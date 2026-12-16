"""Case 04: Adversarial constraint interception & real .eprj3 SHA-256 atomic rollback."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
CASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(CASE_DIR.parent / "_shared"))

from case_helpers import sanitize_personal_text, write_clean_text  # noqa: E402
from ecomorph.auditor import audit_semantic_graph, load_semantic_graph  # noqa: E402
from ecomorph.bridge import TransactionGuard, extract_semantic_graph_from_eprj3  # noqa: E402
from ecomorph.eco import plan_incremental_eco  # noqa: E402


def main() -> None:
    real_v2 = CASE_DIR.parent / "case01_usbc_555_breather" / "v2_healed_eprj3"
    if not real_v2.is_dir():
        raise FileNotFoundError(f"Missing real .eprj3 fixture: {real_v2}")

    # Load real semantic graph extracted directly from Case 01 healed .eprj3
    base_graph = extract_semantic_graph_from_eprj3(real_v2)
    base_graph.constraints.locked_components = ["J1", "U1"]
    base_graph.constraints.locked_nets = ["GND"]
    base_graph.components["J1"].locked = True
    base_graph.components["U1"].locked = True
    # Add an LDO stage to exercise thermal runaway interception in Anomaly 4
    base_graph.components["U_REG"] = load_semantic_graph({
        "components": {
            "U_REG": {
                "category": "ldo",
                "part_number": "AMS1117-3.3",
                "voltage_domain": "5.0V",
                "v_in": 5.0,
                "v_out": 3.3,
                "dropout_v": 0.2,
                "i_load_ma": 200.0,
                "theta_ja": 45.0,
                "pins": {"IN": "VBUS", "OUT": "3V3", "GND": "GND"},
            }
        },
        "nets": {"VBUS": {"voltage": 5.0}, "3V3": {"voltage": 3.3}, "GND": {"voltage": 0.0}},
    }).components["U_REG"]
    base_graph.rebuild_net_endpoints()

    scenarios = [
        (
            "A1_mutate_locked_component",
            "越权替换已锁定主控 U1",
            {"operations": [{"op": "replace_component", "target_ref": "U1", "new": {"part_number": "FAKE_IC"}}]},
        ),
        (
            "A2_resize_locked_outline",
            "越权篡改已锁定板框尺寸 [40.64x25.4mm -> 30x20mm]",
            {"operations": [{"op": "update_outline", "board_size_mm": [30.0, 20.0]}]},
        ),
        (
            "A3_delete_cc_resistor_regression",
            "移除 R_CC1 引入新的 USB-C P0 回归违例",
            {"operations": [{"op": "remove_component", "target_ref": "R_CC1"}]},
        ),
        (
            "A4_ldo_thermal_runaway",
            "替代 LDO 热耗散超标 (Tj = 175°C > 125°C)",
            {
                "operations": [{
                    "op": "replace_component",
                    "target_ref": "U_REG",
                    "new": {
                        "part_number": "HOT-LDO-SOT23",
                        "category": "ldo",
                        "voltage_domain": "5.0V",
                        "v_in": 5.0,
                        "v_out": 1.8,
                        "dropout_v": 0.3,
                        "i_load_ma": 1500.0,
                        "theta_ja": 100.0,
                        "max_temp_c": 125.0,
                        "ambient_temp_c": 25.0,
                    },
                }]
            },
        ),
    ]

    eco_results: list[dict] = []
    for sid, label, req in scenarios:
        plan = plan_incremental_eco(base_graph, req)
        assert plan.ok is False, f"{sid} unexpectedly succeeded"
        assert plan.requires_rollback is True, f"{sid} did not set requires_rollback"
        eco_results.append({
            "id": sid,
            "scenario": label,
            "ok": plan.ok,
            "requires_rollback": plan.requires_rollback,
            "blocked_reasons": plan.blocked_reasons,
            "locked_verification": plan.locked_verification,
        })

    # Real .eprj3 disk TransactionGuard test on a temporary copy
    scratch_proj = CASE_DIR / "_tmp_tx_project"
    if scratch_proj.exists():
        shutil.rmtree(scratch_proj, ignore_errors=True)
    shutil.copytree(real_v2, scratch_proj)
    try:
        guard = TransactionGuard(scratch_proj, backup_root=CASE_DIR / "_tmp_tx_backup")
        manifest = guard.begin()
        pcb_file = scratch_proj / "pcb" / "PCB1.epcb2"
        pcb_file.write_text('{"corrupted": true, "outline_wiped": true}\n', encoding="utf-8")
        (scratch_proj / "_rogue_malicious_script.tmp").write_text("TAMPERED", encoding="utf-8")
        diff_detected = guard.diff()
        guard.mark_failed("检测到非法篡改 PCB 板框与注入临时文件，触发 SHA-256 原子回滚")
        tx_res = guard.rollback()
        assert tx_res.ok is True
        assert tx_res.rolled_back is True
        assert tx_res.verified_restore is True
        assert tx_res.post_hashes == tx_res.pre_hashes
        assert not (scratch_proj / "_rogue_malicious_script.tmp").exists()
        tx_summary = {
            "source_fixture": "cases/case01_usbc_555_breather/v2_healed_eprj3",
            "protected_files_count": len(manifest.file_hashes),
            "total_bytes": manifest.total_bytes,
            "tamper_diff_detected": diff_detected.to_dict(),
            "rolled_back": tx_res.rolled_back,
            "verified_restore": tx_res.verified_restore,
            "sha256_exact_match": tx_res.post_hashes == tx_res.pre_hashes,
        }
    finally:
        shutil.rmtree(scratch_proj, ignore_errors=True)
        shutil.rmtree(CASE_DIR / "_tmp_tx_backup", ignore_errors=True)

    pre_real_audit = audit_semantic_graph(extract_semantic_graph_from_eprj3(real_v2))
    payload = {
        "case": "Case 04 - Abnormal Mutation Interception & Real .eprj3 SHA-256 Atomic Rollback",
        "source_eprj3_audit_passed": pre_real_audit.passed,
        "adversarial_eco_interceptions": eco_results,
        "transaction_guard_eprj3_rollback": tx_summary,
        "all_passed": all(not r["ok"] and r["requires_rollback"] for r in eco_results) and tx_summary["sha256_exact_match"],
    }
    write_clean_text(CASE_DIR / "case04_report.json", json.dumps(payload, ensure_ascii=False, indent=2))

    md_lines = [
        "# Case 04：异常越权拦截与 `.eprj3` SHA-256 原子回滚报告",
        "",
        "## 一、4 类异常改版边界拦截实测结果",
        "",
        "| 场景 ID | 异常注入场景 | 规划放行 | 强制回滚 | 拦截原因证据 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in eco_results:
        reason = sanitize_personal_text("; ".join(r["blocked_reasons"]))
        md_lines.append(f"| `{r['id']}` | {r['scenario']} | `{r['ok']}` | `{r['requires_rollback']}` | {reason} |")

    md_lines += [
        "",
        "## 二、真实 `.eprj3` 目录 SHA-256 原子快照与损坏回滚核验",
        "",
        f"- **基准工程**：`{tx_summary['source_fixture']}`",
        f"- **受保护工程文件数**：`{tx_summary['protected_files_count']}` 个（总计 `{tx_summary['total_bytes']}` 字节）",
        f"- **注入损坏检出**：`modified={tx_summary['tamper_diff_detected']['modified']}`，`added={tx_summary['tamper_diff_detected']['added']}`",
        f"- **回滚还原结果**：`rolled_back={tx_summary['rolled_back']}`，`verified_restore={tx_summary['verified_restore']}`，`sha256_exact_match={tx_summary['sha256_exact_match']}`",
    ]
    write_clean_text(CASE_DIR / "CASE04_REPORT.md", "\n".join(md_lines) + "\n")
    print("Case 04 passed:", payload["all_passed"])


if __name__ == "__main__":
    main()
