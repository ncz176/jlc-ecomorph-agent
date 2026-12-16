"""超越传统 ERC 的确定性电气安全规则引擎与自愈补丁。

覆盖五条确定性规则：

- ``R-PWR-01``  USB-C CC 引脚 5.1kΩ 下拉缺失
- ``R-DOM-01``  跨供电域直连（如 5V 直连 3.3V IO）
- ``R-LDO-01``  LDO 压差 / 结温热裕量
- ``R-BUS-01``  I2C 上拉电阻缺失
- ``R-CAP-01``  电容耐压与降额不足

仅使用 Python 标准库。
"""

from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass, field
from typing import Any

from .semantic_graph import (
    ComponentNode,
    HardwareSemanticGraph,
    NetEdge,
    is_ground_net,
    parse_resistance,
    parse_voltage,
)

# 电容标准耐压档位（V）
_STD_VOLTAGES = (6.3, 10.0, 16.0, 25.0, 35.0, 50.0)


# ---------------------------------------------------------------------------
# 辅助判定
# ---------------------------------------------------------------------------


def net_voltage(graph: HardwareSemanticGraph, name: str) -> float | None:
    """解析网络电压：优先网络自带 voltage，其次网络名。"""
    net = graph.nets.get(name)
    if net is not None and net.voltage is not None:
        return float(net.voltage)
    return parse_voltage(name)


def is_positive_rail(graph: HardwareSemanticGraph, name: str) -> bool:
    """判断网络是否为正电源轨。"""
    v = net_voltage(graph, name)
    if v is not None and v > 0.0:
        return True
    n = name.strip().lower()
    hints = ("vcc", "vdd", "vbatt", "vbat", "vbus", "vsys", "5v", "3v3", "3.3v", "1v8", "1.2v", "1.8v", "vddio", "3v8")
    return any(h in n for h in hints)


def _net_endpoints(graph: HardwareSemanticGraph, net_name: str) -> list[tuple[str, str]]:
    net = graph.nets.get(net_name)
    eps = list(net.endpoints) if net else []
    for ref, comp in graph.components.items():
        for pin, n in comp.pins.items():
            if n == net_name and (ref, pin) not in eps:
                eps.append((ref, pin))
    return eps


def _is_resistor(comp: ComponentNode) -> bool:
    cat = (comp.category or "").strip().lower()
    if cat in ("resistor", "res", "r"):
        return True
    if cat == "" and parse_resistance(comp.value) is not None:
        return True
    return False


def _is_passive(comp: ComponentNode) -> bool:
    cat = (comp.category or "").strip().lower()
    return cat in {
        "resistor", "res", "r", "capacitor", "cap", "c", "inductor", "l",
        "ferrite", "fuse", "connector", "header", "jumper", "switch",
        "testpoint", "test_point",
    }


def _is_five_v_tolerant(comp: ComponentNode) -> bool:
    for k, v in comp.attributes.items():
        kl = str(k).lower()
        if "tolerant" in kl or "tolerance" in kl:
            if v is True or str(v).lower() in ("true", "yes", "1", "5v", "5.5v", "5v-tolerant", "5v_tolerant"):
                return True
    return False


def _is_usb_c(comp: ComponentNode) -> bool:
    cat = (comp.category or "").strip().lower()
    if cat in ("usb_c", "usb-c", "type_c", "type-c", "usbc", "typec"):
        return True
    pins_upper = {p.strip().upper() for p in comp.pins}
    return "CC1" in pins_upper or "CC2" in pins_upper


def _is_ldo(comp: ComponentNode) -> bool:
    cat = (comp.category or "").strip().lower()
    if cat in ("ldo", "regulator", "linear_regulator", "linear", "vreg"):
        return True
    return comp.v_in is not None and comp.v_out is not None


def _find_pin(comp: ComponentNode, names: set[str]) -> str | None:
    for p in comp.pins:
        if p.strip().upper() in names:
            return p
    return None


def _unique_ref(graph: HardwareSemanticGraph, base: str) -> str:
    if base not in graph.components:
        return base
    i = 1
    while f"{base}_{i}" in graph.components:
        i += 1
    return f"{base}_{i}"


def _ensure_net(graph: HardwareSemanticGraph, name: str) -> None:
    if name not in graph.nets:
        graph.nets[name] = NetEdge(name=name)


def _pick_positive_rail(graph: HardwareSemanticGraph) -> str:
    best: tuple[float, str] | None = None
    for name, net in graph.nets.items():
        v = net_voltage(graph, name)
        if v is None or v <= 0.0:
            continue
        if 3.0 <= v <= 3.6:
            return name
        if best is None or v > best[0]:
            best = (v, name)
    if best is not None:
        return best[1]
    for name in graph.nets:
        if is_positive_rail(graph, name):
            return name
    return "VCC"


def _std_voltage_ge(target: float) -> float:
    for v in _STD_VOLTAGES:
        if v >= target:
            return v
    return _STD_VOLTAGES[-1]


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class HealingPatch:
    """自愈补丁。"""

    patch_id: str
    rule_id: str
    action: str
    target_ref: str
    description: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "patch_id": self.patch_id,
            "rule_id": self.rule_id,
            "action": self.action,
            "target_ref": self.target_ref,
            "description": self.description,
            "details": dict(self.details),
        }


@dataclass
class Finding:
    """单条安全审查发现。"""

    rule_id: str
    severity: str
    title: str
    evidence: dict[str, Any]
    message: str = ""
    auto_fixable: bool = False
    patch: HealingPatch | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "title": self.title,
            "evidence": dict(self.evidence),
            "message": self.message,
            "auto_fixable": self.auto_fixable,
            "patch": self.patch.to_dict() if self.patch else None,
        }

    def to_markdown(self) -> str:
        lines = [
            f"### [{self.severity}] {self.rule_id} — {self.title}",
            "",
            f"- 消息：{self.message}" if self.message else "",
            f"- 证据：`{self.evidence}`",
            f"- 可自愈：{'是' if self.auto_fixable else '否'}",
        ]
        if self.patch:
            lines.append(f"- 补丁：`{self.patch.action}` → {self.patch.target_ref}：{self.patch.description}")
        return "\n".join([l for l in lines if l != ""])


@dataclass
class AuditReport:
    """审查报告。"""

    project_name: str
    total_findings: int
    p0_count: int
    p1_count: int
    p2_count: int
    findings: list[Finding]
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_name": self.project_name,
            "total_findings": self.total_findings,
            "p0_count": self.p0_count,
            "p1_count": self.p1_count,
            "p2_count": self.p2_count,
            "passed": self.passed,
            "findings": [f.to_dict() for f in self.findings],
        }

    def to_markdown(self) -> str:
        status = "通过" if self.passed else "未通过"
        lines = [
            f"# 电气安全审查报告：{self.project_name}",
            "",
            f"- 状态：**{status}**",
            f"- 发现总数：{self.total_findings}（P0={self.p0_count}，P1={self.p1_count}，P2={self.p2_count}）",
            "",
        ]
        if not self.findings:
            lines.append("未发现安全隐患。")
            return "\n".join(lines)
        for f in self.findings:
            lines.append(f.to_markdown())
            lines.append("")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 规则实现
# ---------------------------------------------------------------------------


def _rule_pwr_01(graph: HardwareSemanticGraph, pid: itertools.count) -> list[Finding]:
    """USB-C CC1/CC2 各自需要独立的 5.1kΩ(4.7k~5.6k) 下拉到 GND。"""
    findings: list[Finding] = []
    for ref, comp in graph.components.items():
        if not _is_usb_c(comp):
            continue
        cc1 = _find_pin(comp, {"CC1"})
        cc2 = _find_pin(comp, {"CC2"})
        if cc1 is None and cc2 is None:
            continue
        for cc_pin, other_pin, new_ref in ((cc1, cc2, "R_CC1"), (cc2, cc1, "R_CC2")):
            if cc_pin is None:
                continue
            cc_net = comp.pins.get(cc_pin, "")
            other_net = comp.pins.get(other_pin, "") if other_pin else ""
            ok = False
            for r_ref, r in graph.components.items():
                if not _is_resistor(r):
                    continue
                val = parse_resistance(r.value)
                if val is None or not (4700.0 <= val <= 5600.0):
                    continue
                nets = {n for n in r.pins.values() if n}
                if cc_net not in nets:
                    continue
                if not any(is_ground_net(n) for n in nets):
                    continue
                if other_net and other_net in nets:
                    continue  # 与另一 CC 共用，不视为独立下拉
                ok = True
                break
            if ok:
                continue
            findings.append(
                Finding(
                    rule_id="R-PWR-01",
                    severity="P0",
                    title="USB-C CC 引脚缺少独立 5.1kΩ 下拉电阻",
                    evidence={"refdes": ref, "pin": cc_pin, "net": cc_net or "(悬空)"},
                    message=(
                        f"Type-C 接口 {ref} 的 {cc_pin}（网络 {cc_net or '悬空'}）缺少 "
                        "约 5.1kΩ（4.7k~5.6k）下拉到 GND 的独立电阻，可能导致无法被主机识别/供电。"
                    ),
                    auto_fixable=True,
                    patch=HealingPatch(
                        patch_id=f"P{next(pid):03d}",
                        rule_id="R-PWR-01",
                        action="add_pull_down_resistor",
                        target_ref=new_ref,
                        description=f"为 {cc_pin} 添加 {new_ref}（5.1kΩ 0402 下拉到 GND）",
                        details={
                            "refdes": new_ref,
                            "value": "5.1k",
                            "footprint": "0402",
                            "net": cc_net or "",
                            "gnd": "GND",
                            "pin": cc_pin,
                            "host_ref": ref,
                        },
                    ),
                )
            )
    return findings


def _rule_dom_01(graph: HardwareSemanticGraph, pid: itertools.count) -> list[Finding]:
    """跨供电域直连：高电压驱动直连低耐压且非 5V-tolerant 的 IO 引脚。"""
    findings: list[Finding] = []
    for net_name, net in graph.nets.items():
        if is_ground_net(net_name):
            continue
        eps = _net_endpoints(graph, net_name)
        if not eps:
            continue
        # 确定驱动电压
        drive = float(net.voltage) if net.voltage is not None else None
        if drive is None:
            for ref, _pin in eps:
                comp = graph.components.get(ref)
                if comp is None or _is_passive(comp):
                    continue
                v = parse_voltage(comp.voltage_domain)
                if v is None:
                    v = comp.v_out
                if v is not None:
                    drive = v if drive is None else max(drive, v)
        if drive is None:
            continue
        # 检查受害者引脚
        for ref, pin in eps:
            comp = graph.components.get(ref)
            if comp is None or _is_passive(comp):
                continue
            if comp.max_io_voltage is None:
                continue
            if _is_five_v_tolerant(comp):
                continue
            if comp.max_io_voltage < drive:
                findings.append(
                    Finding(
                        rule_id="R-DOM-01",
                        severity="P0",
                        title="跨供电域直连导致 IO 过压风险",
                        evidence={
                            "net": net_name,
                            "victim_ref": ref,
                            "victim_pin": pin,
                            "drive_voltage": drive,
                            "max_io_voltage": comp.max_io_voltage,
                        },
                        message=(
                            f"网络 {net_name} 上 {drive}V 驱动直连 {ref}.{pin}，"
                            f"而该引脚 max_io_voltage={comp.max_io_voltage}V 且非 5V-tolerant。"
                        ),
                        auto_fixable=True,
                        patch=HealingPatch(
                            patch_id=f"P{next(pid):03d}",
                            rule_id="R-DOM-01",
                            action="insert_level_shifter",
                            target_ref=ref,
                            description=f"在 {net_name} 与 {ref}.{pin} 之间插入电平转换/分压模块",
                            details={
                                "net": net_name,
                                "victim_ref": ref,
                                "victim_pin": pin,
                                "driver_voltage": drive,
                                "victim_level": comp.max_io_voltage,
                            },
                        ),
                    )
                )
    return findings


def _rule_ldo_01(graph: HardwareSemanticGraph, pid: itertools.count) -> list[Finding]:
    """LDO 压差与结温热裕量。"""
    findings: list[Finding] = []
    for ref, comp in graph.components.items():
        if not _is_ldo(comp):
            continue
        if comp.v_in is None or comp.v_out is None:
            continue
        vin = float(comp.v_in)
        vout = float(comp.v_out)
        evidence = {"refdes": ref, "v_in": vin, "v_out": vout}

        # 压差检查（P0）
        if comp.dropout_v is not None and (vin - vout) < float(comp.dropout_v):
            evidence["dropout_v"] = comp.dropout_v
            evidence["headroom"] = vin - vout
            findings.append(
                Finding(
                    rule_id="R-LDO-01",
                    severity="P0",
                    title="LDO 压差裕量不足",
                    evidence=evidence,
                    message=(
                        f"{ref} 压差 {vin - vout}V 小于其 dropout {comp.dropout_v}V，"
                        "无法稳定输出目标电压。"
                    ),
                    auto_fixable=False,
                )
            )

        # 热检查（需要 i_load_ma 与 theta_ja）
        if comp.i_load_ma is None or comp.theta_ja is None:
            continue
        p_w = (vin - vout) * (float(comp.i_load_ma) / 1000.0)
        tj = float(comp.ambient_temp_c) + p_w * float(comp.theta_ja)
        max_temp = float(comp.max_temp_c)
        evidence["p_w"] = round(p_w, 4)
        evidence["tj"] = round(tj, 2)
        evidence["max_temp_c"] = max_temp
        if tj > max_temp:
            findings.append(
                Finding(
                    rule_id="R-LDO-01",
                    severity="P0",
                    title="LDO 结温超过最大允许温度",
                    evidence=evidence,
                    message=(
                        f"{ref} 功耗 {p_w:.3f}W，结温 {tj:.1f}°C 超过最大 {max_temp:.0f}°C，"
                        "存在过热烧毁风险，且无可行散热改进。"
                    ),
                    auto_fixable=False,
                )
            )
        elif tj > max_temp * 0.85:
            findings.append(
                Finding(
                    rule_id="R-LDO-01",
                    severity="P1",
                    title="LDO 热降额不足",
                    evidence=evidence,
                    message=(
                        f"{ref} 结温 {tj:.1f}°C 超过最大 {max_temp:.0f}°C 的 85%，"
                        "热裕量不足，建议加强散热或降低负载。"
                    ),
                    auto_fixable=False,
                )
            )
    return findings


def _rule_bus_01(graph: HardwareSemanticGraph, pid: itertools.count) -> list[Finding]:
    """I2C 网络缺少 1k~10k 上拉电阻。"""
    findings: list[Finding] = []
    for net_name, net in graph.nets.items():
        bus = (net.bus_type or "").strip().lower()
        nm = net_name.upper()
        if bus != "i2c" and "SDA" not in nm and "SCL" not in nm:
            continue
        has_pu = False
        for _r_ref, r in graph.components.items():
            if not _is_resistor(r):
                continue
            val = parse_resistance(r.value)
            if val is None or not (1000.0 <= val <= 10000.0):
                continue
            nets = {n for n in r.pins.values() if n}
            if net_name not in nets:
                continue
            if any(is_positive_rail(graph, n) for n in nets):
                has_pu = True
                break
        if has_pu:
            continue
        rail = _pick_positive_rail(graph)
        base_ref = "R_SDA_PU" if "SDA" in nm else "R_SCL_PU"
        findings.append(
            Finding(
                rule_id="R-BUS-01",
                severity="P1",
                title="I2C 网络缺少上拉电阻",
                evidence={"net": net_name, "bus_type": net.bus_type or "I2C"},
                message=(
                    f"I2C 网络 {net_name} 未检测到 1k~10k 上拉电阻连向正电源轨，"
                    "可能导致总线无法释放高电平。"
                ),
                auto_fixable=True,
                patch=HealingPatch(
                    patch_id=f"P{next(pid):03d}",
                    rule_id="R-BUS-01",
                    action="add_pull_up_resistor",
                    target_ref=base_ref,
                    description=f"为 {net_name} 添加 4.7kΩ 上拉电阻到 {rail}",
                    details={
                        "refdes": base_ref,
                        "value": "4.7k",
                        "footprint": "0402",
                        "net": net_name,
                        "rail": rail,
                    },
                ),
            )
        )
    return findings


def _rule_cap_01(graph: HardwareSemanticGraph, pid: itertools.count) -> list[Finding]:
    """电容耐压与降额。"""
    findings: list[Finding] = []
    for ref, comp in graph.components.items():
        cat = (comp.category or "").strip().lower()
        if cat not in ("capacitor", "cap", "c"):
            continue
        if comp.rated_voltage is None:
            continue
        voltages = []
        for n in comp.pins.values():
            if not n or is_ground_net(n):
                continue
            v = net_voltage(graph, n)
            if v is not None:
                voltages.append(v)
        if not voltages:
            continue
        v_net = max(voltages)
        rated = float(comp.rated_voltage)
        severity = None
        reason = ""
        if rated < v_net:
            severity = "P0"
            reason = f"额定耐压 {rated}V 低于工作电压 {v_net}V，存在击穿风险。"
        elif rated < v_net * 1.5:
            severity = "P1"
            reason = f"额定耐压 {rated}V 低于 {v_net}V×1.5 降额要求，降额不足。"
        if severity is None:
            continue
        new_rating = _std_voltage_ge(2.0 * v_net)
        findings.append(
            Finding(
                rule_id="R-CAP-01",
                severity=severity,
                title="电容耐压/降额不足",
                evidence={
                    "refdes": ref,
                    "v_net": v_net,
                    "rated_voltage": rated,
                    "required_derated": round(2.0 * v_net, 2),
                },
                message=f"{ref} {reason}",
                auto_fixable=True,
                patch=HealingPatch(
                    patch_id=f"P{next(pid):03d}",
                    rule_id="R-CAP-01",
                    action="upgrade_capacitor_rating",
                    target_ref=ref,
                    description=f"将 {ref} 耐压由 {rated}V 升级为 {new_rating}V",
                    details={
                        "refdes": ref,
                        "old_rated_voltage": rated,
                        "v_net": v_net,
                        "new_rated_voltage": new_rating,
                    },
                ),
            )
        )
    return findings


# ---------------------------------------------------------------------------
# 审查入口
# ---------------------------------------------------------------------------


def audit_semantic_graph(graph: HardwareSemanticGraph) -> AuditReport:
    """对语义图运行全部确定性电气安全规则。"""
    pid = itertools.count(1)
    findings: list[Finding] = []
    findings += _rule_pwr_01(graph, pid)
    findings += _rule_dom_01(graph, pid)
    findings += _rule_ldo_01(graph, pid)
    findings += _rule_bus_01(graph, pid)
    findings += _rule_cap_01(graph, pid)

    p0 = sum(1 for f in findings if f.severity == "P0")
    p1 = sum(1 for f in findings if f.severity == "P1")
    p2 = sum(1 for f in findings if f.severity == "P2")
    return AuditReport(
        project_name=graph.project_name,
        total_findings=len(findings),
        p0_count=p0,
        p1_count=p1,
        p2_count=p2,
        findings=findings,
        passed=(p0 == 0 and p1 == 0),
    )


# ---------------------------------------------------------------------------
# 自愈补丁应用
# ---------------------------------------------------------------------------


def _apply_add_resistor(graph: HardwareSemanticGraph, patch: HealingPatch) -> dict[str, Any]:
    d = patch.details
    ref = _unique_ref(graph, d.get("refdes", "R_NEW"))
    value = d.get("value", "5.1k")
    footprint = d.get("footprint", "0402")
    net = d.get("net") or ""
    if not net and patch.rule_id == "R-PWR-01":
        host_ref = str(d.get("host_ref") or "")
        host_pin = str(d.get("pin") or "")
        host = graph.components.get(host_ref)
        if host is not None and host_pin:
            candidate = f"{host_ref}_{host_pin}_CC"
            idx = 1
            while candidate in graph.nets:
                candidate = f"{host_ref}_{host_pin}_CC_{idx}"
                idx += 1
            net = candidate
            host.pins[host_pin] = net
            _ensure_net(graph, net)

    other = d.get("gnd") or d.get("rail")
    pins: dict[str, str] = {}
    if net:
        pins["1"] = net
    if other:
        pins["2"] = other
    graph.components[ref] = ComponentNode(
        refdes=ref,
        name=ref,
        value=value,
        footprint=footprint,
        category="resistor",
        pins=pins,
    )
    for n in pins.values():
        _ensure_net(graph, n)
    return {
        "patch_id": patch.patch_id,
        "action": patch.action,
        "target_ref": ref,
        "applied": True,
        "description": patch.description,
        "details": {"value": value, "footprint": footprint, "pins": dict(pins)},
    }


def _apply_upgrade_capacitor(graph: HardwareSemanticGraph, patch: HealingPatch) -> dict[str, Any] | None:
    ref = patch.target_ref
    comp = graph.components.get(ref)
    if comp is None:
        return None
    old = comp.rated_voltage
    comp.rated_voltage = patch.details.get("new_rated_voltage")
    return {
        "patch_id": patch.patch_id,
        "action": patch.action,
        "target_ref": ref,
        "applied": True,
        "description": patch.description,
        "details": {"old_rated_voltage": old, "new_rated_voltage": comp.rated_voltage},
    }


def _apply_insert_level_shifter(graph: HardwareSemanticGraph, patch: HealingPatch) -> dict[str, Any] | None:
    d = patch.details
    net_name = d.get("net")
    victim_ref = d.get("victim_ref")
    victim_pin = d.get("victim_pin")
    if not net_name or not victim_ref or not victim_pin:
        return None
    victim = graph.components.get(victim_ref)
    if victim is None:
        return None
    victim_level = d.get("victim_level") or 3.3
    driver_v = d.get("driver_voltage") or 5.0

    # 新建低侧网络
    new_name = f"{net_name}_LV"
    i = 1
    while new_name in graph.nets:
        new_name = f"{net_name}_LV{i}"
        i += 1
    if victim.pins.get(victim_pin) == net_name:
        victim.pins[victim_pin] = new_name
    graph.nets[new_name] = NetEdge(name=new_name, voltage=float(victim_level))

    # 插入电平转换器件
    ref = _unique_ref(graph, "U_LVL")
    shifter = ComponentNode(
        refdes=ref,
        name="LEVEL_SHIFTER",
        value=f"{driver_v}V->{victim_level}V",
        category="level_shifter",
        voltage_domain=f"{driver_v}V",
        max_io_voltage=float(driver_v),
        pins={"VIN": net_name, "VOUT": new_name, "GND": "GND"},
    )
    graph.components[ref] = shifter
    _ensure_net(graph, net_name)
    _ensure_net(graph, "GND")
    return {
        "patch_id": patch.patch_id,
        "action": patch.action,
        "target_ref": ref,
        "applied": True,
        "description": patch.description,
        "details": {
            "new_net": new_name,
            "victim_ref": victim_ref,
            "victim_pin": victim_pin,
            "level_shifter": ref,
        },
    }


def apply_healing_patches(
    graph: HardwareSemanticGraph, report: AuditReport
) -> tuple[HardwareSemanticGraph, list[dict[str, Any]]]:
    """深拷贝原图并应用所有 ``auto_fixable=True`` 的补丁，返回新图与变更日志。"""
    new_graph = copy.deepcopy(graph)
    log: list[dict[str, Any]] = []
    for f in report.findings:
        if not f.auto_fixable or f.patch is None:
            continue
        if f.patch.action in ("add_pull_down_resistor", "add_pull_up_resistor"):
            entry = _apply_add_resistor(new_graph, f.patch)
        elif f.patch.action == "upgrade_capacitor_rating":
            entry = _apply_upgrade_capacitor(new_graph, f.patch)
        elif f.patch.action == "insert_level_shifter":
            entry = _apply_insert_level_shifter(new_graph, f.patch)
        else:
            continue
        if entry:
            log.append(entry)
    new_graph.rebuild_net_endpoints()
    return new_graph, log
