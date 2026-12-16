"""硬件语义图：器件-引脚-供电域-总线 结构化建模。

仅使用 Python 标准库，面向嘉立创EDA专业版工程与外部语义快照（JSON / dict）之间的
无损转换。所有面向对象数据结构均提供 ``to_dict()``，便于 CLI 输出 JSON。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 数值解析辅助（供电域电压 / 电阻阻值 / 网络角色）
# ---------------------------------------------------------------------------

_VOLTAGE_RE = re.compile(r"^(\d+)[vV](\d+)$")  # 3V3 -> 3.3, 1V8 -> 1.8, 5V0 -> 5.0
_VOLTAGE_PLAIN_RE = re.compile(r"^([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*[vV]?$")  # 5V / 3.3V / 3.3
_RES_RE = re.compile(r"^(\d+(?:\.\d+)?)([kKmMrR])(\d+)?$")  # 4k7 / 5k1 / 4R7 / 47k / 4.7k / 1M
_RES_PLAIN_RE = re.compile(r"^(\d+(?:\.\d+)?)$")


def parse_voltage(value: Any) -> float | None:
    """把 ``"5V"`` / ``"3V3"`` / ``"3.3V"`` / ``3.3`` 解析为浮点伏特，失败返回 ``None``。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        return None
    m = _VOLTAGE_RE.match(s)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = _VOLTAGE_PLAIN_RE.match(s)
    if m:
        return float(m.group(1))
    return None


def parse_resistance(value: Any) -> float | None:
    """把 ``"5.1k"`` / ``"5k1"`` / ``"4k7"`` / ``"10k"`` / ``"1M"`` / ``"4700"`` 解析为欧姆。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    s = re.sub(r"(?i)ohm[s]?$", "", s)
    s = s.replace("Ω", "").replace("Ω", "").strip()
    s = "".join(s.split())  # 去掉内部空白
    if not s:
        return None
    m = _RES_RE.match(s)
    if m:
        base_str = m.group(1)
        base = float(base_str)
        unit = m.group(2).lower()
        tail = m.group(3)
        if unit == "r":
            factor = 1.0
        elif unit == "k":
            factor = 1_000.0
        else:  # m
            factor = 1_000_000.0
        if tail and "." not in base_str:
            # 例如 4k7 -> 4.7 kΩ, 5k1 -> 5.1 kΩ, 4R7 -> 4.7 Ω
            return float(f"{base_str}.{tail}") * factor
        return base * factor
    m = _RES_PLAIN_RE.match(s)
    if m:
        return float(m.group(1))
    return None


_GROUND_NAMES = {
    "gnd", "vss", "agnd", "dgnd", "pgnd", "sgnd", "gnd1", "gnd_1", "gnd_pwr",
}


def is_ground_net(name: str | None) -> bool:
    """判断网络是否为地网络。"""
    if not name:
        return False
    n = name.strip().lower()
    if n in _GROUND_NAMES:
        return True
    if n.startswith("gnd"):
        return True
    if n == "vss":
        return True
    return False


# ---------------------------------------------------------------------------
# 核心数据结构
# ---------------------------------------------------------------------------


@dataclass
class ComponentNode:
    """单个器件节点及其电气/热参数。"""

    refdes: str
    name: str = ""
    value: str = ""
    part_number: str = ""
    footprint: str = ""
    category: str = ""
    voltage_domain: str = ""
    max_io_voltage: float | None = None
    rated_voltage: float | None = None
    v_in: float | None = None
    v_out: float | None = None
    dropout_v: float | None = None
    i_load_ma: float | None = None
    theta_ja: float | None = None
    max_temp_c: float = 125.0
    ambient_temp_c: float = 25.0
    pins: dict[str, str] = field(default_factory=dict)  # 引脚名 -> 网络名
    locked: bool = False
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "refdes": self.refdes,
            "name": self.name,
            "value": self.value,
            "part_number": self.part_number,
            "footprint": self.footprint,
            "category": self.category,
            "voltage_domain": self.voltage_domain,
            "max_io_voltage": self.max_io_voltage,
            "rated_voltage": self.rated_voltage,
            "v_in": self.v_in,
            "v_out": self.v_out,
            "dropout_v": self.dropout_v,
            "i_load_ma": self.i_load_ma,
            "theta_ja": self.theta_ja,
            "max_temp_c": self.max_temp_c,
            "ambient_temp_c": self.ambient_temp_c,
            "pins": dict(self.pins),
            "locked": self.locked,
            "attributes": dict(self.attributes),
        }


@dataclass
class NetEdge:
    """网络节点及其电压 / 总线类型 / 端点。"""

    name: str
    voltage: float | None = None
    bus_type: str = ""
    endpoints: list[tuple[str, str]] = field(default_factory=list)  # (refdes, pin)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "voltage": self.voltage,
            "bus_type": self.bus_type,
            "endpoints": [list(e) for e in self.endpoints],
        }


@dataclass
class BoardConstraints:
    """板级锁定约束。"""

    outline_locked: bool = False
    board_size_mm: tuple[float, float] | None = None
    locked_components: list[str] = field(default_factory=list)
    locked_nets: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "outline_locked": self.outline_locked,
            "board_size_mm": list(self.board_size_mm) if self.board_size_mm is not None else None,
            "locked_components": list(self.locked_components),
            "locked_nets": list(self.locked_nets),
        }


@dataclass
class HardwareSemanticGraph:
    """完整硬件语义图。"""

    project_name: str = ""
    components: dict[str, ComponentNode] = field(default_factory=dict)
    nets: dict[str, NetEdge] = field(default_factory=dict)
    constraints: BoardConstraints = field(default_factory=BoardConstraints)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_name": self.project_name,
            "components": {k: v.to_dict() for k, v in self.components.items()},
            "nets": {k: v.to_dict() for k, v in self.nets.items()},
            "constraints": self.constraints.to_dict(),
        }

    # -- 连接关系双向推导 ---------------------------------------------------

    def _derive_connections(self) -> None:
        """从 ``pins`` 与 ``nets.endpoints`` 双向补齐连接关系（以 pins 为准，endpoints 补缺）。"""
        # pins -> net.endpoints
        for ref, comp in self.components.items():
            for pin, net_name in comp.pins.items():
                if not net_name:
                    continue
                net = self.nets.get(net_name)
                if net is None:
                    net = NetEdge(name=net_name)
                    self.nets[net_name] = net
                ep = (ref, pin)
                if ep not in net.endpoints:
                    net.endpoints.append(ep)
        # net.endpoints -> pins（仅补齐缺失的引脚映射）
        for net in self.nets.values():
            for ref, pin in net.endpoints:
                comp = self.components.get(ref)
                if comp is None:
                    comp = ComponentNode(refdes=ref)
                    self.components[ref] = comp
                if pin not in comp.pins or not comp.pins[pin]:
                    comp.pins[pin] = net.name

    def rebuild_net_endpoints(self) -> None:
        """按器件 ``pins`` 重建所有网络的端点列表（保留电压与总线类型）。"""
        for net in self.nets.values():
            net.endpoints = []
        for ref, comp in self.components.items():
            for pin, net_name in comp.pins.items():
                if not net_name:
                    continue
                net = self.nets.get(net_name)
                if net is None:
                    net = NetEdge(name=net_name)
                    self.nets[net_name] = net
                ep = (ref, pin)
                if ep not in net.endpoints:
                    net.endpoints.append(ep)

    # -- 上下文切片 ---------------------------------------------------------

    def slice_context(
        self,
        focus_refs: list[str] | None = None,
        focus_nets: list[str] | None = None,
    ) -> dict[str, Any]:
        """按关联器件/网络做闭包切片，控制喂给大模型的上下文体量。"""
        focus_refs = list(focus_refs or [])
        focus_nets = list(focus_nets or [])
        if not focus_refs and not focus_nets:
            return self.to_dict()

        sel_refs: set[str] = set(focus_refs)
        sel_nets: set[str] = set(focus_nets)
        changed = True
        while changed:
            changed = False
            for ref in list(sel_refs):
                comp = self.components.get(ref)
                if comp is None:
                    continue
                for net_name in comp.pins.values():
                    if net_name and net_name not in sel_nets:
                        sel_nets.add(net_name)
                        changed = True
            for net_name in list(sel_nets):
                net = self.nets.get(net_name)
                if net is None:
                    continue
                for ref, _pin in net.endpoints:
                    if ref not in sel_refs:
                        sel_refs.add(ref)
                        changed = True

        components = {
            r: self.components[r].to_dict() for r in sorted(sel_refs) if r in self.components
        }
        nets = {
            n: self.nets[n].to_dict() for n in sorted(sel_nets) if n in self.nets
        }
        return {
            "project_name": self.project_name,
            "components": components,
            "nets": nets,
            "constraints": self.constraints.to_dict(),
        }


# ---------------------------------------------------------------------------
# 加载
# ---------------------------------------------------------------------------


def load_semantic_graph(source: dict | str | Path) -> HardwareSemanticGraph:
    """从 JSON 文件路径或 dict 构建语义图，并双向推导连接关系。"""
    if isinstance(source, (str, Path)):
        path = Path(source)
        data = json.loads(path.read_text(encoding="utf-8"))
    elif isinstance(source, dict):
        data = source
    else:
        raise TypeError(
            f"source 必须是 dict / str / Path，收到 {type(source).__name__}"
        )

    component_fields = {f.name for f in fields(ComponentNode)}
    components: dict[str, ComponentNode] = {}
    for ref, raw in data.get("components", {}).items():
        if not isinstance(raw, dict):
            raw = {}
        kwargs = {k: v for k, v in raw.items() if k in component_fields and k != "refdes"}
        components[ref] = ComponentNode(refdes=ref, **kwargs)

    nets: dict[str, NetEdge] = {}
    for name, raw in data.get("nets", {}).items():
        if not isinstance(raw, dict):
            raw = {}
        endpoints = [tuple(e) for e in raw.get("endpoints", []) if e]
        nets[name] = NetEdge(
            name=name,
            voltage=raw.get("voltage"),
            bus_type=raw.get("bus_type", ""),
            endpoints=endpoints,
        )

    c = data.get("constraints", {}) or {}
    board_size = c.get("board_size_mm")
    constraints = BoardConstraints(
        outline_locked=bool(c.get("outline_locked", False)),
        board_size_mm=tuple(board_size) if board_size else None,
        locked_components=[str(x) for x in c.get("locked_components", [])],
        locked_nets=[str(x) for x in c.get("locked_nets", [])],
    )

    graph = HardwareSemanticGraph(
        project_name=data.get("project_name", ""),
        components=components,
        nets=nets,
        constraints=constraints,
    )
    graph._derive_connections()
    return graph
