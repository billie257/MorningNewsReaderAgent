# MATCH · Waveshare 7.5inch e-Paper HAT V2 + Driver HAT Rev2.3

保持原屏、线束、USB 和按键，检查固件与电路的屏幕接口是否一致。

图页 04 MCU and EPD（线束表指定） · morning.yaml · 原生检查 · MorningNews-R3

检查顺序 wiring → selects → power
模型参与方式 host · Codex (GPT-6)
固件编译 compiled · BOM 和 Gerber 已导出供复核

## 核对结果

59 个位号，231 个逻辑端点，198 个已接，44 个网络，0 处差异。
原理图检查项 0，PCB 检查 passed，失败项 0，飞线 0。
独立片选需要 1 路，板上可用 1 路。

| 信号 | 原理图路径 | 主板 | 固件 | 配置行 |
|---|---|---|---|---|
| clk | U1.7 → EPD_CLK → J3.4 | GPIO7 | GPIO7 | 18 |
| mosi | U1.17 → EPD_MOSI → J3.3 | GPIO9 | GPIO9 | 19 |
| cs | U1.18 → EPD_CS_N → J3.5 | GPIO10 | GPIO10 | 25 |
| dc | U1.19 → EPD_DC → J3.6 | GPIO11 | GPIO11 | 26 |
| rst | U1.20 → EPD_RST_N → J3.7 | GPIO12 | GPIO12 | 27 |
| busy | U1.21 → EPD_BUSY_N → J3.8 | GPIO13 | GPIO13 | 29 |

保留网络要求　GPIO19 → USB_DM、GPIO20 → USB_DP、GPIO4 → WAKE_N、GPIO0 → BOOT_N

## 问题与复验建议

本次检查范围内未见冲突。

## 与上次报告对比

- 消失　GPIO_MISMATCH @ U1.18 → EPD_CS_N → J3.5
- 保留　无
- 新增　无
- 摘要有变化的文件　checks.json、firmware、pcb.net、schematic.net

模块资料　https://docs.waveshare.net/7.5inch_e-Paper_HAT/

快照仅回放既有记录。检查范围限于所给接口、固件配置及所列电气检查。未实测屏幕、时序、射频或整机，导出文件仅供复核。
