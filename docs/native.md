# 从本地工程采集原生证据

运行前先在嘉立创 EDA 专业版保存工程。此模块只读取磁盘上的文件，不包含编辑器中尚未保存的改动。原始网表可能包含工程标识、器件和供应商信息，请把输出留在本机。仓库已忽略 `runs/`。

## 仅采集原生证据

在仓库根目录、已安装依赖的 Python 3.11 及以上环境中运行以下示例。将工程路径替换为本地真实文件，每次选择新目录或空目录。若要一起检查目标屏幕与固件，请使用 [README 的 Agent 入口](../README.md)。

```python
from pathlib import Path
from newsagent.native import capture

checks = capture(Path("local/reader/reader.eprj3"), Path("runs/native-01"))
print(checks["schematic_drc"], checks["pcb_state"], checks["pcb_errors"], checks["ratlines"])
```

- 需要 `lceda-pro` 在 PATH 中可用。验证环境为 Windows 和嘉立创 EDA 专业版 4.1.148.7025a4ca。桥接服务未连接或版本不一致时停止。使用其他版本前请先按[预检记录](preflight.md)核对 CLI 和 API。
- 输入范围是文件夹型、单 PCB、单原理图、至少一页的工程。工程名应与索引文件主名相同，`sch/` 与 `pcb/` 和索引同级。不支持符号链接、目录联接、跨项目依赖和仅存于云端的文件。
- 创建临时副本，检查复制内容摘要，再以独立的无界面 OFFLINE 会话打开副本。核对工程名、原理图名、图页 UUID 集合和 PCB UUID。逐页等待文档就绪并检查原理图一致性，读取两份 JLCEDA JSON 网表、原理图 DRC、PCB DRC 和飞线。飞线列表有后续页时继续取数。
- 仅关闭本次创建的专用会话，复核副本和源文件的 SHA-256。结果保存在 `schematic.net`、`pcb.net` 和 `checks.json`。若执行异常，调用方应以本次失败为准。遇到无法确定会话归属或关闭状态的情况会保留临时副本，按错误中的路径核对 `lceda-pro session list`，不要关闭不相关的用户窗口。

## 制造文件的限制

Agent 提供 `export=True` 时可同时传入 `approve(checks, nets)` 回调。模块对本次原生网表按位号、脚号和网络名重比，调用 `newsagent.netlists.compare` 追踪主控与屏幕接口。主控和连接器默认位号为 `U1`、`J3`，可通过 `mcu` 和 `connector` 参数指定。回调需核对固件与目标模块，显式返回 `True` 才允许继续。原生检查和网表一致性要求不能由回调覆盖。拒绝时仍返回网表和带 `export_skipped` 标记的检查结果。读取失败或证据不完整时抛出异常。

直接调用底层函数且不提供回调时只检查 EDA 数据，不具备固件、目标屏幕与模型审核能力。正式验收通过 Agent 主入口进行。

- `bom.csv` 保留工具原始字节。校验时识别 UTF-16 或 UTF-8、制表符或逗号列分隔、单行多位号。核对每行数量、重复位号及 PCB 网表中允许加入 BOM 的位号集合。
- `plots.zip` 校验全部文件 CRC、非空和重名，核对板框、钻孔、顶底铜层与保存的 PCB 所启用内层。当前解析针对专业版的 `.epcb2` 图层记录与默认 Gerber 文件名。R3 四层设计还需 `.G1` 和 `.G2`。

以上检查不覆盖同号焊盘逐个导通、库封装适配、铜图几何、天线净空、丝印效果及整机上电。制造文件通过完整性校验仍需工程复核。

## 单独运行采集模块测试

```powershell
python -B -m unittest discover -s tests -p test_native.py -v
```

测试模拟 CLI 返回值，覆盖会话、源文件保护、异常拦截、审批回调及导出文件完整性，不启动客户端。原生实测需另备上述本地工程及专业版环境。
