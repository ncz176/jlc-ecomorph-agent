# EcoMorph-EDA 多智能体任务分配与研发排期

## 一、多智能体协同分工架构

本项目采用 **跨模型多智能体协同开发（Multi-Model Agent Orchestration）**，各角色职责隔离、接口契约先行、连续 Git 提交溯源：

| 角色代号 | 承担 Agent / 模型 | 职责边界 | 负责目录与产物 |
| --- | --- | --- | --- |
| **Architect & Integrator** | Google Antigravity (`Orchestrator`) | 全局赛事策略、官方 CLI/Skill 环境部署、立项文档与验收标准编制、多模块集成、CLI 统一入口联调、Git 连续 Commit 管理 | `docs/*`, `skills/*`, `README.md`, `pyproject.toml`, `src/ecomorph/cli.py` |
| **Core Bridge Worker** | OpenAI Codex (`gpt-6.3-astra`) | `lceda-pro` / `easyeda-pro` 跨平台探测、CLI Subprocess 管道与超时封装、渐进式 `doc` 查询、`.eprj3` 原子事务快照与回滚引擎 `TransactionGuard` | `src/ecomorph/bridge/*`, `tests/test_bridge.py` |
| **Auditor & ECO Worker** | DeepSeek (`deepseek-v4-pro`) | 硬件语义图构建、超越 ERC 的电气安全规则引擎与自愈补丁生成、锁定约束增量 ECO 规划与 `ECO.md` 生成、多模型厂商兼容注册与评测导出 | `src/ecomorph/auditor/*`, `src/ecomorph/eco/*`, `src/ecomorph/vendors/*`, `tests/test_auditor_eco.py` |

## 二、阶段路线图

### Phase 1：基础设施、核心引擎与自动化测试（当前阶段）
1. 部署官方 `easyeda-cli`、`easyeda-eprj3`、`easyeda-format`、`easyeda-schematic-review` 四大基础 Skill，并安装验证 `lceda-pro v4.1.128` 桌面客户端与 CLI。
2. 初始化 `jlc-ecomorph-agent` 公开仓库雏形，生成立项填报稿、验收表与自研 `jlc-ecomorph` Skill。
3. 并行启动 Codex 与 DeepSeek 子智能体实现 `bridge`、`auditor`、`eco`、`vendors` 四大核心包与单元测试。
4. 联调 `ecomorph` CLI，完成全量 `pytest` 验证并形成连续可溯源 Git 提交记录。

### Phase 2：实机客户端驱动、4 大基准 `.eprj3` 实测与多厂商横评（用户完成平台/客户端登录后立即开展）
1. 用户完成立创开源硬件平台实名报名立项、扫码入群、客户端首次登录及 GitHub 空仓库创建。
2. 驱动真实 `lceda-pro` CLI 跑通官方热身题（Type-C 充电锂电 555 呼吸灯板）及 Cases 02–04 真实 `.eprj3` 工程闭环（含原理图写入、`waitForPersistReady` / `waitForAllDocsConsistent`、ERC/DRC、BOM/Gerber 与对比截图导出）。
3. 使用完全相同的测试样例横向实测 Google Gemini、OpenAI Codex、Anthropic Claude、DeepSeek 等多家厂商模型，导出可复现运行日志。
4. 录制真实运行演示视频，按赛事要求提交作品并附带 `#嘉立创EDA AI生态热身赛` 话题。

---

## 三、交付物强制审核机制（Review Gate）

所有子智能体（包括 DeepSeek、Codex 及其他协同节点）提交的代码、电气规则、工程改版补丁与测试案例，均不得直接跳过审查合并，必须通过以下双层审核门禁：

1. **静态与电气逻辑审计**：主控架构师或独立 GPT 审查节点逐行检查规则公式（USB-C CC 下拉、跨电压域直连、LDO 热耗散/压差、I2C 上拉、电容耐压降额）、锁定约束拦截逻辑与 `.eprj3` 原子回滚完整性。
2. **对抗性测试验证**：除功能正向用例外，必须使用注入边界冲突、越权篡改和异常回滚的对抗测试运行全量 `pytest -v`，确认 100% 通过且无硬编码假结果、无隐私信息泄露后，方可签名提交 Git Commit。

