"""Build real JLCEDA Pro .eprj3 projects (V1 buggy & V2 EcoMorph-healed) and capture real screenshots."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
CASE_DIR = Path(__file__).resolve().parent
SKILLS_SCRIPTS = Path.home() / ".gemini" / "config" / "skills" / "easyeda-eprj3" / "scripts"
BUILD_JS = SKILLS_SCRIPTS / "build.js"
EDA_JS = SKILLS_SCRIPTS / "eda.js"
DRC_JS = SKILLS_SCRIPTS / "drc.js"


def run_cmd(
    cmd: list[str],
    cwd: Path | None = None,
    check: bool = True,
    timeout: int = 180,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or CASE_DIR),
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


def make_base_parts(
    include_cc_fixes: bool,
) -> tuple[list[dict], list[dict], dict[str, list[int]], dict[str, list[int]]]:
    parts: list[dict] = [
        {
            "id": "J1",
            "name": "USB_C_16P",
            "value": "TYPE-C-16P",
            "symbol": {
                "name": "USB_C_PWR",
                "designator": "J",
                "pitch": 40,
                # Ordered bottom -> top so GND sits below VBUS in Y-up coords
                "pins": [
                    "B1A12:GND:P:L",
                    "A1B12:GND:P:L",
                    "B4A9:VBUS:P:L",
                    "A4B9:VBUS:P:L",
                    "B5:CC2:B:R",
                    "A5:CC1:B:R",
                ],
            },
            "footprint": {
                "name": "USB-C_SMD-TYPE-C-31-M-12_1_PWR",
                "designator": "J",
                "pads": [
                    ["A4B9", -94.5, -97.4, 23.6, 51.2],
                    ["A1B12", -126, -97.4, 23.6, 51.2],
                    ["A5", -49.2, -97.4, 11.8, 51.2],
                    ["B5", 68.9, -97.4, 11.8, 51.2],
                    ["B4A9", 94.5, -97.4, 23.6, 51.2],
                    ["B1A12", 126, -97.4, 23.6, 51.2],
                ],
                "outline": [-194, -123, 194, 123],
            },
            "pins": {"A4B9": "VBUS", "B4A9": "VBUS", "A1B12": "GND", "B1A12": "GND", "A5": "CC1", "B5": "CC2"},
        },
        {
            "id": "C1",
            "symbol": "CAP",
            "footprint": "C0603",
            "value": "10uF/16V" if include_cc_fixes else "10uF/6.3V",
            "pins": {"1": "VBUS", "2": "GND"},
        },
        {
            "id": "U1",
            "name": "NE555DR",
            "value": "NE555",
            "pinoutSource": "TI NE555 SOIC-8 datasheet pinout",
            "symbol": {
                "name": "NE555_SYM",
                "designator": "U",
                "pitch": 40,
                # Ordered bottom -> top in Y-up coords
                "pins": [
                    "2:TRIG:I:L",
                    "6:THRES:I:L",
                    "7:DISCH:I:L",
                    "4:RESET:I:L",
                    "8:VCC:P:L",
                    "1:GND:P:R",
                    "5:CONT:B:R",
                    "3:OUT:O:R",
                ],
            },
            "footprint": {"auto": "SOP8"},
            "pins": {"1": "GND", "2": "TRIG", "3": "PWM_OUT", "4": "VBUS", "5": "CTRL", "6": "TRIG", "7": "DISCH", "8": "VBUS"},
        },
        {"id": "R1", "symbol": "RES", "footprint": "R0603", "value": "10k", "pins": {"1": "VBUS", "2": "DISCH"}},
        {"id": "R2", "symbol": "RES", "footprint": "R0603", "value": "47k", "pins": {"1": "DISCH", "2": "TRIG"}},
        {"id": "C2", "symbol": "CAP", "footprint": "C0603", "value": "100nF/16V", "pins": {"1": "VBUS", "2": "GND"}},
        {"id": "C3", "symbol": "CAP", "footprint": "C0603", "value": "22uF/16V", "pins": {"1": "TRIG", "2": "GND"}},
        {"id": "C4", "symbol": "CAP", "footprint": "C0603", "value": "10nF/16V", "pins": {"1": "CTRL", "2": "GND"}},
        {"id": "R3", "symbol": "RES", "footprint": "R0603", "value": "10k", "pins": {"1": "PWM_OUT", "2": "BASE"}},
        {"id": "C5", "symbol": "CAP", "footprint": "C0603", "value": "47uF/16V", "pins": {"1": "BASE", "2": "GND"}},
        {
            "id": "Q1",
            "name": "SS8050",
            "value": "SS8050",
            "pinoutSource": "CJ SS8050 SOT-23 datasheet pinout",
            "symbol": {
                "name": "NPN_SOT23",
                "designator": "Q",
                "pitch": 30,
                "pins": ["1:B:I:L", "2:E:O:R", "3:C:P:R"],
            },
            "footprint": {"auto": "SOT23"},
            "pins": {"1": "BASE", "2": "LED_E", "3": "VBUS"},
        },
        {"id": "R4", "symbol": "RES", "footprint": "R0603", "value": "330R", "pins": {"1": "LED_E", "2": "LED_A"}},
        {
            "id": "D1",
            "symbol": "LED",
            "footprint": "LED0603",
            "value": "BLUE",
            "polarity": {"1": "+", "2": "-"},
            "pins": {"1": "LED_A", "2": "GND"},
        },
    ]

    power_parts = ["J1", "C1"]
    if include_cc_fixes:
        parts.insert(1, {"id": "R_CC1", "symbol": "RES", "footprint": "R0603", "value": "5.1k", "pins": {"1": "CC1", "2": "GND"}})
        parts.insert(2, {"id": "R_CC2", "symbol": "RES", "footprint": "R0603", "value": "5.1k", "pins": {"1": "CC2", "2": "GND"}})
        power_parts = ["J1", "R_CC1", "R_CC2", "C1"]

    blocks = [
        {"title": "USB-C POWER", "parts": power_parts},
        {"title": "NE555 OSCILLATOR", "parts": ["U1", "R1", "R2", "C2", "C3", "C4"]},
        {"title": "BREATHING LED", "parts": ["R3", "C5", "Q1", "R4", "D1"]},
    ]

    sch_place: dict[str, list[int]] = {
        "J1": [260, 460, 0],
        "C1": [120, 390, 270],
        "U1": [680, 440, 0],
        "R1": [540, 520, 270],
        "R2": [540, 440, 270],
        "C2": [470, 370, 270],
        "C3": [540, 340, 270],
        "C4": [780, 360, 270],
        "R3": [840, 440, 0],
        "C5": [900, 350, 270],
        "Q1": [1000, 440, 0],
        "R4": [1100, 425, 0],
        "D1": [1200, 425, 0],
    }
    if include_cc_fixes:
        sch_place["R_CC1"] = [380, 475, 0]
        sch_place["R_CC2"] = [380, 435, 0]

    pcb_place: dict[str, list[int]] = {
        "J1": [210, 500, 270],
        "R_CC1": [455, 320, 90],
        "R_CC2": [455, 680, 90],
        "C1": [555, 500, 90],
        "C2": [675, 750, 0],
        "R1": [665, 575, 90],
        "R2": [665, 355, 90],
        "U1": [835, 500, 0],
        "C3": [790, 200, 0],
        "C4": [975, 245, 90],
        "R3": [1065, 545, 0],
        "C5": [1135, 285, 90],
        "Q1": [1255, 545, 0],
        "R4": [1390, 520, 90],
        "D1": [1500, 520, 90],
    }
    if not include_cc_fixes:
        pcb_place.pop("R_CC1")
        pcb_place.pop("R_CC2")

    return parts, blocks, sch_place, pcb_place


def probe_sheet_pins(design: dict, tmp_name: str) -> dict[str, dict[str, list[int]]]:
    tmp_json = CASE_DIR / f"_tmp_{tmp_name}.json"
    tmp_geom_dir = CASE_DIR / "_tmp_geom_out"
    try:
        tmp_json.write_text(json.dumps(design, ensure_ascii=False, indent=2), encoding="utf-8")
        res = run_cmd(["node", str(BUILD_JS), "--design", str(tmp_json), "--dir", str(tmp_geom_dir), "--geometry"])
        geom = json.loads(res.stdout)
        out: dict[str, dict[str, list[int]]] = {}
        for p in geom["parts"]:
            out[p["ref"]] = {str(pin["num"]): [int(pin["sheetAt"][0]), int(pin["sheetAt"][1])] for pin in p.get("pins", [])}
        return out
    finally:
        if tmp_json.exists():
            tmp_json.unlink()
        if tmp_geom_dir.exists():
            shutil.rmtree(tmp_geom_dir, ignore_errors=True)


def _dedupe_pts(pts: list[list[int]]) -> list[list[int]]:
    out: list[list[int]] = []
    for pt in pts:
        if not out or out[-1] != pt:
            out.append(pt)
    return out


def _assert_orthogonal(wires: list[dict]) -> None:
    for idx, w in enumerate(wires):
        w["points"] = _dedupe_pts(w["points"])
        pts = w["points"]
        if len(pts) < 2:
            raise ValueError(f"Wire[{idx}] net={w.get('net')} collapsed to <2 points: {pts}")
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            if (x1 != x2 and y1 != y2) or (x1 == x2 and y1 == y2):
                raise ValueError(f"Wire[{idx}] net={w.get('net')} seg {i} invalid: {pts[i]} -> {pts[i+1]}")


def build_sch_wires_and_flags(
    pins: dict[str, dict[str, list[int]]],
    include_cc_fixes: bool,
) -> tuple[list[dict], list[dict]]:
    wires: list[dict] = []
    flags: list[dict] = []

    def add_pwr_up(pt: list[int], net: str = "VBUS") -> None:
        stub = [pt[0], pt[1] + 20]
        wires.append({"net": net, "points": [pt, stub], "label": False})
        flags.append({"net": net, "at": stub, "kind": "up"})

    def add_gnd(pt: list[int], dy: int = -20) -> None:
        stub = [pt[0], pt[1] + dy]
        wires.append({"net": "GND", "points": [pt, stub], "label": False})
        flags.append({"net": "GND", "at": stub, "kind": "down"})

    # 1. J1 VBUS pins + C1.1 (top rail going UP)
    j_v1 = pins["J1"]["A4B9"]
    j_v2 = pins["J1"]["B4A9"]
    c1_p1 = pins["C1"]["1"]
    top_vbus = max(j_v1[1], j_v2[1])
    bot_vbus = min(j_v1[1], j_v2[1])
    wires.append({"net": "VBUS", "points": [j_v1, [160, j_v1[1]], [160, bot_vbus], [160, top_vbus + 35]], "label": False})
    wires.append({"net": "VBUS", "points": [j_v2, [160, j_v2[1]]], "label": False})
    wires.append({"net": "VBUS", "points": [c1_p1, [c1_p1[0], top_vbus], [160, top_vbus]], "label": False})
    flags.append({"net": "VBUS", "at": [160, top_vbus + 35], "kind": "up"})
    add_gnd(pins["C1"]["2"])

    # 2. J1 GND pins (bottom rail going DOWN)
    j_g1 = pins["J1"]["A1B12"]
    j_g2 = pins["J1"]["B1A12"]
    top_gnd = max(j_g1[1], j_g2[1])
    bot_gnd = min(j_g1[1], j_g2[1])
    wires.append({"net": "GND", "points": [j_g1, [190, j_g1[1]], [190, bot_gnd], [190, bot_gnd - 35]], "label": False})
    wires.append({"net": "GND", "points": [j_g2, [190, j_g2[1]]], "label": False})
    flags.append({"net": "GND", "at": [190, bot_gnd - 35], "kind": "down"})

    # 3. CC1 / CC2
    j_cc1 = pins["J1"]["A5"]
    j_cc2 = pins["J1"]["B5"]
    if include_cc_fixes:
        r_cc1_p1 = pins["R_CC1"]["1"]
        r_cc2_p1 = pins["R_CC2"]["1"]
        if j_cc1[1] == r_cc1_p1[1]:
            wires.append({"net": "CC1", "points": [j_cc1, r_cc1_p1]})
        else:
            wires.append({"net": "CC1", "points": [j_cc1, [330, j_cc1[1]], [330, r_cc1_p1[1]], r_cc1_p1]})
        if j_cc2[1] == r_cc2_p1[1]:
            wires.append({"net": "CC2", "points": [j_cc2, r_cc2_p1]})
        else:
            wires.append({"net": "CC2", "points": [j_cc2, [340, j_cc2[1]], [340, r_cc2_p1[1]], r_cc2_p1]})
        add_gnd(pins["R_CC1"]["2"])
        add_gnd(pins["R_CC2"]["2"])
    else:
        wires.append({"net": "CC1", "points": [j_cc1, [j_cc1[0] + 50, j_cc1[1]]]})
        wires.append({"net": "CC2", "points": [j_cc2, [j_cc2[0] + 50, j_cc2[1]]]})

    # 4. NE555 VBUS (pins 8 & 4 at top-left)
    u_vcc = pins["U1"]["8"]
    u_rst = pins["U1"]["4"]
    vbus_flag_y = max(u_vcc[1], u_rst[1]) + 35
    wires.append({"net": "VBUS", "points": [u_vcc, [600, u_vcc[1]], [600, u_rst[1]], [600, vbus_flag_y]], "label": False})
    wires.append({"net": "VBUS", "points": [u_rst, [600, u_rst[1]]], "label": False})
    flags.append({"net": "VBUS", "at": [600, vbus_flag_y], "kind": "up"})

    add_pwr_up(pins["C2"]["1"])
    add_gnd(pins["C2"]["2"])

    # 5. DISCH: R1.2 -> R2.1 and tee at mid_y -> U1.7
    r1_p2 = pins["R1"]["2"]
    r2_p1 = pins["R2"]["1"]
    u_disch = pins["U1"]["7"]
    tee_disch = [r1_p2[0], (r1_p2[1] + r2_p1[1]) // 2]
    wires.append({"net": "DISCH", "points": [r1_p2, tee_disch, r2_p1]})
    wires.append({"net": "DISCH", "points": [tee_disch, [590, tee_disch[1]], [590, u_disch[1]], u_disch]})
    add_pwr_up(pins["R1"]["1"])

    # 6. TRIG: R2.2 -> C3.1 and branch right to U1.6 & U1.2
    r2_p2 = pins["R2"]["2"]
    c3_p1 = pins["C3"]["1"]
    u_thres = pins["U1"]["6"]
    u_trig = pins["U1"]["2"]
    tee_trig = [r2_p2[0], u_trig[1]]
    wires.append({"net": "TRIG", "points": [r2_p2, tee_trig, c3_p1]})
    wires.append({"net": "TRIG", "points": [tee_trig, [605, tee_trig[1]], u_trig]})
    wires.append({"net": "TRIG", "points": [[605, tee_trig[1]], [605, u_thres[1]], u_thres]})
    add_gnd(pins["C3"]["2"])

    # 7. U1 right side: pin 1 GND, pin 5 CTRL -> C4, pin 3 OUT -> R3
    u_gnd = pins["U1"]["1"]
    wires.append({"net": "GND", "points": [u_gnd, [755, u_gnd[1]], [755, u_gnd[1] - 40]], "label": False})
    flags.append({"net": "GND", "at": [755, u_gnd[1] - 40], "kind": "down"})

    u_ctrl = pins["U1"]["5"]
    c4_p1 = pins["C4"]["1"]
    wires.append({"net": "CTRL", "points": [u_ctrl, [c4_p1[0], u_ctrl[1]], c4_p1]})
    add_gnd(pins["C4"]["2"])

    # 8. Breathing LED output stage (orthogonal safe routing)
    def add_ortho(net: str, p1: list[int], p2: list[int]) -> None:
        if p1[0] == p2[0] or p1[1] == p2[1]:
            wires.append({"net": net, "points": [p1, p2]})
        else:
            mx = (p1[0] + p2[0]) // 2
            wires.append({"net": net, "points": [p1, [mx, p1[1]], [mx, p2[1]], p2]})

    add_ortho("PWM_OUT", pins["U1"]["3"], pins["R3"]["1"])
    tee_base = [pins["C5"]["1"][0], pins["R3"]["2"][1]]
    wires.append({"net": "BASE", "points": [pins["R3"]["2"], tee_base]})
    add_ortho("BASE", tee_base, pins["Q1"]["1"])
    wires.append({"net": "BASE", "points": [pins["C5"]["1"], tee_base]})
    add_gnd(pins["C5"]["2"])

    add_pwr_up(pins["Q1"]["3"])
    add_ortho("LED_E", pins["Q1"]["2"], pins["R4"]["1"])
    add_ortho("LED_A", pins["R4"]["2"], pins["D1"]["1"])
    add_gnd(pins["D1"]["2"])

    _assert_orthogonal(wires)
    return wires, flags


def main() -> None:
    # 1. Build V1 (buggy schematic)
    v1_parts, v1_blocks, v1_sch_place, _ = make_base_parts(include_cc_fixes=False)
    v1_design = {
        "name": "USBC_555_Breather_V1",
        "board": {"width": 1600, "height": 1000, "layers": 2},
        "powers": {"VBUS": "up", "GND": "down"},
        "blocks": v1_blocks,
        "parts": v1_parts,
        "sch": {"place": v1_sch_place, "wires": []},
    }
    v1_pins = probe_sheet_pins(v1_design, "v1")
    v1_wires, v1_flags = build_sch_wires_and_flags(v1_pins, include_cc_fixes=False)
    v1_design["sch"]["wires"] = v1_wires
    v1_design["sch"]["flags"] = v1_flags
    v1_json_path = CASE_DIR / "v1_buggy_design.json"
    v1_json_path.write_text(json.dumps(v1_design, ensure_ascii=False, indent=2), encoding="utf-8")

    v1_dir = CASE_DIR / "v1_buggy_eprj3"
    run_cmd(["node", str(BUILD_JS), "--design", str(v1_json_path), "--dir", str(v1_dir), "--force", "--schematic-only", "--allow-erc", "--allow-intent"])
    v1_shots = CASE_DIR / "screenshots_v1"
    if v1_shots.exists():
        shutil.rmtree(v1_shots)
    run_cmd(["node", str(EDA_JS), "screenshot", "--dir", str(v1_dir), "--out", str(v1_shots), "--doc", "sch"], timeout=120)
    print("V1 screenshot exported:", [p.name for p in v1_shots.glob("*.png")])

    # 2. Run EcoMorph-EDA Audit & ECO Plan on V1 semantic snapshot
    v1_sem = {
        "project_name": "USBC_555_Breather_Case01",
        "components": {
            "J1": {
                "name": "USB_C_16P",
                "part_number": "TYPE-C-31-M-12",
                "category": "usb_c",
                "locked": True,
                "pins": {"VBUS": "VBUS", "GND": "GND", "CC1": "CC1", "CC2": "CC2"},
            },
            "U_USB": {
                "name": "USB_VBUS_RAIL",
                "category": "power",
                "voltage_domain": "5.0V",
                "v_out": 5.0,
                "pins": {"VOUT": "VBUS", "GND": "GND"},
            },
            "C1": {
                "name": "C_VBUS_BULK",
                "category": "capacitor",
                "value": "10uF",
                "rated_voltage": 6.3,
                "pins": {"1": "VBUS", "2": "GND"},
            },
            "U1": {
                "name": "NE555DR",
                "part_number": "NE555DR",
                "category": "timer",
                "voltage_domain": "5.0V",
                "locked": True,
                "pins": {"VCC": "VBUS", "GND": "GND", "OUT": "PWM_OUT"},
            },
        },
        "nets": {
            "VBUS": {"voltage": 5.0},
            "GND": {"voltage": 0.0},
            "CC1": {},
            "CC2": {},
            "PWM_OUT": {"voltage": 5.0},
        },
        "constraints": {
            "outline_locked": True,
            "board_size_mm": [40.64, 25.4],
            "locked_components": ["J1", "U1"],
            "locked_nets": ["GND"],
        },
    }
    v1_sem_path = CASE_DIR / "v1_semantic.json"
    v1_sem_path.write_text(json.dumps(v1_sem, ensure_ascii=False, indent=2), encoding="utf-8")

    audit_proc = run_cmd([
        sys.executable, "-m", "ecomorph.cli", "audit",
        "--input", str(v1_sem_path),
        "--heal-output", str(CASE_DIR / "v2_healed_semantic.json"),
        "--json",
    ], cwd=REPO_ROOT)
    (CASE_DIR / "v1_audit_report.json").write_text(audit_proc.stdout, encoding="utf-8")

    eco_proc = run_cmd([
        sys.executable, "-m", "ecomorph.cli", "eco-plan",
        "--input", str(v1_sem_path),
        "--output", str(CASE_DIR / "ECO.md"),
        "--json",
    ], cwd=REPO_ROOT)
    (CASE_DIR / "v1_eco_plan.json").write_text(eco_proc.stdout, encoding="utf-8")
    print("EcoMorph audit & ECO.md generated.")

    # 3. Build V2 (healed schematic + 2-layer PCB -> client route -> client GND pour -> sch-drc -> drc -> screenshot)
    v2_parts, v2_blocks, v2_sch_place, v2_pcb_place = make_base_parts(include_cc_fixes=True)
    v2_design = {
        "name": "USBC_555_Breather_V2",
        "board": {"width": 1600, "height": 1000, "layers": 2},
        "powers": {"VBUS": "up", "GND": "down"},
        "blocks": v2_blocks,
        "parts": v2_parts,
        "sch": {"place": v2_sch_place, "wires": []},
        "pcb": {
            "mode": "placed-only",
            "place": v2_pcb_place,
            "rules": {"clearance": 4.0, "trackWidth": 6, "edgeClearance": 10},
        },
    }
    v2_pins = probe_sheet_pins(v2_design, "v2")
    v2_wires, v2_flags = build_sch_wires_and_flags(v2_pins, include_cc_fixes=True)
    v2_design["sch"]["wires"] = v2_wires
    v2_design["sch"]["flags"] = v2_flags
    v2_json_path = CASE_DIR / "v2_healed_design.json"
    v2_json_path.write_text(json.dumps(v2_design, ensure_ascii=False, indent=2), encoding="utf-8")

    v2_dir = CASE_DIR / "v2_healed_eprj3"
    run_cmd(["node", str(BUILD_JS), "--design", str(v2_json_path), "--dir", str(v2_dir), "--force", "--report", str(CASE_DIR / "v2_build_report.json")])

    # Route using real JLCEDA Pro auto-router + add 2-layer GND pour
    route_res = run_cmd(["node", str(EDA_JS), "route", "--dir", str(v2_dir)], timeout=180)
    (CASE_DIR / "v2_route_result.json").write_text(route_res.stdout, encoding="utf-8")

    pour_res = run_cmd(
        ["node", str(EDA_JS), "run", "--dir", str(v2_dir), "--file", str(CASE_DIR / "pour_and_drc.js"), "--pcb", "--save"],
        timeout=240,
    )
    (CASE_DIR / "v2_pour_result.json").write_text(pour_res.stdout, encoding="utf-8")

    # Run official sch-drc, netlist, and local routed DRC
    sch_drc_res = run_cmd(["node", str(EDA_JS), "sch-drc", "--dir", str(v2_dir)], check=False, timeout=180)
    (CASE_DIR / "v2_sch_drc.json").write_text(sch_drc_res.stdout, encoding="utf-8")

    net_res = run_cmd(["node", str(EDA_JS), "netlist", "--dir", str(v2_dir), "--out", str(CASE_DIR / "v2_netlist.json")], timeout=180)
    print("Netlist stats:", net_res.stdout.strip())

    drc_res = run_cmd(
        ["node", str(DRC_JS), "--dir", str(v2_dir), "--design", str(v2_json_path), "--json"],
        check=False,
        timeout=60,
    )
    (CASE_DIR / "v2_pcb_drc.json").write_text(drc_res.stdout, encoding="utf-8")
    print("Local PCB DRC exit:", drc_res.returncode)

    # Export real JLCEDA Pro screenshots for V2 sch and pcb
    v2_shots = CASE_DIR / "screenshots_v2"
    if v2_shots.exists():
        shutil.rmtree(v2_shots)
    run_cmd(["node", str(EDA_JS), "screenshot", "--dir", str(v2_dir), "--out", str(v2_shots), "--doc", "sch"], timeout=120)
    run_cmd(["node", str(EDA_JS), "screenshot", "--dir", str(v2_dir), "--out", str(v2_shots), "--doc", "pcb"], timeout=120)
    print("V2 screenshots exported:", [p.name for p in v2_shots.glob("*.png")])


if __name__ == "__main__":
    main()
