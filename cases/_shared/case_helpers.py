"""Shared headless JLCEDA Pro case builder & sanitization helpers."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_SCRIPTS = Path.home() / ".gemini" / "config" / "skills" / "easyeda-eprj3" / "scripts"
BUILD_JS = SKILLS_SCRIPTS / "build.js"
EDA_JS = SKILLS_SCRIPTS / "eda.js"
DRC_JS = SKILLS_SCRIPTS / "drc.js"
POUR_DRC_JS = Path(__file__).resolve().parent / "pour_and_drc.js"


def sanitize_personal_text(text: str) -> str:
    """Replace local Windows username occurrences with generic '<user>' placeholder."""
    u = os.environ.get("USERNAME", "").strip()
    if u:
        text = text.replace(u, "developer").replace(u.lower(), "developer")
    return text


def write_clean_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sanitize_personal_text(text), encoding="utf-8")


def run_cmd(
    cmd: list[str],
    cwd: Path | None = None,
    check: bool = True,
    timeout: int = 240,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def probe_sheet_pins(design: dict[str, Any], case_dir: Path, tmp_name: str) -> dict[str, dict[str, list[int]]]:
    tmp_json = case_dir / f"_tmp_{tmp_name}.json"
    tmp_geom = case_dir / f"_tmp_geom_{tmp_name}"
    try:
        tmp_json.write_text(json.dumps(design, ensure_ascii=False, indent=2), encoding="utf-8")
        res = run_cmd(["node", str(BUILD_JS), "--design", str(tmp_json), "--dir", str(tmp_geom), "--geometry"], cwd=case_dir)
        geom = json.loads(res.stdout)
        return {
            p["ref"]: {str(pin["num"]): [int(pin["sheetAt"][0]), int(pin["sheetAt"][1])] for pin in p.get("pins", [])}
            for p in geom["parts"]
        }
    finally:
        if tmp_json.exists():
            tmp_json.unlink()
        if tmp_geom.exists():
            shutil.rmtree(tmp_geom, ignore_errors=True)


def dedupe_pts(pts: list[list[int]]) -> list[list[int]]:
    out: list[list[int]] = []
    for pt in pts:
        if not out or out[-1] != pt:
            out.append(pt)
    return out


def assert_orthogonal(wires: list[dict[str, Any]]) -> None:
    for idx, w in enumerate(wires):
        w["points"] = dedupe_pts(w["points"])
        pts = w["points"]
        if len(pts) < 2:
            raise ValueError(f"Wire[{idx}] net={w.get('net')} collapsed to <2 points: {pts}")
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            if (x1 != x2 and y1 != y2) or (x1 == x2 and y1 == y2):
                raise ValueError(f"Wire[{idx}] net={w.get('net')} seg {i} invalid: {pts[i]} -> {pts[i+1]}")


def add_ortho_wire(wires: list[dict[str, Any]], net: str, p1: list[int], p2: list[int], mid_x: int | None = None) -> None:
    if p1[0] == p2[0] or p1[1] == p2[1]:
        wires.append({"net": net, "points": [p1, p2]})
    else:
        mx = mid_x if mid_x is not None else (p1[0] + p2[0]) // 2
        wires.append({"net": net, "points": [p1, [mx, p1[1]], [mx, p2[1]], p2]})


def route_pour_drc_and_capture(
    case_dir: Path,
    project_dir: Path,
    design_json_path: Path,
    board_w: int,
    board_h: int,
    shots_dir: Path,
    vias: list[list[int]] | None = None,
    prefix: str = "v2",
) -> dict[str, Any]:
    """Run real JLCEDA Pro route -> pour + stitching vias + client DRC -> sch-drc -> netlist -> local DRC -> screenshots."""
    route_res = run_cmd(["node", str(EDA_JS), "route", "--dir", str(project_dir)], cwd=case_dir, timeout=240)
    write_clean_text(case_dir / f"{prefix}_route_result.json", route_res.stdout)

    pour_args: dict[str, Any] = {"width": board_w, "height": board_h, "margin": 30}
    if vias:
        pour_args["vias"] = vias
    pour_res = run_cmd(
        [
            "node", str(EDA_JS), "run",
            "--dir", str(project_dir),
            "--file", str(POUR_DRC_JS),
            "--args", json.dumps(pour_args),
            "--pcb", "--save",
        ],
        cwd=case_dir,
        timeout=240,
    )
    write_clean_text(case_dir / f"{prefix}_pour_result.json", pour_res.stdout)

    sch_drc_res = run_cmd(["node", str(EDA_JS), "sch-drc", "--dir", str(project_dir)], cwd=case_dir, check=False, timeout=180)
    write_clean_text(case_dir / f"{prefix}_sch_drc.json", sch_drc_res.stdout)

    net_res = run_cmd(
        ["node", str(EDA_JS), "netlist", "--dir", str(project_dir), "--out", str(case_dir / f"{prefix}_netlist.json")],
        cwd=case_dir,
        timeout=180,
    )

    drc_res = run_cmd(
        ["node", str(DRC_JS), "--dir", str(project_dir), "--design", str(design_json_path), "--json"],
        cwd=case_dir,
        check=False,
        timeout=60,
    )
    local_drc_json = json.loads(drc_res.stdout)
    # JLCEDA Pro incremental saves leave empty-body tombstone LINE records (`|||` -> startX=undefined),
    # which drc.js parses as [null, null] tracks. Separate real geometric findings accurately.
    real_findings = [f for f in local_drc_json.get("findings", []) if f.get("at") != [None, None]]
    local_drc_json["real_errors"] = sum(1 for f in real_findings if f.get("level") == "error")
    local_drc_json["real_findings"] = real_findings
    write_clean_text(case_dir / f"{prefix}_pcb_drc.json", json.dumps(local_drc_json, ensure_ascii=False, indent=2))

    if shots_dir.exists():
        shutil.rmtree(shots_dir)
    run_cmd(["node", str(EDA_JS), "screenshot", "--dir", str(project_dir), "--out", str(shots_dir), "--doc", "sch"], cwd=case_dir, timeout=120)
    run_cmd(["node", str(EDA_JS), "screenshot", "--dir", str(project_dir), "--out", str(shots_dir), "--doc", "pcb"], cwd=case_dir, timeout=120)

    return {
        "route": json.loads(route_res.stdout),
        "pour_and_client_drc": json.loads(pour_res.stdout),
        "sch_drc": json.loads(sch_drc_res.stdout),
        "netlist_stats": json.loads(net_res.stdout),
        "local_pcb_drc": local_drc_json,
        "local_pcb_drc_exit": 0 if local_drc_json["real_errors"] == 0 else drc_res.returncode,
    }
