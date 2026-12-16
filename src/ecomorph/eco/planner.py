"""约束保持增量 ECO 规划引擎与标准中文 ECO.md 变更单生成。

仅使用 Python 标准库，联动 :mod:`ecomorph.auditor` 进行改版前后电气安全核验。
"""

from __future__ import annotations

from collections import Counter
import copy
from dataclasses import dataclass, field
import json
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
    """依据 ``V_out = V_ref * (1 + R1/R2)`` 选择标准 E24 阻值组合（优先 10k~200k 工程常用阻值）。

    返回 ``(r1_ohms, r2_ohms, achieved_v_out)``；当 ``v_ref <= 0``、``v_out < v_ref`` 或无合法误差 <=5% 组合时抛出 ``ValueError``。
    """
    if v_ref <= 0.0:
        raise ValueError(f"无效的基准电压 v_ref={v_ref}（必须 > 0）")
    if v_out < v_ref:
        raise ValueError(f"LDO 反馈分压目标 v_out={v_out}V 低于基准 v_ref={v_ref}V，升压分压不可实现")
    ratio = v_out / v_ref - 1.0
    values = _e24_values()
    best: tuple[tuple[float, int, float], float, float, float] | None = None
    for r2 in values:
        if r2 < 1_000.0 or r2 > 1_000_000.0:
            continue
        target_r1 = r2 * ratio
        if target_r1 < 1.0:
            continue
        r1 = _nearest_e24(values, target_r1)
        achieved = v_ref * (1.0 + r1 / r2)
        err = abs(achieved - v_out)
        # 相同电压精度下优先选用 10k~200k 工程实用阻值区间
        in_preferred_band = 0 if 10_000.0 <= r2 <= 200_000.0 else 1
        score = (round(err, 6), in_preferred_band, abs(r2 - 24_000.0))
        if best is None or score < best[0]:
            best = (score, r1, r2, achieved)
    if best is None:
        raise ValueError(f"未能为 v_ref={v_ref}V / v_out={v_out}V 找到合法的 E24 反馈分压组合")
    _, best_r1, best_r2, achieved = best
    if abs(achieved - v_out) / max(v_out, 1e-9) > 0.05:
        raise ValueError(
            f"标准 E24 阻值组合误差超出 5% 阈值（目标 {v_out}V，最佳仅达 {achieved:.4f}V）"
        )
    return best_r1, best_r2, achieved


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
            try:
                _apply_replace_component(work, op, changes, bom_delta)
            except ValueError as exc:
                blocked.append(f"operation[{i}] replace_component 参数非法：{exc}")
                break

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
            current_audit = audit_semantic_graph(work)
            healed, log = apply_healing_patches(work, current_audit, respect_locks=True)
            work = healed
            blocked_patches = [e for e in log if e.get("blocked_by_lock")]
            if blocked_patches:
                locked_verification["locked_components_untouched"] = False
                blocked.extend(
                    str(e.get("reason") or f"自愈补丁 {e.get('target_ref')} 触及锁定约束")
                    for e in blocked_patches
                )
                break
            applied_count = sum(1 for e in log if e.get("applied"))
            changes.append(ECOChangeItem(
                op="apply_safety_healing",
                target_ref="<graph>",
                description=f"应用电气安全自愈补丁 {applied_count} 处",
                param_changes=[dict(e) for e in log],
                status="applied",
            ))

        else:
            blocked.append(f"operation[{i}] 未知操作类型：{kind}")
            break

    # 权威性不变量后验核对：直接比对原始 graph 与改版后 work 的锁定对象快照
    if not blocked:
        for ref in sorted(locked_refs):
            orig_comp = graph.components.get(ref)
            cur_comp = work.components.get(ref)
            if orig_comp is not None and (cur_comp is None or cur_comp.to_dict() != orig_comp.to_dict()):
                locked_verification["locked_components_untouched"] = False
                blocked.append(f"后验核对发现锁定器件 {ref} 被改写或删除")
        if graph.constraints.outline_locked and work.constraints.board_size_mm != graph.constraints.board_size_mm:
            locked_verification["outline_untouched"] = False
            blocked.append("后验核对发现锁定板框尺寸被修改")
        for lnet in sorted(locked_nets):
            orig_refs_on_net = {e[0] for e in (graph.nets.get(lnet).endpoints if lnet in graph.nets else [])}
            cur_refs_on_net = {e[0] for e in (work.nets.get(lnet).endpoints if lnet in work.nets else [])}
            missing_refs = orig_refs_on_net - cur_refs_on_net
            if missing_refs:
                locked_verification["locked_nets_untouched"] = False
                blocked.append(f"后验核对发现锁定网络 {lnet} 的原有器件连接被断开：{sorted(missing_refs)}")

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

    # 完整安全回归门禁：任何新增 P0/P1 隐患（无论是否可自愈）一律拦截回滚
    def _finding_sig(f: Any) -> tuple[str, str, str]:
        return (f.rule_id, f.severity, json.dumps(f.evidence, sort_keys=True, ensure_ascii=False))

    pre_counts = Counter(_finding_sig(f) for f in pre_audit.findings if f.severity in ("P0", "P1"))
    post_counts = Counter(_finding_sig(f) for f in post_audit.findings if f.severity in ("P0", "P1"))
    regressions: list[str] = []
    for f in post_audit.findings:
        if f.severity not in ("P0", "P1"):
            continue
        sig = _finding_sig(f)
        if post_counts[sig] > pre_counts[sig]:
            pre_counts[sig] += 1  # 逐条比对多重集计数
            regressions.append(
                f"改版后引入新增 {f.severity} 安全隐患：{f.rule_id} {f.title}（{f.message}）"
            )

    if regressions:
        return ECOPlan(
            ok=False,
            summary="ECO 规划触发电气安全回归回滚",
            changes=changes,
            blocked_reasons=regressions,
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
