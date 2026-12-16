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
| 核验锁定器件 | J1, U1 |
| 核验锁定网络 | GND |

## 三、BOM 差异表

| 位号 | 原型号 | 新型号 | 动作 |
| --- | --- | --- | --- |
| - | - | - | 无差异 |

## 四、引脚重映射与外围参数重算明细

### apply_safety_healing → <graph>（applied）
- 说明：应用电气安全自愈补丁 3 处
- 外围参数重算：
  - {'patch_id': 'P001', 'action': 'add_pull_down_resistor', 'target_ref': 'R_CC1', 'applied': True, 'description': '为 CC1 添加 R_CC1（5.1kΩ 0402 下拉到 GND）', 'details': {'value': '5.1k', 'footprint': '0402', 'pins': {'1': 'CC1', '2': 'GND'}}}
  - {'patch_id': 'P002', 'action': 'add_pull_down_resistor', 'target_ref': 'R_CC2', 'applied': True, 'description': '为 CC2 添加 R_CC2（5.1kΩ 0402 下拉到 GND）', 'details': {'value': '5.1k', 'footprint': '0402', 'pins': {'1': 'CC2', '2': 'GND'}}}
  - {'patch_id': 'P003', 'action': 'upgrade_capacitor_rating', 'target_ref': 'C1', 'applied': True, 'description': '将 C1 耐压由 6.3V 升级为 10.0V', 'details': {'old_rated_voltage': 6.3, 'new_rated_voltage': 10.0}}

## 五、改版前后电气安全对比

| 项目 | 改版前 | 改版后 |
| --- | --- | --- |
| 电气安全审查 | P0=2/P1=1/P2=0（未通过） | P0=0/P1=0/P2=0（通过） |