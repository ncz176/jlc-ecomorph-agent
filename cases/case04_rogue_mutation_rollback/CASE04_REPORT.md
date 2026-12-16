# Case 04：异常越权拦截与 `.eprj3` SHA-256 原子回滚报告

## 一、4 类异常改版边界拦截实测结果

| 场景 ID | 异常注入场景 | 规划放行 | 强制回滚 | 拦截原因证据 |
| --- | --- | --- | --- | --- |
| `A1_mutate_locked_component` | 越权替换已锁定主控 U1 | `False` | `True` | operation[0] replace_component 试图修改锁定器件 U1 |
| `A2_resize_locked_outline` | 越权篡改已锁定板框尺寸 [40.64x25.4mm -> 30x20mm] | `False` | `True` | operation[0] update_outline 被拒绝：板框已锁定（outline_locked=True） |
| `A3_delete_cc_resistor_regression` | 移除 R_CC1 引入新的 USB-C P0 回归违例 | `False` | `True` | operation[0] remove_component 试图篡改锁定网络 ['GND'] |
| `A4_ldo_thermal_runaway` | 替代 LDO 热耗散超标 (Tj = 175°C > 125°C) | `False` | `True` | 改版后引入新增 P0 安全隐患：R-LDO-01 LDO 结温超过最大允许温度（U_REG 功耗 4.800W，结温 505.0°C 超过最大 125°C，存在过热烧毁风险，且无可行散热改进。） |

## 二、真实 `.eprj3` 目录 SHA-256 原子快照与损坏回滚核验

- **基准工程**：`cases/case01_usbc_555_breather/v2_healed_eprj3`
- **受保护工程文件数**：`5` 个（总计 `519000` 字节）
- **注入损坏检出**：`modified=['pcb/PCB1.epcb2']`，`added=['_rogue_malicious_script.tmp']`
- **回滚还原结果**：`rolled_back=True`，`verified_restore=True`，`sha256_exact_match=True`
