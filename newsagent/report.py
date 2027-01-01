"""Reproducible JSON record, issue delta and human-readable review."""
import json
from collections import Counter
from pathlib import Path

from .model_api import _object


def read(path):
    return _object(Path(path).read_text(encoding="utf-8-sig"))


def write(path, obj):
    with Path(path).open("x", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def delta(old, current):
    def keys(r):
        if (r.get("schema") != 1 or r.get("verdict") not in ("MATCH", "BLOCK", "REVIEW")
                or not isinstance(r.get("findings"), list)):
            raise ValueError("复验需提供有效的上一次报告")
        return Counter(f"{x['code']} @ {x['location']}" for x in r["findings"])
    a, b = keys(old), keys(current)
    return dict(resolved=list((a-b).elements()), remaining=list((a & b).elements()),
                new=list((b-a).elements()), changed_inputs=sorted(
                    k for k in old["sha256"].keys() | current["sha256"].keys()
                    if old["sha256"].get(k) != current["sha256"].get(k)))


def markdown(r):
    def gpio(n):
        return "未识别" if n is None else f"GPIO{n}"
    n, c, export = r["netlist"], r["checks"], r["export"]
    model = r["model"]
    lines = [
        f"# {r['verdict']} · {r['panel']}", "", r["task"], "",
        f"图页 {r['sheet']}（线束表指定） · {r['firmware']} · {r['source']}",
        f"\n检查顺序 {' → '.join(r['steps'])}  ",
        f"模型参与方式 {model['mode']} · {model.get('name', '未调用')}  ",
        f"固件编译 {r['build']['status']} · BOM 和 Gerber {export['status']}", "",
        "## 核对结果", "",
        f"{n['refs']} 个位号，{n['pins']} 个逻辑端点，{n['connected']} 个已接，"
        f"{n['nets']} 个网络，{len(n['differences'])} 处差异。  ",
        f"原理图检查项 {c['schematic_drc']}，PCB 检查 {c['pcb_state']}，"
        f"失败项 {c['pcb_errors']}，飞线 {c['ratlines']}。  ",
        f"独立片选需要 {r['selects']['required']} 路，板上可用 {r['selects']['available']} 路。", "",
        "| 信号 | 原理图路径 | 主板 | 固件 | 配置行 |", "|---|---|---|---|---|",
    ]
    for t in r["trace"]:
        lines.append(f"| {t['signal']} | {t['path']} | {gpio(t['board_gpio'])} | "
                     f"{gpio(t['firmware_gpio'])} | {t['line'] or '—'} |")
    if r["protected_gpio_nets"]:
        lines.extend(["", "保留网络要求　" + "、".join(
            f"GPIO{pin} → {net}" for pin, net in r["protected_gpio_nets"].items())])
    lines.extend(["", "## 问题与复验建议", ""])
    for item in r["findings"]:
        lines.append(f"- **{item['code']}** · {item['level']} · {item['location']}  \n"
                     f"  {item['evidence']}。{item['fix']}")
    if not r["findings"]:
        lines.append("本次检查范围内未见冲突。")
    if "delta" in r:
        lines.extend(["", "## 与上次报告对比", ""])
        for key, label in (("resolved", "消失"), ("remaining", "保留"), ("new", "新增"),
                           ("changed_inputs", "摘要有变化的文件")):
            lines.append(f"- {label}　{'、'.join(r['delta'][key]) or '无'}")
    if "diagnosis" in r:
        lines.extend(["", "## 模型建议（需人工复核）", "", r["diagnosis"]["analysis"]])
    lines.extend(["", f"模块资料　{r['reference']}", "",
                  "快照仅回放既有记录。检查范围限于所给接口、固件配置及所列电气检查。"
                  "未实测屏幕、时序、射频或整机，导出文件仅供复核。", ""])
    return "\n".join(line.rstrip().replace("  \n", "\n") for line in lines)
