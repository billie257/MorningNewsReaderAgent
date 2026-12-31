# 立项阶段的嘉立创 EDA CLI 预检

**日期**　2026 年 12 月 31 日，北京时间

**环境**　Windows x64，嘉立创 EDA 专业版 4.1.148.7025a4ca，CLI 与编辑器桥接版本一致

**对象**　已有 MorningNews R3 阅读器工程的临时副本，4 页原理图和 1 块四层板

[查看脱敏数据摘要](../evidence/cli-preflight.json) · [对照计划中的 Agent 测试](test-plan.md)

## 预检回答了什么

在当前安装版本上，能从同一工程中取得两份网表、运行原生检查、查询飞线并生成可解析的物料与光绘文件。由此可以设计后续的自动验收条件。这是使用现有工具完成的 CLI 预检，没有执行参赛 Agent，也没有开展模型厂商实测。

## 环境与操作

以下命令用于确认当前客户端和接口。打开桌面专业版后运行，先检查连接与版本。若未连接，不对工程执行读写。

```powershell
lceda-pro --help
lceda-pro doctor
lceda-pro mode query
lceda-pro session list
lceda-pro doc api --search getNetlistFile
lceda-pro doc api --class-name PCB_Drc --method-name checkDetailed
lceda-pro doc api --class-name PCB_ManufactureData --method-name getBomFile
lceda-pro doc api --class-name PCB_ManufactureData --method-name getGerberFile
```

首次探测命令成功返回，连接状态为 false。后续复查确认为已连接且版本匹配。默认模式为 HALF_OFFLINE。打开副本前确认没有冲突会话，使用专用无界面 OFFLINE 会话，核对了项目、四个图页和 PCB 身份。没有切换全局模式。

按本机安装版帮助使用 `open`、`invoke` 和 `session close`。读取前等待文档就绪和原理图一致。每步分别检查退出状态、CLI 外层结果、业务返回值和导出内容。仅关闭本次创建的临时会话，复查已结束。原目录和临时副本各 8 个工程文件的 SHA-256 与建立副本前一致。

## 结果

| 检查 | 取数依据 | 实测结果 |
| --- | --- | --- |
| 原理图 | SCH_Drc.check、SCH_ManufactureData.getNetlistFile | 原生检查 0 项，网表 59 个位号 |
| PCB | PCB_Drc.checkDetailed、PCB_Document.getRatlines、PCB_ManufactureData.getNetlistFile | DRC 通过，失败项 0，飞线 0，网表 59 个位号 |
| 双网表 | 按位号与引脚号配对，先核对键集合，再比对网络名 | 231 个逻辑引脚中 198 个接入 44 个网络、33 个网络名为空，差异 0 |
| 物料 | PCB_ManufactureData.getBomFile | 39 条物料记录、55 件。C101、C102 为不贴装项，TP1、TP2 为测试点 |
| 光绘 | PCB_ManufactureData.getGerberFile | ZIP 共 18 项，CRC 检查通过，无空文件，包含 4 个铜层、板框和 3 个钻孔文件 |

### 对后续开发有用的两个发现

- 原理图和 PCB 网表都显示 J3.5 为 EPD_CS_N，J3.1 与 J3.9 共用 EPD_3V3。两份网表一致并不回答能否接入双片选屏幕。该问题需要把工程连接与目标模块要求一起核对。
- 本次按 CSV 导出的 BOM 实际为带字节序标记的 UTF-16LE 文本，列由制表符分隔。位号单元格内还含逗号。读取时需先识别编码和列分隔符，再核对数量和位号集合。

## 限制

本次按逻辑引脚对照网表，不能据此推断每个同号焊盘都已单独核验。光绘检查只覆盖包完整性与关键文件存在性，不构成制板放行。原型既有严格格式检查还报告过 D102 和测试点库封装的字段兼容问题，需另行复核。

没有在本次预检中运行固件编译、实物点亮、联网更新、模型诊断或换屏后复验。公开摘要仅保留事实和本机产物校验值。原始工程、网表、制造文件、会话标识及个人路径未随本次材料上传。输出文件可能带动态字段，复现时应比较工程事实，不能强求不同运行生成的文件字节完全相同。
