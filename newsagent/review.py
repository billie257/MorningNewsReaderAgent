"""Trace electrical facts and validate model hypotheses without trusting free text."""

from collections import Counter

ROLES = {
    "DIN": "mosi", "MOSI": "mosi", "SDI": "mosi", "CLK": "clk", "SCLK": "clk",
    "SCK": "clk", "CS": "cs", "CS_N": "cs", "CS_M": "cs", "CS_S": "cs2",
    "DC": "dc", "D/C": "dc", "RST": "rst", "RESET": "rst", "BUSY": "busy",
    "PWR": "pwr", "VCC": "vcc", "GND": "gnd",
}
STEPS = ("wiring", "selects", "power")
SPI = ("clk", "mosi", "cs", "dc", "rst", "busy")


def validate(harness, panel):
    for name in ("connector", "mcu", "sheet", "supply_net", "ground_net"):
        if not isinstance(harness.get(name), str) or not harness[name].strip():
            raise ValueError(f"线束缺少 {name}")
    if harness["supply_net"] == harness["ground_net"]:
        raise ValueError("电源与地不能同名")
    reserved = harness.get("protected_gpio_nets", {})
    if not isinstance(reserved, dict) or any(
            not pin.isdecimal() or not isinstance(net, str) or not net.strip() for pin, net in reserved.items()):
        raise ValueError("保留功能必须指定 GPIO 编号和网络名")
    pins = harness.get("pins")
    if not isinstance(pins, dict) or not pins:
        raise ValueError("需要连接器针脚到信号名的映射")
    roles = {}
    for pin, label in pins.items():
        if not pin or not isinstance(label, str) or label.upper() not in ROLES:
            raise ValueError(f"无法确定接口信号 {pin} → {label}")
        role = ROLES[label.upper()]
        if role in roles:
            raise ValueError(f"线束信号重复 {role}")
        roles[role] = pin
    missing = set((*SPI, "vcc", "gnd")) - roles.keys()
    if missing:
        raise ValueError("线束信号缺失 " + ", ".join(sorted(missing)))
    for name in ("name", "spec", "source"):
        if not isinstance(panel.get(name), str) or not panel[name].strip():
            raise ValueError(f"屏幕资料缺少 {name}")
    selects = panel.get("selects")
    if (not isinstance(selects, list) or len(selects) not in (1, 2)
            or not all(isinstance(t, str) and t.strip() for t in selects)
            or len(set(selects)) != len(selects)):
        raise ValueError("须给出一至两路独立片选的信号名")
    if panel.get("power") not in ("unknown", "shared", "independent"):
        raise ValueError("缺失或未知 PWR 条件请显式填写 unknown")
    return roles


def check_board(checks):
    if not isinstance(checks, dict):
        raise ValueError("缺少板级检查记录")
    for key in ("schematic_drc", "pcb_errors", "ratlines"):
        if type(checks.get(key)) is not int or checks[key] < 0:
            raise ValueError(f"缺少或非法的检查计数 {key}")
    if checks.get("pcb_state") not in ("passed", "failed"):
        raise ValueError("PCB DRC 无最终结论")
    if "pcb_details" in checks:
        pcb = checks["pcb_details"]
        if (pcb["state"] != checks["pcb_state"] or pcb["failedItems"] != checks["pcb_errors"]
                or (pcb["state"] == "passed" and (pcb["totalCount"] or pcb["failedItems"]
                    or pcb["violations"] or any(g["count"] for g in pcb["groups"])))):
            raise ValueError("PCB 检查摘要与明细相互矛盾")
    if "rat_details" in checks:
        rat = checks["rat_details"]
        if rat["hasMore"] is not False or rat["total"] != checks["ratlines"] or len(rat["items"]) != rat["total"]:
            raise ValueError("飞线检查摘要与明细相互矛盾")
    if "schematic_details" in checks and len(checks["schematic_details"]) != checks["schematic_drc"]:
        raise ValueError("原理图检查摘要与明细相互矛盾")


def evaluate(nets, checks, fw, harness, panel, plan=None, *, controls=None):
    """Keep board/firmware findings and the test oracle separate."""
    check_board(checks)
    roles = validate(harness, panel)
    issues, trace = [], []
    c, u = harness["connector"], harness["mcu"]
    interface = nets["connector"]

    def at(pin):
        return f"{c}.{pin}"

    def add(code, location, evidence, fix, level="block"):
        issues.append(dict(code=code, location=location, evidence=evidence, fix=fix, level=level))

    for row in nets["differences"]:
        add("NET_MISMATCH", row["ref"] + "." + row["pin"],
            f"原理图 {row['schematic']!r}，PCB {row['pcb']!r}",
            "核实两端网络、导入变更和未连接脚，重新导出配对网表。")
    if checks["schematic_drc"]:
        add("SCHEMATIC_DRC", "SCH", str(checks["schematic_drc"]), "复核原理图检查明细。")
    if checks["pcb_state"] != "passed" or checks["pcb_errors"]:
        add("PCB_DRC", "PCB", str(checks["pcb_errors"]), "定位并处理原生 DRC 违规。")
    if checks["ratlines"]:
        add("RATLINES", "PCB", f"飞线 {checks['ratlines']} 条", "查断线或未布网络，重新执行飞线检查。")

    protected = harness.get("protected_gpio_nets", {})
    for pin, expected in protected.items():
        actual = nets["gpio_nets"].get(pin)
        if actual != expected:
            add("PROTECTED_NET", f"{u} GPIO{pin}", f"应保留 {expected}，实际 {actual}",
                "恢复原功能或核实变更后的保留条件。")

    for pin, signal in harness["pins"].items():
        gpio = str(interface.get(pin, {}).get("gpio"))
        if gpio in protected:
            add("RESERVED_GPIO", at(pin), f"{signal} 占用 GPIO{gpio} 的 {protected[gpio]}",
                "应为屏接口另选独立 GPIO。")
        if pin not in interface or not interface[pin]["net"]:
            add("MISSING_CONTACT", at(pin), signal, "确认接口针号与真实网络。")
    cs_pins = [roles[k] for k in ("cs", "cs2") if k in roles]
    select_gpios = {interface.get(p, {}).get("gpio") for p in cs_pins} - {None}
    required = len(panel["selects"])

    def wiring():
        for role in SPI:
            pin = roles[role]
            actual = interface.get(pin, {})
            cfg = fw.get(role, {})
            gpio, fw_gpio = actual.get("gpio"), cfg.get("gpio")
            line = cfg.get("line")
            path = f"{u}.{actual.get('mcu_pin') or '?'} → {actual.get('net') or '?'} → {at(pin)}"
            trace.append(dict(signal=role, path=path, board_gpio=gpio, firmware_gpio=fw_gpio, line=line))
            if gpio is None or fw_gpio is None:
                add("INCOMPLETE_MAPPING", path, f"{role} 缺少有效端点或配置", "核对主控引脚、线束和配置文件。", "review")
            elif gpio != fw_gpio:
                add("GPIO_MISMATCH", path, f"{role} 配置第 {line} 行为 GPIO{fw_gpio}，硬件为 GPIO{gpio}",
                    f"按图核对后将 {role} 改回 GPIO{gpio}，再编译复验。")
        for gpio, count in Counter(t["board_gpio"] for t in trace).items():
            if gpio is not None and count > 1:
                add("SIGNAL_SHARED", u, f"独立功能共用了 GPIO{gpio}", "确认是否有短接或线束定义错误。")

    def selects():
        if len(select_gpios) < required:
            add("MISSING_CS", ", ".join(at(p) for p in cs_pins),
                f"需要 {required} 路独立片选（{', '.join(panel['selects'])}），实际 {len(select_gpios)} 路",
                "保留接口时选单片选模块，或另行设计独立片选通路并复核线束。仅改 GPIO 编号无法增加连接。")
        elif required > 1:
            add("DUAL_DRIVER", c, "当前固件解析只覆盖单片选驱动", "核实两路片选的固件时序。", "review")
        for name, gpio in panel.get("example_gpio", {}).items():
            occupied = nets["gpio_nets"].get(str(gpio))
            if occupied and gpio not in select_gpios:
                add("EXAMPLE_PIN", u, f"示例 {name} 用 GPIO{gpio}，本板连接 {occupied}",
                    "示例选脚可重映射，需保留原网络功能。", "info")

    def power():
        for role, key in (("vcc", "supply_net"), ("gnd", "ground_net")):
            pin = roles[role]
            net = interface.get(pin, {}).get("net")
            if net != harness[key]:
                add("POWER_NET", at(pin), f"{net} 与 {harness[key]} 不一致", "核对供电域和线序。")
        pwr = interface.get(roles.get("pwr"), {})
        same = pwr.get("net") == harness["supply_net"]
        loc = at(roles["pwr"]) if "pwr" in roles else c
        if panel["power"] == "unknown":
            add("POWER_UNVERIFIED", loc, f"PWR 网络 {pwr.get('net')}，未确认驱动板电源时序",
                "补充驱动板版次、PWR 与 VCC 上电条件及电平要求。", "review")
        elif panel["power"] == "independent":
            used = {interface.get(roles[k], {}).get("gpio") for k in SPI} | select_gpios
            if same or pwr.get("gpio") is None or pwr.get("gpio") in used:
                add("POWER_CONTROL", loc, "未发现独立 GPIO 控制 PWR", "核对独立使能通路。")
            elif not controls or controls.get("pwr") != pwr["gpio"]:
                add("POWER_UNVERIFIED", loc, f"PWR 接 GPIO{pwr['gpio']}，固件未核实独立使能",
                    "核对使能配置、有效电平和上电顺序。", "review")
        elif panel["power"] == "shared" and not same:
            add("POWER_UNVERIFIED", loc, "与本样例的共电源假设不同", "核实 PWR 接法与板卡时序。", "review")

    dispatch = dict(wiring=wiring, selects=selects, power=power)
    order = plan["steps"] if plan else list(STEPS)
    if sorted(order) != sorted(STEPS):
        raise ValueError("检查计划须完整且无重复")
    for step in order:
        dispatch[step]()
    if plan:
        if (plan["cs_count"] != required or plan["power"] != panel["power"]
                or plan["aliases"] != {harness["pins"][pin]: role for role, pin in roles.items()}):
            add("SPEC_CONFLICT", panel["name"], "模型提取的信号、片选数或 PWR 条件与复核表不符",
                "对照手册确认信号和时序要求，不能自动放行。", "review")
    verdict = "BLOCK" if any(i["level"] == "block" for i in issues) else (
        "REVIEW" if any(i["level"] == "review" for i in issues) else "MATCH")
    return dict(verdict=verdict, trace=trace, findings=issues, protected_gpio_nets=protected,
                selects={"required": required, "available": len(select_gpios)}, steps=order)
