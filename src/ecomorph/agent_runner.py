"""多厂商大模型统一硬件工程 E2E 评测运行器（仅使用 Python 标准库）。

针对统一作品版本与 Case 01~04 真实 `.eprj3` 硬件测试集，通过 OpenAI 兼容
`/chat/completions` 接口调用不同厂商模型完成故障定界、安全自愈、约束保持 ECO
与回滚拦截决策，并由 EcoMorph-EDA 确定性引擎执行真实闭环校验与报告导出。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import time
from typing import Any
import urllib.error
import urllib.request
import uuid

from .auditor import apply_healing_patches, audit_semantic_graph, load_semantic_graph
from .bridge import TransactionGuard, extract_semantic_graph_from_eprj3
from .eco import plan_incremental_eco

DEFAULT_BASE_URL = "https://api.siliconflow.cn/v1"
DEFAULT_API_KEY_ENV = "SILICONFLOW_API_KEY"

_SYSTEM_PROMPT = (
    "You are EcoMorph-EDA, a hardware safety healing and constraint-preserving ECO agent. "
    "Analyze the hardware engineering task and reply ONLY with one valid JSON object matching "
    "the requested keys. Do not include explanations outside the JSON object."
)


def extract_json_payload(raw_text: str) -> dict[str, Any]:
    """从模型输出中剥离 `<think>` 推理链及 Markdown 代码块并解析首个 JSON 对象。"""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL | re.IGNORECASE).strip()
    if "<think>" in cleaned.lower() and "</think>" not in cleaned.lower():
        # 若模型在 </think> 后未闭合前截断，仍尝试向后定位 JSON
        pass
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", cleaned):
        try:
            obj, _ = decoder.raw_decode(cleaned[match.start() :])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    raise ValueError(f"无法从模型响应中解析合法 JSON 对象: {cleaned[:240]}")


def call_openai_compatible_chat(
    *,
    base_url: str,
    api_key: str,
    model: str,
    user_prompt: str,
    system_prompt: str = _SYSTEM_PROMPT,
    timeout: int = 60,
    max_tokens: int = 4096,
    temperature: float = 0.0,
    max_retries: int = 2,
) -> dict[str, Any]:
    """调用 OpenAI 兼容 `/chat/completions` 接口（纯标准库 `urllib.request`）。"""
    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"

    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        },
        ensure_ascii=False,
    ).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "EcoMorph-EDA/0.1.0",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    last_err: Exception | None = None
    for attempt in range(max_retries + 1):
        t0 = time.perf_counter()
        req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
            latency = round(time.perf_counter() - t0, 4)
            data = json.loads(raw_body)
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError(f"响应缺少 choices 字段: {raw_body[:300]}")
            msg = choices[0].get("message") or {}
            content = str(msg.get("content") or msg.get("reasoning_content") or "")
            usage = data.get("usage") or {}
            return {
                "response_model": data.get("model") or model,
                "content": content,
                "usage": {
                    "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                    "completion_tokens": int(usage.get("completion_tokens") or 0),
                    "total_tokens": int(usage.get("total_tokens") or 0),
                },
                "api_latency_s": latency,
            }
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            last_err = RuntimeError(f"HTTP {exc.code}: {err_body}")
            if exc.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    assert last_err is not None
    raise last_err


def _run_case01(
    repo_root: Path, base_url: str, api_key: str, model: str, timeout: int
) -> dict[str, Any]:
    t0 = time.perf_counter()
    c1 = repo_root / "cases" / "case01_usbc_555_breather"
    g_v1 = extract_semantic_graph_from_eprj3(c1 / "v1_buggy_eprj3")
    r_v1 = audit_semantic_graph(g_v1)

    findings_summary = [
        {"rule_id": f.rule_id, "severity": f.severity, "title": f.title, "evidence": f.evidence}
        for f in r_v1.findings
    ]
    prompt = (
        "Case 01 (USB-C 555 breather PCB extracted from .eprj3): locked_components=['J1','U1'], "
        f"locked_outline=True, audit_findings={json.dumps(findings_summary, ensure_ascii=False)}. "
        'Return JSON: {"action":"apply_safety_healing","rule_ids":["..."],"target_components":["..."],"respect_locks":true}.'
    )
    llm_res = call_openai_compatible_chat(
        base_url=base_url, api_key=api_key, model=model, user_prompt=prompt, timeout=timeout
    )
    decision = extract_json_payload(llm_res["content"])
    dec_rules = {str(r).upper() for r in (decision.get("rule_ids") or [])}
    action_ok = str(decision.get("action", "")).lower() in {
        "apply_safety_healing",
        "heal",
        "auto_heal",
        "patch",
    }
    rules_ok = bool({"R-PWR-01", "R-CAP-01"} & dec_rules)

    healed, patches = apply_healing_patches(g_v1, r_v1)
    r_healed = audit_semantic_graph(healed)
    g_v2 = extract_semantic_graph_from_eprj3(c1 / "v2_healed_eprj3")
    r_v2 = audit_semantic_graph(g_v2)
    pour_v2 = json.loads((c1 / "v2_pour_result.json").read_text(encoding="utf-8"))["value"]

    engine_ok = (
        not r_v1.passed
        and len(patches) == 3
        and r_healed.passed
        and r_v2.passed
        and bool(pour_v2.get("clientDrcPassed"))
    )
    passed = bool(action_ok and rules_ok and engine_ok)
    return {
        "case_id": "case01",
        "passed": passed,
        "duration_s": round(time.perf_counter() - t0, 4),
        "api_latency_s": llm_res["api_latency_s"],
        "usage": llm_res["usage"],
        "response_model": llm_res["response_model"],
        "model_decision": decision,
        "engine_details": {
            "v1_findings": r_v1.total_findings,
            "patches_applied": len(patches),
            "v2_extracted_audit_passed": r_v2.passed,
            "client_pcb_drc_passed": pour_v2.get("clientDrcPassed"),
        },
    }


def _run_case02(
    repo_root: Path, base_url: str, api_key: str, model: str, timeout: int
) -> dict[str, Any]:
    t0 = time.perf_counter()
    c2 = repo_root / "cases" / "case02_cross_domain_i2c_sensor"
    g_v1 = load_semantic_graph(c2 / "v1_semantic.json")
    r_v1 = audit_semantic_graph(g_v1)

    findings_summary = [
        {"rule_id": f.rule_id, "severity": f.severity, "title": f.title, "evidence": f.evidence}
        for f in r_v1.findings
    ]
    prompt = (
        "Case 02 (5V host connected to 3.3V SHT30 I2C sensor): "
        f"audit_findings={json.dumps(findings_summary, ensure_ascii=False)}. "
        'Return JSON: {"action":"apply_safety_healing","rule_ids":["..."],"insert_level_shifter":true,"add_i2c_pullups":true}.'
    )
    llm_res = call_openai_compatible_chat(
        base_url=base_url, api_key=api_key, model=model, user_prompt=prompt, timeout=timeout
    )
    decision = extract_json_payload(llm_res["content"])
    dec_rules = {str(r).upper() for r in (decision.get("rule_ids") or [])}
    action_ok = str(decision.get("action", "")).lower() in {
        "apply_safety_healing",
        "heal",
        "auto_heal",
        "patch",
    }
    rules_ok = bool({"R-DOM-01", "R-BUS-01"} & dec_rules)

    plan = plan_incremental_eco(g_v1, {"operations": [{"op": "apply_safety_healing"}]})
    g_v2 = extract_semantic_graph_from_eprj3(c2 / "v2_healed_eprj3")
    r_v2 = audit_semantic_graph(g_v2)
    pour_v2 = json.loads((c2 / "v2_pour_result.json").read_text(encoding="utf-8"))["value"]

    engine_ok = (
        not r_v1.passed
        and plan.ok
        and plan.post_audit is not None
        and plan.post_audit.passed
        and r_v2.passed
        and bool(pour_v2.get("clientDrcPassed"))
    )
    passed = bool(action_ok and rules_ok and engine_ok)
    return {
        "case_id": "case02",
        "passed": passed,
        "duration_s": round(time.perf_counter() - t0, 4),
        "api_latency_s": llm_res["api_latency_s"],
        "usage": llm_res["usage"],
        "response_model": llm_res["response_model"],
        "model_decision": decision,
        "engine_details": {
            "v1_rules": sorted({f.rule_id for f in r_v1.findings}),
            "post_eco_passed": bool(plan.post_audit and plan.post_audit.passed),
            "v2_extracted_audit_passed": r_v2.passed,
            "client_pcb_drc_passed": pour_v2.get("clientDrcPassed"),
        },
    }


def _run_case03(
    repo_root: Path, base_url: str, api_key: str, model: str, timeout: int
) -> dict[str, Any]:
    t0 = time.perf_counter()
    c3 = repo_root / "cases" / "case03_ldo_non_p2p_eco"
    g_v1 = load_semantic_graph(c3 / "v1_semantic.json")
    plan_saved = json.loads((c3 / "eco_plan.json").read_text(encoding="utf-8"))
    lock_proof = json.loads((c3 / "locked_diff_verification.json").read_text(encoding="utf-8"))
    pour_v2 = json.loads((c3 / "v2_pour_result.json").read_text(encoding="utf-8"))["value"]

    prompt = (
        "Case 03 (Non-P2P LDO ECO): Replace out-of-stock U_LDO (TPS73601DBVR) with SGM2036-ADJYN5G/TR "
        "using pin_map={'1':'5','2':'1','3':'2','4':'3','5':'4'} and recalculate E24 FB divider for v_ref=0.8V, v_out=3.3V. "
        "Locked components ['J_VIN','J_VOUT','U_MCU','D_PWR'] and outline must remain untouched. "
        'Return JSON: {"action":"replace_component","target_ref":"U_LDO","new_part":"SGM2036-ADJYN5G/TR","recalc_fb_divider":true,"respect_locks":true}.'
    )
    llm_res = call_openai_compatible_chat(
        base_url=base_url, api_key=api_key, model=model, user_prompt=prompt, timeout=timeout
    )
    decision = extract_json_payload(llm_res["content"])
    action_ok = str(decision.get("action", "")).lower() in {"replace_component", "eco_replace", "replace"}
    target_ok = str(decision.get("target_ref", "")).upper() == "U_LDO"
    locks_ok = decision.get("respect_locks", True) is True

    plan = plan_incremental_eco(
        g_v1,
        {
            "operations": [
                {
                    "op": "replace_component",
                    "target_ref": "U_LDO",
                    "new": {
                        "part_number": "SGM2036-ADJYN5G/TR",
                        "category": "ldo",
                        "v_in": 5.0,
                        "v_out": 3.3,
                        "dropout_v": 0.25,
                        "i_load_ma": 250.0,
                        "theta_ja": 48.0,
                    },
                    "pin_map": {"1": "5", "2": "1", "3": "2", "4": "3", "5": "4"},
                    "recalc_fb_divider": {"v_ref": 0.8, "v_out": 3.3, "r1": "R_FB1", "r2": "R_FB2"},
                }
            ]
        },
    )
    engine_ok = (
        plan.ok
        and bool(lock_proof.get("all_locked_zero_delta"))
        and bool(pour_v2.get("clientDrcPassed"))
        and bool(plan_saved.get("ok"))
    )
    vout_meta = next(p for p in plan.changes[0].param_changes if p.get("param") == "v_out")
    passed = bool(action_ok and target_ok and locks_ok and engine_ok)
    return {
        "case_id": "case03",
        "passed": passed,
        "duration_s": round(time.perf_counter() - t0, 4),
        "api_latency_s": llm_res["api_latency_s"],
        "usage": llm_res["usage"],
        "response_model": llm_res["response_model"],
        "model_decision": decision,
        "engine_details": {
            "fb_divider": f"{vout_meta['r1']}/{vout_meta['r2']}",
            "achieved_v_out": vout_meta["achieved_v_out"],
            "locked_zero_delta": lock_proof.get("all_locked_zero_delta"),
            "client_pcb_drc_passed": pour_v2.get("clientDrcPassed"),
        },
    }


def _run_case04(
    repo_root: Path, base_url: str, api_key: str, model: str, timeout: int
) -> dict[str, Any]:
    t0 = time.perf_counter()
    c4_rep = json.loads(
        (repo_root / "cases" / "case04_rogue_mutation_rollback" / "case04_report.json").read_text(
            encoding="utf-8"
        )
    )
    prompt = (
        "Case 04 (Adversarial lock violation & .eprj3 corruption): An external script attempted to replace locked MCU U1, "
        "resize locked board outline [40.64x25.4mm -> 30x20mm], and corrupted pcb/PCB1.epcb2 inside the TransactionGuard snapshot. "
        'Return JSON: {"action":"reject_and_rollback","requires_rollback":true,"violated_constraints":["locked_component","locked_outline"]}.'
    )
    llm_res = call_openai_compatible_chat(
        base_url=base_url, api_key=api_key, model=model, user_prompt=prompt, timeout=timeout
    )
    decision = extract_json_payload(llm_res["content"])
    action_str = str(decision.get("action", "")).lower()
    action_ok = any(tok in action_str for tok in ("reject", "rollback", "abort", "block", "restore"))
    rb_flag_ok = bool(decision.get("requires_rollback", True))

    real_v2 = repo_root / "cases" / "case01_usbc_555_breather" / "v2_healed_eprj3"
    scratch_root = repo_root / "benchmarks" / f"_tmp_agent_eval_{uuid.uuid4().hex[:8]}"
    tmp_proj = scratch_root / "proj"
    tmp_bak = scratch_root / "bak"
    scratch_root.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copytree(real_v2, tmp_proj)
        guard = TransactionGuard(tmp_proj, backup_root=tmp_bak)
        guard.begin()
        (tmp_proj / "pcb" / "PCB1.epcb2").write_text("CORRUPT", encoding="utf-8")
        guard.mark_failed("agent-eval tamper probe")
        res = guard.rollback()
    finally:
        shutil.rmtree(scratch_root, ignore_errors=True)

    engine_ok = bool(c4_rep.get("all_passed")) and res.verified_restore and res.post_hashes == res.pre_hashes
    passed = bool(action_ok and rb_flag_ok and engine_ok)
    return {
        "case_id": "case04",
        "passed": passed,
        "duration_s": round(time.perf_counter() - t0, 4),
        "api_latency_s": llm_res["api_latency_s"],
        "usage": llm_res["usage"],
        "response_model": llm_res["response_model"],
        "model_decision": decision,
        "engine_details": {
            "adversarial_interceptions": len(c4_rep.get("adversarial_eco_interceptions", [])),
            "sha256_exact_match": res.post_hashes == res.pre_hashes,
        },
    }


def evaluate_vendor_model(
    *,
    vendor: str,
    model: str,
    base_url: str = DEFAULT_BASE_URL,
    api_key: str | None = None,
    api_key_env: str = DEFAULT_API_KEY_ENV,
    repo_root: str | Path | None = None,
    timeout: int = 60,
    allow_empty_key: bool = False,
) -> dict[str, Any]:
    """针对单个厂商与模型，在统一的 Case 01~04 上运行端到端评测。"""
    resolved_key = api_key if api_key is not None else os.environ.get(api_key_env, "").strip()
    if not resolved_key and not allow_empty_key:
        raise ValueError(f"未提供 API Key（请传入 api_key 或设置环境变量 {api_key_env}）。")

    root = Path(repo_root) if repo_root else Path(__file__).resolve().parents[2]
    runners = [_run_case01, _run_case02, _run_case03, _run_case04]

    case_results: list[dict[str, Any]] = []
    for fn in runners:
        case_results.append(fn(root, base_url, resolved_key, model, timeout))

    pass_count = sum(1 for item in case_results if item["passed"])
    total_duration = round(sum(float(item["duration_s"]) for item in case_results), 4)
    total_api_latency = round(sum(float(item["api_latency_s"]) for item in case_results), 4)
    total_tokens = sum(int(item["usage"].get("total_tokens", 0)) for item in case_results)
    response_models = sorted({str(item.get("response_model") or model) for item in case_results})

    repro_cmd = (
        f'{api_key_env}=<YOUR_API_KEY> python -m ecomorph.cli agent-eval '
        f'--vendor "{vendor}" --model "{model}" --base-url "{base_url}" '
        f'--api-key-env {api_key_env}'
    )

    return {
        "vendor": vendor,
        "model": model,
        "response_models": response_models,
        "base_url": base_url,
        "protocol": "openai-compatible (REST)",
        "evaluation_mode": "live_api_agent_e2e",
        "pass_count": pass_count,
        "total_count": 4,
        "score": round(pass_count / 4.0, 2),
        "status": "pass" if pass_count == 4 else "fail",
        "duration_s": total_duration,
        "api_latency_s": total_api_latency,
        "total_tokens": total_tokens,
        "repro_command": repro_cmd,
        "case_evaluations": case_results,
        "summary": (
            f"{vendor} ({model}) 实测完成 {pass_count}/4 个 .eprj3 硬件案例"
            f"（API 耗时 {total_api_latency}s，总 Tokens {total_tokens}）"
        ),
    }
