# 多厂商实测对比表

| 厂商 | 模型 | 任务 | 状态 | 得分 | 通过/总数 | 耗时(s) | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Google Gemini | gemini-pro-orchestrator | E2E Case 01-04 + JLCEDA Pro v4.1.128 | pass | 1.0 | 4/4 | 0.1392 | 主控架构、4/4真实.eprj3闭环与双层铺铜DRC=0验证通过 |
| Anthropic | claude-sonnet-5-5 | E2E Case 01-04 + 43项独立工程审查 | pass | 1.0 | 4/4 | 5.77 | 4/4用例及32项初版单测实测通过；所提5项高危审核缺陷已于Commit 6599ca2修复并通过47项回归 |
| DeepSeek | deepseek-ai/DeepSeek-V3.2 / DeepSeek-V4-Pro | Live API Agent-Eval + Core Engine (Case 01-04) | pass | 1.0 | 4/4 | 24.6785 | 同一厂商合并计1次：SiliconFlow API (1210 tokens) 与核心引擎验证均 4/4 通过 |
| Alibaba Qwen | Qwen/Qwen2.5-7B-Instruct | Live API Agent-Eval (Case 01-04) | pass | 1.0 | 4/4 | 5.2613 | SiliconFlow OpenAI-compatible REST 实测，消耗 1204 tokens |
| Zhipu GLM | THUDM/GLM-4-9B-0414 | Live API Agent-Eval (Case 01-04) | pass | 1.0 | 4/4 | 6.1339 | SiliconFlow OpenAI-compatible REST 实测，消耗 1170 tokens |
| ByteDance Doubao | ByteDance-Seed/Seed-OSS-36B-Instruct | Live API Agent-Eval (Case 01-04) | pass | 1.0 | 4/4 | 67.2101 | SiliconFlow OpenAI-compatible REST 实测，消耗 3881 tokens |
| Tencent Hunyuan | tencent/Hunyuan-MT-7B | Live API Agent-Eval (Case 01-04) | pass | 1.0 | 4/4 | 37.6665 | SiliconFlow OpenAI-compatible REST 实测，消耗 1185 tokens |
| Ant InclusionAI | inclusionAI/Ling-flash-2.0 | Live API Agent-Eval (Case 01-04) | pass | 1.0 | 4/4 | 5.5326 | SiliconFlow OpenAI-compatible REST 实测，消耗 1298 tokens |
| Meituan LongCat | meituan-longcat/LongCat-2.0 | Live API Agent-Eval (Case 01-04) | pass | 1.0 | 4/4 | 37.0719 | SiliconFlow OpenAI-compatible REST 实测，消耗 2491 tokens |
| XingChenAGI | XingChenAGI/Xing4.1-Preview | Live API Agent-Eval (Case 01-04) | pass | 1.0 | 4/4 | 50.5077 | SiliconFlow OpenAI-compatible REST 实测，消耗 3541 tokens |

## 厂商清单

| 厂商 | 协议 | 推荐模型 | Base URL |
| --- | --- | --- | --- |
| Google Gemini | google-generativeai (REST) | gemini-2.5-pro | https://generativelanguage.googleapis.com/v1beta |
| OpenAI | openai-compatible (REST) | gpt-4o | https://api.openai.com/v1 |
| Anthropic | anthropic-messages (REST) | claude-sonnet-4 | https://api.anthropic.com/v1 |
| DeepSeek | openai-compatible (REST) | deepseek-chat | https://api.deepseek.com/v1 |
| Alibaba Qwen | openai-compatible (REST) | qwen-max | https://dashscope.aliyuncs.com/compatible-mode/v1 |
| Zhipu GLM | openai-compatible (REST) | glm-4-plus | https://open.bigmodel.cn/api/paas/v4 |
| Moonshot Kimi | openai-compatible (REST) | moonshot-v1-128k | https://api.moonshot.cn/v1 |
| MiniMax | openai-compatible (REST) | abab6.5s-chat | https://api.minimax.chat/v1 |
| ByteDance Doubao | openai-compatible (REST) | doubao-1.5-pro-32k | https://ark.cn-beijing.volces.com/api/v3 |
| Ollama Local | ollama (local REST) | qwen2.5:14b | http://localhost:11434 |