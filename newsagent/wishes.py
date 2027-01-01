"""A bounded natural-language workflow for one verified ESP32-S3 reader family."""
import csv
import json
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata
from datetime import datetime, timezone

from . import cost, display, firmware, locks, planner, reader, report
from .native import _require

FAMILY = "morning-esp32s3-75-v1"
LOCKS = ["board", "mounting_holes", "antenna", "usb", "buttons", "battery", "library"]
PROJECT = {"mono": "Reader-Mono", "color": "Reader-Color"}
FIXTURE = reader.ROOT / "examples/r3/firmware/morning.yaml"
PROFILE = {
    "mcu": "ESP32-S3-WROOM-1-N16R8", "board_mm": [91.44, 63.50], "layers": 4,
    "radio": ["Wi-Fi", "BLE"], "charging": "USB-C / BQ24074 / 1S",
    "connector": "J3 · 9 contacts + 2 mechanical lands", "resolution": [800, 480],
    "display_inches": 7.5, "power": "GPIO14 → U4 → EPD_3V3",
}
CHOICES = {
    "mono": "V2 800×480，单片选，PWR 与 VCC 受控共电源",
    "color": "H 31123 800×480，单片选四色，单独引出 GPIO21 控制 PWR",
    "cost": "保持设计与型号，按阶梯价优化采购量，缺货缺价不报整板总价",
}
ACTIONS = {"new": ["mono", "color"], "mono": ["color", "cost"], "color": ["cost"]}


def _parent(previous):
    if previous is None:
        return "new", None, None
    source = previous / "state.json"
    data = report.read(source)
    variant = data["variant"]
    _require(data["family"] == FAMILY and variant in PROJECT and data["complete"] is True,
             "只接受本工具已完成的阅读器版本")
    name = PROJECT[variant]
    project = previous / name / (name + ".eprj3")
    _require(project.resolve().is_relative_to(previous.resolve()) and not project.parent.is_symlink(),
             "上版工程路径异常")
    inventory = reader.files(project)
    _require(data["files"] == inventory, "上版工程已被外部修改，停止自动改线，请先审查差异")
    if variant == "mono":
        _require(inventory == report.read(reader.KIT / "kit.json")["mono"], "基础版与受支持的工程不符")
    for filename in ("display.yaml", "panel.json", "harness.json", "library.csv"):
        _require(data["support"][filename] == reader.fingerprint(previous / filename),
                 f"上版 {filename} 已变更，请复核")
    locks.verify(reader.TEMPLATE, project.parent, color=variant == "color")
    return variant, project, reader.fingerprint(source)


def _text(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).lower()


def _constraints(text, action):
    _require(1 <= len(text) <= 3000, "请给出阅读器设计或改版要求")
    sizes = re.findall(r"(\d+(?:\.\d+)?)(?:英寸|寸|inches|inch|\")", text)
    _require(all(float(n) == 7.5 for n in sizes), "当前设计仅适配 7.5 英寸外置驱动板")
    for pattern, reason in (
        (r"(?:双|两|二|2)(?:个|路)?(?:独立)?(?:片选|cs)|cs_s|36147|六色|6色|1024[×x*]600|7\.5(?:英寸|寸)?e款",
         "J3.5 仅有一路片选，不能直接支持 E 款。请运行 review --case C"),
        (r"stm32|esp32-?(?:c[236]|s2|p4)|esp8266|树莓派|锂电池串联|两串|2s电池|5v屏|裸屏|oled|tft|液晶|触摸屏|双层板|两层板|去掉蓝牙|去掉电池|去掉usb",
         "需求超出已核实的 ESP32-S3 四层单节电池参考设计"),
        (r"(?<!不)更换(?:器件|主控|料号)|(?<!不)自动替换|(?<!不)允许替换|换成更便宜|(?<!不)直接投板|(?<!不)自动下单",
         "换料需先确认具体库件和匹配依据，本工具不换料或下单"),
    ):
        if re.search(pattern, text):
            raise ValueError(reason)
    if action == "color":
        mask = re.sub(r"(?:电路板|主板|pcb|板)(?:外形|尺寸|板框|大小|层数|安装孔|边界|框)", "", text)
        if re.search(r"(?:不能|不|无需|禁止|不允许)改(?:动|变)?(?:电路|主板|板|pcb|布线|走线)|"
                     r"(?:保持|保留)(?:全部|所有)布线|免改板|只改固件|原板直连|直插|主板不变", mask):
            raise ValueError("本方案需要断开 J3.9 的旧供电线。若必须免改板，请核实 PWR 接法再用 review --case D")
    if re.search(r"(?:预算|不超过|控制在|低于|上限).{0,10}\d+(?:\.\d+)?(?:元|美元|rmb|usd)|\d+元以内", text):
        raise ValueError("现有报价不完整，不能承诺硬预算。请先做不设预算的采购比较")


def describe(a):
    previous, base, origin = _parent(a.previous)
    text = _text(a.task)
    qty = re.findall(r"(?<![.\d])([0-9]+)(?:块|台|套|片|pcs)", text)
    if qty and (len(set(map(int, qty))) != 1 or (a.quantity is not None and a.quantity != int(qty[0]))):
        raise ValueError("采购数量有冲突，请给出唯一的目标板数")
    count = a.quantity if a.quantity is not None else int(qty[0]) if qty else 1
    _require(1 <= count <= 100000, "数量须为 1 至 100000 块")
    data = dict(task=a.task, parent=previous, parent_id=origin, supported=PROFILE, options=CHOICES,
                allowed=ACTIONS[previous], quantity=count, locks=LOCKS)
    return dict(request_id=planner.fingerprint(data), data=data,
                instructions="根据需求和上版独立选择 action。输出 JSON，字段为 request_id、action、"
                             "locks、quantity、reason、unresolved。原样保留锁定项和数量，reason 写设计依据。"
                             "unresolved 为未满足要求的字符串数组，有缺项时不要生成工程。"), base


def decide(a, request):
    data = request["data"]
    text = _text(a.task)
    save = bool(re.search(r"降本|省钱|降价|降低.{0,8}(?:成本|费用|价格)|价格优化|采购|便宜|成本优化|节省|省点|更省|cost|budget", text))
    color = bool(re.search(r"彩色|彩屏|四色|4色|31123|红黄|color|colour|换彩|升级.{0,5}彩", text))
    create = bool(re.search(r"阅读器|晨报|早报|电子纸|墨水屏|reader|e-paper|epaper", text))
    if save and data["parent"] != "new" and not re.search(r"换成|换为|改成|改为|升级为", text):
        action = "cost"
    else:
        action = "color" if color else "mono" if create else ""
    _require(bool(a.plan) == bool(a.model and a.model.strip()), "请同时提供宿主计划 --plan 和真实 --model")
    if a.plan:
        plan = report.read(a.plan)
        _require(set(plan) == {"request_id", "action", "locks", "quantity", "reason", "unresolved"}
                 and plan["request_id"] == request["request_id"] and type(plan["quantity"]) is int
                 and plan["quantity"] == data["quantity"] and isinstance(plan["locks"], list)
                 and all(isinstance(s, str) for s in plan["locks"]) and sorted(plan["locks"]) == sorted(LOCKS)
                 and isinstance(plan["reason"], str) and 3 <= len(plan["reason"].strip()) <= 1200,
                 "计划版本、锁定项、数量或依据不符")
        _require(plan["unresolved"] == [], "模型仍有未满足条件 " + str(plan["unresolved"])[:500])
        _require(not action or plan["action"] == action, "模型选择与需求冲突")
        action = plan["action"]
    else:
        plan = dict(request_id=request["request_id"], action=action, locks=LOCKS, quantity=data["quantity"],
                    reason=CHOICES.get(action, ""), unresolved=[])
    _constraints(text, action)
    _require(action in data["allowed"], "当前版本无法执行这项许愿。降本需 --previous，换屏需黑白基线")
    _require(action == "cost" or a.quotes is None, "报价文件仅在降本阶段读取")
    _require(action != "cost" or not (a.live or a.compile or a.export), "降本保留电路，请省略硬件构建选项")
    _require(not a.export or (a.live and a.compile and a.plan), "导出需要 --live --compile 及宿主确认的 --plan 和 --model")
    return plan


def library(out, rows, color):
    target = reader.expected(color)
    for row in rows:
        ref = row["位号"]
        values = []
        for item in row["引脚与设计网络"].split(" | "):
            number, value = item.split("=", 1)
            endpoint = ref + "." + number
            if color and endpoint in reader.NEW:
                value = reader.CONTROL
            _require(value == (target[endpoint] or "NC"), f"{endpoint} 的网络与清单不同")
            values.append(number + "=" + value)
        row["引脚与设计网络"] = " | ".join(values)
    with (out / "library.csv").open("x", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _restore(dirpath):
    """Replay only a board previously synchronized and checked in the desktop client."""
    cached = reader.ROOT / "designs/R4/Reader-Color" / reader.PCB
    _require(reader.fingerprint(cached) == report.read(reader.KIT / "kit.json")["replay"],
             "已同步的 PCB 参考文件变化")
    shutil.copyfile(cached, dirpath / reader.PCB)


def _build(project, out, a, color, results):
    if color:
        if a.live:
            results["sync"] = reader.sync(project, out)
        else:
            _restore(project.parent)
    results["locks"] = locks.verify(reader.TEMPLATE, project.parent, color=color)
    results["mode"] = "native" if a.live else "reference"
    build = firmware.compile_firmware(out / "display.yaml", out) if a.compile else {"status": "skipped"}
    results["build"] = build
    if a.live:
        with tempfile.TemporaryDirectory(dir=out, prefix=".pending-") as stage:
            evidence = Path(stage) / "eda"
            results["electrical"] = reader.gate(project, out, evidence, color, a.export, build)
            checks = report.read(evidence / "checks.json")
            results["checks"] = {k: v for k, v in checks.items() if not k.endswith("_details")}
            if a.export:
                from . import rf
                antenna = rf.check(evidence / "plots.zip")
                report.write(out / "antenna.json", antenna)
                _require(antenna["projection_clear"] and antenna["status"] != "BLOCK", "铜图天线审查不通过")
                results["antenna"] = antenna["status"]
                results["artifacts"] = {k: reader.fingerprint(evidence / k) for k in
                                        ("plots.zip", "bom.csv", "placement.csv")}
            evidence.rename(out / "eda")


def _fork(source, out, previous):
    name = source.stem
    dest = out / name
    inventory = reader.files(source)
    for rel in inventory:
        folder = (dest / rel).parent
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source.parent / rel, dest / rel)
    for f in ("display.yaml", "panel.json", "harness.json"):
        shutil.copyfile(previous / f, out / f)
    result = dest / source.name
    _require(reader.files(result) == inventory, "降本不允许改变工程")
    return result


def run(a):
    req, base = describe(a)
    if a.describe:
        print(json.dumps(req, ensure_ascii=False, indent=2))
        return 0
    plan = decide(a, req)
    out, action = a.out, plan["action"]
    rows = reader.verify_kit()
    data = req["data"]
    variant = action if action != "cost" else data["parent"]
    color = variant == "color"
    state = dict(family=FAMILY, version="0.2.0", created=datetime.now(timezone.utc).isoformat(),
                 task=a.task, parent_id=data["parent_id"], variant=variant, action=action,
                 profile=PROFILE, plan=plan, model=a.model, production_release=False)
    report.write(out / "request.json", req)
    report.write(out / "plan.json", plan)
    if action == "cost":
        project = _fork(base, out, a.previous)
        state.update(mode="procurement", locks=locks.verify(reader.TEMPLATE, project.parent, color=color))
    else:
        if color:
            if not base:
                base = reader.instantiate(reader.INDEX, out / "baseline", color=False)
            project = reader.instantiate(base, out, color=True)
            state["display"] = display.adapt(FIXTURE, out, pwr_gpio=21)
        else:
            project = reader.instantiate(reader.INDEX, out, color=False)
            state["display"] = display.baseline(FIXTURE, out)
    library(out, rows, color)
    if action == "cost":
        _require(reader.fingerprint(out / "library.csv") == reader.fingerprint(a.previous / "library.csv"),
                 "采购前后 BOM 发生变化")
        result = cost.optimize(out / "library.csv", plan["quantity"], out / "procurement", a.quotes)
        state["pricing"] = {k: v for k, v in result.items() if k not in ("lines", "excluded")}
    else:
        _build(project, out, a, color, state)
    if a.previous:
        _require(_parent(a.previous)[2] == data["parent_id"], "上版输入在运行中发生变化")
    state["files"] = reader.files(project)
    state["support"] = {name: reader.fingerprint(out / name)
                        for name in ("display.yaml", "panel.json", "harness.json", "library.csv")}
    state["project"] = project.relative_to(out).as_posix()
    state["complete"] = True
    markdown = summary(state)
    (out / "report.md").write_text(markdown, encoding="utf-8", newline="\n")
    report.write(out / "state.json", state)
    print(markdown)
    return 0


def summary(s):
    mode = {"native": "本次原生检查", "reference": "参考工程离线复现，未启动 EDA",
            "procurement": "采购测算，原工程逐文件保持不变"}[s["mode"]]
    title = {"mono": "建立黑白屏基线", "color": "切换独立 PWR 四色屏", "cost": "核对采购成本"}[s["action"]]
    geom = s["locks"]
    lines = [
        "# " + title, "", s["task"], "", f"**{mode}** · " + (s["model"] or "本地规则"), "",
        f"[打开可编辑工程]({s['project']}) · [59 个位号](library.csv) · [固件](display.yaml) · [记录](state.json)",
        "", "## 设计依据", "", s["plan"]["reason"], "",
        "本工程基于既有 R3 参考设计。U1 为 ESP32-S3-WROOM-1-N16R8，支持 Wi-Fi 与 BLE。"
        "J1 接 USB-C，U2 管理单节电池，U3 稳压，U4 经 GPIO14 控制屏幕供电。",
        "", f"板框 91.44 × 63.50 mm，四层，保留 {geom['mounting_holes']} 个安装孔、天线禁布区、"
        f"USB 和按键。已核对 {geom['components']} 个器件及 {geom['pads']} 个物理焊盘。", "",
    ]
    if s["variant"] == "color":
        lines += ["微雪 7.5 英寸 H 款，800 × 480 四色。与 R3 相比删除 J3.9 旧供电支路的 5 段线，"
                  "新增顶层 8 mil 的 3 段线。U1.23（GPIO21）→ EPD_PWR → J3.9。"
                  "J3.1 保持 EPD_3V3。严禁在原板将 GPIO21 直接并入 3.3 V。", ""]
        if s["mode"] == "reference":
            lines += ["本次按变更规则生成原理图并配套已原生同步的 R4 板文件，未执行新的原生同步。", ""]
    else:
        lines += ["7.5 英寸 V2 黑白屏，800 × 480。J3.1 与 J3.9 均接 EPD_3V3。", ""]
    if "pricing" in s:
        p = s["pricing"]
        lines += ["## 采购对比", "", f"{p['boards']} 块主板，{p['parts']} 种物料中 {p['priced']} 种计价。"
                  f"已计价部分 {p['currency']} {p['baseline']} → {p['optimized']}，差额 {p['savings']}，"
                  f"多买 {p['extra_units']} 件。未换料，单板用量不变。缺货或缺价时整板总价未知。"
                  if p["priced"] else "没有可计价的物料，无法计算节省。", "",
                  "[查看价格、余量与未计入项](procurement/cost.md)", ""]
    if "build" in s:
        lines += ["固件编译　" + s["build"]["status"], ""]
    if "checks" in s:
        c = s["checks"]
        lines += ["## 重新打开后的原生复核", "", f"双网表 231 个端点，差异 0。原理图检查项 {c['schematic_drc']}，"
                  f"PCB 失败项 {c['pcb_errors']}，飞线 {c['ratlines']}。[原理图](eda/sheets.zip) · [PCB](eda/board.png)", ""]
    if "artifacts" in s:
        lines += ["[BOM](eda/bom.csv) · [坐标](eda/placement.csv) · [光绘](eda/plots.zip) · [天线铜图复核](antenna.json)", ""]
    lines += ["## 仍需人工确认", "",
              "本版仅供设计评审。继承的 D102 和测试点库字段有严格格式兼容问题。"
              "请复核 J2 孔径、U2 盘中孔、固定孔与天线余量、外壳、电池及屏幕线束和上电时序。"
              "固件用于屏幕测试，未烧录，未验证整机联网、实际刷新或电池续航。", ""]
    return "\n".join(lines)
