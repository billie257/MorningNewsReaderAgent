# 让自己的 AI 助手设计和审查电子纸硬件

## WorkBuddy 桌面端

1. 在本机备好 Python 3.11+。下载 [Skill ZIP](https://github.com/billie257/MorningNewsReaderAgent/raw/refs/heads/main/packages/morning-news-reader-agent.zip)。压缩包包括工具、依赖清单、R3 参考工程、R4 离线重放所需 PCB 和审查样例，不含密钥或客户端。如果安装过 0.1，请确认加载的是含 `wish` 子命令的新版本。
2. 在“专家·技能·连接器”打开“技能”，选择“添加技能 → 上传技能”，选中 ZIP，在已安装列表中确认。菜单以[腾讯官方指引](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)和客户端实际版本为准。若客户端无法导入，可解压至本地工作目录，在能运行 Python 的助手里指定读取其中的 SKILL.md。
3. 使用“这台电脑”环境启动新会话，选择该技能及自己要用的模型。首次运行允许在项目虚拟环境安装 `requirements.txt` 中的 PyYAML。主机需要有执行本地命令和写结果目录的能力。手机会话不会自动获得电脑的嘉立创 CLI。
4. 按[三次许愿](wishes.md)逐条发需求，在同一个会话保留上一次成功输出的目录。每次等待新报告再发下一条。若只想试用原先的审查功能，再看下方 A 至 D 案例。公开样例无需向脚本提供模型密钥。

开始三次许愿前可以先发送这段设置。

> 使用 morning-news-reader-agent 和你当前的模型，等我逐条许愿。每次先取得 --describe，根据实际需求写计划。前两次使用本机嘉立创 EDA 原生模式，在新目录完整构建、编译并导出复核资料。后一次用 --previous 接续上一次成功的目录，第三次只做采购优化。请给我工程和报告路径以及每次验证结论。原生操作失败请列明原因，别切换成离线回放。

若只想在没有嘉立创客户端的电脑上了解结果，把“使用本机嘉立创 EDA 原生模式，在新目录完整构建、编译并导出复核资料”改成“仅在新目录离线复现”。

> 用 morning-news-reader-agent 评估案例 C。保留原接口、线束、USB 和按键，能否直接换到目标彩屏？按 Skill 的流程自行读规格，先形成计划，再用离线快照检查。引用具体网络、针号和证据，区分厂家要求与示例接法。保存计划、工具报告和你的诊断。只用当前宿主模型。

> 用 morning-news-reader-agent 先检查 B，再以 A 作为修正配置，用 previous 对照两次结果。指出固件改动行、保留功能和消失的问题。每次换一个新目录，报告各自的工具返回码。不要更改设计、启用外部 API 或导出制造文件。

宿主已有模型足以做规划和解释。本项目默认不向任何模型 API 发送请求。宿主本身按其产品设置处理会话和选中的文件。需要保密的工程先在本机整理，避免让宿主读取原始日志和未经授权的输入。

## 不同助手共用的协议

在解压目录或仓库根目录中执行以下命令，示例使用已经装好 PyYAML 的 Python。模型名请填宿主显示的真实值，未提供版本时如实标注。下列 `runs` 下的文件是本次生成的，先创建父目录。

```powershell
New-Item -ItemType Directory -Force runs
python -m newsagent prepare --case C
```

**第一次模型判断**　让助手直接看 prepare 的输出。它只展示任务、规格摘要、接口信号和受限的输出格式。助手将计划写为 `runs/c-plan.json`。模型不能指定可执行代码、文件路径或省略检查。程序将片选、别名和供电推断与输入复核表交叉检查。复核表由提供工程的人按手册填写，不能充当独立测试的模型答案。

```powershell
python -m newsagent review --case C --plan runs/c-plan.json --model "实际模型与版本" --out runs/c1
$LASTEXITCODE
```

**第二次模型判断**　让助手读新生成的 `question.json` 和 `report.json`，依据真实位置解释问题并写 `runs/c-answer.json`。执行下列命令，程序核对判定、问题码集合和至少一个位置引用，单独保存 `diagnosis.json`。这只能保证引用形式对齐，工程建议仍需人审核。报告中的模型名是宿主声明值。

```powershell
python -m newsagent explain --run runs/c1 --answer runs/c-answer.json
```

计划由任务、接口和规格摘要绑定。修改其中任何一项应再次执行 prepare。板卡和固件由审查程序每次单独读取并记录摘要。输出目录禁止复用。主报告里的 `command` 记录参数，发布前核对路径、用户名和自定义任务文本。

## 复验和导出

完整安装按[固件说明](firmware.md)和[嘉立创说明](native.md)准备。这里用可信的公开工程，输出目录是示例。B 与 A 只改一行固件，任务、接口和规格相同，所以可以复用同一份宿主计划。使用模型先读 `python -m newsagent prepare --case B`，写 `runs/host-plan.json`。在根目录运行下列命令。

```powershell
$board = "designs/R3/MorningNews-R3/MorningNews-R3.eprj3"
$model = "实际模型与版本"
python -m newsagent review --case B --project $board --plan runs/host-plan.json --model $model --compile --export --out runs/gate-b
python -m newsagent review --case A --project $board --plan runs/host-plan.json --model $model --compile --export --previous runs/gate-b/report.json --out runs/gate-a
```

B 应阻止导出，A 的 `delta.resolved` 应包含 GPIO_MISMATCH。两次分别读 question 并完成 explain。仅当当次编译成功、计划与复核表一致、原生检查和网表合格、固件与接口相符时，才可生成 `eda/bom.csv` 和 `eda/plots.zip`。快照无法导出。复验按问题码和位置对照，需结合输入摘要判断变化原因。执行失败请查看 `error.json`，中断时不能使用残留文件。原始制造文件留在本机。

## 换自己的工程

对 prepare 和 review 同时去掉 `--case`，传入同一组 `--task`、`--panel`、`--harness`、`--firmware`，后者还需指定 `--project` 或 `--snapshot`。默认检查流程适用于直接连接的一组 SPI、一个显示器和 IOx 或 GPIOx 命名的 MCU。多板、跨电平转换器追线、任意 C++、双片选驱动的完整时序暂不支持。

| 文件 | 如何准备 |
| --- | --- |
| [线束](../examples/r3/harness.json) | 指定位号、图页、针号到信号名、供电和地。可用 protected_gpio_nets 锁定已确认的 USB 和按键等网络。检查仅覆盖所列 GPIO 的网络名，不等同于功能测试。 |
| [屏幕](../examples/r3/panels/) | 填写具体型号、手册来源和规格摘要，另填独立片选清单与电源条件。证据不足用 unknown。示例 GPIO 仅供提示。 |
| [固件](../examples/r3/firmware/) | 使用无密码的单文件 ESPHome YAML 和明确的 GPIO 字面量。仅对可信代码使用 --compile。 |
| 快照 | 两份 JLCEDA JSON 网表 schematic.net、pcb.net 及 checks.json。来源由提供者负责，不能作为当次原生检查。 |

## 可选的 API 适配器

只有显式传 `--provider deepseek` 或 `--provider openai` 以及 `--model` 才会直连对应服务，不能与 `--plan` 同用。凭据仅从本机环境变量 DEEPSEEK_API_KEY 或 OPENAI_API_KEY 读取，切勿写入仓库或对话。需要支持 JSON 对象响应的模型。一次完整运行会尝试两次请求，可能计费。第一次发送任务、规格和针脚，第二次发送任务、判定、GPIO 路径、问题摘要及位置。请只使用允许对外发送的数据。失败时不会降级冒充成功。该分支当前仅做模拟测试。
