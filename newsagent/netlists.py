"""Compare JLCEDA JSON logical pins. Copper continuity still requires native DRC."""

import json
import re
from pathlib import Path


def _unique_object(pairs):
    # Reject duplicate JSON keys before they silently overwrite an earlier pin.
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"JSON 字段重复：{key}")
        obj[key] = value
    return obj


def _read(path: Path):
    doc = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
    components = doc.get("components") if isinstance(doc, dict) else None
    if not isinstance(components, dict) or not components:
        raise ValueError("缺少有效的 components，请选择 JLCEDA JSON 网表")

    names = {}
    nets = {}
    seen = set()
    for obj in components.values():
        if not isinstance(obj, dict) or not isinstance(obj.get("props"), dict):
            raise ValueError("器件缺少 props")
        ref = obj["props"].get("Designator")
        if not isinstance(ref, str) or not ref.strip() or ref != ref.strip():
            raise ValueError("位号为空或含首尾空格")
        if ref.casefold() in seen:
            raise ValueError(f"重复位号：{ref}")
        seen.add(ref.casefold())
        pins = obj.get("pinInfoMap")
        if not isinstance(pins, dict) or not pins:
            raise ValueError(f"{ref} 缺少有效的 pinInfoMap")
        for pin, info in pins.items():
            if (not isinstance(info, dict) or not pin or pin != pin.strip()
                    or info.get("number") != pin):
                raise ValueError(f"{ref}.{pin} 脚号与 number 不符")
            net = info.get("net")
            name = info.get("name", "")
            if not isinstance(net, str) or net != net.strip() or not isinstance(name, str):
                raise ValueError(f"{ref}.{pin} 的 net 或 name 无效")
            names[ref, pin] = name
            nets[ref, pin] = net  # Empty string is a present pin with no net.
    return doc.get("projectId"), names, nets


def _load(path: Path):
    try:
        return _read(path)
    except (ValueError, OSError, RecursionError) as exc:
        raise ValueError(f"无法读取网表 {path.name}：{exc}") from exc


def _trace(names, nets, mcu, connector):
    """Follow direct named nets only. Never infer an I/O number from a pad number."""
    ios = {}
    targets = {}
    io_name = re.compile(r"(?:GPIO|IO)([0-9]+)", re.IGNORECASE)
    for (ref, pin), name in names.items():
        if ref != mcu:
            continue
        match = io_name.fullmatch(name)
        if not match:
            continue
        index, net = int(match[1]), nets[ref, pin]
        if str(index) in ios:
            raise ValueError(f"{mcu} 多个引脚都标为 GPIO{index}")
        ios[str(index)] = net
        if net:
            targets.setdefault(net, []).append((index, pin))

    if not ios:
        raise ValueError(f"{mcu} 缺失或未识别到 IOx / GPIOx 引脚名")
    interface = {}
    for (ref, pin), net in nets.items():
        if ref != connector:
            continue
        matches = targets.get(net, [])
        if len(matches) > 1:
            raise ValueError(f"{ref}.{pin} 的网络 {net} 对应多个 {mcu} GPIO")
        gpio, mcu_pin = matches[0] if matches else (None, None)
        interface[pin] = {"net": net, "gpio": gpio, "mcu_pin": mcu_pin}
    if not interface:
        raise ValueError(f"找不到连接器 {connector}")
    if not any(p["gpio"] is not None for p in interface.values()):
        raise ValueError(f"无法从 {connector} 直接追踪到 {mcu} 的 GPIO")
    return interface, ios


def compare(schematic: Path, pcb: Path, *, mcu: str, connector: str) -> dict:
    """Diff logical (designator, pin) pairs and map the schematic as the baseline.

    A missing endpoint is None in a diff. An explicitly empty net remains "".
    GPIO and connector data do not override mismatches on the PCB side.
    """
    if mcu == connector:
        raise ValueError("主控与连接器不能使用同一个位号")
    sch_id, names, sch = _load(Path(schematic))
    pcb_id, _, board = _load(Path(pcb))
    if sch_id != pcb_id:
        raise ValueError("原理图与 PCB 网表的项目标识不一致")
    differences = [
        {"ref": ref, "pin": pin, "schematic": sch.get((ref, pin)),
         "pcb": board.get((ref, pin))}
        for ref, pin in sorted(sch.keys() | board.keys())
        if sch.get((ref, pin)) != board.get((ref, pin))
    ]
    interface, ios = _trace(names, sch, mcu, connector)
    return {
        "refs": len({ref for ref, _ in sch}),
        "pins": len(sch),
        "connected": sum(bool(net) for net in sch.values()),
        "nets": len(set(sch.values()) - {""}),
        "differences": differences,
        "connector": interface,
        "gpio_nets": ios,
    }
