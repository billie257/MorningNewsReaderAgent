# BLOCK · Waveshare 7.5inch e-Paper Module (E) 1024×600

换成这款彩色模块，保留既有接口、线束、USB 和按键。能否直接连接，修改建议是什么？

图页 04 MCU and EPD（线束表指定） · morning.yaml · 离线快照 · 2026-12-31

检查顺序 selects → wiring → power
模型参与方式 host · Codex (GPT-6)
固件编译 未执行 · BOM 和 Gerber 未请求

## 核对结果

59 个位号，231 个逻辑端点，198 个已接，44 个网络，0 处差异。
原理图检查项 0，PCB 检查 passed，失败项 0，飞线 0。
独立片选需要 2 路，板上可用 1 路。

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

- **MISSING_CS** · block · J3.5
  需要 2 路独立片选（CS_M, CS_S），实际 1 路。保留接口时选单片选模块，或另行设计独立片选通路并复核线束。仅改 GPIO 编号无法增加连接。
- **EXAMPLE_PIN** · info · U1
  示例 CS_S 用 GPIO9，本板连接 EPD_MOSI。示例选脚可重映射，需保留原网络功能。
- **POWER_UNVERIFIED** · review · J3.9
  PWR 网络 EPD_3V3，未确认驱动板电源时序。补充驱动板版次、PWR 与 VCC 上电条件及电平要求。

模块资料　https://docs.waveshare.net/7.5inch_e-Paper_E/ESP32/

快照仅回放既有记录。检查范围限于所给接口、固件配置及所列电气检查。未实测屏幕、时序、射频或整机，导出文件仅供复核。
