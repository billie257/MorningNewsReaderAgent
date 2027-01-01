# 晨报阅读器主板从 R1 到 R4

**建议对照 R3 与 [R4](R4/) 阅读。** R3 是黑白参考板。R4 是 Agent 同步改线后的四色版。各版均为设计评审资料，尚未完成打样、上电和整机验证。R1 含早期自绘符号和封装，**仅作历史对照，禁止用于生产**。

## 打开工程

下载或克隆完整仓库，在嘉立创 EDA 专业版中打开下表的工程入口。每版请保留整个工程目录，包括 `sch/`、`pcb/` 以及图页旁的 `.ecfg` 和 `.evar`。单独下载 `.eprj3` 会缺少图纸。历史评审使用的客户端版本为 `4.1.148.7025a4ca`。

| 版本 | 工程目录与入口 | 原理图 | PCB | 建议观察 |
| --- | --- | --- | --- | --- |
| R1 | [MorningNews / MorningNews-R1.eprj3](R1/MorningNews/MorningNews-R1.eprj3) | [四页图纸](R1/MorningNews/sch/Schematic1/) | [PCB1](R1/MorningNews/pcb/PCB1.epcb2) | 供电路径和整板分区 |
| R2 | [MorningNews-R2 / MorningNews-R2.eprj3](R2/MorningNews-R2/MorningNews-R2.eprj3) | [四页图纸](R2/MorningNews-R2/sch/MorningNews/) | [PCB1](R2/MorningNews-R2/pcb/PCB1.epcb2) | 库件来源、连接器及焊盘变化 |
| R3 | [MorningNews-R3 / MorningNews-R3.eprj3](R3/MorningNews-R3/MorningNews-R3.eprj3) | [四页图纸](R3/MorningNews-R3/sch/MorningNews/) | [PCB1](R3/MorningNews-R3/pcb/PCB1.epcb2) | 第 4 页的主控与屏幕接口、板顶天线区 |
| R4 | [Reader-Color / Reader-Color.eprj3](R4/Reader-Color/Reader-Color.eprj3) | [四页图纸](R4/Reader-Color/sch/MorningNews/) | [PCB1](R4/Reader-Color/pcb/PCB1.epcb2) | [第 4 页](R4/previews/page4.png)与[改线后的 PCB](R4/previews/board.png) |

## 直接看图

| 版本 | 原理图预览 | PCB 预览 |
| --- | --- | --- |
| R1 | [USB-C](R1/previews/sheet-1.png) · [充电](R1/previews/sheet-2.png) · [供电](R1/previews/sheet-3.png) · [主控与屏幕](R1/previews/sheet-4.png) | [历史原型](R1/previews/pcb.png) |
| R2 | [原理图与 PCB 五页 PDF](R2/previews/MorningNews-R2.pdf) | [库件版](R2/previews/pcb.png) |
| R3 | [原理图与 PCB 五页 PDF](R3/previews/MorningNews-R3.pdf) | [禁布区修订版](R3/previews/pcb.png) |

R1 到 R3 是立项前已经存在的阅读器设计，现按版本归档。提交日期是本次公开整理的时间。查看引脚、焊盘和尺寸请打开工程，预览只用于走读。

## R1 到 R2，逐位号追溯器件

R1 确定了 91.44 × 63.50 mm 四层主板和外接屏幕驱动板的方案。沿四页原理图可以依次查看 USB-C 输入、电池充电与电源路径、稳压及屏幕供电、ESP32-S3 主控与 J3 接口。早期自绘库件缺少与现货实物一一对应的依据，电路连通也不能保证零件装得上。

R2 沿用板框，按嘉立创 EDA 系统库的实际脚号和焊盘重新放置器件、调整布线。59 个位号中有 57 个带立创商城编号，TP1、TP2 使用系统库 0.5 mm 测试点。USB-C 插座 J1 从 USB4105-GF-A 换为 GT-USB-7010ASV（C2988369），解决原选型号库槽孔与手册推荐尺寸不符的问题。

对照 [R2 器件来源表](R2/review/library.csv) 和 [R3 器件来源表](R3/review/library.csv) 可以查到每个位号的型号、原库器件、符号、封装及网络。两份表内容相同。表中的原库 UUID 可通过工程内嵌库记录的 `META.source` 追溯。以 U1 为例，41 脚对应 9 个接地焊盘，因此全板 231 个符号引脚对应 239 个器件焊盘。另有 4 个板级安装孔。

## R2 到 R3，简化图纸并约束天线区

先并排打开两版第 4 页。R3 将无线主控、按键和屏幕接口分区，地符号和阻容靠近相应引脚，屏幕信号通过两端同名网络对应。该页异网交叉点从 16 处降至 0 处。

| 原理图指标 | R2 | R3 |
| --- | ---: | ---: |
| 四页功能框合计 | 6 | 17 |
| 异网正交导线内部交叉点 | 32 | 10 |
| GND 导线总长（图纸坐标单位） | 5,495 | 3,345 |

[逐页对比记录](R3/review/changes.json)包含统计口径及交叉点坐标。表中长度只衡量图纸上的连线。PCB 的 59 个器件实例、239 条焊盘网络记录、502 段走线、89 个过孔及 4 个安装孔保持一致，231 个符号引脚的网络分配也保持一致。

在 R3 的 PCB 顶边选中天线禁布区，可与[保存后回读的区域属性](R3/review/keepout.json)核对。区域尺寸为 48.768 × 7.620 mm，锁定并约束所有铜层的走线、铺铜、填充和内电层铜。U1 的 40 MHz 晶振及负载电容集成在模组内，主板没有外置晶振走线。

## 仍需验证的事项

- **文件兼容性。** R2、R3 的历史严格格式检查各报出 18 项错误，涉及 D102 的封装以及 TP1 与 TP2 共用的测试点封装。工程保留原库数据。打样前应在目标客户端复核钻孔、阻焊和钢网输出。
- **首件装配。** J1 需核对 0.80 mm 推荐板厚和插拔行程。J2 仍用 JST B3B-PH-K-S，库孔径 1.00 mm，手册推荐 0.70–0.80 mm，首件需试插、试焊并检查保持力。另需复核 L101 焊盘及 U2 盘中孔工艺。
- **天线与结构。** 禁布区右侧扩展范围与右上安装孔相交。历史光绘检查按标称孔径扣除后，内层 1 的最小余量仅 1 mil。天线下方仍有板材，需要核对钻孔公差、屏背板、电池、紧固件和支架位置，再实测 Wi-Fi 与蓝牙。
- **彩屏适配。** J3 接外部驱动板，不能直接连接裸屏排线。早期接口以 7.5 英寸黑白屏驱动板为参考。选定彩屏后，还需核对电压、峰值电流、线序和驱动时序，并实测刷新、休眠及续航。
