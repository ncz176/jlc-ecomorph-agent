"""全球大模型厂商接入清单与多厂商评测记录导出。

仅使用 Python 标准库。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 厂商配置清单（接入协议 / 推荐模型 / 配置模板）
# ---------------------------------------------------------------------------

VENDOR_REGISTRY: list[dict[str, Any]] = [
    {
        "name": "Google Gemini",
        "vendor_key": "google-gemini",
        "protocol": "google-generativeai (REST)",
        "recommended_model": "gemini-2.5-pro",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "config_template": {
            "api_key_env": "GOOGLE_API_KEY",
            "endpoint": "{base_url}/models/{model}:generateContent",
            "headers": {"Content-Type": "application/json"},
            "auth": "x-goog-api-key",
            "note": "适用于 Antigravity / T3 Agent Host 编排。",
        },
    },
    {
        "name": "OpenAI",
        "vendor_key": "openai",
        "protocol": "openai-compatible (REST)",
        "recommended_model": "gpt-4o",
        "base_url": "https://api.openai.com/v1",
        "config_template": {
            "api_key_env": "OPENAI_API_KEY",
            "endpoint": "{base_url}/chat/completions",
            "headers": {"Authorization": "Bearer ${OPENAI_API_KEY}"},
            "auth": "bearer",
            "note": "适用于 GPT / Codex 工具调用与 delegate 编排。",
        },
    },
    {
        "name": "Anthropic",
        "vendor_key": "anthropic",
        "protocol": "anthropic-messages (REST)",
        "recommended_model": "claude-sonnet-4",
        "base_url": "https://api.anthropic.com/v1",
        "config_template": {
            "api_key_env": "ANTHROPIC_API_KEY",
            "endpoint": "{base_url}/messages",
            "headers": {"x-api-key": "${ANTHROPIC_API_KEY}", "anthropic-version": "2023-06-01"},
            "auth": "x-api-key",
            "note": "适用于 Claude Code / Agent Host。",
        },
    },
    {
        "name": "DeepSeek",
        "vendor_key": "deepseek",
        "protocol": "openai-compatible (REST)",
        "recommended_model": "deepseek-chat",
        "base_url": "https://api.deepseek.com/v1",
        "config_template": {
            "api_key_env": "DEEPSEEK_API_KEY",
            "endpoint": "{base_url}/chat/completions",
            "headers": {"Authorization": "Bearer ${DEEPSEEK_API_KEY}"},
            "auth": "bearer",
            "note": "deepseek-reasoner 可用于复杂规则推理。",
        },
    },
    {
        "name": "Alibaba Qwen",
        "vendor_key": "alibaba-qwen",
        "protocol": "openai-compatible (REST)",
        "recommended_model": "qwen-max",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "config_template": {
            "api_key_env": "DASHSCOPE_API_KEY",
            "endpoint": "{base_url}/chat/completions",
            "headers": {"Authorization": "Bearer ${DASHSCOPE_API_KEY}"},
            "auth": "bearer",
            "note": "百炼平台兼容模式。",
        },
    },
    {
        "name": "Zhipu GLM",
        "vendor_key": "zhipu-glm",
        "protocol": "openai-compatible (REST)",
        "recommended_model": "glm-4-plus",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "config_template": {
            "api_key_env": "ZHIPU_API_KEY",
            "endpoint": "{base_url}/chat/completions",
            "headers": {"Authorization": "Bearer ${ZHIPU_API_KEY}"},
            "auth": "bearer",
            "note": "智谱开放平台。",
        },
    },
    {
        "name": "Moonshot Kimi",
        "vendor_key": "moonshot-kimi",
        "protocol": "openai-compatible (REST)",
        "recommended_model": "moonshot-v1-128k",
        "base_url": "https://api.moonshot.cn/v1",
        "config_template": {
            "api_key_env": "MOONSHOT_API_KEY",
            "endpoint": "{base_url}/chat/completions",
            "headers": {"Authorization": "Bearer ${MOONSHOT_API_KEY}"},
            "auth": "bearer",
            "note": "Kimi 长上下文。",
        },
    },
    {
        "name": "MiniMax",
        "vendor_key": "minimax",
        "protocol": "openai-compatible (REST)",
        "recommended_model": "abab6.5s-chat",
        "base_url": "https://api.minimax.chat/v1",
        "config_template": {
            "api_key_env": "MINIMAX_API_KEY",
            "endpoint": "{base_url}/chat/completions",
            "headers": {"Authorization": "Bearer ${MINIMAX_API_KEY}"},
            "auth": "bearer",
            "note": "MiniMax 开放平台。",
        },
    },
    {
        "name": "ByteDance Doubao",
        "vendor_key": "bytedance-doubao",
        "protocol": "openai-compatible (REST)",
        "recommended_model": "doubao-1.5-pro-32k",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "config_template": {
            "api_key_env": "ARK_API_KEY",
            "endpoint": "{base_url}/chat/completions",
            "headers": {"Authorization": "Bearer ${ARK_API_KEY}"},
            "auth": "bearer",
            "note": "火山方舟平台。",
        },
    },
    {
        "name": "Ollama Local",
        "vendor_key": "ollama-local",
        "protocol": "ollama (local REST)",
        "recommended_model": "qwen2.5:14b",
        "base_url": "http://localhost:11434",
        "config_template": {
            "api_key_env": None,
            "endpoint": "{base_url}/api/chat",
            "headers": {"Content-Type": "application/json"},
            "auth": "none",
            "note": "本地离线推理，无需密钥。",
        },
    },
]


@dataclass
class BenchmarkRecord:
    """一条多厂商实测记录。"""

    vendor: str
    model: str
    task: str
    status: str = "unknown"
    score: float = 0.0
    pass_count: int = 0
    total_count: int = 0
    duration_seconds: float = 0.0
    notes: str = ""
    timestamp: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def export_vendor_matrix(
    records: list[BenchmarkRecord], out_dir: str | Path
) -> dict[str, str]:
    """把多厂商实测记录导出为可复现的 JSON 与 Markdown 对比表。

    返回 ``{"json": <path>, "markdown": <path>}``。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {
        "vendor_registry": VENDOR_REGISTRY,
        "records": [r.to_dict() for r in records],
    }
    json_path = out / "vendor_matrix.json"
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    md_lines = [
        "# 多厂商实测对比表",
        "",
        "| 厂商 | 模型 | 任务 | 状态 | 得分 | 通过/总数 | 耗时(s) | 备注 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in records:
        md_lines.append(
            f"| {r.vendor} | {r.model} | {r.task} | {r.status} | {r.score} | "
            f"{r.pass_count}/{r.total_count} | {r.duration_seconds} | {r.notes} |"
        )
    md_lines += [
        "",
        "## 厂商清单",
        "",
        "| 厂商 | 协议 | 推荐模型 | Base URL |",
        "| --- | --- | --- | --- |",
    ]
    for v in VENDOR_REGISTRY:
        md_lines.append(
            f"| {v['name']} | {v['protocol']} | {v['recommended_model']} | {v['base_url']} |"
        )

    md_path = out / "vendor_matrix.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}
