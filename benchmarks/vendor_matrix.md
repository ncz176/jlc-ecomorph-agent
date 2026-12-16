# 多厂商实测对比表

| 厂商 | 模型 | 任务 | 状态 | 得分 | 通过/总数 | 耗时(s) | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Google Gemini | gemini-pro-orchestrator | E2E Case 01-04 + JLCEDA Pro v4.1.128 | pass | 1.0 | 4/4 | 0.0977 | 主控架构、4/4真实.eprj3闭环与双层铺铜DRC=0验证通过 |
| Anthropic | claude-sonnet-5-5 | E2E Case 01-04 + 43项独立工程审查 | pass | 1.0 | 4/4 | 5.77 | 4/4用例及32项初版单测实测通过；所提5项高危审核缺陷已于Commit 6599ca2修复并通过44项回归 |
| DeepSeek | DeepSeek-V4-Pro | Core Engine + .eprj3 Extractor + E2E Case 01-04 | pass | 1.0 | 4/4 | 0.46 | 完成auditor/eco/vendors及.eprj3提取器，经主审加固后4/4真实病例通过 |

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