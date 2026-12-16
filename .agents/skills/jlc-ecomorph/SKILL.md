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

当需要基于 **嘉立创EDA专业版（`lceda-pro` / `easyeda-pro`）** 对已有或新建的 `.eprj3` 硬件工程进行**直接语义提取、电气安全自愈或锁定约束增量改版（ECO）**时，请严格按本 Skill 工作流执行。

## 核心工作原则

1. **先探测、再快照、后改版**：
   - 运行 `ecomorph detect`（内部联动 `lceda-pro --help` 与 `doctor`）确认本机可执行路径、客户端版本（要求 `v4.1.70+`，推荐 `v4.1.118+`，已实测 `v4.1.128`）与运行模式。
   - **禁止**凭记忆猜测 CLI 参数或 API 签名；通过 `lceda-pro doc api --search <kw>` 与 `doc format --class-name <type>` 渐进查询。
   - 注意 JLCEDA Pro Y-up 坐标下矩形覆铜 `['R', x, y, w, h, 0, 0]` 的 `(x, y)` 为**左上角**（向下延展 `h`），且无底部器件的双面板需放 GND 缝合过孔再双层铺铜。
   - 对任何 `.eprj3` 磁盘目录执行写操作前，必须通过 `TransactionGuard` 创建 SHA-256 快照；还原时采用暂存目录切换且校验失败保留备份。
2. **保护锁定约束与全量回归门禁**：
   - 增量改版与安全自愈（`respect_locks=True`）均严禁篡改 `locked_components`、`locked_outline` 与 `locked_nets`。
   - 改版后若引入任何新的 `P0`/`P1` 电气违例（无论是否可自愈）或反馈分压超过 5% 误差/出现 `v_out < v_ref`，立即拦截并回滚。
3. **跨手册电气安全自愈（Beyond ERC）**：
   - 支持直接读取 `.eprj3` 目录（`ecomorph extract --project-dir` / `ecomorph audit --project-dir`）或严格校验的 JSON 语义图（拒绝拼写错误字段静默放行）。
   - 执行 5 大规则检出与最小侵入自愈补丁，优先复用既有 `GND`/`AGND` 地网，然后驱动客户端运行 `sch-drc` 与 `pcb_Drc.check(true, false, true)` 实机复核。

## 标准命令接口

```bash
# 1. 探测客户端与运行环境
ecomorph detect

# 2. 直接从真实 .eprj3 目录提取语义图 JSON
ecomorph extract --project-dir <eprj3_dir> --output graph.json --json

# 3. 执行电气安全审查与自愈修复（支持 --project-dir 或 --input）
ecomorph audit --project-dir <eprj3_dir> --heal --strict --json

# 4. 规划约束保持增量 ECO 并生成中文 ECO.md
ecomorph eco-plan --input <eco_request.json> --output ECO.md

# 5. 运行 .eprj3 事务快照与异常回滚自检
ecomorph tx-demo --project-dir <eprj3_dir> --simulate-failure

# 6. 查看多厂商实测对比矩阵与 10 家适配模板
ecomorph vendors
```
