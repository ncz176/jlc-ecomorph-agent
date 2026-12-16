"""单元测试：从真实 ``.eprj3`` 工程目录提取语义图（``eprj3_extractor``）。

覆盖：
- 测试 1：纯标准库构造独立合成 ``.eprj3``（无外部 BOM/report），验证板框尺寸、
  USB-C 漏 CC 与电容耐压隐患被 ``audit_semantic_graph`` 精确抓出。
- 测试 2：针对仓库真实 ``cases/case01_usbc_555_breather/v2_healed_eprj3`` 执行提取，
  验证 C1 耐压 16.0、R_CC1 / R_CC2 被识别且审查通过。

严禁硬编码任何本机用户名或绝对个人路径：真实工程路径一律相对本文件推导。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ecomorph.auditor import HardwareSemanticGraph, audit_semantic_graph
from ecomorph.bridge.eprj3_extractor import extract_semantic_graph_from_eprj3

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CASE01_V1 = _REPO_ROOT / "cases" / "case01_usbc_555_breather" / "v1_buggy_eprj3"
_CASE01 = _REPO_ROOT / "cases" / "case01_usbc_555_breather" / "v2_healed_eprj3"


def _rec(header: dict, payload: dict | None = None) -> str:
    """把一条记录序列化为 ``<header>||<payload>|`` 行。"""
    head = json.dumps(header, ensure_ascii=False)
    body = json.dumps(payload, ensure_ascii=False) if payload is not None else ""
    return f"{head}||{body}|\n"


def _build_synthetic_eprj3(root: Path) -> Path:
    """构造仅含 USB-C 漏 CC + C1(10uF/6.3V) + 板框的合成工程（无外部元数据）。"""
    proj = root / "synth.eprj3"
    pcb_dir = proj / "pcb"
    sch_dir = proj / "sch" / "Schematic1"
    pcb_dir.mkdir(parents=True)
    sch_dir.mkdir(parents=True)

    # 工程描述文件（普通 JSON，非记录流）。
    (proj / "synth.eprj3").write_text(
        json.dumps({"name": "Synthetic_USBC"}, ensure_ascii=False), encoding="utf-8"
    )

    pcb_lines: list[str] = [
        _rec({"type": "DOCHEAD", "ticket": 1}, {"docType": "PCB"}),
        _rec(
            {"type": "POLY", "ticket": 2, "id": "outline1"},
            {
                "layerId": 11,
                "width": 10,
                "path": ["R", 0, 1000, 1600, 1000, 0, 0],
                "polyType": "BOARD_OUTLINE",
            },
        ),
    ]
    # J1：USB-C 器件及其 PAD_NET（CC1/CC2 悬空，无下拉）。
    for pad_num, net in (("A5", "CC1"), ("B5", "CC2"), ("A4B9", "VBUS"), ("B4A9", "VBUS"),
                         ("A1B12", "GND"), ("B1A12", "GND")):
        pcb_lines.append(
            _rec(
                {"type": "PAD_NET", "ticket": len(pcb_lines) + 1, "id": json.dumps(["PAD_NET", "j1", pad_num, f"e_{pad_num}"])},
                {"padNet": net},
            )
        )
    pcb_lines.append(
        _rec(
            {"type": "COMPONENT", "ticket": len(pcb_lines) + 1, "id": "j1"},
            {"attrs": {"DeviceName": json.dumps({"name": "USB_C_16P", "source": "", "uuid": "dev_j1"})}, "locked": False},
        )
    )
    pcb_lines.append(_rec({"type": "ATTR", "ticket": len(pcb_lines) + 1, "id": "j1d"}, {"parentId": "j1", "key": "Designator", "value": "J1"}))

    # C1：电容，10uF/6.3V 接 VBUS/GND。
    pcb_lines.append(
        _rec({"type": "PAD_NET", "ticket": len(pcb_lines) + 1, "id": json.dumps(["PAD_NET", "c1", "1", "e_1"])}, {"padNet": "VBUS"})
    )
    pcb_lines.append(
        _rec({"type": "PAD_NET", "ticket": len(pcb_lines) + 1, "id": json.dumps(["PAD_NET", "c1", "2", "e_2"])}, {"padNet": "GND"})
    )
    pcb_lines.append(
        _rec(
            {"type": "COMPONENT", "ticket": len(pcb_lines) + 1, "id": "c1"},
            {"attrs": {"DeviceName": json.dumps({"name": "CAP", "source": "", "uuid": "dev_c1"})}, "locked": False},
        )
    )
    pcb_lines.append(_rec({"type": "ATTR", "ticket": len(pcb_lines) + 1, "id": "c1d"}, {"parentId": "c1", "key": "Designator", "value": "C1"}))
    pcb_lines.append(_rec({"type": "ATTR", "ticket": len(pcb_lines) + 1, "id": "c1v"}, {"parentId": "c1", "key": "Value", "value": "10uF/6.3V"}))
    (pcb_dir / "PCB1.epcb2").write_text("".join(pcb_lines), encoding="utf-8")

    # 原理图：SYMBOL（USB-C 引脚名）+ DEVICE（名称/符号/封装）+ SCH_PAGE（实例）。
    sch_lines: list[str] = [
        _rec({"type": "DOCHEAD", "ticket": 1}, {"docType": "SYMBOL", "uuid": "sym_usb", "user": {}}),
        _rec({"type": "PART", "ticket": 2, "id": "pid1"}, {"BBOX": [-30, -20, 30, 20]}),
    ]
    for idx, (pin_id, pad_num, pin_name) in enumerate(
        (("p1", "A5", "CC1"), ("p2", "B5", "CC2"), ("p3", "A4B9", "VBUS"),
         ("p4", "B4A9", "VBUS"), ("p5", "A1B12", "GND"), ("p6", "B1A12", "GND")),
        start=1,
    ):
        sch_lines.append(_rec({"type": "PIN", "ticket": idx * 3, "id": pin_id}, {"partId": "pid1"}))
        sch_lines.append(_rec({"type": "ATTR", "ticket": idx * 3 + 1, "id": f"{pin_id}n"}, {"parentId": pin_id, "key": "Pin Number", "value": pad_num}))
        sch_lines.append(_rec({"type": "ATTR", "ticket": idx * 3 + 2, "id": f"{pin_id}m"}, {"parentId": pin_id, "key": "Pin Name", "value": pin_name}))

    sch_lines += [
        _rec({"type": "DOCHEAD", "ticket": 1}, {"docType": "DEVICE", "uuid": "dev_usb", "user": {}}),
        _rec(
            {"type": "META", "ticket": 1, "id": "META"},
            {"title": "USB_C_16P", "attributes": {"Name": "USB_C_16P", "Symbol": "sym_usb", "FootprintName": json.dumps({"name": "USB-C_SMD", "uuid": "x", "source": ""})}},
        ),
        _rec({"type": "DOCHEAD", "ticket": 1}, {"docType": "SCH_PAGE", "uuid": "page1", "user": {}}),
        _rec({"type": "COMPONENT", "ticket": 1, "id": "j1sch"}, {"attrs": {"DeviceName": json.dumps({"name": "USB_C_16P", "source": "", "uuid": "dev_usb"})}}),
        _rec({"type": "ATTR", "ticket": 2, "id": "j1d"}, {"parentId": "j1sch", "key": "Designator", "value": "J1"}),
        _rec({"type": "COMPONENT", "ticket": 3, "id": "c1sch"}, {"attrs": {"DeviceName": json.dumps({"name": "CAP", "source": "", "uuid": "dev_cap"})}}),
        _rec({"type": "ATTR", "ticket": 4, "id": "c1d"}, {"parentId": "c1sch", "key": "Designator", "value": "C1"}),
        _rec({"type": "ATTR", "ticket": 5, "id": "c1v"}, {"parentId": "c1sch", "key": "Value", "value": "10uF/6.3V"}),
    ]
    (sch_dir / "P1.esch2").write_text("".join(sch_lines), encoding="utf-8")

    return proj


def test_extract_synthetic_eprj3_standalone(tmp_path: Path) -> None:
    """测试 1：独立合成 .eprj3（无 BOM/report）提取板框、USB-C 漏 CC 与电容耐压。"""
    proj = _build_synthetic_eprj3(tmp_path)
    graph = extract_semantic_graph_from_eprj3(proj)

    assert isinstance(graph, HardwareSemanticGraph)
    assert graph.constraints.outline_locked is True
    assert list(graph.constraints.board_size_mm or []) == [40.64, 25.4]

    assert "J1" in graph.components
    j1 = graph.components["J1"]
    assert j1.category == "usb_c"
    assert j1.pins.get("CC1") == "CC1"
    assert j1.pins.get("CC2") == "CC2"

    assert "C1" in graph.components
    c1 = graph.components["C1"]
    assert c1.category == "capacitor"
    assert c1.rated_voltage == 6.3
    assert graph.nets["VBUS"].voltage == 5.0

    report = audit_semantic_graph(graph)
    rule_ids = {f.rule_id for f in report.findings}
    assert "R-PWR-01" in rule_ids
    assert "R-CAP-01" in rule_ids
    assert report.passed is False


def test_extract_real_healed_eprj3(tmp_path: Path) -> None:
    """测试 2：真实 v2_healed_eprj3 提取，验证 C1=16V、R_CC1/R_CC2 且审查通过。"""
    if not _CASE01.is_dir():
        pytest.skip("真实样例工程缺失，跳过集成测试")

    graph = extract_semantic_graph_from_eprj3(_CASE01)

    assert graph.components["C1"].rated_voltage == 16.0

    r_cc1 = graph.components.get("R_CC1")
    r_cc2 = graph.components.get("R_CC2")
    assert r_cc1 is not None and r_cc2 is not None
    assert r_cc1.category == "resistor"
    assert r_cc2.category == "resistor"
    assert r_cc1.value == "5.1k"
    assert r_cc2.value == "5.1k"

    assert graph.components["J1"].category == "usb_c"

    report = audit_semantic_graph(graph)
    assert report.passed is True, f"审查应通过，实际发现：{report.to_dict()}"


def test_extract_real_buggy_v1_isolated_from_v2_metadata() -> None:
    """回归验证：同级存在 v2_bom.csv 时，提取 v1_buggy_eprj3 不得串用 v2 参数。"""
    if not _CASE01_V1.is_dir():
        pytest.skip("V1 样例工程缺失，跳过")

    graph = extract_semantic_graph_from_eprj3(_CASE01_V1)
    assert "R_CC1" not in graph.components
    assert "R_CC2" not in graph.components
    assert graph.components["C1"].rated_voltage == 6.3
    report = audit_semantic_graph(graph)
    assert report.passed is False
    assert {f.rule_id for f in report.findings} == {"R-PWR-01", "R-CAP-01"}


def test_extract_spi_sclk_not_flagged_as_i2c(tmp_path: Path) -> None:
    """回归验证：SPI_SCLK 不得误判为 I2C 总线。"""
    proj = tmp_path / "spi.eprj3"
    pcb_dir = proj / "pcb"
    pcb_dir.mkdir(parents=True)
    lines = [
        _rec({"type": "DOCHEAD", "ticket": 1}, {"docType": "PCB"}),
        _rec({"type": "PAD_NET", "ticket": 2, "id": json.dumps(["PAD_NET", "u1", "1", "e1"])}, {"padNet": "SPI_SCLK"}),
        _rec({"type": "COMPONENT", "ticket": 3, "id": "u1"}, {"attrs": {"DeviceName": "STM32F103"}, "locked": False}),
        _rec({"type": "ATTR", "ticket": 4, "id": "a1"}, {"parentId": "u1", "key": "Designator", "value": "U1"}),
    ]
    (pcb_dir / "PCB1.epcb2").write_text("".join(lines), encoding="utf-8")
    graph = extract_semantic_graph_from_eprj3(proj)
    assert graph.nets["SPI_SCLK"].bus_type == ""
    report = audit_semantic_graph(graph)
    assert all(f.rule_id != "R-BUS-01" for f in report.findings)
