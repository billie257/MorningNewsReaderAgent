# 0.1 运行记录

2027 年 1 月 1 日在 Windows 上使用 Python 3.13.12。审查工具对应 [9ed3a35](https://github.com/billie257/MorningNewsReaderAgent/commit/9ed3a35)，Skill 包对应 [44c7efc](https://github.com/billie257/MorningNewsReaderAgent/commit/44c7efc)。模型方式为本次开发会话的 **OpenAI Codex，GPT-6**。宿主未提供更细的模型构建号。宿主从 prepare 的规格和针序生成计划，读回工具结果后提供解释，程序进行一致性校验。没有额外调用外部模型 API，未做 WorkBuddy 实机验证或跨厂商对照。模型名为宿主声明，未取得独立厂商 API 返回的版本凭据。

| 案例 | 运行证据 | 工程判定与验收结果 |
| --- | --- | --- |
| B 片选改为 GPIO8 | [计划](B/plan.json) · [报告](B/report.md) · [JSON](B/report.json) · [诊断](B/diagnosis.json) | BLOCK，退出 1。编译成功，工具定位第 25 行和 J3.5，导出被拦截，符合预期 |
| A 恢复 GPIO10 | [计划](A/plan.json) · [报告](A/report.md) · [JSON](A/report.json) · [诊断](A/diagnosis.json) | MATCH，退出 0。复验消除 GPIO_MISMATCH，无新增或保留问题，导出供复核，符合预期 |
| C 双片选 | [计划](C/plan.json) · [报告](C/report.md) · [JSON](C/report.json) · [诊断](C/diagnosis.json) | BLOCK，退出 1。J3.5 是唯一片选，硬件少一路，符合预期 |
| D 供电资料不足 | [计划](D/plan.json) · [报告](D/report.md) · [JSON](D/report.json) · [诊断](D/diagnosis.json) | REVIEW，退出 2。PWR 的上电条件未确认，符合预期 |

## 怎样核验

- 每个目录的 request.json 和 question.json 分别是模型规划和解释的输入。plan.json 与 diagnosis.json 是宿主提交并经程序校验的结果。report.json 的 command、sha256、build、checks、trace、findings、export 记录工具命令、输入、板级证据和判定。复验方法见[宿主指南](../../docs/host.md)。
- 按 B → A 运行同一套原生检查。固件模板只改变第 25 行。两次均用 ESPHome 2026.12.3 编译得到 287232 字节工厂镜像。嘉立创 EDA 专业版 4.1.148.7025a4ca 在专用离线会话检查 [R3 工程](../../designs/R3/MorningNews-R3/)，两次均核实工程 8 个文件检查前后未变，专用会话已关闭。两份网表对比涉及 59 个位号、231 个逻辑端点、198 个已接端点、44 个网络。网络差异、原理图检查项、PCB 错误和飞线均为 0。
- B 的实际输出无 BOM 和光绘。A 的 BOM 有 39 行、55 件，光绘 ZIP 共有 18 项，CRC、顶底铜、两个内层、板框和钻孔检查通过。原始网表、编译目录和制造文件只留在本机。生成文件可能带有时间和顺序等动态内容，因此 A 的 delta 还列出两份网表和检查记录摘要变化。两次逻辑网络完全一致。
- C、D 使用同一份[历史快照](../../examples/r3/snapshot/)，不执行原生检查或编译。独立 ZIP 解压目录和源码目录各执行一次，任务摘要、引脚、检查结论和发现一致。参照微雪的 [E 款](https://docs.waveshare.net/7.5inch_e-Paper_E/ESP32/)和 [H 款](https://docs.waveshare.net/7.5inch_e-Paper_HAT_H/User-Guide-ESP32/)接线资料，示例 GPIO 仅作参考。
- 从仓库根目录运行 `python -m unittest discover -v`。其中 [公开证据测试](../../tests/test_public_records.py)重新计算输入摘要、用脱敏网表复核四例的工具判断、对照诊断和 ZIP 源码。它不会调用模型、编译固件或启动 EDA，不能取代重新运行这些步骤。E、F 只做了离线故障注入。

## 范围

原生 DRC 与库文件严格格式检查属于不同检查。R2、R3 仍有[历史库字段兼容问题及首件风险](../../designs/README.md#仍需验证的事项)。本次只核验文件和接口。尚未打样、烧录或验证屏幕刷新。
