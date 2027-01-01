# 从同一块阅读器到三次可核验的交付

2027-01-01 在 Windows 上使用 Codex（GPT-6）作宿主模型，Python 3.13、ESPHome 2026.12.3、嘉立创 EDA 专业版 4.1.148.7025a4ca。[第一愿代码](https://github.com/billie257/MorningNewsReaderAgent/tree/b515b3c)随后[修订光绘时间核对](https://github.com/billie257/MorningNewsReaderAgent/commit/b0c9f84)，第二、三愿使用修订版。本次是宿主规划与本地工具实测。尚未在 WorkBuddy 或另一家模型 API 中复测。

| 需求 | 模型输入和决策 | 对照结果 |
| --- | --- | --- |
| 1 建立黑白屏阅读器 | [请求](1/request.json) · [计划](1/plan.json) | [工程记录](1/state.json) · [测试固件](1/display.yaml) · [编译](1/build-check.json) · [59 个位号](1/library.csv) |
| 2 保留机械和外设，换四色屏 | [请求](2/request.json) · [计划](2/plan.json) | [原生同步](2/sync.json) · [工程记录](2/state.json) · [测试固件](2/display.yaml) · [编译](2/build-check.json) · [位号与网络](2/library.csv) |
| 3 保持器件和功能，比较 9 板采购 | [请求](3/request.json) · [计划](3/plan.json) | [工程记录](3/state.json) · [金额、缺价和库存](3/procurement/cost.md) · [逐行计算](3/procurement/comparison.csv) |

三次命令均返回 0。第一愿生成 V2 工程，第二愿在新目录断开 J3.9 旧电源，接到 U1.23。两次均完成原生复查及导出，双网表 231 个逻辑端点一致，原理图检查项、PCB DRC 失败项及飞线为 0。两份测试固件分别为 288672 字节、292544 字节，没有烧录。第三愿仅优化同料号采购，32 种可计价物料节省 3.7662 USD。缺价 4 种，缺货 3 种，整板总价仍未知。

## 怎样复查

1. 阅读每步的 request 和 plan，再看 state 中的 plan、model 和 mode。后两步的 parent_id 应分别等于前一个 state.json 文件的 SHA-256。第三步的 files 和 support 应与第二步完全一致。
2. 查看前两步的 checks、electrical 和 build。source_sha256 将实际工程和固件输入绑定到当次结果。两组原生会话均已关闭。光绘、BOM 和坐标文件只公开摘要，重新执行原生命令可在本机生成原件。公开的 [R4 完整工程](../../designs/R4/)来自一次独立同步，新增图元 ID 允许不同。
3. [黑白版](1/antenna.json)与[四色版](2/antenna.json)的天线投影无铜、无孔。右侧扩展区含安装孔，按标称非金属化孔扣除重合图形后，最小余量仅 0.0254 mm。两版均为 REVIEW。对照[严格格式和焊盘风险](../../designs/R4/)，不签核投产。
4. 从仓库根目录运行 `python -B -m unittest tests.test_wish_records -v`。测试重新计算请求和上版摘要、核对编译输入及检查记录，再用公开报价重算采购明细。它不会启动 EDA 或重跑模型。

## 本次执行命令

已按仓库相对路径整理。在 PowerShell 里使用安装依赖后的 Python。下面是历史记录，若要重新构建，先照[三次许愿教程](../../docs/wishes.md)逐步运行 `--describe`，让**实际使用的模型**为每次新输入生成自己的计划并据实填写模型版本。第二次起不能照搬历史计划，因为上版状态含时间及工程摘要。

```powershell
python -B -m newsagent wish '帮我设计一台 ESP32-S3 桌面晨报阅读器，7.5 英寸电子纸，电池、Type-C 充电、Wi-Fi 和蓝牙。' --plan runs/plan1.json --model "Codex (GPT-6)" --live --compile --export --out runs/proof1
python -B -m newsagent wish '换为7.5英寸彩色屏，保留USB、按键、板框和安装孔。' --previous runs/proof1 --plan runs/plan2.json --model "Codex (GPT-6)" --live --compile --export --out runs/proof2b
python -B -m newsagent wish '保留功能和型号，帮我降低采购成本，按9块主板比较。' --previous runs/proof2b --plan runs/plan3.json --model "Codex (GPT-6)" --out runs/proof3
```

## 调试中被拒绝的结果

- 建立 V2 工程时，客户端在关闭检查副本时删除了索引文件末尾的换行。逐字节校验因此失败。写出索引时改用客户端的原始格式，保留严格比较，另开目录重建。
- 第一次接续换屏时，同一个导出包未通过以秒为单位的时间戳完全一致检查，工具返回 3，未采纳该批文件。现在逐份验证导出头、版本和时间范围，同时复核实际几何。[边界用例](../../tests/test_rf.py)覆盖跨秒、超过允许范围、重复文件头和版本不符的情况。
