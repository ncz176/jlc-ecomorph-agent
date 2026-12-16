"""约束保持增量 ECO 规划引擎与标准中文 ECO.md 变更单生成。

仅使用 Python 标准库，联动 :mod:`ecomorph.auditor` 进行改版前后电气安全核验。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from ..auditor import (
    AuditReport,
    HardwareSemanticGraph,
    apply_healing_patches,
    audit_semantic_graph,
)

# E24 阻值基数列
_E24_BASE = (
    1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
    3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1,
)


def _e24_values() -> list[float]:
    values: list[float] = []
    for decade in (100.0, 1_000.0, 10_000.0, 100_000.0, 1_000_000.0):
        for base in _E24_BASE:
            values.append(base * decade)
    return values


def _nearest_e24(values: list[float], target: float) -> float:
    return min(values, key=lambda x: abs(x - target))


def select_fb_divider(v_ref: float, v_out: float) -> tuple[float, float, float]:
    """依据 ``V_out = V_ref * (1 + R1/R2)`` 选择标准 E24 阻值组合。

    返回 ``(r1_ohms, r2_ohms, achieved_v_out)``。
    """
    ratio = max(0.0, v_out / v_ref - 1.0)
    values = _e24_values()
    best: tuple[float, float, float, float] | None = None
    for r2 in values:
        if r2 < 1_000.0 or r2 > 1_000_000.0:
            continue
        target_r1 = r2 * ratio
        if target_r1 < 1.0:
            continue
        r1 = _nearest_e24(values, target_r1)
        achieved = v_ref * (1.0 + r1 / r2)
        err = abs(achieved - v_out)
        if best is None or err < best[0]:
            best = (err, r1, r2, achieved)
    if best is None:
        return 0.0, 0.0, 0.0
    return best[1], best[2], best[3]


def format_resistance(ohms: float) -> str:
    """把欧姆值格式化为 ``4.7k`` / ``10k`` / ``1M`` 等可读字符串。"""
    if ohms >= 1_000_000.0:
        v = ohms / 1_000_000.0
        return f"{int(v)}M" if float(v).is_integer() else f"{v:g}M"
    if ohms >= 1_000.0:
        v = ohms / 1_000.0
        return f"{int(v)}k" if float(v).is_integer() else f"{v:g}k"
    return f"{ohms:g}"


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class ECORequest:
    """ECO 变更请求。"""

    project_name: str = ""
    operations: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"project_name": self.project_name, "operations": self.operations}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ECORequest":
        return cls(
            project_name=d.get("project_name", ""),
            operations=[dict(o) for o in d.get("operations", [])],
        )


@dataclass
class ECOChangeItem:
    """单条变更明细。"""

    op: str
    target_ref: str
    description: str = ""
    from_value: Any = None
    to_value: Any = None
    pin_map: dict[str, str] = field(default_factory=dict)
    param_changes: list[dict[str, Any]] = field(default_factory=list)
    status: str = "planned"

    def to_dict(self) -> dict[str, Any]:
        return {
            "op": self.op,
            "target_ref": self.target_ref,
            "description": self.description,
            "from_value": self.from_value,
            "to_value": self.to_value,
            "pin_map": dict(self.pin_map),
            "param_changes": [dict(p) for p in self.param_changes],
            "status": self.status,
        }


@dataclass
class ECOPlan:
    """ECO 规划结果。"""

    ok: bool
    summary: str
    changes: list[ECOChangeItem] = field(default_factory=list)
    blocked_reasons: list[str] = field(default_factory=list)
    requires_rollback: bool = False
    locked_verification: dict[str, Any] = field(default_factory=dict)
    bom_delta: list[dict[str, Any]] = field(default_factory=list)
    pre_audit: AuditReport | None = None
    post_audit: AuditReport | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "summary": self.summary,
            "changes": [c.to_dict() for c in self.changes],
            "blocked_reasons": list(self.blocked_reasons),
            "requires_rollback": self.requires_rollback,
            "locked_verification": dict(self.locked_verification),
            "bom_delta": [dict(b) for b in self.bom_delta],
            "pre_audit": self.pre_audit.to_dict() if self.pre_audit else None,
            "post_audit": self.post_audit.to_dict() if self.post_audit else None,
        }


# ---------------------------------------------------------------------------
# 变更应用辅助
# ---------------------------------------------------------------------------


def _locked_refs(graph: HardwareSemanticGraph) -> set[str]:
    s = set(graph.constraints.locked_components)
    for ref, comp in graph.components.items():
        if comp.locked:
            s.add(ref)
    return s


def _apply_replace_component(
    graph: HardwareSemanticGraph,
    op: dict[str, Any],
    changes: list[ECOChangeItem],
    bom_delta: list[dict[str, Any]],
) -> None:
    target = op.get("target_ref")
    comp = graph.components[target]
    new_spec = dict(op.get("new", {}) or {})
    old_part = comp.part_number or comp.name or target
    new_part = new_spec.get("part_number") or new_spec.get("name") or old_part

    pin_map = {str(k): str(v) for k, v in (op.get("pin_map", {}) or {}).items()}
    old_pins = dict(comp.pins)
    new_pins: dict[str, str] = {}
    for old_pin, net in old_pins.items():
        new_pins[pin_map.get(old_pin, old_pin)] = net
    comp.pins = new_pins

    for key in (
        "name", "value", "part_number", "footprint", "category", "voltage_domain",
        "max_io_voltage", "rated_voltage", "v_in", "v_out", "dropout_v",
        "i_load_ma", "theta_ja", "max_temp_c", "ambient_temp_c",
    ):
        if key in new_spec:
            setattr(comp, key, new_spec[key])

    param_changes: list[dict[str, Any]] = []
    fb = op.get("recalc_fb_divider")
    if fb:
        v_ref = fb.get("v_ref")
        v_out = fb.get("v_out")
        if v_ref is not None and v_out is not None:
            r1, r2, achieved = select_fb_divider(float(v_ref), float(v_out))
            r1_ref = fb.get("r1")
            r2_ref = fb.get("r2")
            for refdes, ohms in ((r1_ref, r1), (r2_ref, r2)):
                if refdes and refdes in graph.components:
                    old_v = graph.components[refdes].value
                    graph.components[refdes].value = format_resistance(ohms)
                    param_changes.append({
                        "refdes": refdes,
                        "param": "value",
                        "old": old_v,
                        "new": format_resistance(ohms),
                    })
            param_changes.append({
                "param": "v_out",
                "formula": "V_out = V_ref * (1 + R1/R2)",
                "v_ref": v_ref,
                "target_v_out": v_out,
                "achieved_v_out": round(achieved, 4),
                "r1": format_resistance(r1),
                "r2": format_resistance(r2),
            })

    graph.rebuild_net_endpoints()
    changes.append(ECOChangeItem(
        op="replace_component",
        target_ref=target,
        description=f"将 {target} 由 {old_part} 替换为 {new_part}",
        from_value=old_part,
        to_value=new_part,
        pin_map=pin_map,
        param_changes=param_changes,
        status="applied",
    ))
    bom_delta.append({
        "refdes": target,
        "from": old_part,
        "to": new_part,
        "action": "replace",
    })


def _apply_remove_component(
    graph: HardwareSemanticGraph,
    target: str,
    changes: list[ECOChangeItem],
    bom_delta: list[dict[str, Any]],
) -> None:
    comp = graph.components.pop(target, None)
    if comp is None:
        return
    graph.rebuild_net_endpoints()
    changes.append(ECOChangeItem(
        op="remove_component",
        target_ref=target,
        description=f"移除器件 {target}",
        from_value=comp.part_number or comp.name or target,
        to_value=None,
        status="applied",
    ))
    bom_delta.append({
        "refdes": target,
        "from": comp.part_number or comp.name or target,
        "to": None,
        "action": "remove",
    })


def _apply_update_outline(
    graph: HardwareSemanticGraph,
    op: dict[str, Any],
    changes: list[ECOChangeItem],
) -> None:
    new_size = op.get("board_size_mm")
    old = graph.constraints.board_size_mm
    graph.constraints.board_size_mm = tuple(new_size) if new_size else None
    changes.append(ECOChangeItem(
        op="update_outline",
        target_ref="<board>",
        description="更新板框尺寸",
        from_value=list(old) if old else None,
        to_value=list(graph.constraints.board_size_mm) if graph.constraints.board_size_mm else None,
        status="applied",
    ))


# ---------------------------------------------------------------------------
# 规划入口
# ---------------------------------------------------------------------------


def plan_incremental_eco(
    graph: HardwareSemanticGraph, request: dict[str, Any] | ECORequest
) -> ECOPlan:
    """规划约束保持的增量 ECO，拦截任何越权修改并做改版前后安全核验。"""
    pre_audit = audit_semantic_graph(graph)
    if isinstance(request, dict):
        req = ECORequest.from_dict(request)
    elif isinstance(request, ECORequest):
        req = request
    else:
        raise TypeError(f"request 必须是 dict 或 ECORequest，收到 {type(request).__name__}")

    work = copy.deepcopy(graph)
    changes: list[ECOChangeItem] = []
    bom_delta: list[dict[str, Any]] = []
    blocked: list[str] = []

    locked_verification: dict[str, Any] = {
        "locked_components_untouched": True,
        "locked_nets_untouched": True,
        "outline_untouched": True,
        "checked_locked_components": list(graph.constraints.locked_components),
        "checked_locked_nets": list(graph.constraints.locked_nets),
        "outline_locked": graph.constraints.outline_locked,
    }
    locked_refs = _locked_refs(graph)
    locked_nets = set(graph.constraints.locked_nets)

    for i, op in enumerate(req.operations):
        if not isinstance(op, dict):
            blocked.append(f"operation[{i}] 不是有效的操作对象")
            break
        kind = op.get("op")
        target = op.get("target_ref") or op.get("ref")

        if kind == "replace_component":
            if not target:
                blocked.append(f"operation[{i}] replace_component 缺少 target_ref")
                break
            if target in locked_refs:
                locked_verification["locked_components_untouched"] = False
                blocked.append(f"operation[{i}] replace_component 试图修改锁定器件 {target}")
                break
            comp = work.components.get(target)
            if comp is None:
                blocked.append(f"operation[{i}] 目标器件不存在：{target}")
                break
            fb = op.get("recalc_fb_divider")
            if isinstance(fb, dict):
                locked_fb = [
                    str(fb.get(k))
                    for k in ("r1", "r2")
                    if fb.get(k) and str(fb.get(k)) in locked_refs
                ]
                if locked_fb:
                    locked_verification["locked_components_untouched"] = False
                    blocked.append(
                        f"operation[{i}] recalc_fb_divider 试图修改锁定分压电阻 {locked_fb}"
                    )
                    break
            touched_locked_nets = sorted({n for n in comp.pins.values() if n in locked_nets})
            new_spec = op.get("new") or {}
            if touched_locked_nets:
                if op.get("net_map"):
                    locked_verification["locked_nets_untouched"] = False
                    blocked.append(
                        f"operation[{i}] replace_component 试图篡改锁定网络 {touched_locked_nets}"
                    )
                    break
                if isinstance(new_spec, dict) and "pins" in new_spec and isinstance(new_spec["pins"], dict):
                    preserved = set(new_spec["pins"].values())
                    if not set(touched_locked_nets).issubset(preserved):
                        locked_verification["locked_nets_untouched"] = False
                        blocked.append(
                            f"operation[{i}] replace_component 替换引脚后丢失锁定网络 {touched_locked_nets}"
                        )
                        break
            _apply_replace_component(work, op, changes, bom_delta)

        elif kind == "remove_component":
            if not target:
                blocked.append(f"operation[{i}] remove_component 缺少 target_ref")
                break
            if target in locked_refs:
                locked_verification["locked_components_untouched"] = False
                blocked.append(f"operation[{i}] remove_component 试图删除锁定器件 {target}")
                break
            comp = work.components.get(target)
            if comp is None:
                blocked.append(f"operation[{i}] 目标器件不存在：{target}")
                break
            touched_locked_nets = sorted({n for n in comp.pins.values() if n in locked_nets})
            if touched_locked_nets:
                locked_verification["locked_nets_untouched"] = False
                blocked.append(
                    f"operation[{i}] remove_component 试图篡改锁定网络 {touched_locked_nets}"
                )
                break
            _apply_remove_component(work, target, changes, bom_delta)

        elif kind == "update_outline":
            if graph.constraints.outline_locked:
                locked_verification["outline_untouched"] = False
                blocked.append(
                    f"operation[{i}] update_outline 被拒绝：板框已锁定（outline_locked=True）"
                )
                break
            _apply_update_outline(work, op, changes)

        elif kind == "apply_safety_healing":
            healed, log = apply_healing_patches(work, pre_audit)
            work = healed
            changes.append(ECOChangeItem(
                op="apply_safety_healing",
                target_ref="<graph>",
                description=f"应用电气安全自愈补丁 {len(log)} 处",
                param_changes=[dict(e) for e in log],
                status="applied",
            ))

        else:
            blocked.append(f"operation[{i}] 未知操作类型：{kind}")
            break

    if blocked:
        return ECOPlan(
            ok=False,
            summary="ECO 规划被锁定约束拦截，已终止并标记回滚",
            changes=changes,
            blocked_reasons=blocked,
            requires_rollback=True,
            locked_verification=locked_verification,
            bom_delta=bom_delta,
            pre_audit=pre_audit,
            post_audit=None,
        )

    post_audit = audit_semantic_graph(work)

    # 新增的、无法自愈的 P0 失效 -> 回滚
    pre_fatal_keys = {
        f"{f.rule_id}::{f.evidence.get('refdes') or f.evidence.get('victim_ref') or f.evidence.get('net') or ''}"
        for f in pre_audit.findings
        if f.severity == "P0" and not f.auto_fixable
    }
    new_fatal: list[str] = []
    for f in post_audit.findings:
        if f.severity != "P0" or f.auto_fixable:
            continue
        key = f"{f.rule_id}::{f.evidence.get('refdes') or f.evidence.get('victim_ref') or f.evidence.get('net') or ''}"
        if key not in pre_fatal_keys:
            new_fatal.append(f"改版后引入无法自愈的 P0 失效：{f.rule_id} {f.title}（{f.message}）")

    if new_fatal:
        return ECOPlan(
            ok=False,
            summary="ECO 规划触发电气安全回滚",
            changes=changes,
            blocked_reasons=new_fatal,
            requires_rollback=True,
            locked_verification=locked_verification,
            bom_delta=bom_delta,
            pre_audit=pre_audit,
            post_audit=post_audit,
        )

    return ECOPlan(
        ok=True,
        summary="ECO 规划成功，锁定约束未受破坏",
        changes=changes,
        blocked_reasons=[],
        requires_rollback=False,
        locked_verification=locked_verification,
        bom_delta=bom_delta,
        pre_audit=pre_audit,
        post_audit=post_audit,
    )


# ---------------------------------------------------------------------------
# ECO.md 渲染
# ---------------------------------------------------------------------------


def _fmt(v: Any) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (int, float)):
        return str(v)
    return str(v)


def render_eco_markdown(plan: ECOPlan) -> str:
    """输出结构清晰的中文 ECO 工程变更单。"""
    lines: list[str] = [
        "# 工程变更单（ECO）",
        "",
        "## 一、变更状态",
        "",
        f"- 状态：{'通过' if plan.ok else '被拦截'}",
        f"- 需要回滚：{_fmt(plan.requires_rollback)}",
        f"- 摘要：{plan.summary}",
    ]
    if plan.blocked_reasons:
        lines.append("- 拦截原因：")
        lines += [f"  - {r}" for r in plan.blocked_reasons]

    lines += ["", "## 二、锁定约束核验表", "", "| 约束项 | 结果 |", "| --- | --- |"]
    lv = plan.locked_verification
    lines.append(f"| 锁定器件未改动 | {_fmt(lv.get('locked_components_untouched'))} |")
    lines.append(f"| 锁定网络未改动 | {_fmt(lv.get('locked_nets_untouched'))} |")
    lines.append(f"| 板框未改动 | {_fmt(lv.get('outline_untouched'))} |")
    lines.append(f"| 板框锁定 | {_fmt(lv.get('outline_locked'))} |")
    lines.append(f"| 核验锁定器件 | {', '.join(lv.get('checked_locked_components', [])) or '-'} |")
    lines.append(f"| 核验锁定网络 | {', '.join(lv.get('checked_locked_nets', [])) or '-'} |")

    lines += ["", "## 三、BOM 差异表", "", "| 位号 | 原型号 | 新型号 | 动作 |", "| --- | --- | --- | --- |"]
    if plan.bom_delta:
        for b in plan.bom_delta:
            lines.append(
                f"| {b.get('refdes', '-')} | {_fmt(b.get('from'))} | {_fmt(b.get('to'))} | {b.get('action', '-')} |"
            )
    else:
        lines.append("| - | - | - | 无差异 |")

    lines += ["", "## 四、引脚重映射与外围参数重算明细", ""]
    if plan.changes:
        for c in plan.changes:
            lines.append(f"### {c.op} → {c.target_ref}（{c.status}）")
            lines.append(f"- 说明：{c.description}")
            if c.pin_map:
                lines.append("- 引脚重映射（旧 → 新）：")
                lines += [f"  - {k} → {v}" for k, v in c.pin_map.items()]
            if c.param_changes:
                lines.append("- 外围参数重算：")
                for p in c.param_changes:
                    lines.append(f"  - {p}")
    else:
        lines.append("无变更明细。")

    lines += ["", "## 五、改版前后电气安全对比", "", "| 项目 | 改版前 | 改版后 |", "| --- | --- | --- |"]
    pre = plan.pre_audit
    post = plan.post_audit
    pre_txt = f"P0={pre.p0_count}/P1={pre.p1_count}/P2={pre.p2_count}（{'通过' if pre.passed else '未通过'}）" if pre else "-"
    post_txt = f"P0={post.p0_count}/P1={post.p1_count}/P2={post.p2_count}（{'通过' if post.passed else '未通过'}）" if post else "-"
    lines.append(f"| 电气安全审查 | {pre_txt} | {post_txt} |")

    return "\n".join(lines)
