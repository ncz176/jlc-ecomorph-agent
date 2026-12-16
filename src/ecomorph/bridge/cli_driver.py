"""Subprocess CLI driver for JLCEDA Pro / EasyEDA Pro with progressive doc & format guards."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any

from .detector import detect_eda_cli


@dataclass
class CliResult:
    """Normalized response envelope from JLCEDA Pro / EasyEDA Pro CLI commands."""

    ok: bool
    command: list[str]
    returncode: int
    value: Any = None
    error: dict[str, Any] | None = None
    logs: list[Any] = field(default_factory=list)
    duration_ms: int | None = None
    raw_stdout: str = ""
    raw_stderr: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize result to a plain dictionary."""
        return asdict(self)


def _norm_path(path: str | Path) -> str:
    return str(path).replace("\\", "/")


def _extract_json_envelope(text: str) -> dict[str, Any] | None:
    stripped = (text or "").strip()
    if not stripped:
        return None
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    for line in reversed(stripped.splitlines()):
        candidate = line.strip()
        if candidate.startswith("{") and candidate.endswith("}"):
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    return None


class LcedaCliDriver:
    """Safe Python subprocess wrapper around `lceda-pro` / `easyeda-pro` CLI."""

    def __init__(
        self,
        executable: str | None = None,
        dry_run: bool = False,
        default_timeout: int = 30,
    ) -> None:
        self.dry_run = dry_run
        self.default_timeout = default_timeout
        if executable:
            self.executable: str | None = _norm_path(executable)
        elif dry_run:
            self.executable = "lceda-pro"
        else:
            detected = detect_eda_cli(run_probe=False)
            self.executable = detected.executable if detected.ok else None

    def run_command(self, args: list[str], timeout: int | None = None) -> CliResult:
        """Execute a CLI command and normalize its JSON or text response envelope."""
        exe_label = self.executable or "lceda-pro"
        full_cmd = [exe_label, *args]

        if self.dry_run:
            return self._simulate_dry_run(full_cmd, args)

        if not self.executable:
            return CliResult(
                ok=False,
                command=full_cmd,
                returncode=-1,
                error={
                    "code": "CLI_NOT_FOUND",
                    "message": "No JLCEDA Pro or EasyEDA Pro CLI executable was detected.",
                },
            )

        effective_timeout = timeout or self.default_timeout
        try:
            proc = subprocess.run(
                full_cmd,
                capture_output=True,
                text=True,
                timeout=effective_timeout,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired as exc:
            return CliResult(
                ok=False,
                command=full_cmd,
                returncode=-1,
                error={
                    "code": "REQUEST_TIMEOUT",
                    "message": f"CLI command timed out after {effective_timeout}s.",
                },
                raw_stdout=exc.stdout if isinstance(exc.stdout, str) else "",
                raw_stderr=exc.stderr if isinstance(exc.stderr, str) else "",
            )
        except OSError as exc:
            return CliResult(
                ok=False,
                command=full_cmd,
                returncode=-1,
                error={
                    "code": "SPAWN_ERROR",
                    "message": str(exc),
                },
            )

        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        envelope = _extract_json_envelope(stdout)
        if envelope is not None and "ok" in envelope:
            ok_flag = bool(envelope.get("ok"))
            return CliResult(
                ok=ok_flag,
                command=full_cmd,
                returncode=proc.returncode,
                value=envelope.get("value"),
                error=envelope.get("error"),
                logs=envelope.get("logs") or [],
                duration_ms=envelope.get("durationMs"),
                raw_stdout=stdout,
                raw_stderr=stderr,
            )

        ok_flag = proc.returncode == 0
        error_obj = None
        if not ok_flag:
            error_obj = {
                "code": "CLI_EXIT_ERROR",
                "message": (stderr or stdout).strip() or f"Process exited with code {proc.returncode}.",
            }
        return CliResult(
            ok=ok_flag,
            command=full_cmd,
            returncode=proc.returncode,
            value=stdout.strip(),
            error=error_obj,
            raw_stdout=stdout,
            raw_stderr=stderr,
        )

    def _simulate_dry_run(self, full_cmd: list[str], args: list[str]) -> CliResult:
        if args == ["doctor"]:
            value: Any = {
                "endpoint": "DRY_RUN_ENDPOINT",
                "connected": False,
                "bridgeVersion": None,
                "versionMatch": None,
                "dryRun": True,
            }
        elif args == ["mode", "query"]:
            value = {"mode": "HALF_OFFLINE", "dryRun": True}
        elif args and args[0] == "open":
            value = {"sessionId": "dry-run-session-1", "headless": True, "dryRun": True}
        elif args[:2] == ["format", "validate"]:
            value = {"ok": True, "summary": {"errors": 0, "warnings": 0}, "problems": [], "dryRun": True}
        else:
            value = {"dryRun": True, "args": args}
        return CliResult(
            ok=True,
            command=full_cmd,
            returncode=0,
            value=value,
            duration_ms=0,
        )

    def doctor(self) -> CliResult:
        """Probe the local editor bridge status."""
        return self.run_command(["doctor"])

    def mode_query(self) -> CliResult:
        """Query the desktop client run mode (`ONLINE`, `HALF_OFFLINE`, `OFFLINE`)."""
        return self.run_command(["mode", "query"])

    def help_summary(self, command: str | None = None) -> CliResult:
        """Read top-level or command-specific `--help` output from the installed CLI."""
        args = [command, "--help"] if command else ["--help"]
        return self.run_command(args)

    def doc_query(
        self,
        namespace: str = "api",
        search: str | None = None,
        class_name: str | None = None,
        method_name: str | None = None,
    ) -> CliResult:
        """Query `doc api` / `doc format` / `doc external` progressively to protect context."""
        if namespace not in {"api", "format", "external"}:
            return CliResult(
                ok=False,
                command=["doc", namespace],
                returncode=-1,
                error={
                    "code": "INVALID_NAMESPACE",
                    "message": f"Unsupported doc namespace '{namespace}'. Expected api, format, or external.",
                },
            )

        if not any((search, class_name, method_name)):
            return CliResult(
                ok=False,
                command=["doc", namespace],
                returncode=-1,
                error={
                    "code": "PROGRESSIVE_DOC_REQUIRED",
                    "message": (
                        "Bare `doc` listing is blocked to prevent dumping hundreds of entries into context. "
                        "Provide --search, --class-name, or --method-name."
                    ),
                },
            )

        if search and (class_name or method_name):
            return CliResult(
                ok=False,
                command=["doc", namespace],
                returncode=-1,
                error={
                    "code": "INVALID_QUERY",
                    "message": "--search is mutually exclusive with --class-name and --method-name.",
                },
            )

        args = ["doc", namespace]
        if search:
            args.extend(["--search", search])
        if class_name:
            args.extend(["--class-name", class_name])
        if method_name:
            args.extend(["--method-name", method_name])
        return self.run_command(args)

    def open_project(self, project_path: str | Path, headless: bool = True) -> CliResult:
        """Open a `.eprj3` / `.eprj2` / `.eprj` project and return a session ID."""
        args = ["open", "--path", _norm_path(project_path), "--headless", "true" if headless else "false"]
        return self.run_command(args)

    def close_session(self, session_id: str, destroy: bool = True) -> CliResult:
        """Close a CLI-opened session (destroying its headless/GUI renderer window by default)."""
        args = ["session", "close", "--session", str(session_id)]
        if destroy:
            args.append("--destroy")
        return self.run_command(args)

    def invoke_js(
        self,
        session_id: str,
        code: str,
        args: dict[str, Any] | None = None,
        timeout_ms: int = 60000,
        ext_uuid: str = "eda",
        fn_name: str = "run",
    ) -> CliResult:
        """Execute JavaScript inside an editor session via `--code-file` (avoiding 32KB cmd limit)."""
        if args is not None and not isinstance(args, dict):
            return CliResult(
                ok=False,
                command=["invoke"],
                returncode=-1,
                error={
                    "code": "INVALID_ARGS",
                    "message": "`args` must be a JSON object (dict) or None.",
                },
            )

        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".js",
                encoding="utf-8",
                delete=False,
            ) as tmp:
                tmp.write(code)
                tmp_path = tmp.name

            cmd = [
                "invoke",
                "--session",
                str(session_id),
                "--code-file",
                _norm_path(tmp_path),
                "--fn",
                fn_name,
                "--ext-uuid",
                ext_uuid,
                "--timeout",
                str(int(timeout_ms)),
            ]
            if args is not None:
                cmd.extend(["--args", json.dumps(args, ensure_ascii=False)])

            proc_timeout = max(self.default_timeout, int(timeout_ms / 1000) + 15)
            res = self.run_command(cmd, timeout=proc_timeout)
            # Propagate inner Source API failure object if JS returned `{ok: false, error: ...}`
            if res.ok and isinstance(res.value, dict) and res.value.get("ok") is False and "error" in res.value:
                res.ok = False
                res.error = res.value.get("error")
            return res
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def validate_format(
        self,
        file_path: str | Path,
        lenient: bool = False,
        max_problems: int | None = None,
    ) -> CliResult:
        """Validate an `.esch2`/`.epcb2`/`.epan2` record stream and inspect nested `value.ok`."""
        args = ["format", "validate", "--file", _norm_path(file_path)]
        if lenient:
            args.extend(["--lenient", "true"])
        if max_problems is not None:
            args.extend(["--max-problems", str(int(max_problems))])

        res = self.run_command(args)
        if res.ok and isinstance(res.value, dict) and res.value.get("ok") is False:
            res.ok = False
            res.error = {
                "code": "FORMAT_VALIDATION_FAILED",
                "message": "Format validation reported schema or structural errors.",
                "summary": res.value.get("summary"),
                "problems": res.value.get("problems", []),
            }
        return res

    def build_workflow_preview(self, project_path: str | Path) -> dict[str, Any]:
        """Return the ordered CLI + TransactionGuard execution plan for a `.eprj3` project."""
        norm_proj = _norm_path(project_path)
        return {
            "project_path": norm_proj,
            "executable": self.executable or "lceda-pro",
            "steps": [
                "1. Begin TransactionGuard atomic snapshot + SHA-256 manifest on .eprj3 folder",
                f"2. Open project session headless: open --path {norm_proj} --headless true",
                "3. Read/mutate via Source APIs or canvas fallback; await waitForPersistReady + waitForAllDocsConsistent",
                "4. Run SCH_Drc.check / PCB_Drc.checkDetailed and export netlist, BOM, Gerber, PNG preview",
                "5. Close CLI-created session with session close --session <id> --destroy",
                "6. Commit snapshot if DRC/safety gates pass; otherwise rollback byte-for-byte",
            ],
        }
