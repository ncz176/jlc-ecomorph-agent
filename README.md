# EcoMorph-EDA：基于嘉立创EDA CLI 的电气安全自愈与约束保持增量改版 Agent

> #嘉立创EDA AI生态热身赛

[![赛道](https://img.shields.io/badge/赛道-AI%20Agent%20赛道-6D28D9)](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)
[![EDA](https://img.shields.io/badge/JLCEDA%20Pro-CLI%20v4.1.128%2B-1D5EFF)](https://lceda.cn/page/download)
[![License](https://img.shields.io/badge/License-Apache--2.0-green)](LICENSE)

**EcoMorph-EDA** 是一个面向 **嘉立创EDA专业版（`lceda-pro` / `easyeda-pro`）** 与 **`.eprj3`** 工程文件的智能硬件工程改版与电气安全自愈 Agent。
它不重复造“一句话从零画简单开发板”的薄封装，也不止步于“只读检查原理图”，而是直击真实硬件研发中占比超 70% 的高难度痛点：**旧板改版、缺货替代、隐患自愈、锁定结构保护与可回滚验证闭环**。

---

## 一、核心能力与差异化价值

| 核心模块 | 解决的工程痛点 | 实现机制 |
| --- | --- | --- |
| **1. CLI Bridge & 渐进式自省** (`ecomorph.bridge`) | 硬编码老旧 CLI/API 签名极易失效；Windows PowerShell 直接捕获 `lceda-pro` stdout 易丢输出 | 跨平台探测 `lceda-pro` / `easyeda-pro` 安装路径与版本，运行时读取 `--help` 与 `doc api`/`doc format`，并通过子进程管道安全解析 JSON Envelope |
| **2. `.eprj3` 原子事务护栏** (`TransactionGuard`) | AI 直接改板一旦布线破坏或 DRC 恶化，工程极易损坏且难以复原 | 修改 `.eprj3` 工程前自动生成带 SHA-256 校验清单的原子快照；修改后计算结构 Diff，若电气校验或 DRC 恶化则一键无损回滚 |
| **3. 跨手册语义安全审查与自愈** (`ecomorph.auditor`) | 传统 ERC 只查悬空引脚和网络名拼写，查不出“5V 直连 3.3V IO”、“USB-C 漏 CC 5.1kΩ 下拉导致无法供电”、“LDO 压差过热”、“电容耐压裕量不足”等致命烧板隐患 | 构建器件-引脚-供电域-总线语义图，运行确定性安全规则 `R-PWR-01` / `R-DOM-01` / `R-LDO-01` / `R-BUS-01` / `R-CAP-01`，**不仅定位精确证据，还直接生成可落地的修复补丁** |
| **4. 约束保持增量 ECO 引擎** (`ecomorph.eco`) | 换主控、升级 Type-C、LDO 国产替代时，传统自动重建会冲掉已调好的板框、安装孔与关键走线 | 显式声明 `locked_components`、`locked_outline` 与 `locked_nets`，规划精确局部器件/网络/外围阻容替换方案，拦截任何越权修改，并生成标准中文 `ECO.md` 变更单 |
| **5. 多厂商模型兼容评测套件** (`ecomorph.vendors`) | 需验证同一套 Agent Skill 与规则闭环在国内外不同模型上是否稳定可用 | 内置标准化多厂商评测接口与运行记录导出器，覆盖 Google Gemini、OpenAI GPT/Codex、Anthropic Claude、DeepSeek、Qwen、GLM、Kimi 等模型 |

---

## 二、系统架构

```text
+-------------------------------------------------------------------+
|               Agent 宿主 / Skill 层 (skills/jlc-ecomorph)           |
|   Antigravity · Claude Code · Codex · OpenCode · 嘉立创专用 Agent   |
+----------------------------------+--------------------------------+
                                   |
                                   v
+-------------------------------------------------------------------+
|                   EcoMorph-EDA 核心调度 CLI (`ecomorph`)           |
+-------------------+-------------------------+---------------------+
|  Semantic Auditor |   Constraint ECO Planner|  Vendor Benchmarker |
|  - 供电域/协议语义图|   - 锁定边界保护校验    |  - 多厂商统一评测     |
|  - 烧板隐患自动自愈 |   - 非P2P替代阻容重算   |  - 实测证据导出JSON   |
+---------+---------+------------+------------+----------+----------+
          |                      |                       |
          +----------------------+-----------------------+
                                 |
                                 v
+-------------------------------------------------------------------+
|            TransactionGuard (.eprj3 原子快照 & 事务回滚)            |
+----------------------------------+--------------------------------+
                                   |
                                   v
+-------------------------------------------------------------------+
|     JLCEDA CLI Driver (`lceda-pro` / `easyeda-pro` v4.1.128+)     |
|  detector · doctor · mode query · doc api/format · invoke · export |
+-------------------------------------------------------------------+
```

---

## 三、安装与快速开始

### 3.1 前置环境
1. **嘉立创EDA专业版桌面客户端**：推荐 **v4.1.118+**（当前实测环境为 `lceda-pro v4.1.128`），可从 [嘉立创EDA官网](https://lceda.cn/page/download) 下载。
2. **Python 3.10+**（核心引擎纯标准库实现，零复杂第三方依赖，运行测试仅需 `pytest`）。
3. （可选）官方基础 Skill 挂载：
   - `easyeda-cli`、`easyeda-eprj3`、`easyeda-format`、`easyeda-schematic-review`

### 3.2 安装本项目

```powershell
git clone https://github.com/<owner>/jlc-ecomorph-agent.git
cd jlc-ecomorph-agent
python -m pip install -e ".[dev]"
```

挂载自研 Skill 到本地 Agent Skills 目录（以通用 `.agents/skills` 为例）：

```powershell
# 仓库内置 .agents/skills/jlc-ecomorph/SKILL.md，亦可在个人全局目录复制 skills/jlc-ecomorph
```

### 3.3 常用命令速查

```bash
# 1. 自动探测本机嘉立创EDA专业版 CLI 与运行状态
ecomorph detect

# 2. 对工程语义快照执行电气安全审查并导出修复建议
ecomorph audit --input tests/fixtures/case02_unsafe_usbc_555.json --json

# 3. 执行锁定约束保护下的增量 ECO 改版规划并输出 ECO.md
ecomorph eco-plan --input tests/fixtures/case03_ldo_swap.json --output out/ECO.md

# 4. 演示 .eprj3 原子事务快照、篡改注入与安全回滚
ecomorph tx-demo --project-dir tests/fixtures/sample_eprj3 --simulate-failure

# 5. 查看支持的全球模型厂商兼容清单与评测命令模板
ecomorph vendors
```

---

## 四、可运行测试案例与验收说明

详细的逐项验收标准见 [目标验收表](docs/ACCEPTANCE_CHECKLIST.md)。运行全部自动化单元测试：

```bash
python -m pytest -v
```

| 案例编号 | 测试案例名称 | 场景类型 | 运行命令 | 预期结果 | 状态 |
| --- | --- | --- | --- | --- | --- |
| **Case 01** | 官方热身基准：Type-C 锂电充电 555 呼吸灯板 | 正常全闭环 | `ecomorph detect` + Phase 2 实机脚本 | 完成原理图/PCB/ERC/DRC 与生产包导出 | Phase 1 环境就绪 / Phase 2 实板待登录跑通 |
| **Case 02** | 跨电压域直连与 USB-C 漏接 CC 5.1kΩ 电阻自愈 | 电气安全诊断 + 自动修复 | `ecomorph audit` / `pytest -k safety` | 精准检出 `R-PWR-01`、`R-DOM-01` 等隐患并生成补丁 | Phase 1 规则单测已设计，Phase 2 接入 `.eprj3` 实板 |
| **Case 03** | 缺货 LDO 非 Pin-to-Pin 国产替代增量 ECO | 约束保持增量改版 | `ecomorph eco-plan` / `pytest -k eco` | 保护 `board_outline` 与锁定元件，生成 `ECO.md` | Phase 1 规划单测已设计，Phase 2 接入 `.eprj3` 实板 |
| **Case 04** | 越权修改锁定器件或超出热耗散约束触发回滚 | 异常边界拦截 + 事务回滚 | `ecomorph tx-demo --simulate-failure` | 拒绝越权规划并通过 `TransactionGuard` 字节级恢复工程 | Phase 1 事务回滚单测已设计 |

---

## 五、全球模型厂商接入与兼容性计划

本项目采用标准 CLI + JSON 工具契约 + Agent Skill 协议，可无缝接入全球主流大模型与 Agent 宿主。详见 [任务分配与评测计划](docs/TASK_ALLOCATION.md)。

| 厂商 | 模型名称与版本 | 接入方式 | 测试状态 |
| --- | --- | --- | --- |
| Google | Gemini 4 / Gemini Pro Orchestrator | Antigravity / T3 Agent Host | 架构协同中（Phase 2 统一样例实测） |
| OpenAI | GPT-6.3 Astra (Codex) | T3 Delegate / Codex CLI | 核心桥接模块研发中（Phase 2 统一样例实测） |
| DeepSeek | DeepSeek-V4-Pro | T3 Delegate / API | 安全审查与 ECO 模块研发中（Phase 2 统一样例实测） |
| Anthropic | Claude Opus / Sonnet | Agent Host / Claude Code | 计划 Phase 2 统一样例实测 |
| 其他主流厂商 | Qwen / GLM / Kimi / MiniMax 等 | OpenAI-Compatible Adapter | 已预置配置模板，Phase 2 实测拓展 |

---

## 六、项目文档导航

- [官网报名立项一键填报稿](docs/PROPOSAL_APPLICATION.md)
- [目标验收表](docs/ACCEPTANCE_CHECKLIST.md)
- [多智能体任务分配与开发计划](docs/TASK_ALLOCATION.md)
- [自研 Agent Skill 说明](skills/jlc-ecomorph/SKILL.md)

#嘉立创EDA AI生态热身赛
