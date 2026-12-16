---
name: jlc-ecomorph
description: >-
  EcoMorph-EDA Agent Skill for JLCEDA Pro / EasyEDA Pro (lceda-pro / easyeda-pro)
  and .eprj3 projects: inspect hardware semantic graphs, detect cross-domain
  electrical safety hazards beyond basic ERC (USB-C CC pull-down, 5V/3.3V
  domain mismatch, LDO thermal margin, I2C pull-up, capacitor voltage derating),
  plan constraint-preserving incremental ECO modifications with locked outline/parts,
  and wrap every .eprj3 mutation in an atomic SHA-256 snapshot transaction guard.
---

# EcoMorph-EDA：电气安全自愈与约束保持增量改版 Skill

当需要基于 **嘉立创EDA专业版（`lceda-pro` / `easyeda-pro`）** 对已有或新建的 `.eprj3` 硬件工程进行**电气安全审查、隐患自愈或锁定约束增量改版（ECO）**时，请严格按本 Skill 工作流执行。

## 核心工作原则

1. **先探测、再快照、后改版**：
   - 运行 `ecomorph detect`（内部联动 `lceda-pro --help` 与 `doctor`）确认本机可执行路径、客户端版本（要求 `v4.1.70+`，推荐 `v4.1.118+`）与运行模式。
   - **禁止**凭记忆猜测 CLI 参数或 API 签名；通过 `lceda-pro doc api --search <kw>` 与 `doc format --class-name <type>` 渐进查询。
   - 对任何 `.eprj3` 磁盘目录执行写操作前，必须通过 `TransactionGuard` 创建原子备份快照与 SHA-256 校验清单。
2. **保护锁定约束（Constraint Preservation）**：
   - 增量改版前必须明确 `locked_components`、`locked_outline` 与 `locked_nets`。
   - 任何违反锁定边界或超出电气/热降额安全阈值的变更规划必须立即中止并触发安全回滚。
3. **跨手册电气安全自愈（Beyond ERC）**：
   - 执行 `ecomorph audit` 校验供电域、USB-C CC 电阻、LDO 热耗散与压差、I2C 上拉及电容耐压裕量。
   - 针对检出的 `P0`/`P1` 隐患，优先应用自愈补丁，然后重跑审查与客户端 ERC/DRC 核验。
4. **等待正确的持久化和一致性屏障**：
   - 调用 `lceda-pro` Source API 写操作后，读写磁盘前必须等待 `SCH_SourceDocument.waitForPersistReady`；运行网表/DRC 前必须等待 `SCH_Document.waitForAllDocsConsistent`。
   - 脚本自建的 CLI 会话在结束后必须执行 `session close --session <id> --destroy`，禁止关闭或终止 `origin:user` 会话。

## 标准命令接口

```bash
# 1. 探测客户端与运行环境
ecomorph detect

# 2. 执行电气安全审查与修复建议
ecomorph audit --input <design_or_graph.json>

# 3. 规划约束保持增量 ECO 并生成 ECO.md
ecomorph eco-plan --input <eco_request.json> --output ECO.md

# 4. 运行 .eprj3 事务快照与异常回滚自检
ecomorph tx-demo --project-dir <eprj3_dir> --simulate-failure

# 5. 查看兼容的模型厂商与多厂商评测模板
ecomorph vendors
```
