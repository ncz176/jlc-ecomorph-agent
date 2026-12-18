# 嘉立创EDA「AI驱动硬件开发—工具生态热身赛」报名立项填报稿

> 对应官网活动页：`https://oshwhub.com/activities/ai-hardware-tool-ecosystem`
> 填报前请确认已安装并登录最新版嘉立创EDA专业版，并将本表内容填入官网「报名立项」弹窗。
> 报名提交后，请扫码加入官方赛事微信群：[community_qrcode.png](assets/community_qrcode.png)

---

## 1. 赛道选择（`track_type`）
- 选择：**AI Agent 赛道（Agent / Skill / Workflow）**（表单值 `track_type = 1`）

---

## 2. 项目名称（`project_name`，严格 ≤ 30 字符）
- 推荐填写（24 字符）：
  `EcoMorph-EDA安全自愈与改版Agent`

---

## 3. 项目目标简述（`project_goal`，≤ 2000 字符，已去除官方占位提示词）

> 直接全选复制下方框内正文粘贴到官网「项目目标简述」文本框即可（已按官网 4 段结构编写并控制在 950 字左右）：

```text
1. 场景与痛点：
面向硬件工程中占研发周期 70% 以上的“工程改版、供应链器件替代与跨手册电气安全审查”高频刚需场景。当前常规 ERC 仅能发现悬空引脚或重名网络等语法错误，无法识别 USB-C 漏接 CC 5.1kΩ 下拉电阻、5V 与 3.3V 跨电压域直连、LDO 压差过热、I2C 漏上拉、电容耐压降额不足等致命烧板隐患；同时，现有 AI 生成脚本一旦在既有板卡上做“升级接口、换主控或降本替代”改版，往往破坏原有板框、安装孔及已调优走线，缺乏安全回滚护栏。

2. 核心功能：
研发 EcoMorph-EDA（面向嘉立创EDA专业版的电气安全自愈与约束保持增量改版 Agent）：
（1）硬件工程语义图切片器：从工程与网表中提取电源树、供电域、接口协议与锁定几何边界，避免大模型上下文溢出，精准定位违例器件位号、引脚与网络证据。
（2）电气安全诊断与自动自愈：内置多条超越常规 ERC 的工程安全规则，不仅输出量化诊断报告，还可直接规划并执行最小侵入式修复补丁（如自动补齐 CC 下拉、插入电平转换或更新分压/限流阻容参数）。
（3）约束保持增量 ECO 引擎：支持非 Pin-to-Pin 国产器件替代与接口升级改版，强制校验并锁定已有板框、安装孔与受保护网络，自动产出标准中文 ECO.md 变更单。
（4）原子事务快照护栏：每次修改工程前自动生成带 SHA-256 校验的工程快照，任何越权修改或校验失败均自动无损回滚。

3. EDA 接入方案：
以嘉立创EDA专业版桌面客户端（lceda-pro v4.1.128+）内置 CLI 与 .eprj3 工程格式为核心执行底座：
（1）集成官方 easyeda-cli Skill 检测机制与渐进式 doc api / doc format 运行时自省，确保命令签名与当前版本严格对齐；
（2）通过 lceda-pro 会话管理与 Source API / invoke 管道读取、修改工程并等待持久化与一致性屏障（waitForPersistReady / waitForAllDocsConsistent），联动导出网表、BOM、Gerber 与对比截图；
（3）通过本地 .eprj3 目录原子快照守护与格式校验保障改版零破坏。

4. 预期交付与验证：
最终交付开源 Python 工具包、可复用的 Agent Skill（SKILL.md）以及跨厂商模型评测套件。将在真实 lceda-pro 环境下完成 4 个可一键复现的测试案例验收：
（1）Type-C 锂电充电 555 呼吸灯板基准构建与安全自愈闭环；
（2）USB-C CC 漏阻与 5V/3.3V 跨电压域直连自动修复；
（3）缺货 LDO 非 Pin-to-Pin 国产替代且严格锁定原板框的增量 ECO；
（4）注入超出热耗散极限或篡改锁定安装孔的异常场景，实测拦截并触发工程原子回滚。并基于同一组测试样例完成多家全球主流大模型兼容性实测对比。
```

---

## 4. 已验证的全球模型厂商清单（实测全部 4/4 通过，共 10 家独立厂商）
以下 10 家均为统一 4 案例实测 4/4 通过的独立厂商（含实测 JSON 凭证，可直接逐行填入提交表单）：
1. `Google Gemini` (`gemini-pro-orchestrator`)
2. `Anthropic` (`claude-sonnet-5-5`)
3. `DeepSeek` (`deepseek-ai/DeepSeek-V3.2` / `DeepSeek-V4-Pro`，同一厂商合并计 1 次)
4. `Alibaba Qwen` (`Qwen/Qwen2.5-7B-Instruct`)
5. `Zhipu GLM` (`THUDM/GLM-4-9B-0414`)
6. `ByteDance Doubao` (`ByteDance-Seed/Seed-OSS-36B-Instruct`)
7. `Tencent Hunyuan` (`tencent/Hunyuan-MT-7B`)
8. `Ant InclusionAI` (`inclusionAI/Ling-flash-2.0`)
9. `Meituan LongCat` (`meituan-longcat/LongCat-2.0`)
10. `XingChenAGI` (`XingChenAGI/Xing4.1-Preview`)

---

## 5. 提交注意事项
1. 务必使用**参赛者本人**嘉立创账号与真实姓名、手机号报名（一个手机号仅可报名一次，审核通过后才开放作品提交）。
2. 报名成功后**请第一时间扫码加入官方微信群**（二维码文件已保存在 [community_qrcode.png](assets/community_qrcode.png)）。
3. 后续提交作品时，GitHub 公开仓库地址格式必须为 `https://github.com/<owner>/<repo>`，且仓库 `README.md` 与演示视频简介中须原样包含 `#嘉立创EDA AI生态热身赛`。
