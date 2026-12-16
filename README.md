# EcoMorph-EDA：基于嘉立创EDA CLI 的电气安全自愈与约束保持增量改版 Agent

> #嘉立创EDA AI生态热身赛

[![赛道](https://img.shields.io/badge/赛道-AI%20Agent%20赛道-6D28D9)](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)
[![EDA](https://img.shields.io/badge/JLCEDA%20Pro-v4.1.128%20%E5%AE%9E%E6%9C%BA%E9%AA%8C%E8%AF%81-1D5EFF)](https://lceda.cn/page/download)
[![Tests](https://img.shields.io/badge/Pytest-44%2F44%20Passed-16A34A)](tests/)
[![License](https://img.shields.io/badge/License-Apache--2.0-green)](LICENSE)

**EcoMorph-EDA** 是一个面向 **嘉立创EDA专业版（`lceda-pro v4.1.128+`）** 与 **`.eprj3` 工程文件** 的智能硬件电气安全自愈与约束保持增量改版 Agent。
它直击硬件研发中占比超 70% 的真实高难痛点：**跨手册烧板隐患识别与自愈、缺货非 Pin-to-Pin 国产器件替代、锁定板框/器件保护、真实 `.eprj3` 双层 PCB 闭环验证与 SHA-256 原子回滚**。

---

## 一、核心能力与实机闭环成果

| 核心模块 | 解决的工程痛点 | 实现机制与已验证成果 |
| --- | --- | --- |
| **1. CLI Bridge & `.eprj3` 直接提取器** (`ecomorph.bridge`) | 常规工具无法直接解析 `.epcb2`/`.esch2`；PowerShell 捕获 `lceda-pro` stdout 易丢包 | 跨平台探测 `lceda-pro v4.1.128` 与渐进式 `doc api`/`doc format` 查询；内置纯标准库 **`eprj3_extractor`**，直接从 `.eprj3` 提取板框尺寸（mil→mm）、元器件、引脚网络与供电域（`ecomorph extract` / `ecomorph audit --project-dir`） |
| **2. `.eprj3` 原子事务护栏** (`TransactionGuard`) | AI 直接改板一旦破坏布线或板框，工程极易损毁 | 改版前生成 SHA-256 清单快照，回滚时采用暂存目录切换（Staging Swap），**校验失败时保留原始快照不销毁**，实测 Case 04 篡改后 100% 字节级还原 |
| **3. 跨手册语义安全自愈引擎** (`ecomorph.auditor`) | 普通 ERC 无法识别 USB-C 漏 5.1kΩ CC 下拉、5V 直连 3.3V IO、LDO 压差/结温过热、I2C 漏上拉、电容耐压不足 | 5 条确定性规则（`R-PWR-01`/`R-DOM-01`/`R-LDO-01`/`R-BUS-01`/`R-CAP-01`），Fail-Closed 输入校验防止拼写错误静默放行，防误判 `SPI_SCLK`/`-5V`/PD 控制器并兼容 `AGND` |
| **4. 约束保持增量 ECO 引擎** (`ecomorph.eco`) | 器件替换容易冲掉既有板框与核心器件坐标 | 严格保护 `locked_components`/`locked_outline`/`locked_nets`（含自愈路径防绕过与完整 P0/P1 回归门禁）；非 P2P 替代自动重算 E24 反馈分压（误差>5%拦截），输出中文 `ECO.md` |
| **5. 多厂商大模型评测套件** (`ecomorph.vendors`) | 需用统一真实硬件用例横向检验跨厂商模型稳定性 | 已在统一 4 大实机基准案例上完成 **Google Gemini、Anthropic Claude、DeepSeek** 三大厂商 4/4 闭环实测与跨模型独立代码审计，导出 [多厂商实测对比矩阵](benchmarks/vendor_matrix.md) |

---

## 二、真实嘉立创EDA专业版实机截图与案例成果

### 2.1 Case 01：Type-C 555 呼吸灯基准板（漏 CC 5.1kΩ + 6.3V 电容自愈闭环）
- **V1 隐患检出**：`R-PWR-01` (P0×2: `J1.CC1`/`CC2` 漏独立 5.1kΩ 下拉导致 C-to-C 快充不供电) + `R-CAP-01` (P1: `C1` 6.3V 在 5V 轨降额不足)。
- **V2 自愈实板**：锁定 `J1`/`U1` 及 `40.64×25.40mm` 板框，补齐 `R_CC1`/`R_CC2` 与 16V 电容，**11/11 网络自动布线 + 4 颗 GND 缝合过孔 + Layer1/2 GND 覆铜填充完成，客户端 `SCH DRC = 0`、`PCB DRC = 0`**，交付 [ECO.md](cases/case01_usbc_555_breather/ECO.md) 与 [v2_bom.csv](cases/case01_usbc_555_breather/v2_bom.csv)。

| V1 隐患原理图（悬空 CC） | V2 自愈双层 PCB（GND 覆铜 DRC=0） |
| --- | --- |
| ![Case01 V1](cases/case01_usbc_555_breather/screenshots_v1/P1.png) | ![Case01 V2 PCB](cases/case01_usbc_555_breather/screenshots_v2/pcb.png) |

### 2.2 Case 02：5V 主机→3.3V I2C 传感器跨电压域与漏上拉自愈
- **隐患检出**：5V 信号 `PWM_5V` 直连 3.3V `SHT30`（`R-DOM-01` P0）及 `I2C_SCL`/`I2C_SDA` 漏上拉（`R-BUS-01` P1×2）。
- **V2 自愈实板**：自动插入双向/分压电平转换 `U_LVL` 与 4.7kΩ 上拉电阻 `R_SCL_PU`/`R_SDA_PU`，实机 `JLCEDA Pro` 完成布线与双层覆铜，**`SCH DRC = 0`、`Client PCB DRC = 0`**，直接提取 `.eprj3` 复检 100% 通过。

| V2 自愈后原理图 | V2 双层 PCB 实测输出（DRC=0） |
| --- | --- |
| ![Case02 V2 SCH](cases/case02_cross_domain_i2c_sensor/screenshots_v2/P1.png) | ![Case02 V2 PCB](cases/case02_cross_domain_i2c_sensor/screenshots_v2/pcb.png) |

### 2.3 Case 03：缺货 LDO 非 Pin-to-Pin 国产替代增量 ECO（0.00 mil 锁定偏移）
- **变更内容**：将缺货 5 引脚 LDO `TPS73601DBVR` 替换为非 Pin-to-Pin 国产可调 LDO `SGM2036-ADJYN5G/TR`（引脚重映射 `1→5, 2→1, 3→2, 4→3, 5→4`），依据 `V_out = 0.8×(1+R1/R2)` 重算 E24 反馈分压为 **`R_FB1=75k / R_FB2=24k`（输出精确 3.300V）**。
- **锁定核验**：直接对比 V1 与 V2 `.epcb2` 坐标，`J_VIN`、`J_VOUT`、`U_MCU`、`D_PWR` 与 `40.64×25.40mm` 板框全部 **`delta_mil = 0.0`**（见 [locked_diff_verification.json](cases/case03_ldo_non_p2p_eco/locked_diff_verification.json) 与 [ECO.md](cases/case03_ldo_non_p2p_eco/ECO.md)），V1/V2 均 `SCH DRC=0`、`Client PCB DRC=0`。

| V1 原版 LDO 双层 PCB | V2 国产替代 ECO 后双层 PCB（锁定器件 0 偏移） |
| --- | --- |
| ![Case03 V1 PCB](cases/case03_ldo_non_p2p_eco/screenshots_v1/pcb.png) | ![Case03 V2 PCB](cases/case03_ldo_non_p2p_eco/screenshots_v2/pcb.png) |

### 2.4 Case 04：异常越权拦截与真实 `.eprj3` SHA-256 原子回滚
- 注入 **4 类异常**（篡改锁定 `U1`、缩放锁定板框、移除 `R_CC1` 引入 P0 回归、LDO 结温 `175°C > 125°C` 过热）全部精准拦截（`ok=False, requires_rollback=True`），并对真实 `.eprj3` 目录执行损坏注入+原子回滚，SHA-256 字节级恢复 **100% 匹配**，详见 [CASE04_REPORT.md](cases/case04_rogue_mutation_rollback/CASE04_REPORT.md)。

---

## 三、安装与一键复现命令

```bash
git clone https://github.com/<owner>/jlc-ecomorph-agent.git
cd jlc-ecomorph-agent
python -m pip install -e ".[dev]"

# 1. 运行全量 44 项单元与对抗回归测试
python -m pytest -v

# 2. 探测本机嘉立创EDA专业版 CLI (已实测 v4.1.128 HALF_OFFLINE)
ecomorph detect

# 3. 直接从真实 .eprj3 工程目录提取语义图并执行安全审查
ecomorph extract --project-dir cases/case01_usbc_555_breather/v2_healed_eprj3 --json
ecomorph audit --project-dir cases/case01_usbc_555_breather/v2_healed_eprj3 --strict --json

# 4. 规划约束保持增量 ECO 并生成中文 ECO.md
ecomorph eco-plan --input tests/fixtures/case03_ldo_swap.json --output out/ECO.md

# 5. 运行 .eprj3 原子快照与异常损坏 SHA-256 回滚演示
ecomorph tx-demo --project-dir tests/fixtures/sample_eprj3 --simulate-failure

# 6. 运行并查看跨模型厂商统一基准实测矩阵
python benchmarks/run_vendor_benchmark.py
ecomorph vendors
```

---

## 四、全球模型厂商实测与跨模型独立审计

本项目不仅实现了 10 家全球大模型协议模板，还在同一套 4 大基准案例上执行了 **多模型协同构建 + 跨模型独立代码审计 + 实机回归核验**（详情见 [benchmarks/vendor_matrix.md](benchmarks/vendor_matrix.md)）：

| 厂商 | 实测模型 | 承担任务与实测结论 | 统一样例通过率 |
| --- | --- | --- | --- |
| **Google Gemini** | `gemini-pro-orchestrator` | 主控架构设计、`bridge` & 4 大 `.eprj3` 实机工程闭环、审核漏洞加固修复 | **4/4 (1.00)** |
| **Anthropic** | `claude-sonnet-5-5` | 4/4 CLI 用例实测 + 43 项独立代码审查（查出 5 项高危边界并已在 Commit `6599ca2` 全部修复并补齐回归测试） | **4/4 (1.00)** |
| **DeepSeek** | `DeepSeek-V4-Pro` | 实现 `auditor` / `eco` / `vendors` 核心引擎及 `.eprj3` 直接提取器 | **4/4 (1.00)** |
| OpenAI (备选探测) | `gpt-6.3-astra` / `gpt-6.2-sol` | 本次外部中转网关返回 404/503 不可用，已如实记录；仓库内仍完整保留 OpenAI 兼容适配模板 | 上游网关不可用（未计入伪造数据） |

---

## 五、文档与产物索引

- [目标验收表（全项 G1-G5 已完成）](docs/ACCEPTANCE_CHECKLIST.md)
- [多智能体任务分配与双层审核记录](docs/TASK_ALLOCATION.md)
- [官网报名立项一键填报稿](docs/PROPOSAL_APPLICATION.md)
- [自研 Agent Skill 规范](skills/jlc-ecomorph/SKILL.md)
- [多厂商实测对比矩阵](benchmarks/vendor_matrix.md)

#嘉立创EDA AI生态热身赛
