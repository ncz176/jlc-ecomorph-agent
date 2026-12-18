"""EcoMorph-EDA 统一命令行入口 (`ecomorph`)。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from . import __version__
from .agent_runner import (
    DEFAULT_API_KEY_ENV,
    DEFAULT_BASE_URL,
    evaluate_vendor_model,
)
from .auditor import (
    SemanticGraphValidationError,
    apply_healing_patches,
    audit_semantic_graph,
    load_semantic_graph,
)
from .bridge import (
    LcedaCliDriver,
    TransactionGuard,
    detect_eda_cli,
    extract_semantic_graph_from_eprj3,
)
from .eco import plan_incremental_eco, render_eco_markdown
from .vendors import VENDOR_REGISTRY, BenchmarkRecord, export_vendor_matrix


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _cmd_detect(args: argparse.Namespace) -> int:
    info = detect_eda_cli(prefer_edition=args.edition, run_probe=not args.no_probe)
    doctor_data: dict[str, Any] | None = None
    mode_data: dict[str, Any] | None = None
    if info.ok and not args.no_probe:
        driver = LcedaCliDriver(executable=info.executable, default_timeout=15)
        doc_res = driver.doctor()
        doctor_data = doc_res.to_dict()
        mode_res = driver.mode_query()
        mode_data = mode_res.to_dict()

    payload = {
        "ok": info.ok,
        "ecomorph_version": __version__,
        "installation": info.to_dict(),
        "doctor": doctor_data,
        "mode": mode_data,
    }
    if args.json:
        _print_json(payload)
    else:
        if info.ok:
            print(
                f"[OK] 检测到 {info.product} ({info.edition}) v{info.version or 'unknown'}\n"
                f"     可执行文件: {info.executable}\n"
                f"     运行模式:   {(mode_data or {}).get('value', {}).get('mode', 'UNKNOWN')}\n"
                f"     本地桥接:   connected={(doctor_data or {}).get('value', {}).get('connected')}"
            )
            for warn in info.warnings or []:
                print(f"[WARN] {warn}")
        else:
            print("[FAIL] 未检测到可用的嘉立创EDA专业版 / EasyEDA Pro CLI 客户端。")
            for warn in info.warnings or []:
                print(f"       {warn}")
    return 0 if info.ok else 1


def _load_graph_from_args(input_path: str | None, project_dir: str | None) -> Any:
    if project_dir:
        return extract_semantic_graph_from_eprj3(project_dir)
    if input_path:
        return load_semantic_graph(input_path)
    raise SemanticGraphValidationError("必须提供 --input 或 --project-dir")


def _cmd_extract(args: argparse.Namespace) -> int:
    graph = extract_semantic_graph_from_eprj3(
        args.project_dir,
        netlist_json=args.netlist,
        metadata_path=args.metadata,
        auto_discover_metadata=not args.no_auto_metadata,
    )
    payload = graph.to_dict()
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json or not args.output:
        _print_json(payload)
    else:
        print(
            f"[OK] 已从 .eprj3 提取语义图: {graph.project_name} "
            f"({len(graph.components)} 器件, {len(graph.nets)} 网络) -> {args.output}"
        )
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    graph = _load_graph_from_args(args.input, getattr(args, "project_dir", None))
    report = audit_semantic_graph(graph)
    healed_graph = None
    patch_log: list[dict[str, Any]] = []
    post_report = None

    if args.heal or args.heal_output:
        healed_graph, patch_log = apply_healing_patches(graph, report)
        post_report = audit_semantic_graph(healed_graph)
        if args.heal_output:
            out_path = Path(args.heal_output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(healed_graph.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    payload: dict[str, Any] = {
        "audit": report.to_dict(),
        "applied_patches": patch_log,
        "post_audit": post_report.to_dict() if post_report else None,
        "healed_output": str(args.heal_output) if args.heal_output else None,
    }
    if args.json:
        _print_json(payload)
    else:
        print(report.to_markdown())
        if post_report is not None:
            print("\n--- 自愈应用补丁数:", len(patch_log), "---")
            print(post_report.to_markdown())
    if args.strict and not (post_report.passed if post_report else report.passed):
        return 2
    return 0


def _cmd_eco_plan(args: argparse.Namespace) -> int:
    raw_input = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if args.request:
        req_data = json.loads(Path(args.request).read_text(encoding="utf-8"))
        graph_data = raw_input
    elif isinstance(raw_input, dict) and ("graph" in raw_input or "eco_request" in raw_input):
        graph_data = raw_input.get("graph") or raw_input
        req_data = raw_input.get("eco_request") or raw_input.get("request") or {"operations": []}
    else:
        graph_data = raw_input
        req_data = {"operations": [{"op": "apply_safety_healing"}]}

    graph = load_semantic_graph(graph_data)
    plan = plan_incremental_eco(graph, req_data)
    eco_md = render_eco_markdown(plan)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(eco_md, encoding="utf-8")

    if args.json:
        payload = plan.to_dict()
        payload["eco_markdown_path"] = str(args.output) if args.output else None
        _print_json(payload)
    else:
        print(eco_md)
    return 0 if plan.ok else 2


def _cmd_tx_demo(args: argparse.Namespace) -> int:
    proj_dir = Path(args.project_dir).resolve()
    guard = TransactionGuard(proj_dir)
    manifest = guard.begin()
    marker = proj_dir / "_ecomorph_injected_fault.tmp"

    if args.simulate_failure:
        marker.write_text("SIMULATED_CORRUPTION_OR_DRC_REGRESSION\n", encoding="utf-8")
        guard.mark_failed("模拟 DRC 恶化或锁定约束违例，触发原子事务回滚。")
        result = guard.rollback()
    else:
        result = guard.commit()

    payload = {
        "manifest": manifest.to_dict(),
        "transaction": result.to_dict(),
    }
    if args.json:
        _print_json(payload)
    else:
        status = "已回滚并验证SHA-256 100%一致" if result.rolled_back and result.verified_restore else "已提交"
        print(
            f"[TransactionGuard] 工程: {proj_dir}\n"
            f"                   状态: {status}\n"
            f"                   变更检测: added={result.diff.added}, modified={result.diff.modified}, deleted={result.diff.deleted}\n"
            f"                   还原校验: verified_restore={result.verified_restore}"
        )
    return 0 if result.ok else 1


def _load_benchmark_records() -> list[BenchmarkRecord]:
    matrix_path = Path(__file__).resolve().parents[2] / "benchmarks" / "vendor_matrix.json"
    if matrix_path.is_file():
        try:
            data = json.loads(matrix_path.read_text(encoding="utf-8"))
            rows = data.get("records") or []
            if rows:
                return [
                    BenchmarkRecord(
                        vendor=str(r.get("vendor", "")),
                        model=str(r.get("model", "")),
                        task=str(r.get("task", "")),
                        status=str(r.get("status", "")),
                        score=float(r.get("score", 0.0)),
                        pass_count=int(r.get("pass_count", 0)),
                        total_count=int(r.get("total_count", 0)),
                        duration_seconds=float(r.get("duration_seconds", 0.0)),
                        notes=str(r.get("notes", "")),
                    )
                    for r in rows
                ]
        except Exception:
            pass
    return []


def _cmd_vendors(args: argparse.Namespace) -> int:
    records = _load_benchmark_records()
    exported: dict[str, str] | None = None
    if args.export_dir:
        exported = export_vendor_matrix(records, args.export_dir)

    if args.json:
        _print_json({"vendors": VENDOR_REGISTRY, "records": [r.to_dict() for r in records], "exported": exported})
    else:
        print(f"已内置 {len(VENDOR_REGISTRY)} 家全球大模型厂商兼容模板：")
        for idx, item in enumerate(VENDOR_REGISTRY, 1):
            print(
                f"  {idx:2d}. {item['name']:18s} | {item['protocol']:28s} | {item['recommended_model']}"
            )
        if records:
            print(f"\n已加载 {len(records)} 条实测记录：")
            for rec in records:
                print(f"  - {rec.vendor} ({rec.model}): {rec.status} {rec.pass_count}/{rec.total_count} (score={rec.score:.2f})")
        if exported:
            print(f"\n已导出评测对比矩阵: {exported['json']} / {exported['markdown']}")
    return 0


def _cmd_agent_eval(args: argparse.Namespace) -> int:
    report = evaluate_vendor_model(
        vendor=args.vendor,
        model=args.model,
        base_url=args.base_url,
        api_key_env=args.api_key_env,
        timeout=args.timeout,
        allow_empty_key=args.allow_empty_key,
    )
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json or not args.output:
        _print_json(report)
    else:
        print(
            f"[agent-eval] {report['vendor']} ({report['model']}): "
            f"{report['status']} {report['pass_count']}/{report['total_count']} "
            f"(api_latency={report['api_latency_s']}s, tokens={report['total_tokens']})"
        )
    return 0 if report["pass_count"] == report["total_count"] else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ecomorph",
        description="EcoMorph-EDA: 面向嘉立创EDA专业版的电气安全自愈与约束保持增量改版 CLI",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_det = sub.add_parser("detect", help="探测本机嘉立创EDA专业版 CLI 路径、版本与桥接状态")
    p_det.add_argument("--edition", choices=["mainland", "international"], default=None)
    p_det.add_argument("--no-probe", action="store_true")
    p_det.add_argument("--json", action="store_true")
    p_det.set_defaults(func=_cmd_detect)

    p_ext = sub.add_parser("extract", help="从真实 JLCEDA Pro .eprj3 工程目录提取硬件语义图 JSON")
    p_ext.add_argument("--project-dir", required=True, help=".eprj3 工程目录路径")
    p_ext.add_argument("--netlist", default=None, help="可选的网表 JSON 文件路径")
    p_ext.add_argument("--metadata", default=None, help="可选的 BOM / Build Report 元数据路径")
    p_ext.add_argument("--no-auto-metadata", action="store_true", help="禁用自动同级元数据发现")
    p_ext.add_argument("--output", default=None, help="导出语义图 JSON 文件路径")
    p_ext.add_argument("--json", action="store_true")
    p_ext.set_defaults(func=_cmd_extract)

    p_aud = sub.add_parser("audit", help="执行超越传统 ERC 的电气安全诊断与自愈补丁规划")
    p_aud_src = p_aud.add_mutually_exclusive_group(required=True)
    p_aud_src.add_argument("--input", default=None, help="语义图 JSON 文件路径")
    p_aud_src.add_argument("--project-dir", default=None, help="直接传入 .eprj3 工程目录执行提取与审查")
    p_aud.add_argument("--heal", action="store_true", help="同时应用可自愈补丁并输出复检报告")
    p_aud.add_argument("--heal-output", default=None, help="将自愈后的语义图写入指定 JSON 文件")
    p_aud.add_argument("--strict", action="store_true", help="存在未消除 P0/P1 隐患时返回非零退出码")
    p_aud.add_argument("--json", action="store_true")
    p_aud.set_defaults(func=_cmd_audit)

    p_eco = sub.add_parser("eco-plan", help="规划锁定约束保护下的增量 ECO 并输出 ECO.md")
    p_eco.add_argument("--input", required=True, help="工程语义图 JSON（或包含 graph + eco_request）")
    p_eco.add_argument("--request", default=None, help="独立的 ECO 请求 JSON 文件路径")
    p_eco.add_argument("--output", default=None, help="输出中文 ECO.md 文件路径")
    p_eco.add_argument("--json", action="store_true")
    p_eco.set_defaults(func=_cmd_eco_plan)

    p_tx = sub.add_parser("tx-demo", help="演示 .eprj3 目录原子快照、故障注入与 SHA-256 无损回滚")
    p_tx.add_argument("--project-dir", required=True, help=".eprj3 工程目录路径")
    p_tx.add_argument("--simulate-failure", action="store_true", help="注入故障并触发回滚验证")
    p_tx.add_argument("--json", action="store_true")
    p_tx.set_defaults(func=_cmd_tx_demo)

    p_ven = sub.add_parser("vendors", help="列出全球模型厂商兼容清单并导出评测对比矩阵")
    p_ven.add_argument("--export-dir", default=None, help="导出 vendor_matrix.json/md 的目录")
    p_ven.add_argument("--json", action="store_true")
    p_ven.set_defaults(func=_cmd_vendors)

    p_eval = sub.add_parser("agent-eval", help="通过 OpenAI 兼容 API 对指定厂商模型运行 Case 01~04 端到端评测")
    p_eval.add_argument("--vendor", required=True, help="厂商名称，如 Alibaba Qwen")
    p_eval.add_argument("--model", required=True, help="模型 ID，如 Qwen/Qwen2.5-7B-Instruct")
    p_eval.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"API Base URL（默认 {DEFAULT_BASE_URL}）")
    p_eval.add_argument("--api-key-env", default=DEFAULT_API_KEY_ENV, help=f"读取 API Key 的环境变量名（默认 {DEFAULT_API_KEY_ENV}）")
    p_eval.add_argument("--output", default=None, help="评测结果 JSON 保存路径")
    p_eval.add_argument("--timeout", type=int, default=60, help="单次请求超时秒数")
    p_eval.add_argument("--allow-empty-key", action="store_true", help="允许无 API Key 调用本地/Mock 接口")
    p_eval.add_argument("--json", action="store_true")
    p_eval.set_defaults(func=_cmd_agent_eval)

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except SemanticGraphValidationError as exc:
        if getattr(args, "json", False):
            _print_json({"ok": False, "error": {"code": "SEMANTIC_GRAPH_VALIDATION_ERROR", "message": str(exc)}})
        else:
            print(f"[ERROR] 语义图输入校验失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
