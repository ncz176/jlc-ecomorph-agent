"""ecomorph.auditor / eco / vendors 单元测试。

覆盖：
- 场景 A：电气隐患识别 + 自愈后复检清零
- 场景 B：缺货 LDO 非 Pin-to-Pin 增量 ECO + 中文 ECO.md
- 场景 C：锁定约束拦截 + 换型热失效回滚
- 场景 D：多厂商清单与矩阵导出
"""

from __future__ import annotations

import itertools
import json
import shutil
from pathlib import Path

import pytest

from ecomorph.auditor import (
    AuditReport,
    HardwareSemanticGraph,
    SemanticGraphValidationError,
    apply_healing_patches,
    audit_semantic_graph,
    load_semantic_graph,
    parse_resistance,
    parse_voltage,
)
from ecomorph.eco import (
    ECORequest,
    plan_incremental_eco,
    render_eco_markdown,
    select_fb_divider,
)
from ecomorph.vendors import (
    VENDOR_REGISTRY,
    BenchmarkRecord,
    export_vendor_matrix,
)


_TMP_SEQ = itertools.count()


def _make_tmp_dir() -> Path:
    """在项目工作区内创建临时目录（避免依赖系统 temp 目录权限）。"""
    base = Path(__file__).resolve().parent
    d = base / f"_ecomorph_tmp_{next(_TMP_SEQ)}"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------------------
# 场景图构建
# ---------------------------------------------------------------------------


def _graph_a() -> HardwareSemanticGraph:
    data = {
        "project_name": "caseA",
        "components": {
            "J1": {
                "name": "USB-C", "category": "usb_c", "footprint": "TYPE-C",
                "pins": {"VBUS": "5V", "GND": "GND", "CC1": "CC1", "CC2": "CC2"},
            },
            "P5V": {
                "name": "5V source", "category": "power", "voltage_domain": "5.0V",
                "pins": {"VOUT": "5V"},
            },
            "U1": {
                "name": "MCU", "category": "mcu", "voltage_domain": "3.3V",
                "max_io_voltage": 3.3,
                "pins": {"GPIO1": "5V", "SDA": "SDA", "SCL": "SCL"},
            },
            "C1": {
                "name": "C1", "category": "capacitor", "value": "10uF",
                "rated_voltage": 6.3, "pins": {"1": "5V", "2": "GND"},
            },
        },
        "nets": {
            "5V": {"voltage": 5.0},
            "GND": {"voltage": 0.0},
            "CC1": {},
            "CC2": {},
            "SDA": {"bus_type": "I2C"},
            "SCL": {"bus_type": "I2C"},
        },
        "constraints": {
            "outline_locked": False,
            "board_size_mm": None,
            "locked_components": [],
            "locked_nets": [],
        },
    }
    return load_semantic_graph(data)


def _graph_b() -> HardwareSemanticGraph:
    data = {
        "project_name": "caseB",
        "components": {
            "U1": {
                "name": "MCU", "category": "mcu", "part_number": "MCU-X",
                "voltage_domain": "3.3V", "max_io_voltage": 3.3, "locked": True,
                "pins": {"PWR": "3V3", "GND": "GND"},
            },
            "U2": {
                "name": "LDO", "category": "ldo", "part_number": "LDO-OLD",
                "voltage_domain": "5.0V", "v_in": 5.0, "v_out": 3.3, "dropout_v": 0.2,
                "i_load_ma": 300.0, "theta_ja": 40.0, "max_temp_c": 125.0,
                "ambient_temp_c": 25.0,
                "pins": {"VIN": "5V", "VOUT": "3V3", "GND": "GND", "ADJ": "FB"},
            },
            "R1": {"name": "R1", "category": "resistor", "value": "18k",
                   "pins": {"1": "3V3", "2": "FB"}},
            "R2": {"name": "R2", "category": "resistor", "value": "10k",
                   "pins": {"1": "FB", "2": "GND"}},
        },
        "nets": {
            "5V": {"voltage": 5.0},
            "3V3": {"voltage": 3.3},
            "FB": {},
            "GND": {"voltage": 0.0},
        },
        "constraints": {
            "outline_locked": True,
            "board_size_mm": [50.0, 30.0],
            "locked_components": ["U1"],
            "locked_nets": [],
        },
    }
    return load_semantic_graph(data)


def _graph_c() -> HardwareSemanticGraph:
    data = {
        "project_name": "caseC",
        "components": {
            "U1": {
                "name": "MCU", "category": "mcu", "part_number": "MCU-X",
                "locked": True, "pins": {"PWR": "3V3", "GND": "GND"},
            },
            "U2": {
                "name": "LDO", "category": "ldo", "part_number": "LDO-OLD",
                "v_in": 5.0, "v_out": 3.3, "dropout_v": 0.2, "i_load_ma": 300.0,
                "theta_ja": 40.0, "max_temp_c": 125.0, "ambient_temp_c": 25.0,
                "pins": {"VIN": "5V", "VOUT": "3V3", "GND": "GND"},
            },
            "R9": {"name": "R9", "category": "resistor", "value": "10k",
                   "pins": {"1": "3V3", "2": "GND"}},
        },
        "nets": {
            "5V": {"voltage": 5.0},
            "3V3": {"voltage": 3.3},
            "GND": {"voltage": 0.0},
        },
        "constraints": {
            "outline_locked": True,
            "board_size_mm": [50.0, 30.0],
            "locked_components": ["U1"],
            "locked_nets": ["3V3"],
        },
    }
    return load_semantic_graph(data)


# ---------------------------------------------------------------------------
# 基础解析 / 加载
# ---------------------------------------------------------------------------


def test_parse_helpers():
    assert parse_voltage("5V") == 5.0
    assert parse_voltage("3V3") == 3.3
    assert parse_voltage("1V8") == 1.8
    assert parse_voltage("3.3V") == 3.3
    assert parse_voltage(3.3) == 3.3
    assert parse_voltage("VCC") is None

    assert parse_resistance("5.1k") == 5100.0
    assert parse_resistance("5k1") == 5100.0
    assert parse_resistance("4k7") == 4700.0
    assert parse_resistance("10k") == 10000.0
    assert parse_resistance("1M") == 1_000_000.0
    assert parse_resistance("4700") == 4700.0


def test_load_semantic_graph_dict_and_bidirectional():
    graph = _graph_a()
    # pins -> endpoints
    assert ("J1", "CC1") in graph.nets["CC1"].endpoints
    # nets.endpoints -> pins（补缺）
    data = {
        "components": {"R1": {"category": "resistor"}},
        "nets": {"N1": {"endpoints": [["R1", "1"], ["R2", "A"]]}},
    }
    g = load_semantic_graph(data)
    assert g.components["R1"].pins["1"] == "N1"
    assert "R2" in g.components
    assert g.components["R2"].pins["A"] == "N1"


def test_load_semantic_graph_json_file():
    graph = _graph_a()
    td = _make_tmp_dir()
    try:
        p = td / "graph.json"
        p.write_text(json.dumps(graph.to_dict(), ensure_ascii=False), encoding="utf-8")
        g2 = load_semantic_graph(p)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    assert g2.project_name == "caseA"
    assert set(g2.components) == set(graph.components)


def test_slice_context():
    graph = _graph_a()
    full = graph.slice_context()
    assert full["components"]["J1"]["category"] == "usb_c"

    # 使用隔离的小图验证闭包切片
    isolated = load_semantic_graph({
        "components": {
            "R1": {"category": "resistor", "pins": {"1": "N1", "2": "GND"}},
            "U2": {"category": "mcu", "pins": {"A": "N2"}},
        },
        "nets": {"N1": {}, "N2": {}, "GND": {}},
    })
    sliced = isolated.slice_context(focus_nets=["N1"])
    assert "R1" in sliced["components"]
    assert "U2" not in sliced["components"]
    assert "N1" in sliced["nets"]
    assert "N2" not in sliced["nets"]


# ---------------------------------------------------------------------------
# 场景 A：隐患识别与自愈
# ---------------------------------------------------------------------------


def test_scenario_a_audit_reports_all_rules():
    graph = _graph_a()
    report = audit_semantic_graph(graph)
    rules = {f.rule_id for f in report.findings}
    assert rules == {"R-PWR-01", "R-DOM-01", "R-BUS-01", "R-CAP-01"}
    assert report.p0_count == 3  # CC1 + CC2 + 5V/3.3V 直连
    assert report.p1_count == 3  # SDA + SCL + 电容降额
    assert report.total_findings == 6
    assert report.passed is False


def test_scenario_a_healing_clears_findings():
    graph = _graph_a()
    report = audit_semantic_graph(graph)
    healed, log = apply_healing_patches(graph, report)
    assert len(log) == 6
    # 原图未被修改（深拷贝）
    assert "R_CC1" not in graph.components
    recheck = audit_semantic_graph(healed)
    assert recheck.total_findings == 0
    assert recheck.passed is True


# ---------------------------------------------------------------------------
# 场景 B：非 Pin-to-Pin 增量 ECO
# ---------------------------------------------------------------------------


def test_scenario_b_replace_ldo_eco():
    graph = _graph_b()
    request = {
        "project_name": "caseB",
        "operations": [
            {
                "op": "replace_component",
                "target_ref": "U2",
                "new": {
                    "part_number": "LDO-NEW", "name": "LDO-NEW", "category": "ldo",
                    "voltage_domain": "5.0V", "v_in": 5.0, "v_out": 3.3,
                    "dropout_v": 0.3, "i_load_ma": 500.0, "theta_ja": 40.0,
                    "max_temp_c": 125.0, "ambient_temp_c": 25.0,
                },
                "pin_map": {"VIN": "1", "VOUT": "2", "GND": "3", "ADJ": "4"},
                "recalc_fb_divider": {"v_ref": 1.2, "v_out": 3.3, "r1": "R1", "r2": "R2"},
            }
        ],
    }
    plan = plan_incremental_eco(graph, request)
    assert plan.ok is True
    assert plan.requires_rollback is False

    # BOM 差异
    assert plan.bom_delta[0]["from"] == "LDO-OLD"
    assert plan.bom_delta[0]["to"] == "LDO-NEW"

    # 引脚重映射
    change = plan.changes[0]
    assert change.op == "replace_component"
    assert change.pin_map == {"VIN": "1", "VOUT": "2", "GND": "3", "ADJ": "4"}

    # FB 电阻重算
    recalc = [p for p in change.param_changes if p.get("param") == "v_out"]
    assert recalc, "应包含 v_out 反馈电阻重算明细"
    achieved = recalc[0]["achieved_v_out"]
    assert abs(achieved - 3.3) < 0.15

    # 锁定约束核验：MCU / 板框未动
    assert plan.locked_verification["locked_components_untouched"] is True
    assert plan.locked_verification["outline_untouched"] is True
    # 输入图未被就地修改
    assert graph.components["U1"].locked is True
    assert graph.constraints.board_size_mm == (50.0, 30.0)


def test_scenario_b_render_markdown():
    graph = _graph_b()
    request = {
        "operations": [
            {
                "op": "replace_component", "target_ref": "U2",
                "new": {"part_number": "LDO-NEW", "category": "ldo"},
                "pin_map": {"VIN": "1", "VOUT": "2", "GND": "3", "ADJ": "4"},
                "recalc_fb_divider": {"v_ref": 1.2, "v_out": 3.3, "r1": "R1", "r2": "R2"},
            }
        ]
    }
    plan = plan_incremental_eco(graph, request)
    md = render_eco_markdown(plan)
    assert "工程变更单" in md
    assert "锁定约束核验表" in md
    assert "BOM 差异表" in md
    assert "LDO-NEW" in md
    assert "改版前后电气安全对比" in md


def test_select_fb_divider_e24():
    r1, r2, achieved = select_fb_divider(1.2, 3.3)
    assert r1 > 0 and r2 > 0
    assert abs(achieved - 3.3) < 0.15
    # V_out = V_ref * (1 + R1/R2)
    assert abs(1.2 * (1 + r1 / r2) - achieved) < 1e-6


# ---------------------------------------------------------------------------
# 场景 C：锁定约束拦截与热失效回滚
# ---------------------------------------------------------------------------


def test_scenario_c_locked_component_blocked():
    graph = _graph_c()
    plan = plan_incremental_eco(graph, {
        "operations": [{"op": "replace_component", "target_ref": "U1",
                        "new": {"part_number": "MCU-Y"}}],
    })
    assert plan.ok is False
    assert plan.requires_rollback is True
    assert any("U1" in r for r in plan.blocked_reasons)


def test_scenario_c_locked_outline_blocked():
    graph = _graph_c()
    plan = plan_incremental_eco(graph, {
        "operations": [{"op": "update_outline", "board_size_mm": [80.0, 60.0]}],
    })
    assert plan.ok is False
    assert plan.requires_rollback is True
    assert any("板框" in r for r in plan.blocked_reasons)


def test_scenario_c_locked_net_blocked():
    graph = _graph_c()
    plan = plan_incremental_eco(graph, {
        "operations": [{"op": "remove_component", "target_ref": "R9"}],
    })
    assert plan.ok is False
    assert plan.requires_rollback is True
    assert any("锁定网络" in r or "3V3" in r for r in plan.blocked_reasons)


def test_scenario_c_ldo_thermal_overlimit_rollback():
    graph = _graph_c()
    plan = plan_incremental_eco(graph, {
        "operations": [
            {
                "op": "replace_component", "target_ref": "U2",
                "new": {
                    "part_number": "LDO-BAD", "category": "ldo", "voltage_domain": "5.0V",
                    "v_in": 5.0, "v_out": 1.8, "dropout_v": 0.3,
                    "i_load_ma": 1000.0, "theta_ja": 100.0, "max_temp_c": 125.0,
                    "ambient_temp_c": 25.0,
                },
            }
        ]
    })
    assert plan.ok is False
    assert plan.requires_rollback is True
    assert any("R-LDO-01" in r for r in plan.blocked_reasons)


def test_eco_request_from_dict():
    req = ECORequest.from_dict({"project_name": "p", "operations": [{"op": "x"}]})
    assert req.project_name == "p"
    assert req.to_dict()["operations"] == [{"op": "x"}]


# ---------------------------------------------------------------------------
# 场景 D：多厂商清单与矩阵导出
# ---------------------------------------------------------------------------


def test_vendor_registry_has_ten_vendors():
    assert len(VENDOR_REGISTRY) == 10
    names = {v["name"] for v in VENDOR_REGISTRY}
    for expected in (
        "Google Gemini", "OpenAI", "Anthropic", "DeepSeek", "Alibaba Qwen",
        "Zhipu GLM", "Moonshot Kimi", "MiniMax", "ByteDance Doubao", "Ollama Local",
    ):
        assert expected in names
    for v in VENDOR_REGISTRY:
        assert v["protocol"]
        assert v["recommended_model"]
        assert isinstance(v["config_template"], dict)


def test_export_vendor_matrix():
    records = [
        BenchmarkRecord(vendor="DeepSeek", model="deepseek-chat", task="audit",
                        status="pass", score=0.95, pass_count=5, total_count=5,
                        duration_seconds=12.3, notes="稳定"),
        BenchmarkRecord(vendor="OpenAI", model="gpt-4o", task="eco-plan",
                        status="pass", score=0.9, pass_count=4, total_count=5,
                        duration_seconds=20.0, notes=""),
    ]
    td = _make_tmp_dir()
    try:
        out = export_vendor_matrix(records, td)
        json_path = Path(out["json"])
        md_path = Path(out["markdown"])
        assert json_path.exists() and md_path.exists()

        payload = json.loads(json_path.read_text(encoding="utf-8"))
        assert len(payload["records"]) == 2
        assert len(payload["vendor_registry"]) == 10

        md = md_path.read_text(encoding="utf-8")
        assert "多厂商实测对比表" in md
        assert "DeepSeek" in md
    finally:
        shutil.rmtree(td, ignore_errors=True)


def test_audit_report_markdown_and_dict():
    graph = _graph_a()
    report = audit_semantic_graph(graph)
    md = report.to_markdown()
    assert "电气安全审查报告" in md
    assert "[P0]" in md
    d = report.to_dict()
    assert d["total_findings"] == 6
    assert isinstance(d["findings"][0]["patch"], (dict, type(None)))


def test_finding_to_dict_serializable():
    graph = _graph_a()
    report = audit_semantic_graph(graph)
    # 确保 to_dict 可 JSON 序列化
    json.dumps(report.to_dict(), ensure_ascii=False)


def test_adversarial_floating_usbc_cc_healed():
    """对抗测试：当 USB-C CC1/CC2 处于完全悬空（空网络名）时，自愈后须自动建网并清零隐患。"""
    graph = load_semantic_graph({
        "project_name": "floating_cc",
        "components": {
            "J1": {
                "name": "USB-C",
                "category": "usb_c",
                "pins": {"VBUS": "5V", "GND": "GND", "CC1": "", "CC2": ""},
            }
        },
        "nets": {"5V": {"voltage": 5.0}, "GND": {"voltage": 0.0}},
    })
    pre = audit_semantic_graph(graph)
    assert pre.p0_count == 2
    healed, log = apply_healing_patches(graph, pre)
    assert len(log) == 2
    assert healed.components["J1"].pins["CC1"] == "J1_CC1_CC"
    assert healed.components["J1"].pins["CC2"] == "J1_CC2_CC"
    post = audit_semantic_graph(healed)
    assert post.total_findings == 0
    assert post.passed is True


def test_adversarial_locked_fb_resistor_blocked():
    """对抗测试：当分压电阻 R1 被锁定时，replace_component 的 recalc_fb_divider 不得越权修改。"""
    graph = _graph_b()
    graph.constraints.locked_components.append("R1")
    plan = plan_incremental_eco(
        graph,
        {
            "operations": [
                {
                    "op": "replace_component",
                    "target_ref": "U2",
                    "new": {"part_number": "LDO-NEW", "category": "ldo"},
                    "recalc_fb_divider": {"v_ref": 1.2, "v_out": 3.3, "r1": "R1", "r2": "R2"},
                }
            ]
        },
    )
    assert plan.ok is False
    assert plan.requires_rollback is True
    assert plan.locked_verification["locked_components_untouched"] is False
    assert any("R1" in reason for reason in plan.blocked_reasons)
    assert graph.components["R1"].value == "18k"


# ---------------------------------------------------------------------------
# 跨模型独立代码审核发现的高/中危边界回归测试
# ---------------------------------------------------------------------------


def test_regression_locked_component_blocked_in_eco_healing():
    """H1: apply_safety_healing 不得修改锁定电容耐压或锁定 USB-C 悬空引脚。"""
    g = load_semantic_graph({
        "components": {
            "C9": {"category": "capacitor", "value": "10uF", "rated_voltage": 6.3, "locked": True, "pins": {"1": "5V", "2": "GND"}},
            "J1": {"category": "usb_c", "locked": True, "pins": {"VBUS": "5V", "GND": "GND", "CC1": "", "CC2": "CC2"}},
        },
        "nets": {"5V": {"voltage": 5.0}, "GND": {"voltage": 0.0}, "CC2": {}},
        "constraints": {"locked_components": ["C9", "J1"]},
    })
    plan = plan_incremental_eco(g, {"operations": [{"op": "apply_safety_healing"}]})
    assert plan.ok is False
    assert plan.requires_rollback is True
    assert plan.locked_verification["locked_components_untouched"] is False
    assert any("C9" in r or "J1" in r for r in plan.blocked_reasons)


def test_regression_gate_blocks_new_fixable_p0_or_p1():
    """H2: ECO 若移除唯一 5.1kΩ 下拉引入可自愈的 P0 违例，同样必须拦截并要求回滚。"""
    g = load_semantic_graph({
        "components": {
            "J1": {"category": "usb_c", "pins": {"VBUS": "5V", "GND": "GND", "CC1": "CC1", "CC2": "CC2"}},
            "R_CC1": {"category": "resistor", "value": "5.1k", "pins": {"1": "CC1", "2": "GND"}},
            "R_CC2": {"category": "resistor", "value": "5.1k", "pins": {"1": "CC2", "2": "GND"}},
            "R_TMP": {"category": "resistor", "value": "5.1k", "pins": {"1": "CC1", "2": "GND"}},
        },
        "nets": {"5V": {"voltage": 5.0}, "GND": {"voltage": 0.0}, "CC1": {}, "CC2": {}},
    })
    # 移除两颗均接 CC1 的电阻后，R-PWR-01（可自愈 P0）将出现
    g_single = load_semantic_graph({
        "components": {
            "J1": {"category": "usb_c", "pins": {"VBUS": "5V", "GND": "GND", "CC1": "CC1", "CC2": "CC2"}},
            "R_CC1": {"category": "resistor", "value": "5.1k", "pins": {"1": "CC1", "2": "GND"}},
            "R_CC2": {"category": "resistor", "value": "5.1k", "pins": {"1": "CC2", "2": "GND"}},
        },
        "nets": {"5V": {"voltage": 5.0}, "GND": {"voltage": 0.0}, "CC1": {}, "CC2": {}},
    })
    assert g is not None
    plan = plan_incremental_eco(g_single, {"operations": [{"op": "remove_component", "target_ref": "R_CC1"}]})
    assert plan.ok is False
    assert plan.requires_rollback is True
    assert any("R-PWR-01" in r for r in plan.blocked_reasons)


def test_regression_select_fb_divider_invalid_target_raises_and_blocks_eco():
    """H3: v_out < v_ref 或 v_ref <= 0 必须显式报错拦截，禁止静默写入 '0' 欧姆。"""
    with pytest.raises(ValueError):
        select_fb_divider(0.8, 0.5)
    with pytest.raises(ValueError):
        select_fb_divider(0.0, 3.3)

    g = _graph_b()
    plan = plan_incremental_eco(g, {
        "operations": [{
            "op": "replace_component",
            "target_ref": "U2",
            "new": {"part_number": "LDO-LOW", "category": "ldo"},
            "recalc_fb_divider": {"v_ref": 1.2, "v_out": 0.8, "r1": "R1", "r2": "R2"},
        }],
    })
    assert plan.ok is False
    assert plan.requires_rollback is True
    assert g.components["R1"].value == "18k"


def test_regression_semantic_graph_fail_closed_on_typo_and_bad_types():
    """H4 & M-type: 未知/拼写错误字段或非法电压类型必须 Fail-Closed 抛出 SemanticGraphValidationError。"""
    with pytest.raises(SemanticGraphValidationError, match="rated_volatge"):
        load_semantic_graph({
            "components": {"C1": {"category": "capacitor", "rated_volatge": 6.3, "pins": {"1": "5V", "2": "GND"}}},
            "nets": {"5V": {"voltage": 5.0}, "GND": {"voltage": 0.0}},
        })
    with pytest.raises(SemanticGraphValidationError):
        load_semantic_graph({
            "components": {"U1": {"category": "mcu", "max_io_voltage": "INVALID", "pins": {"A": "5V"}}},
        })


def test_regression_spi_sclk_negative_rail_pd_controller_agnd_and_hv_cap():
    """M-family: SPI_SCLK、-5V 负轨、PD 控制器、AGND 唯一地网、>50V 电容降额均不得误报或破坏。"""
    g = load_semantic_graph({
        "components": {
            "J1": {"category": "usb_c", "pins": {"CC1": "CC1", "GND": "AGND"}},
            "U_PD": {"category": "pd_controller", "pins": {"CC1": "CC1", "CC2": "CC2", "GND": "AGND"}},
            "U_MCU": {"category": "mcu", "voltage_domain": "3.3V", "pins": {"SCLK": "SPI_SCLK", "GND": "AGND"}},
            "C_HV": {"category": "capacitor", "rated_voltage": 25.0, "pins": {"1": "48V", "2": "AGND"}},
        },
        "nets": {"AGND": {"voltage": 0.0}, "CC1": {}, "CC2": {}, "SPI_SCLK": {}, "48V": {"voltage": 48.0}, "-5V": {}},
    })
    rep = audit_semantic_graph(g)
    by_rule = [f for f in rep.findings]
    # 不得把 SPI_SCLK 当作 I2C，也不得把 U_PD 当 USB-C 接口
    assert not any(f.rule_id == "R-BUS-01" for f in by_rule)
    assert all(f.evidence.get("refdes") != "U_PD" for f in by_rule if f.rule_id == "R-PWR-01")
    # 48V 电容升级应选 100V (>= 2*48V) 且 J1 补丁必须接入 AGND 而非造新 GND
    cap_f = next(f for f in by_rule if f.rule_id == "R-CAP-01")
    assert cap_f.patch is not None and cap_f.patch.details["new_rated_voltage"] == 100.0
    healed, _ = apply_healing_patches(g, rep)
    assert "GND" not in healed.nets
    assert healed.components["R_CC1"].pins["2"] == "AGND"


