"""Cross-platform detector for JLCEDA Pro / EasyEDA Pro desktop CLI installations."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

_MIN_CLI_VERSION = (4, 1, 70)
_RECOMMENDED_VERSION = (4, 1, 118)
_VERSION_RE = re.compile(r"(JLCEDA Pro|EasyEDA Pro)\s+([0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9a-fA-F]+)?)", re.IGNORECASE)


@dataclass
class EdaInstallation:
    """Detected desktop CLI installation metadata."""

    ok: bool
    edition: str = ""
    distribution: str = ""
    product: str = ""
    executable: str = ""
    install_dir: str = ""
    version: str = ""
    build_id: str = ""
    on_path: bool = False
    cli_capable: bool = False
    warnings: list[str] | None = None
    source: str = ""

    def __post_init__(self) -> None:
        if self.warnings is None:
            self.warnings = []

    def to_dict(self) -> dict[str, Any]:
        """Serialize installation info to a plain dictionary."""
        return asdict(self)


def _norm(path: str | Path) -> str:
    return str(path).replace("\\", "/")


def _parse_semver(version_text: str) -> tuple[int, int, int]:
    parts = re.findall(r"\d+", version_text or "")
    nums = [int(x) for x in parts[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def _read_build_id(install_dir: Path) -> str:
    version_file = install_dir / "version"
    if version_file.is_file():
        try:
            text = version_file.read_text(encoding="utf-8", errors="ignore").strip()
            if text:
                return text.splitlines()[0].strip()
        except OSError:
            return ""
    return ""


def _windows_registry_candidates() -> list[tuple[str, str, str]]:
    """Query Windows Uninstall registry keys for installed EDA Pro paths."""
    if sys.platform != "win32":
        return []
    candidates: list[tuple[str, str, str]] = []
    try:
        import winreg
    except ImportError:
        return candidates

    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for idx in range(count):
                    try:
                        name = winreg.EnumKey(key, idx)
                        with winreg.OpenKey(key, name) as item:
                            display_name = ""
                            install_loc = ""
                            try:
                                display_name = str(winreg.QueryValueEx(item, "DisplayName")[0])
                            except OSError:
                                pass
                            try:
                                install_loc = str(winreg.QueryValueEx(item, "InstallLocation")[0])
                            except OSError:
                                pass
                            if not install_loc:
                                continue
                            loc = Path(install_loc.strip().strip('"'))
                            for dist, exe_name in (("lceda-pro", "lceda-pro.exe"), ("easyeda-pro", "easyeda-pro.exe")):
                                exe = loc / exe_name
                                if exe.is_file():
                                    candidates.append((dist, str(exe), "registry"))
                            if "嘉立创EDA" in display_name or "JLCEDA" in display_name:
                                exe = loc / "lceda-pro.exe"
                                if exe.is_file():
                                    candidates.append(("lceda-pro", str(exe), "registry"))
                    except OSError:
                        continue
        except OSError:
            continue
    return candidates


def _candidate_binaries() -> list[tuple[str, str, str]]:
    """Collect candidate (distribution, executable_path, discovery_source) tuples."""
    found: list[tuple[str, str, str]] = []
    for dist in ("lceda-pro", "easyeda-pro"):
        which_path = shutil.which(dist)
        if which_path:
            found.append((dist, which_path, "path"))

    if sys.platform == "win32":
        found.extend(_windows_registry_candidates())
        local_app = os.environ.get("LOCALAPPDATA", "")
        known_roots = [
            Path("C:/Program Files"),
            Path("C:/Program Files (x86)"),
        ]
        if local_app:
            known_roots.extend([Path(local_app) / "Programs", Path(local_app)])
        for root in known_roots:
            for dist in ("lceda-pro", "easyeda-pro"):
                exe = root / dist / f"{dist}.exe"
                if exe.is_file():
                    found.append((dist, str(exe), "known-dir"))
    elif sys.platform == "darwin":
        mac_candidates = [
            ("lceda-pro", "/Applications/JLCEDA Pro.app/Contents/MacOS/lceda-pro"),
            ("easyeda-pro", "/Applications/EasyEDA Pro.app/Contents/MacOS/easyeda-pro"),
            ("lceda-pro", str(Path.home() / "Applications/JLCEDA Pro.app/Contents/MacOS/lceda-pro")),
            ("easyeda-pro", str(Path.home() / "Applications/EasyEDA Pro.app/Contents/MacOS/easyeda-pro")),
        ]
        for dist, path_str in mac_candidates:
            if Path(path_str).is_file():
                found.append((dist, path_str, "app-bundle"))
    else:
        for base in ("/opt", "/usr/local/bin", str(Path.home() / ".local/bin")):
            for dist in ("lceda-pro", "easyeda-pro"):
                p = Path(base) / dist / dist if base == "/opt" else Path(base) / dist
                if p.is_file():
                    found.append((dist, str(p), "known-dir"))

    deduped: list[tuple[str, str, str]] = []
    seen_paths: set[str] = set()
    for dist, raw_exe, src in found:
        try:
            resolved = _norm(Path(raw_exe).resolve())
        except OSError:
            resolved = _norm(raw_exe)
        key = resolved.lower() if sys.platform == "win32" else resolved
        if key not in seen_paths and Path(resolved).is_file():
            seen_paths.add(key)
            deduped.append((dist, resolved, src))
    return deduped


def _probe_help(executable: str, timeout: int) -> tuple[bool, str, str]:
    """Run `<executable> --help` via subprocess and extract product + version."""
    try:
        proc = subprocess.run(
            [executable, "--help"],
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return False, "", ""

    text = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    match = _VERSION_RE.search(text)
    if match:
        return proc.returncode == 0, match.group(2), match.group(0)
    return proc.returncode == 0, "", ""


def detect_eda_cli(
    prefer_edition: str | None = None,
    probe_timeout: int = 20,
    run_probe: bool = True,
) -> EdaInstallation:
    """Detect installed JLCEDA Pro / EasyEDA Pro desktop CLI across platforms."""
    candidates = _candidate_binaries()
    if not candidates:
        return EdaInstallation(
            ok=False,
            warnings=[
                "No JLCEDA Pro or EasyEDA Pro desktop CLI installation was detected. "
                "Install v4.1.70+ (v4.1.118+ recommended) and retry."
            ],
        )

    records: list[EdaInstallation] = []
    editions_present: set[str] = set()
    for dist, exe_path, src in candidates:
        edition = "mainland" if dist == "lceda-pro" else "international"
        product = "JLCEDA Pro" if dist == "lceda-pro" else "EasyEDA Pro"
        editions_present.add(edition)

        install_dir_path = Path(exe_path).parent
        build_id = _read_build_id(install_dir_path)
        which_hit = shutil.which(dist)
        on_path = False
        if which_hit:
            try:
                on_path = _norm(Path(which_hit).resolve()).lower() == exe_path.lower()
            except OSError:
                on_path = True

        cli_capable = True
        version = ""
        if run_probe:
            cli_capable, version, _ = _probe_help(exe_path, probe_timeout)

        warnings: list[str] = []
        if not on_path:
            warnings.append(
                f"Executable '{dist}' is not on PATH; invoke via absolute path '{exe_path}'."
            )
        if version:
            semver = _parse_semver(version)
            if semver < _MIN_CLI_VERSION:
                warnings.append(
                    f"Detected version {version} is below minimum CLI requirement 4.1.70."
                )
            elif semver < _RECOMMENDED_VERSION:
                warnings.append(
                    f"Detected version {version} is older than recommended 4.1.118+ "
                    "(Source wait barriers may be unavailable)."
                )

        records.append(
            EdaInstallation(
                ok=True,
                edition=edition,
                distribution=dist,
                product=product,
                executable=exe_path,
                install_dir=_norm(install_dir_path),
                version=version,
                build_id=build_id,
                on_path=on_path,
                cli_capable=cli_capable,
                warnings=warnings,
                source=src,
            )
        )

    filtered = records
    if prefer_edition:
        pref = prefer_edition.strip().lower()
        matching = [
            r for r in records if r.edition == pref or r.distribution == pref
        ]
        if matching:
            filtered = matching

    selected = max(
        filtered,
        key=lambda r: (
            1 if r.cli_capable else 0,
            _parse_semver(r.version),
            1 if r.on_path else 0,
        ),
    )

    if len(editions_present) > 1 and not prefer_edition:
        selected.warnings.append(
            "Both mainland (lceda-pro) and international (easyeda-pro) editions were found; "
            "pass prefer_edition explicitly to avoid mixing sessions."
        )

    return selected
