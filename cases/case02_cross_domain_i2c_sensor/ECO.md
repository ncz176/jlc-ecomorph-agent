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
| 核验锁定器件 | J1 |
| 核验锁定网络 | GND |

## 三、BOM 差异表

| 位号 | 原型号 | 新型号 | 动作 |
| --- | --- | --- | --- |
| - | - | - | 无差异 |

## 四、引脚重映射与外围参数重算明细

### apply_safety_healing → <graph>（applied）
- 说明：应用电气安全自愈补丁 3 处
- 外围参数重算：
  - {'patch_id': 'P001', 'action': 'insert_level_shifter', 'target_ref': 'U_LVL', 'applied': True, 'description': '在 PWM_5V 与 U1.ALERT 之间插入电平转换/分压模块', 'details': {'new_net': 'PWM_5V_LV', 'victim_ref': 'U1', 'victim_pin': 'ALERT', 'level_shifter': 'U_LVL'}}
  - {'patch_id': 'P002', 'action': 'add_pull_up_resistor', 'target_ref': 'R_SCL_PU', 'applied': True, 'description': '为 I2C_SCL 添加 4.7kΩ 上拉电阻到 3V3', 'details': {'value': '4.7k', 'footprint': '0402', 'pins': {'1': 'I2C_SCL', '2': '3V3'}}}
  - {'patch_id': 'P003', 'action': 'add_pull_up_resistor', 'target_ref': 'R_SDA_PU', 'applied': True, 'description': '为 I2C_SDA 添加 4.7kΩ 上拉电阻到 3V3', 'details': {'value': '4.7k', 'footprint': '0402', 'pins': {'1': 'I2C_SDA', '2': '3V3'}}}

## 五、改版前后电气安全对比

| 项目 | 改版前 | 改版后 |
| --- | --- | --- |
| 电气安全审查 | P0=1/P1=2/P2=0（未通过） | P0=0/P1=0/P2=0（通过） |