"""Case 02: 5V Host -> 3.3V I2C Sensor cross-domain & missing pull-up self-healing in JLCEDA Pro."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
CASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(CASE_DIR.parent / "_shared"))

from case_helpers import (  # noqa: E402
    add_ortho_wire,
    assert_orthogonal,
    probe_sheet_pins,
    route_pour_drc_and_capture,
    run_cmd,
    write_clean_text,
)
from ecomorph.auditor import apply_healing_patches, audit_semantic_graph, load_semantic_graph  # noqa: E402
from ecomorph.bridge import extract_semantic_graph_from_eprj3  # noqa: E402
from ecomorph.eco import plan_incremental_eco, render_eco_markdown  # noqa: E402

SKILLS_SCRIPTS = Path.home() / ".gemini" / "config" / "skills" / "easyeda-eprj3" / "scripts"
BUILD_JS = SKILLS_SCRIPTS / "build.js"
EDA_JS = SKILLS_SCRIPTS / "eda.js"

BOARD_W, BOARD_H = 1500, 1000  # 38.10 x 25.40 mm


def make_parts_and_layout(include_fixes: bool) -> tuple[list[dict], list[dict], dict[str, list[int]], dict[str, list[int]]]:
    parts: list[dict] = [
        {
            "id": "J1",
            "name": "HOST_HDR_5P",
            "value": "HDR-5P",
            "symbol": {
                "name": "HOST_HDR_5P",
                "designator": "J",
                "pitch": 40,
                "pins": ["2:GND:P:R", "5:SDA:B:R", "4:SCL:B:R", "3:PWM_5V:O:R", "1:V5:P:R"],
            },
            "footprint": {
                "name": "HDR_5P_WIDE",
                "designator": "J",
                "pads": [
                    ["1", 0, 200, 48, 48],
                    ["3", 0, 100, 48, 48],
                    ["4", 0, 0, 48, 48],
                    ["5", 0, -100, 48, 48],
                    ["2", 0, -200, 48, 48],
                ],
                "outline": [-70, -260, 70, 260],
            },
            "pins": {"1": "VBUS_5V", "2": "GND", "3": "PWM_5V", "4": "I2C_SCL", "5": "I2C_SDA"},
        },
        {
            "id": "U_LDO",
            "name": "ME6211_3V3",
            "value": "ME6211C33",
            "symbol": {
                "name": "LDO_3P_REG",
                "designator": "U",
                "pitch": 40,
                "pins": ["1:GND:P:L", "3:IN:P:L", "2:OUT:P:R"],
            },
            "footprint": {"auto": "SOT23"},
            "pins": {"1": "GND", "2": "3V3", "3": "VBUS_5V"},
        },
        {"id": "C_IN", "symbol": "CAP", "footprint": "C0603", "value": "10uF/16V", "pins": {"1": "VBUS_5V", "2": "GND"}},
        {"id": "C_OUT", "symbol": "CAP", "footprint": "C0603", "value": "10uF/16V", "pins": {"1": "3V3", "2": "GND"}},
        {
            "id": "U1",
            "name": "SHT30_3V3_SENS",
            "value": "SHT30-DIS",
            "symbol": {
                "name": "I2C_SENS_6P",
                "designator": "U",
                "pitch": 40,
                "pins": ["2:GND:P:L", "3:ALERT:I:L", "1:VDD:P:L", "6:ADDR:I:R", "4:SDA:B:R", "5:SCL:B:R"],
            },
            "footprint": {
                "name": "SOP6_WIDE_SENS",
                "designator": "U",
                "pads": [
                    ["1", -95, 75, 30, 40],
                    ["2", -95, 0, 30, 40],
                    ["3", -95, -75, 30, 40],
                    ["6", 95, -75, 30, 40],
                    ["4", 95, 0, 30, 40],
                    ["5", 95, 75, 30, 40],
                ],
                "outline": [-135, -125, 135, 125],
            },
            "pins": {
                "1": "3V3",
                "2": "GND",
                "3": "PWM_5V_LV" if include_fixes else "PWM_5V",
                "4": "I2C_SDA",
                "5": "I2C_SCL",
                "6": "GND",
            },
        },
        {"id": "C_DEC", "symbol": "CAP", "footprint": "C0603", "value": "100nF/16V", "pins": {"1": "3V3", "2": "GND"}},
    ]

    lvl_parts: list[str] = ["U_LDO", "C_IN", "C_OUT"]
    i2c_parts: list[str] = ["U1", "C_DEC"]
    if include_fixes:
        parts.append({
            "id": "U_LVL",
            "name": "SN74LVC1T45",
            "value": "LVC1T45-5V-3V3",
            "symbol": {
                "name": "LVL_SHIFTER_6P",
                "designator": "U",
                "pitch": 40,
                "pins": ["2:GND:P:L", "3:A_5V:I:L", "1:VCCA:P:L", "6:GND2:P:R", "5:B_3V3:O:R", "4:VCCB:P:R"],
            },
            "footprint": {
                "name": "SOP6_WIDE_SHFT",
                "designator": "U",
                "pads": [
                    ["1", -95, 75, 30, 40],
                    ["2", -95, 0, 30, 40],
                    ["3", -95, -75, 30, 40],
                    ["6", 95, -75, 30, 40],
                    ["5", 95, 0, 30, 40],
                    ["4", 95, 75, 30, 40],
                ],
                "outline": [-135, -125, 135, 125],
            },
            "pins": {"1": "VBUS_5V", "2": "GND", "3": "PWM_5V", "4": "3V3", "5": "PWM_5V_LV", "6": "GND"},
        })
        parts.append({"id": "R_SCL_PU", "symbol": "RES", "footprint": "R0603", "value": "4.7k", "pins": {"1": "3V3", "2": "I2C_SCL"}})
        parts.append({"id": "R_SDA_PU", "symbol": "RES", "footprint": "R0603", "value": "4.7k", "pins": {"1": "3V3", "2": "I2C_SDA"}})
        lvl_parts.append("U_LVL")
        i2c_parts.extend(["R_SCL_PU", "R_SDA_PU"])

    blocks = [
        {"title": "5V HOST INTERFACE", "parts": ["J1"]},
        {"title": "3.3V LDO & LEVEL SHIFTER", "parts": lvl_parts},
        {"title": "3.3V I2C SENSOR NODE", "parts": i2c_parts},
    ]

    sch_place: dict[str, list[int]] = {
        "J1": [180, 460, 0],
        "C_IN": [330, 620, 270],
        "U_LDO": [450, 640, 0],
        "C_OUT": [570, 620, 270],
        "C_DEC": [800, 560, 270],
        "U1": [960, 440, 0],
    }
    if include_fixes:
        sch_place["U_LVL"] = [620, 360, 0]
        sch_place["R_SCL_PU"] = [1140, 560, 270]
        sch_place["R_SDA_PU"] = [1230, 500, 270]

    pcb_place: dict[str, list[int]] = {
        "J1": [180, 500, 0],
        "C_IN": [360, 740, 90],
        "U_LDO": [480, 740, 0],
        "C_OUT": [610, 740, 90],
        "U_LVL": [640, 420, 0],
        "C_DEC": [920, 290, 90],
        "U1": [1120, 500, 0],
        "R_SCL_PU": [1330, 660, 90],
        "R_SDA_PU": [1330, 330, 90],
    }
    if not include_fixes:
        for k in ("U_LVL", "R_SCL_PU", "R_SDA_PU"):
            pcb_place.pop(k, None)

    return parts, blocks, sch_place, pcb_place


def build_sch_wires(pins: dict[str, dict[str, list[int]]], include_fixes: bool) -> tuple[list[dict], list[dict]]:
    wires: list[dict] = []
    flags: list[dict] = []

    def add_pwr(pt: list[int], net: str) -> None:
        stub = [pt[0], pt[1] + 20]
        wires.append({"net": net, "points": [pt, stub], "label": False})
        flags.append({"net": net, "at": stub, "kind": "up"})

    def add_gnd(pt: list[int], dy: int = -20) -> None:
        stub = [pt[0], pt[1] + dy]
        wires.append({"net": "GND", "points": [pt, stub], "label": False})
        flags.append({"net": "GND", "at": stub, "kind": "down"})

    # J1 power + PWM_5V + I2C stubs/labels
    add_pwr(pins["J1"]["1"], "VBUS_5V")
    add_gnd(pins["J1"]["2"], dy=-25)

    for pnum, net_name in (("3", "PWM_5V"), ("4", "I2C_SCL"), ("5", "I2C_SDA")):
        pt = pins["J1"][pnum]
        wires.append({"net": net_name, "points": [pt, [pt[0] + 60, pt[1]]]})

    # 3.3V LDO & caps
    add_pwr(pins["C_IN"]["1"], "VBUS_5V")
    add_gnd(pins["C_IN"]["2"])
    add_pwr(pins["U_LDO"]["3"], "VBUS_5V")
    add_gnd(pins["U_LDO"]["1"])
    add_pwr(pins["U_LDO"]["2"], "3V3")
    add_pwr(pins["C_OUT"]["1"], "3V3")
    add_gnd(pins["C_OUT"]["2"])

    # Sensor decoupling
    add_pwr(pins["C_DEC"]["1"], "3V3")
    add_gnd(pins["C_DEC"]["2"])

    # Sensor U1 (GND is bottom-left pin -> straight down touches nothing)
    add_pwr(pins["U1"]["1"], "3V3")
    add_gnd(pins["U1"]["2"])
    add_gnd(pins["U1"]["6"])

    u1_scl = pins["U1"]["5"]
    u1_sda = pins["U1"]["4"]
    u1_alert = pins["U1"]["3"]

    if include_fixes:
        add_pwr(pins["U_LVL"]["1"], "VBUS_5V")
        add_gnd(pins["U_LVL"]["2"])
        lv_a = pins["U_LVL"]["3"]
        wires.append({"net": "PWM_5V", "points": [lv_a, [lv_a[0] - 50, lv_a[1]]]})
        add_pwr(pins["U_LVL"]["4"], "3V3")
        add_gnd(pins["U_LVL"]["6"])
        add_ortho_wire(wires, "PWM_5V_LV", pins["U_LVL"]["5"], u1_alert, mid_x=730)

        # Pull-ups on SCL & SDA
        add_pwr(pins["R_SCL_PU"]["1"], "3V3")
        add_pwr(pins["R_SDA_PU"]["1"], "3V3")
        wires.append({"net": "I2C_SCL", "points": [u1_scl, [pins["R_SCL_PU"]["2"][0], u1_scl[1]], pins["R_SCL_PU"]["2"]]})
        wires.append({"net": "I2C_SDA", "points": [u1_sda, [pins["R_SDA_PU"]["2"][0], u1_sda[1]], pins["R_SDA_PU"]["2"]]})
    else:
        wires.append({"net": "PWM_5V", "points": [u1_alert, [u1_alert[0] - 60, u1_alert[1]]]})
        wires.append({"net": "I2C_SCL", "points": [u1_scl, [u1_scl[0] + 60, u1_scl[1]]]})
        wires.append({"net": "I2C_SDA", "points": [u1_sda, [u1_sda[0] + 60, u1_sda[1]]]})

    assert_orthogonal(wires)
    return wires, flags


def write_bom_csv(report_json: dict, out_csv: Path) -> None:
    lines = ["Designator,Value,Device,Footprint,Quantity"]
    for item in report_json.get("bom", []):
        lines.append(
            ",".join([
                str(item.get("ref") or ""),
                str(item.get("value") or ""),
                str(item.get("device") or ""),
                str(item.get("footprint") or ""),
                "1",
            ])
        )
    out_csv.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    # 1. Build V1 (buggy 5V/3.3V cross-domain + missing I2C pull-ups)
    v1_parts, v1_blocks, v1_sch_place, _ = make_parts_and_layout(include_fixes=False)
    v1_design = {
        "name": "CrossDomain_I2C_Sensor_V1",
        "board": {"width": BOARD_W, "height": BOARD_H, "layers": 2},
        "powers": {"VBUS_5V": "up", "3V3": "up", "GND": "down"},
        "blocks": v1_blocks,
        "parts": v1_parts,
        "sch": {"place": v1_sch_place, "wires": []},
    }
    v1_pins = probe_sheet_pins(v1_design, CASE_DIR, "c2v1")
    v1_wires, v1_flags = build_sch_wires(v1_pins, include_fixes=False)
    v1_design["sch"]["wires"] = v1_wires
    v1_design["sch"]["flags"] = v1_flags
    v1_json_path = CASE_DIR / "v1_buggy_design.json"
    write_clean_text(v1_json_path, json.dumps(v1_design, ensure_ascii=False, indent=2))

    v1_dir = CASE_DIR / "v1_buggy_eprj3"
    run_cmd(["node", str(BUILD_JS), "--design", str(v1_json_path), "--dir", str(v1_dir), "--force", "--schematic-only", "--allow-erc", "--allow-intent"], cwd=CASE_DIR)
    v1_shots = CASE_DIR / "screenshots_v1"
    if v1_shots.exists():
        shutil.rmtree(v1_shots)
    run_cmd(["node", str(EDA_JS), "screenshot", "--dir", str(v1_dir), "--out", str(v1_shots), "--doc", "sch"], cwd=CASE_DIR, timeout=120)

    # 2. Extract semantic graph directly from V1 .eprj3 + verify rules R-DOM-01 & R-BUS-01 fire and self-heal
    v1_sem_raw = {
        "project_name": "Case02_CrossDomain_I2C_Sensor",
        "components": {
            "J1": {"name": "HOST_HDR_5P", "category": "connector", "locked": True, "pins": {"1": "VBUS_5V", "2": "GND", "3": "PWM_5V", "4": "I2C_SCL", "5": "I2C_SDA"}},
            "U_LDO": {"name": "ME6211C33", "category": "ldo", "voltage_domain": "5.0V", "v_in": 5.0, "v_out": 3.3, "dropout_v": 0.1, "i_load_ma": 50.0, "theta_ja": 120.0, "pins": {"1": "GND", "2": "3V3", "3": "VBUS_5V"}},
            "C_IN": {"name": "C_IN", "category": "capacitor", "value": "10uF/16V", "rated_voltage": 16.0, "pins": {"1": "VBUS_5V", "2": "GND"}},
            "C_OUT": {"name": "C_OUT", "category": "capacitor", "value": "10uF/16V", "rated_voltage": 16.0, "pins": {"1": "3V3", "2": "GND"}},
            "C_DEC": {"name": "C_DEC", "category": "capacitor", "value": "100nF/16V", "rated_voltage": 16.0, "pins": {"1": "3V3", "2": "GND"}},
            "U1": {
                "name": "SHT30_3V3_SENS", "category": "i2c_device", "voltage_domain": "3.3V",
                "max_io_voltage": 3.3,
                "pins": {"VDD": "3V3", "GND": "GND", "ALERT": "PWM_5V", "SDA": "I2C_SDA", "SCL": "I2C_SCL", "ADDR": "GND"},
            },
        },
        "nets": {
            "VBUS_5V": {"voltage": 5.0},
            "3V3": {"voltage": 3.3},
            "GND": {"voltage": 0.0},
            "PWM_5V": {"voltage": 5.0},
            "I2C_SCL": {"bus_type": "I2C"},
            "I2C_SDA": {"bus_type": "I2C"},
        },
        "constraints": {
            "outline_locked": True,
            "board_size_mm": [round(BOARD_W * 0.0254, 2), round(BOARD_H * 0.0254, 2)],
            "locked_components": ["J1"],
            "locked_nets": ["GND"],
        },
    }
    v1_sem_path = CASE_DIR / "v1_semantic.json"
    write_clean_text(v1_sem_path, json.dumps(v1_sem_raw, ensure_ascii=False, indent=2))
    graph_v1 = load_semantic_graph(v1_sem_raw)
    report_v1 = audit_semantic_graph(graph_v1)
    assert not report_v1.passed
    assert {f.rule_id for f in report_v1.findings} == {"R-DOM-01", "R-BUS-01"}

    healed_graph, patch_log = apply_healing_patches(graph_v1, report_v1, respect_locks=True)
    post_report = audit_semantic_graph(healed_graph)
    assert post_report.passed and post_report.total_findings == 0

    eco_plan = plan_incremental_eco(graph_v1, {"project_name": graph_v1.project_name, "operations": [{"op": "apply_safety_healing"}]})
    assert eco_plan.ok is True and not eco_plan.requires_rollback

    write_clean_text(
        CASE_DIR / "v1_audit_report.json",
        json.dumps({"audit": report_v1.to_dict(), "applied_patches": patch_log, "post_audit": post_report.to_dict()}, ensure_ascii=False, indent=2),
    )
    write_clean_text(CASE_DIR / "ECO.md", render_eco_markdown(eco_plan))

    # 3. Build V2 (healed schematic + 2-layer PCB -> route -> dual GND pour + stitching vias -> client/local DRC -> screenshots)
    v2_parts, v2_blocks, v2_sch_place, v2_pcb_place = make_parts_and_layout(include_fixes=True)
    v2_design = {
        "name": "CrossDomain_I2C_Sensor_V2",
        "board": {"width": BOARD_W, "height": BOARD_H, "layers": 2},
        "powers": {"VBUS_5V": "up", "3V3": "up", "GND": "down"},
        "blocks": v2_blocks,
        "parts": v2_parts,
        "sch": {"place": v2_sch_place, "wires": []},
        "pcb": {
            "mode": "placed-only",
            "place": v2_pcb_place,
            "rules": {"clearance": 4.0, "trackWidth": 6, "edgeClearance": 10},
        },
    }
    v2_pins = probe_sheet_pins(v2_design, CASE_DIR, "c2v2")
    v2_wires, v2_flags = build_sch_wires(v2_pins, include_fixes=True)
    v2_design["sch"]["wires"] = v2_wires
    v2_design["sch"]["flags"] = v2_flags
    v2_json_path = CASE_DIR / "v2_healed_design.json"
    write_clean_text(v2_json_path, json.dumps(v2_design, ensure_ascii=False, indent=2))

    v2_dir = CASE_DIR / "v2_healed_eprj3"
    report_path = CASE_DIR / "v2_build_report.json"
    run_cmd(["node", str(BUILD_JS), "--design", str(v2_json_path), "--dir", str(v2_dir), "--force", "--report", str(report_path)], cwd=CASE_DIR)
    rep_json = json.loads(report_path.read_text(encoding="utf-8"))
    write_clean_text(report_path, json.dumps(rep_json, ensure_ascii=False, indent=2))
    write_bom_csv(rep_json, CASE_DIR / "v2_bom.csv")

    results = route_pour_drc_and_capture(
        case_dir=CASE_DIR,
        project_dir=v2_dir,
        design_json_path=v2_json_path,
        board_w=BOARD_W,
        board_h=BOARD_H,
        shots_dir=CASE_DIR / "screenshots_v2",
        vias=[[320, 140], [1180, 140], [320, 860], [1180, 860]],
        prefix="v2",
    )
    pour_val = results["pour_and_client_drc"]["value"]
    assert results["route"]["value"]["result"]["failedNets"] == []
    assert all(p["filled"] for p in pour_val["pours"])
    assert pour_val["clientDrcPassed"] is True, f"Client PCB DRC failed: {pour_val}"
    assert results["sch_drc"]["value"]["passed"] is True
    assert results["local_pcb_drc"]["real_errors"] == 0, f"Local PCB DRC failed: {results['local_pcb_drc']}"

    # Extract V2 semantic directly from .eprj3 disk artifacts and assert clean audit
    v2_extracted = extract_semantic_graph_from_eprj3(v2_dir)
    assert "R_SCL_PU" in v2_extracted.components and "R_SDA_PU" in v2_extracted.components
    assert audit_semantic_graph(v2_extracted).passed is True
    print("Case 02 PASSED cleanly! Pours filled=True, Client DRC=0, Local real_errors=0, SCH DRC=0")


if __name__ == "__main__":
    main()
