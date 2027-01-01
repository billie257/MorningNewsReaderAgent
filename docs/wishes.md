# 三次许愿，核验同一台阅读器的三次变化

这份教程面向评委和首次试用者。可以在支持本地工具的 AI 助手里调用 `morning-news-reader-agent`，按下方顺序逐条说出引号里的要求。也可以在终端直接运行，独立核对工具结果。

工具支持本仓库的 ESP32-S3 阅读器、指定四色屏和同料号采购比较。第一愿复用已完成布局布线的 R3 参考设计。任意产品设计、从空白板自动布局、整机取报和实物点亮均超出本演示范围。

## 在 WorkBuddy 里逐次试

先按[桌面助手安装说明](host.md)导入 ZIP。用同一个本机会话，分三条发送。第一、二次需兼容的嘉立创客户端和 ESPHome。只想做离线演示时，把“调用本机嘉立创 EDA，编译并导出复核资料”换成“仅在新目录离线复现”。

**第一愿**

> 调用 morning-news-reader-agent，使用你当前的模型，帮我设计一台 ESP32-S3 桌面晨报阅读器，7.5 英寸黑白电子纸，电池、Type-C 充电、Wi-Fi 和蓝牙。调用本机嘉立创 EDA，编译并导出复核资料。保存计划和完整工程，告诉我输出目录。

打开报告。原生构建要能看到 `mode: native` 对应的运行记录，以及屏幕测试固件的编译摘要。此时保留完整目录，避免手动编辑其中的上版文件。

**第二愿**

> 以上一愿成功的输出为基准，换成 7.5 英寸彩色电子纸。保留 USB、按键、板框和安装孔。调用本机嘉立创 EDA，编译并导出复核资料。列出实际改动的针脚和走线，给我新工程路径。

从前后两页图上各找一次 J3.9。要能解释为何原板不能直接并接 GPIO21，并检查原生模式下的 `sync.json`。

**第三愿**

> 沿用上一次的四色版，保留所有功能、尺寸和器件型号。按 9 块主板帮我降低采购成本，列明多买数量、节省金额、缺货和未报价项，验证工程没有改变。

看 `procurement/comparison.csv`，任选一行用实际数量乘单价复算。前后两份 `state.json` 的 `files` 和 `support` 应完全相同。展开[本次三愿的实际记录](../evidence/v0.2/)进行对照。

还想检验 Agent 遇到矛盾需求的表现，可以从第一愿另开分支，要求“保持主板不变，直接换成需要两路独立片选的六色屏”。预期得到接口不兼容的说明，不能得到声称可以直连的工程。

## 先离线走完三步

使用完整源码仓库、Python 3.11 或更新版本。以下命令在仓库根目录运行，适用于 PowerShell。每次选择新输出目录。`--previous` 指向上次运行的**目录**，其中应保留 `state.json` 和完整工程。每步完成后先读 `report.md`，再对照 `state.json` 核验输入和结果。

```powershell
python -m pip install -r requirements.txt
python -m newsagent wish '帮我设计一台 ESP32-S3 桌面晨报阅读器，7.5 英寸电子纸，电池、Type-C 充电、Wi-Fi 和蓝牙。' --out runs/w1
python -m newsagent wish '换为7.5英寸彩色屏，保留USB、按键、板框和安装孔。' --previous runs/w1 --out runs/w2
python -m newsagent wish '保留功能和型号，帮我降低采购成本，按9块主板比较。' --previous runs/w2 --out runs/w3
```

默认离线流程复用已保存的工程与检查资料。第二愿使用已同步的 [R4 彩屏板](../designs/R4/Reader-Color/) 重放校验。**离线结果不能证明本次执行了 EDA 改线、原生 DRC、编译或制造文件导出。**

### 第一愿　确认原屏基准

打开 `runs/w1/Reader-Mono/Reader-Mono.eprj3`，连同同目录的 `sch/`、`pcb/` 一起保留。查看第 4 页 MCU 和屏幕接口，核对 U1.18（GPIO10）经 EPD_CS_N 到 J3.5。GPIO14 控制主板的屏幕供电开关，J3.1 和 J3.9 同接 EPD_3V3。固件使用黑白屏驱动 `7.50inv2`。

### 第二愿　核对只改了哪两个端点

打开 `runs/w2/Reader-Color/Reader-Color.eprj3`，在第 4 页和 PCB 分别高亮 EPD_PWR，对照[原理图预览](../designs/R4/previews/page4.png)和[PCB 预览](../designs/R4/previews/board.png)。

| 核验项 | 第一愿 | 第二愿 |
| --- | --- | --- |
| J3.9 屏端 PWR | EPD_3V3 | EPD_PWR |
| U1.23 / GPIO21 | 未连接 | EPD_PWR |
| J3.1 屏端 VCC | EPD_3V3 | 仍为 EPD_3V3 |
| 屏幕驱动 | 黑白 V2 | 微雪 31123，`Waveshare-7.5in-H`，800 × 480 黑白黄红 |

核对 59 个位号未换料、USB 的 GPIO19/20、按键的 GPIO0/4、六条屏幕信号、板框和安装孔均保持原设计。**禁止把 GPIO21 并接到原版 R3 的 J3.9，该脚仍是电源。** 上电前按[接线与首件实测清单](display.md)确认线束和驱动板版次。

### 第三愿　手算一行采购差额

打开 `runs/w3/procurement/cost.md` 和同目录的 `comparison.csv`。以随附报价快照中的 J3 为例，9 件 × 0.3911 USD 为 3.5199 USD，10 件 × 0.3086 USD 为 3.0860 USD。多买 1 件可节省 0.4339 USD，装配用量仍为每板 1 件。

9 块板可计价部分应从 115.4472 降到 111.6810 USD，节省 3.7662 USD。结果为 `PARTIAL`，39 种料中有 32 种参与比较。缺价和缺货项不能按零元计算，也不能把节省比例外推到整机。程序不替料、不下单。未指定数量时默认 1 块，可用 `--quantity` 指定批量，用 `--quotes` 导入[自己的报价](cost.md#导入自己的报价)。

## 用嘉立创 EDA 重新验证前两愿

按[原生环境说明](native.md)准备嘉立创 EDA 专业版 4.1.148，确认 `lceda-pro` 可用。只编译已核实的配置，首次安装工具链可能联网。另选新目录，避免混用离线记录。

下方的 `--live` 会重新执行检查，第二愿在独立副本完成同步、切断旧支路、绘制新走线、重铺和保存。`--compile` 重新编译屏幕测试程序。如需同时演示导出，按下一节提供模型计划，再加 `--export`。没有安装 ESPHome 时可省略编译和导出，单独复验电路。

```powershell
python -m pip install "esphome==2026.12.3"
python -m newsagent wish '帮我设计一台 ESP32-S3 桌面晨报阅读器，7.5 英寸电子纸，电池、Type-C 充电、Wi-Fi 和蓝牙。' --live --compile --out runs/live1
python -m newsagent wish '换为7.5英寸彩色屏，保留USB、按键、板框和安装孔。' --previous runs/live1 --live --compile --out runs/live2
```

第二条命令在新工程副本中断开原 J3.9 电源支路，将 J3.9 和 U1.23 接入 EPD_PWR，重铺铜、保存并重新打开复查。网表、检查结果、原生图和可选生产文件在输出目录的 `eda/` 内。

## 用自己的模型规划与导出

安装 [Skill](../packages/morning-news-reader-agent.zip) 后，建议打开桌面端的本机工作目录，让宿主助手执行以下流程，无需另填 API 密钥。

1. 在实际许愿命令中用 `--describe` 替换输出参数，保留原话、上版目录和数量。宿主核对可用方案，生成包含 request_id、action、locks、quantity、reason、unresolved 的 JSON。首版用 mono，第二愿用 color，第三愿用 cost。模型须解释动作依据，不能满足的要求写进 unresolved 数组，非空时停止生成。
2. 宿主把上一步结果保存成单独的 UTF-8 文件。将 `--plan 计划文件路径 --model "宿主实际模型及版本"` 追加到原始命令，显式要求导出时才同时加 `--live --compile --export`。每次选新的输出目录，切换版本后重新生成计划。Windows 本地构建如出现 ESP-IDF 检索上级 Git 目录的问题，可只在本次 PowerShell 使用 `$env:GIT_CEILING_DIRECTORIES="$HOME\AppData"`。
3. 结果文件不能只看是否存在。检查本次退出码为 0、state.json 中 complete 为 true 并核对 mode。若为采购阶段，查阅已报价范围与多买的余量。不要公开本机原始日志和密钥。

| 查看文件 | 通过条件 |
| --- | --- |
| `schematic.net`、`pcb.net`、`checks.json` | 同版原理图与 PCB 的 231 个逻辑端点对应一致，原理图检查项、PCB 错误和飞线均为 0 |
| `build-check.json`、`display.yaml` | 当次编译成功，输入摘要对应本版配置，彩屏版另有 GPIO21 使能 |
| `sheets.zip`、`board.png` | 四页原理图齐全，屏幕支路与对应 PCB 版本一致 |
| 显式导出时的 `bom.csv`、`placement.csv`、`plots.zip` | 核对位号、贴片坐标、Gerber 铜层、板框和钻孔，仅供人工复核 |

若上一步未完成、前序目录不匹配、CLI 不可用或编译失败，先解决对应问题，再换新目录重跑。遇到超时先确认专用会话是否结束。缺少本次证据的步骤应标为未验证，不能用其他目录中的旧结果补齐。
