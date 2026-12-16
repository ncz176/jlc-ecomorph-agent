"""Case 03: Non-Pin-to-Pin LDO substitution incremental ECO with locked constraints in JLCEDA Pro."""

from __future__ import annotations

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
from ecomorph.auditor import audit_semantic_graph, load_semantic_graph  # noqa: E402
from ecomorph.bridge.eprj3_extractor import _split_record  # noqa: E402
from ecomorph.eco import plan_incremental_eco, render_eco_markdown  # noqa: E402

SKILLS_SCRIPTS = Path.home() / ".gemini" / "config" / "skills" / "easyeda-eprj3" / "scripts"
BUILD_JS = SKILLS_SCRIPTS / "build.js"
EDA_JS = SKILLS_SCRIPTS / "eda.js"

BOARD_W, BOARD_H = 1600, 1000  # 40.64 x 25.40 mm
LOCKED_REFS = ["J_VIN", "J_VOUT", "U_MCU", "D_PWR"]


def extract_epcb2_geometry(pcb_path: Path) -> dict:
    """Parse exact component coords & BOARD_OUTLINE from .epcb2 for zero-delta verification."""
    comps: dict[str, dict] = {}
    attrs: dict[str, dict[str, str]] = {}
    outline = None
    for line in pcb_path.read_text(encoding="utf-8", errors="replace").splitlines():
        parsed = _split_record(line)
        if parsed is None:
            continue
        head, body = parsed
        rtype = head.get("type")
        if rtype == "COMPONENT":
            comps[head["id"]] = {"x": body.get("x"), "y": body.get("y"), "angle": body.get("angle")}
        elif rtype == "ATTR" and body.get("parentId") in comps:
            attrs.setdefault(body["parentId"], {})[str(body.get("key"))] = str(body.get("value"))
        elif rtype == "POLY" and (body.get("polyType") == "BOARD_OUTLINE" or body.get("layerId") == 11):
            outline = body.get("path")
    by_ref = {}
    for cid, pos in comps.items():
        ref = attrs.get(cid, {}).get("Designator")
        if ref:
            by_ref[ref] = pos
    return {"components": by_ref, "outline": outline}


def make_design_data(is_v2: bool, r1_val: str = "18k", r2_val: str = "10k") -> tuple[list[dict], list[dict], dict[str, list[int]], dict[str, list[int]]]:
    if not is_v2:
        # V1: TPS73601DBVR pinout: 1=OUT, 2=IN, 3=GND, 4=EN, 5=FB
        u_ldo = {
            "id": "U_LDO",
            "name": "TPS73601DBVR",
            "value": "TPS73601",
            "symbol": {
                "name": "LDO_5P_ORIG",
                "designator": "U",
                "pitch": 40,
                "pins": ["3:GND:P:L", "4:EN:I:L", "2:IN:P:L", "5:FB:I:R", "1:OUT:P:R"],
            },
            "footprint": {
                "name": "SOT23_5_WIDE_V1",
                "designator": "U",
                "pads": [
                    ["2", -90, 65, 28, 36],
                    ["4", -90, 0, 28, 36],
                    ["3", -90, -65, 28, 36],
                    ["5", 90, -65, 28, 36],
                    ["1", 90, 65, 28, 36],
                ],
                "outline": [-130, -110, 130, 110],
            },
            "pins": {"1": "3V3", "2": "5V", "3": "GND", "4": "5V", "5": "FB"},
        }
    else:
        # V2: Non-P2P Domestic SGM2036-ADJYN5G/TR: 1=IN, 2=GND, 3=EN, 4=FB, 5=OUT
        u_ldo = {
            "id": "U_LDO",
            "name": "SGM2036-ADJYN5G/TR",
            "value": "SGM2036-ADJ",
            "symbol": {
                "name": "LDO_5P_ECO",
                "designator": "U",
                "pitch": 40,
                "pins": ["2:GND:P:L", "3:EN:I:L", "1:IN:P:L", "4:FB:I:R", "5:OUT:P:R"],
            },
            "footprint": {
                "name": "SOT23_5_WIDE_V2",
                "designator": "U",
                "pads": [
                    ["1", -90, 65, 28, 36],
                    ["3", -90, 0, 28, 36],
                    ["2", -90, -65, 28, 36],
                    ["4", 90, -65, 28, 36],
                    ["5", 90, 65, 28, 36],
                ],
                "outline": [-130, -110, 130, 110],
            },
            "pins": {"1": "5V", "2": "GND", "3": "5V", "4": "FB", "5": "3V3"},
        }

    parts: list[dict] = [
        {
            "id": "J_VIN",
            "name": "VIN_5V_HDR",
            "value": "HDR-2P",
            "symbol": {"name": "HDR_2P", "designator": "J", "pitch": 40, "pins": ["2:GND:P:R", "1:5V:P:R"]},
            "footprint": {
                "name": "HDR_2P_WIDE",
                "designator": "J",
                "pads": [["1", 0, 75, 48, 48], ["2", 0, -75, 48, 48]],
                "outline": [-65, -135, 65, 135],
            },
            "pins": {"1": "5V", "2": "GND"},
        },
        {"id": "C_IN", "symbol": "CAP", "footprint": "C0603", "value": "10uF/16V", "pins": {"1": "5V", "2": "GND"}},
        u_ldo,
        {"id": "R_FB1", "symbol": "RES", "footprint": "R0603", "value": r1_val, "pins": {"1": "3V3", "2": "FB"}},
        {"id": "R_FB2", "symbol": "RES", "footprint": "R0603", "value": r2_val, "pins": {"1": "FB", "2": "GND"}},
        {"id": "C_OUT", "symbol": "CAP", "footprint": "C0603", "value": "10uF/16V", "pins": {"1": "3V3", "2": "GND"}},
        {
            "id": "U_MCU",
            "name": "CH32V203_MCU",
            "value": "CH32V203",
            "symbol": {
                "name": "MCU_4P",
                "designator": "U",
                "pitch": 40,
                "pins": ["2:GND:P:L", "1:VDD:P:L", "4:GND2:P:R", "3:STAT:O:R"],
            },
            "footprint": {
                "name": "SOP4_MCU_WIDE",
                "designator": "U",
                "pads": [
                    ["1", -90, 55, 30, 38],
                    ["2", -90, -55, 30, 38],
                    ["4", 90, -55, 30, 38],
                    ["3", 90, 55, 30, 38],
                ],
                "outline": [-130, -105, 130, 105],
            },
            "pins": {"1": "3V3", "2": "GND", "3": "LED_SIG", "4": "GND"},
        },
        {"id": "R_LED", "symbol": "RES", "footprint": "R0603", "value": "1k", "pins": {"1": "LED_SIG", "2": "LED_A"}},
        {"id": "D_PWR", "symbol": "LED", "footprint": "LED0603", "value": "GREEN", "polarity": {"1": "+", "2": "-"}, "pins": {"1": "LED_A", "2": "GND"}},
        {
            "id": "J_VOUT",
            "name": "VOUT_3V3_HDR",
            "value": "HDR-2P",
            "symbol": {"name": "HDR_2P_L", "designator": "J", "pitch": 40, "pins": ["2:GND:P:L", "1:3V3:P:L"]},
            "footprint": {
                "name": "HDR_2P_WIDE_OUT",
                "designator": "J",
                "pads": [["1", 0, 75, 48, 48], ["2", 0, -75, 48, 48]],
                "outline": [-65, -135, 65, 135],
            },
            "pins": {"1": "3V3", "2": "GND"},
        },
    ]

    blocks = [
        {"title": "5V INPUT (LOCKED)", "parts": ["J_VIN", "C_IN"]},
        {"title": "NON-P2P LDO ECO STAGE", "parts": ["U_LDO", "R_FB1", "R_FB2", "C_OUT"]},
        {"title": "3.3V LOCKED MCU LOAD", "parts": ["U_MCU", "R_LED", "D_PWR", "J_VOUT"]},
    ]

    sch_place = {
        "J_VIN": [180, 440, 0],
        "C_IN": [330, 400, 270],
        "U_LDO": [520, 450, 0],
        "R_FB1": [680, 460, 270],
        "R_FB2": [680, 350, 270],
        "C_OUT": [790, 400, 270],
        "U_MCU": [980, 440, 0],
        "R_LED": [1120, 460, 0],
        "D_PWR": [1230, 460, 0],
        "J_VOUT": [1260, 340, 0],
    }

    # Identical PCB coordinates for locked refs & board outline across V1 -> V2
    pcb_place = {
        "J_VIN": [180, 500, 0],
        "C_IN": [400, 500, 90],
        "U_LDO": [630, 500, 0],
        "R_FB1": [810, 620, 90],
        "R_FB2": [810, 360, 90],
        "C_OUT": [950, 500, 90],
        "U_MCU": [1150, 500, 0],
        "R_LED": [1220, 270, 90],
        "D_PWR": [1320, 270, 90],
        "J_VOUT": [1440, 500, 0],
    }
    return parts, blocks, sch_place, pcb_place


def build_sch_wires(pins: dict[str, dict[str, list[int]]], is_v2: bool) -> tuple[list[dict], list[dict]]:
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

    add_pwr(pins["J_VIN"]["1"], "5V")
    add_gnd(pins["J_VIN"]["2"])
    add_pwr(pins["C_IN"]["1"], "5V")
    add_gnd(pins["C_IN"]["2"])

    in_p = pins["U_LDO"]["1"] if is_v2 else pins["U_LDO"]["2"]
    gnd_p = pins["U_LDO"]["2"] if is_v2 else pins["U_LDO"]["3"]
    en_p = pins["U_LDO"]["3"] if is_v2 else pins["U_LDO"]["4"]
    fb_p = pins["U_LDO"]["4"] if is_v2 else pins["U_LDO"]["5"]
    out_p = pins["U_LDO"]["5"] if is_v2 else pins["U_LDO"]["1"]

    v5_x = in_p[0] - 40
    wires.append({"net": "5V", "points": [in_p, [v5_x, in_p[1]], [v5_x, en_p[1]], [v5_x, max(in_p[1], en_p[1]) + 35]], "label": False})
    wires.append({"net": "5V", "points": [en_p, [v5_x, en_p[1]]], "label": False})
    flags.append({"net": "5V", "at": [v5_x, max(in_p[1], en_p[1]) + 35], "kind": "up"})

    gnd_x = gnd_p[0] - 25
    wires.append({"net": "GND", "points": [gnd_p, [gnd_x, gnd_p[1]], [gnd_x, gnd_p[1] - 30]], "label": False})
    flags.append({"net": "GND", "at": [gnd_x, gnd_p[1] - 30], "kind": "down"})

    # OUT -> 3V3 rail & R_FB1 top; FB divider R_FB1.2 <-> R_FB2.1 with explicit tee
    add_pwr(out_p, "3V3")
    add_pwr(pins["R_FB1"]["1"], "3V3")
    mid_fb_y = (pins["R_FB1"]["2"][1] + pins["R_FB2"]["1"][1]) // 2
    tee_fb = [pins["R_FB1"]["2"][0], mid_fb_y]
    wires.append({"net": "FB", "points": [pins["R_FB1"]["2"], tee_fb, pins["R_FB2"]["1"]]})
    add_ortho_wire(wires, "FB", fb_p, tee_fb, mid_x=fb_p[0] + 35)
    add_gnd(pins["R_FB2"]["2"])

    add_pwr(pins["C_OUT"]["1"], "3V3")
    add_gnd(pins["C_OUT"]["2"])

    # MCU load & LED
    add_pwr(pins["U_MCU"]["1"], "3V3")
    u_g = pins["U_MCU"]["2"]
    wires.append({"net": "GND", "points": [u_g, [u_g[0] - 25, u_g[1]], [u_g[0] - 25, u_g[1] - 30]], "label": False})
    flags.append({"net": "GND", "at": [u_g[0] - 25, u_g[1] - 30], "kind": "down"})
    add_gnd(pins["U_MCU"]["4"])

    add_ortho_wire(wires, "LED_SIG", pins["U_MCU"]["3"], pins["R_LED"]["1"])
    add_ortho_wire(wires, "LED_A", pins["R_LED"]["2"], pins["D_PWR"]["1"])
    add_gnd(pins["D_PWR"]["2"])

    add_pwr(pins["J_VOUT"]["1"], "3V3")
    add_gnd(pins["J_VOUT"]["2"])

    assert_orthogonal(wires)
    return wires, flags


def main() -> None:
    # 1. Run EcoMorph constraint-preserving ECO engine
    orig_sem = {
        "project_name": "Case03_LDO_NonP2P_ECO",
        "components": {
            "J_VIN": {"name": "VIN_5V_HDR", "category": "connector", "locked": True, "pins": {"1": "5V", "2": "GND"}},
            "J_VOUT": {"name": "VOUT_3V3_HDR", "category": "connector", "locked": True, "pins": {"1": "3V3", "2": "GND"}},
            "U_MCU": {"name": "CH32V203_MCU", "category": "mcu", "part_number": "CH32V203", "voltage_domain": "3.3V", "max_io_voltage": 3.3, "locked": True, "pins": {"VDD": "3V3", "GND": "GND", "STAT": "LED_SIG", "GND2": "GND"}},
            "D_PWR": {"name": "D_PWR", "category": "led", "locked": True, "pins": {"1": "LED_A", "2": "GND"}},
            "U_LDO": {
                "name": "TPS73601DBVR", "part_number": "TPS73601DBVR", "category": "ldo", "voltage_domain": "5.0V",
                "v_in": 5.0, "v_out": 3.3, "dropout_v": 0.2, "i_load_ma": 250.0, "theta_ja": 45.0,
                "pins": {"1": "3V3", "2": "5V", "3": "GND", "4": "5V", "5": "FB"},
            },
            "R_FB1": {"name": "R_FB1", "category": "resistor", "value": "18k", "pins": {"1": "3V3", "2": "FB"}},
            "R_FB2": {"name": "R_FB2", "category": "resistor", "value": "10k", "pins": {"1": "FB", "2": "GND"}},
            "C_IN": {"name": "C_IN", "category": "capacitor", "value": "10uF/16V", "rated_voltage": 16.0, "pins": {"1": "5V", "2": "GND"}},
            "C_OUT": {"name": "C_OUT", "category": "capacitor", "value": "10uF/16V", "rated_voltage": 16.0, "pins": {"1": "3V3", "2": "GND"}},
        },
        "nets": {"5V": {"voltage": 5.0}, "3V3": {"voltage": 3.3}, "FB": {}, "LED_SIG": {"voltage": 3.3}, "LED_A": {}, "GND": {"voltage": 0.0}},
        "constraints": {
            "outline_locked": True,
            "board_size_mm": [round(BOARD_W * 0.0254, 2), round(BOARD_H * 0.0254, 2)],
            "locked_components": LOCKED_REFS,
            "locked_nets": ["GND"],
        },
    }
    graph_v1 = load_semantic_graph(orig_sem)
    eco_req = {
        "project_name": "Case03_LDO_NonP2P_ECO",
        "operations": [{
            "op": "replace_component",
            "target_ref": "U_LDO",
            "new": {
                "part_number": "SGM2036-ADJYN5G/TR",
                "name": "SGM2036-ADJ",
                "category": "ldo",
                "voltage_domain": "5.0V",
                "v_in": 5.0,
                "v_out": 3.3,
                "dropout_v": 0.25,
                "i_load_ma": 250.0,
                "theta_ja": 48.0,
            },
            "pin_map": {"1": "5", "2": "1", "3": "2", "4": "3", "5": "4"},
            "recalc_fb_divider": {"v_ref": 0.8, "v_out": 3.3, "r1": "R_FB1", "r2": "R_FB2"},
        }],
    }
    plan = plan_incremental_eco(graph_v1, eco_req)
    assert plan.ok is True and not plan.requires_rollback
    vout_rec = next(p for p in plan.changes[0].param_changes if p.get("param") == "v_out")
    r1_new, r2_new = vout_rec["r1"], vout_rec["r2"]
    assert r1_new == "75k" and r2_new == "24k", f"Unexpected E24 divider: {vout_rec}"

    write_clean_text(CASE_DIR / "v1_semantic.json", json.dumps(orig_sem, ensure_ascii=False, indent=2))
    write_clean_text(CASE_DIR / "eco_plan.json", json.dumps(plan.to_dict(), ensure_ascii=False, indent=2))
    write_clean_text(CASE_DIR / "ECO.md", render_eco_markdown(plan))

    # 2. Build V1 (TPS73601) and V2 (SGM2036-ADJ + 75k/24k) in JLCEDA Pro & verify both
    built_geom: dict[str, dict] = {}
    for prefix, is_v2, r1_v, r2_v, dirname, shot_dir in (
        ("v1", False, "18k", "10k", "v1_orig_eprj3", "screenshots_v1"),
        ("v2", True, r1_new, r2_new, "v2_eco_eprj3", "screenshots_v2"),
    ):
        parts, blocks, sch_p, pcb_p = make_design_data(is_v2, r1_val=r1_v, r2_val=r2_v)
        design = {
            "name": f"LDO_NonP2P_ECO_{prefix.upper()}",
            "board": {"width": BOARD_W, "height": BOARD_H, "layers": 2},
            "powers": {"5V": "up", "3V3": "up", "GND": "down"},
            "blocks": blocks,
            "parts": parts,
            "sch": {"place": sch_p, "wires": []},
            "pcb": {"mode": "placed-only", "place": pcb_p, "rules": {"clearance": 4.0, "trackWidth": 6, "edgeClearance": 10}},
        }
        pins = probe_sheet_pins(design, CASE_DIR, f"c3{prefix}")
        wires, flags = build_sch_wires(pins, is_v2)
        design["sch"]["wires"] = wires
        design["sch"]["flags"] = flags
        djson = CASE_DIR / f"{prefix}_design.json"
        write_clean_text(djson, json.dumps(design, ensure_ascii=False, indent=2))

        pdir = CASE_DIR / dirname
        rjson = CASE_DIR / f"{prefix}_build_report.json"
        run_cmd(["node", str(BUILD_JS), "--design", str(djson), "--dir", str(pdir), "--force", "--report", str(rjson)], cwd=CASE_DIR)
        rep_data = json.loads(rjson.read_text(encoding="utf-8"))
        write_clean_text(rjson, json.dumps(rep_data, ensure_ascii=False, indent=2))

        if is_v2:
            lines = ["Designator,Value,Device,Footprint,Quantity"]
            for it in rep_data.get("bom", []):
                lines.append(f"{it.get('ref','')},{it.get('value','')},{it.get('device','')},{it.get('footprint','')},1")
            (CASE_DIR / "v2_bom.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")

        res = route_pour_drc_and_capture(
            case_dir=CASE_DIR,
            project_dir=pdir,
            design_json_path=djson,
            board_w=BOARD_W,
            board_h=BOARD_H,
            shots_dir=CASE_DIR / shot_dir,
            vias=[[320, 140], [1260, 140], [320, 860], [1260, 860]],
            prefix=prefix,
        )
        pv = res["pour_and_client_drc"]["value"]
        assert res["route"]["value"]["result"]["failedNets"] == []
        assert all(p["filled"] for p in pv["pours"])
        assert pv["clientDrcPassed"] is True, f"{prefix} Client PCB DRC failed: {pv}"
        assert res["sch_drc"]["value"]["passed"] is True
        assert res["local_pcb_drc"]["real_errors"] == 0, f"{prefix} Local DRC failed: {res['local_pcb_drc']}"
        built_geom[prefix] = extract_epcb2_geometry(pdir / "pcb" / "PCB1.epcb2")

    # 3. Verify 0.00 mil delta on all locked parts & board outline directly from .epcb2
    deltas = {}
    for ref in LOCKED_REFS:
        g1 = built_geom["v1"]["components"][ref]
        g2 = built_geom["v2"]["components"][ref]
        assert g1 == g2, f"Locked {ref} moved: {g1} vs {g2}"
        deltas[ref] = {"v1": g1, "v2": g2, "delta_mil": 0.0}
    assert built_geom["v1"]["outline"] == built_geom["v2"]["outline"]
    lock_proof = {
        "outline_v1": built_geom["v1"]["outline"],
        "outline_v2": built_geom["v2"]["outline"],
        "outline_delta": 0.0,
        "locked_components": deltas,
        "all_locked_zero_delta": True,
    }
    write_clean_text(CASE_DIR / "locked_diff_verification.json", json.dumps(lock_proof, ensure_ascii=False, indent=2))
    print("Case 03 PASSED cleanly! V1 & V2 DRC=0, R_FB=75k/24k (3.300V), locked_delta=0.0")


if __name__ == "__main__":
    main()
