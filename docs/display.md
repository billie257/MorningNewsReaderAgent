# 原屏与四色屏的接线和验证固件

两种配置都从 [R3 公开固件样例](../examples/r3/firmware/morning.yaml) 生成。第一种保留黑白屏，补上 GPIO14 控制的负载开关。第二种使用微雪 **7.5inch e-Paper HAT (H)，SKU 31123**，分辨率 800 × 480，带驱动板，支持黑、白、黄、红。屏幕规格见[微雪产品资料](https://docs.waveshare.net/7.5inch_e-Paper_HAT_H/)。

**四色样例只用于 J3.9 已改为独立 PWR 的主板。** 原板 J3.9 与 J3.1 同接受控 3.3 V。不得把 GPIO21 并到这个电源网上。直接用原版 R3 快照审查四色样例，应报告 `POWER_CONTROL`，位置为 J3.9。

## 为什么将 PWR 单独接出

[微雪 H 型 ESP32 接线表](https://docs.waveshare.net/7.5inch_e-Paper_HAT_H/User-Guide-ESP32/) 把 VCC 接 3.3 V，PWR 接 IO33。IO33 是示例开发板上的选择。[通用 Driver HAT Rev2.3 说明](https://www.waveshare.com/wiki/E-Paper_Driver_HAT) 还允许将 PWR 接 3.3 V。本项目选择单独控制，便于分开观察主板负载开关和屏端使能。现有资料不能说明所有 H 型模组都需要独立 GPIO。

J3 保留 [R3 物料表中的 JST BM09B-GHS-TBT](../designs/R3/review/library.csv)，主板侧为 1.25 mm 间距 GH 九针顶插，配对壳体参考 [JST GH 系列图纸](https://www.jst-mfg.com/product/pdf/eng/eGH.pdf) 的 GHR-09V-S。J3 的 10、11 为固定焊片。屏端按实际驱动板的接口丝印和手册核实。下表的 P2 编号只适用于[微雪通用 Rev2.3 原理图](https://files.waveshare.com/upload/8/8e/E-Paper_Driver_HAT.pdf) 所示接口。H 型套件实物的版次和插头朝向仍待核实。

| J3 | 屏端信号 | 参考 P2 | 微雪 ESP32 示例 | 本项目 ESP32-S3 |
|---|---|---|---|---|
| 1 | VCC | 1 | 3.3 V | U4 受控输出 EPD_3V3 |
| 2 | GND | 2 | GND | GND |
| 3 | DIN | 3 | IO14 | U1.17 / GPIO9，MOSI |
| 4 | CLK | 4 | IO13 | U1.7 / GPIO7 |
| 5 | CS | 5 | IO15 | U1.18 / GPIO10，低有效 |
| 6 | DC | 6 | IO27 | U1.19 / GPIO11 |
| 7 | RST | 7 | IO26 | U1.20 / GPIO12，低有效 |
| 8 | BUSY | 8 | IO25 | U1.21 / GPIO13，输入，低为忙 |
| 9 | PWR | 9 | IO33 | 原版同 J3.1，独立控制版为 U1.23 / GPIO21 |

## 生成并复核

在源码仓库根目录执行以下命令。生成只用 Python 3.11+ 和 PyYAML，每次使用新的目录。

```powershell
python -m pip install "PyYAML>=6,<7"
python -c "from pathlib import Path as P; from newsagent.display import baseline; print(baseline(P('examples/r3/firmware/morning.yaml'), P('runs/mono')))"
python -c "from pathlib import Path as P; from newsagent.display import adapt; print(adapt(P('examples/r3/firmware/morning.yaml'), P('runs/color'), pwr_gpio=21))"
python -m unittest -v tests.test_display
```

每版输出 `display.yaml`、`panel.json`、`harness.json`。两种方案中 J3 各针的信号名称保持不变，线束定义相同。供电约束保存在模块资料中。脚本拒绝把任意应用固件、外部依赖或网络凭据带进生成结果。USB 的 GPIO19/20 和按键的 GPIO0/4 保留给原有电路。

如需编译，使用已安装 ESPHome 的环境。首次安装可能下载 ESP-IDF 工具链。以下操作仅编译，未包含烧录。

```powershell
python -m pip install "esphome==2026.12.3"
python -c "from pathlib import Path as P; from newsagent.firmware import compile_firmware; print(compile_firmware(P('runs/mono/display.yaml'), P('runs/mono')))"
python -c "from pathlib import Path as P; from newsagent.firmware import compile_firmware; print(compile_firmware(P('runs/color/display.yaml'), P('runs/color')))"
```

两版 `build-check.json` 的 `source_sha256` 应各自匹配生成步骤中对应 YAML 的 `firmware_sha256`。编译记录中的 `firmware_sha256` 指向二进制文件。黑白样例保留原平台 `waveshare_epaper` 的 `7.50inv2`，此平台在上述 ESPHome 版本会提示弃用。四色样例使用 [ESPHome 内置 epaper_spi](https://esphome.io/components/display/epaper_spi/) 的 `Waveshare-7.5in-H`，对应 JD79660，采用 SPI 模式 0、4 MHz，BUSY 配置反相。四个像素占一字节，整帧为 96,000 字节，编码见[微雪 H 驱动](https://github.com/waveshareteam/e-Paper/blob/master/E-paper_Separate_Program/7in5_e-Paper_H/ESP32/EPD_7in5h.h)。

## 首件实测清单

1. 断开电池、USB 和线束两端。确认驱动板型号、插座第一针和四线 SPI 设置。用万用表核对每根线的两个端点及与其他芯线的绝缘，填入[线束实测表](../examples/wishes/display/continuity.csv)。不能只看导线颜色或插头外形。检查改线版 J3.9 已与 J3.1 分离，J3.9 只通 U1.23，J3.1 仍由主板开关供电。
2. 屏端供电与逻辑电平都用 3.3 V。核对 GPIO14 高电平使能 U4 的 EPD_EN。四色版待主板电源启动后再拉高 GPIO21。样例通过两个 `power_supply` 的启动优先级 1200、1100 控制顺序，各留 30 ms 余量，早于优先级 1000 的 SPI 初始化。30 ms 是待实测的设计值，实际应检查两级波形、上电稳定时间和掉电反灌。
3. 启动后延时 1 秒，仅请求一次全屏刷新。检查外框和左上角定位块，原屏应显示黑白两栏，四色屏从左到右应为黑、白、黄、红。记录 BUSY 由低恢复高的时间及照片。H 型全刷标称约 22 秒，不能仅凭固定延时认定成功。长时间无响应时先断电排查供电、线序和驱动板版次，避免反复复位触发刷新。
4. 该固件只用于上电和图案测试，运行期间保持两个外部使能有效。未实现整机休眠断电、联网、蓝牙或晨报解码。编译成功不能证明实物点亮、线束导通、模组兼容性或电池续航。
