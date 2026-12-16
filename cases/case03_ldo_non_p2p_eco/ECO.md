# 工程变更单（ECO）

## 一、变更状态

- 状态：通过
- 需要回滚：否
- 摘要：ECO 规划成功，锁定约束未受破坏

## 二、锁定约束核验表

| 约束项 | 结果 |
| --- | --- |
| 锁定器件未改动 | 是 |
| 锁定网络未改动 | 是 |
| 板框未改动 | 是 |
| 板框锁定 | 是 |
| 核验锁定器件 | J_VIN, J_VOUT, U_MCU, D_PWR |
| 核验锁定网络 | GND |

## 三、BOM 差异表

| 位号 | 原型号 | 新型号 | 动作 |
| --- | --- | --- | --- |
| U_LDO | TPS73601DBVR | SGM2036-ADJYN5G/TR | replace |

## 四、引脚重映射与外围参数重算明细

### replace_component → U_LDO（applied）
- 说明：将 U_LDO 由 TPS73601DBVR 替换为 SGM2036-ADJYN5G/TR
- 引脚重映射（旧 → 新）：
  - 1 → 5
  - 2 → 1
  - 3 → 2
  - 4 → 3
  - 5 → 4
- 外围参数重算：
  - {'refdes': 'R_FB1', 'param': 'value', 'old': '18k', 'new': '75k'}
  - {'refdes': 'R_FB2', 'param': 'value', 'old': '10k', 'new': '24k'}
  - {'param': 'v_out', 'formula': 'V_out = V_ref * (1 + R1/R2)', 'v_ref': 0.8, 'target_v_out': 3.3, 'achieved_v_out': 3.3, 'r1': '75k', 'r2': '24k'}

## 五、改版前后电气安全对比

| 项目 | 改版前 | 改版后 |
| --- | --- | --- |
| 电气安全审查 | P0=0/P1=0/P2=0（通过） | P0=0/P1=0/P2=0（通过） |