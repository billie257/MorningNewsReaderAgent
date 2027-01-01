# 电子纸接口固件样例

[正常配置](../examples/r3/firmware/morning.yaml) 和 [故意错配](../examples/r3/firmware/cs8.yaml) 提取了阅读器 R3 的 ESP32-S3、PSRAM、SPI 与黑白屏配置。两份样例仅第 25 行不同。A 的 CS 指向 GPIO10，B 改为 GPIO8。两份都应能生成固件，但只有 A 的片选与 R3 主板走线相符。固件编译器并不知道电路板上的实际连线。

样例仅用于编译。没有 Wi-Fi 或蓝牙凭据、刷屏内容、受控电源启动及休眠流程，不要烧录到硬件。这里没有验证实物、通信或彩屏驱动。

## 读取 GPIO

在仓库根目录运行。静态检查仅需 Python 和 PyYAML，无需安装 ESPHome。

```powershell
python -m pip install "PyYAML>=6,<7"
python -c "from pathlib import Path; from newsagent.firmware import read_pins; print(read_pins(Path('examples/r3/firmware/morning.yaml')))"
```

| 含义 | 返回键 | A 的 GPIO | B 的 GPIO | 行号 |
| --- | --- | ---: | ---: | ---: |
| 时钟 | clk | 7 | 7 | 18 |
| 数据 | mosi | 9 | 9 | 19 |
| 片选 | cs | 10 | 8 | 25 |
| 命令选择 | dc | 11 | 11 | 26 |
| 复位 | rst | 12 | 12 | 27 |
| 忙信号 | busy | 13 | 13 | 29 |

工具读取 YAML 节点位置，行号从 1 开始。支持单个 SPI 总线和单个显示器，使用 GPIO 数字或 GPIO 前缀，也支持引脚映射的 `number` 字段。不会执行配置代码，或读取 `!secret` 和 `!include` 指向的文件。多实例、重复键、引脚表达式或分包配置需要先整理为无歧义的字面量输入。未声明的信号不返回，交给上层按屏幕要求判定。结果不涵盖控制极性、供电时序、复用限制或 C++ 代码动态配置。

## 单独验证固件编译

仅编译自己核实过的可信单文件样例。ESPHome 的构建过程可运行自定义代码，首次安装工具链与依赖可能联网。编译器复制单个 YAML 到新的工作目录，不复制其他文件。该目录仅隔离构建产物，不是安全沙箱。请勿使用真实密码或密钥。

```powershell
python -m pip install "esphome==2026.12.3"
python -c "from pathlib import Path; from newsagent.firmware import compile_firmware; print(compile_firmware(Path('examples/r3/firmware/morning.yaml'),Path('runs/firmware-a')))"
python -c "from pathlib import Path; from newsagent.firmware import compile_firmware; print(compile_firmware(Path('examples/r3/firmware/cs8.yaml'),Path('runs/firmware-b')))"
```

使用安装 ESPHome 的 Python 解释器。推荐 Windows 环境使用较短的项目与输出路径。每次使用新的输出目录，已有编译目录会被拒绝，防止旧产物被误当作本次输出。只调用 `esphome compile`，不会调用烧录命令。

编译成功需同时满足进程返回 0 且生成唯一非空的 `firmware.factory.bin`。输出目录中的 `build-check.json` 记录工具版本、输入和产物 SHA-256、大小及未做实物验证的标记。失败时请在本地检查 `compile.log`。不要上传日志、构建目录或固件镜像。换行格式、工具链与构建环境可能造成哈希变化。
