# MorningNewsReaderAgent

**许愿式硬件开发 Agent**　·　#嘉立创EDA AI生态热身赛

在桌面 AI 助手里分三次提出需求。每一次都能打开工程检查结果，下一次沿用上版继续修改。晨报阅读器是第一个支持的产品。

[下载独立 Skill](https://github.com/billie257/MorningNewsReaderAgent/raw/refs/heads/main/packages/morning-news-reader-agent.zip) · [三次许愿教程](docs/wishes.md) · [原生运行记录](evidence/v0.2/) · [验收表](docs/acceptance.md) · [立项目标](docs/proposal.txt)

## 试着许三个愿

| 在同一对话逐条发送 | 打开结果核对 |
| --- | --- |
| 帮我设计一台 ESP32-S3 桌面晨报阅读器，7.5 英寸电子纸，电池、Type-C 充电、Wi-Fi 和蓝牙。 | 用已验证的 R3 布局创建可编辑的黑白 V2 工程。查 59 个位号、屏幕供电和测试固件。 |
| 换为 7.5 英寸彩色屏，保留 USB、按键、板框和安装孔。 | [第 4 页](designs/R4/previews/page4.png)和[主板](designs/R4/previews/board.png)的 J3.9 改为 GPIO21 独立控制，复核供电、双网表和四色驱动。 |
| 保留功能和型号，帮我降低采购成本，按 9 块主板比较。 | 核对工程未改，比较同料号采购总价。按随附报价只计算有价有货项，缺项另列。 |

先告诉助手“使用 morning-news-reader-agent 和当前模型，逐次保存结果。前两愿调用本机嘉立创 EDA，编译并导出复核资料，后续沿用上一次成功的输出。” 要求本机有兼容的客户端和编译环境。想先离线试用可以省略原生操作，离线模式用已同步的 R4 板复现。

该版本面向指定阅读器家族。复用现有库件与参考板，支持指定单片选 H 款四色模块。未覆盖任意新产品自动布板、整机联网应用、实物点亮或生产签核。

## 先看工程怎样演进

| 版本 | 这一版解决了什么 | 设计资料 |
| --- | --- | --- |
| [R1](designs/R1/MorningNews/) | 初定 USB-C、电池、ESP32-S3 和屏幕接口。含早期自绘图元，仅存档，禁止生产 | [四页原理图和 PCB](designs/R1/previews/) |
| [R2](designs/R2/MorningNews-R2/) | 以实际库件重建，逐位号追踪符号和封装，调整连接器与布线 | [五页 PDF](designs/R2/previews/MorningNews-R2.pdf) · [59 个位号](designs/R2/review/library.csv) |
| [R3](designs/R3/MorningNews-R3/) | 按 17 个功能区整理图纸，异网交叉点从 32 降至 10，锁定多层天线禁布区 | [五页 PDF](designs/R3/previews/MorningNews-R3.pdf) · [PCB](designs/R3/previews/pcb.png) · [差异统计](designs/R3/review/changes.json) |
| [R4](designs/R4/) | 从黑白版增量改到四色，J3.9 脱离旧电源，新增 3 段顶层线 | [完整工程](designs/R4/Reader-Color/) · [同步回执](designs/R4/review/sync.json) · [引脚清单](designs/R4/review/library.csv) |

![R4 四色主板原生 PCB 预览](designs/R4/previews/board.png)

R1 至 R3 是立项前设计。**R3 的 J3.9 仍接电源，禁止直接并入 GPIO21。** R4 在立项后由 Agent 改版。完整工程要连同 `sch/`、`pcb/` 和配置文件一起下载。请先读[工程风险和首件复核项](designs/README.md#仍需验证的事项)及[天线复核说明](docs/rf.md)。

下面是保留的 [0.1 四组审查案例](evidence/v0.1/)。例如把固件中的 `cs_pin: GPIO10` 改成 `GPIO8`，编译仍然成功，工具会用 **U1.18（GPIO10）→ EPD_CS_N → J3.5** 定位错配。案例 C 和 D 检查 R3，不能代替 R4 测试。

## 用自己的模型

在支持本地脚本的 AI 助手中使用 [SKILL.md](SKILL.md)。WorkBuddy 桌面端可在技能页使用“添加技能 → 上传技能”选择上面的 ZIP。[官方操作说明](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market) · [完整使用方法和可复制提示词](docs/host.md)

> 请调用 morning-news-reader-agent，用当前模型审查案例 C。保留原有线束、USB 和按键。先独立提取目标屏要求，再执行工具，说明能否直连，引用连接器针号和网络，保存计划、报告和诊断。不调用其他模型。

宿主负责读自然语言与规格、安排检查顺序并解释证据。程序独立读取网表和配置，校验模型计划，决定哪些问题要拦截。宿主模式无需给脚本提供 API 密钥。ZIP 内有工具与四个离线样例，原生检查另需完整工程和本机 EDA。当前已用 Codex 做宿主流程试跑，WorkBuddy 客户端和独立 API 厂商复验待补。

## 不接模型也能核对工具结果

需要 Python 3.11 或更新版本。以下命令从空目录开始，使用 PowerShell。其他系统把虚拟环境中的解释器路径改为 `.venv/bin/python`。

```powershell
git clone https://github.com/billie257/MorningNewsReaderAgent.git
cd MorningNewsReaderAgent
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -m newsagent review --case B --out runs/b
& $py -m newsagent review --case A --previous runs/b/report.json --out runs/fixed
& $py -m newsagent review --case C --out runs/c
& $py -m newsagent review --case D --out runs/d
& $py -m unittest discover -v
```

| 案例 | 应看到的结论 | 返回码 |
| --- | --- | ---: |
| B 错配 | BLOCK，GPIO8 与 J3.5 所接 GPIO10 冲突 | 1 |
| A 恢复基线 | MATCH，上一条 GPIO_MISMATCH 消失，双网表无差异 | 0 |
| C 双片选彩屏 | BLOCK，CS_M 和 CS_S 需要两路，主板只引出一路 | 1 |
| D 供电资料不全 | REVIEW，J3.9 与 J3.1 共电源，须核实 PWR 条件 | 2 |

每次选新目录，打开其中的 `report.md` 和 `report.json`。1 和 2 是预期工程判定。工具异常返回 3，参数错误或无完整报告也视为无效。**默认回放已保存的网表和检查记录**，不连接模型、不编译、不启动 EDA、不生成制造文件。

## 从工程重新采集

已保存的单板文件夹工程可由嘉立创 EDA 专业版 CLI 在临时副本上打开。先按[原生环境说明](docs/native.md)确认工具可用，随后在仓库根目录执行。

```powershell
$board = "designs/R3/MorningNews-R3/MorningNews-R3.eprj3"
& $py -m newsagent review --case A --project $board --out runs/live
```

- [固件编译](docs/firmware.md)使用可信的 ESPHome 单文件配置。样例只验证编译和引脚，不含设备密码和取报服务。
- [完整构建与导出](docs/host.md#复验和导出)需要模型计划、原生检查、当次编译及明确的导出参数。文件只供人工复核。未核准库封装、工艺和实物前不能据此下单。
- [测试设计](docs/test-plan.md)给出 A–F 的条件、动作和判错边界。[立项预检](docs/preflight.md)单独存档。实物、Wi-Fi 自动取报和蓝牙手动传输为后续验证。

开源代码采用 [Apache-2.0](LICENSE)。第三方库件和厂商资料的权利归各自权利人。
