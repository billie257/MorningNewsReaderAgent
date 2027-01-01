"""Instantiate the audited R3 reference and edit only the J3.9 power-control branch.

All 59 physical components stay in place. No library object is synthesized.
The board net assignment must come from a native schematic import.
"""
import csv
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import tempfile

from . import native, report
from .native import _require

ROOT = Path(__file__).resolve().parents[1]
if (Path(__file__).parent / "designs/R3/kit.json").exists():
    ROOT = Path(__file__).parent
KIT = ROOT / "designs/R3"
TEMPLATE = KIT / "MorningNews-R3"
INDEX = TEMPLATE / "MorningNews-R3.eprj3"
LIBRARY = KIT / "review/library.csv"
SHEET4 = Path("sch/MorningNews/04 MCU and EPD.esch2")
PCB = Path("pcb/PCB1.epcb2")
CONTROL = "EPD_PWR"
BRANCH = ["104ce05f62c916c3", "2cf9d3a96f981805", "6fbfbbaddaadf045",
          "4c11be6489faa140", "d988bd8b76c5dbe0"]
TRACE = [[2625, 1461.697], [2625, 1360], [2676.855, 1308.145], [2676.855, 1166.772]]
TITLE = "MORNING     /     R3"
NEW = {"J3.9": ["EPD_3V3", CONTROL], "U1.23": ["", CONTROL]}


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files(project):
    return {f.as_posix(): sha for f, sha in native._fingerprints(project).items()}


def verify_kit():
    inputs = report.read(KIT / "kit.json")
    _require(files(INDEX) == inputs["project"], "参考工程有变化，须重新核实引脚、走线与库件")
    _require(hashlib.sha256(LIBRARY.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
             == inputs["library"], "器件凭证有变化")
    with LIBRARY.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    _require(len({row["位号"] for row in rows}) == len(rows) == 59, "位号清单无效")
    sheets = {i: p.read_text(encoding="utf-8") for i, p in
              enumerate(sorted(TEMPLATE.rglob("*.esch2")), 1)}
    for row in rows:
        page = sheets[int(row["图页"])]
        for key in ("器件UUID", "符号UUID", "封装UUID"):
            ref = row[key] + "|" + row["系统库UUID"]
            _require(row[key] and row["系统库UUID"] and ref in page, f"{row['位号']} 未核实 {key}")
    return rows


def _patch_sheet(path):
    text = path.read_text(encoding="utf-8")
    lines, kept, removed = text.splitlines(keepends=True), [], []
    active, maximum, prototypes = False, 0, {}
    for line in lines:
        header, body = line.rstrip("\r\n").removesuffix("|").split("||", 1)
        meta = json.loads(header)
        kind, uid = meta["type"], meta.get("id")
        if kind == "DOCHEAD":
            active = json.loads(body)["docType"] == "SCH_PAGE"
        if not active:
            kept.append(line)
            continue
        maximum = max(maximum, meta.get("ticket", 0))
        atom = json.loads(body or "{}")
        if uid == "263500b358f8af45":
            _require((atom.get("key"), atom.get("parentId"), atom.get("x"), atom.get("y"))
                     == ("NO_CONNECT", "cdeb8c5eb55be2b0-e93", 670, 500), "U1.23 并非预期的 NC")
        if uid == "eadb3e3459b94cb5":
            _require("共用受控" in atom["value"], "原屏接口说明不符")
            line = line.replace(atom["value"], "J3 接 H 款驱动板。1 脚为受控 3.3 V，9 脚由 GPIO21 控制。10、11 脚为固定焊片。")
        if uid == "2917f5947de6badc":
            prototypes["ATTR"] = atom
        if (uid in ("263500b358f8af45", "63e5c110cde30f47", "176bd8955bf0dbfd")
                or atom.get("parentId") in ("63e5c110cde30f47", "176bd8955bf0dbfd")
                or atom.get("lineGroup") == "176bd8955bf0dbfd"):
            if kind in ("WIRE", "LINE"):
                prototypes[kind] = atom
            removed.append(uid)
            continue
        kept.append(line)
    _require(active and len(removed) == 22 and len(prototypes) == 3, "J3.9 原电源支路不符")

    def insert(kind, **changes):
        uid = secrets.token_hex(8)
        nonlocal maximum
        maximum += 1
        header = {"type": kind, "id": uid, "ticket": maximum}
        parts = [json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
                 for obj in (header, {**prototypes[kind], **changes})]
        kept.append("||".join(parts) + "|\n")
        return uid

    # Keep the two functional blocks readable. Labels align with the existing SPI group.
    for index, (points, label) in enumerate((
        ([(670, 500), (670, 445), (925, 445)], (837, 448)),
        ([(1450, 270), (1370, 270), (1370, 150), (1165, 150)], (1176, 153)),
    )):
        wire = insert("WIRE", zIndex=580 + 2 * index)
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            insert("LINE", lineGroup=wire, startX=x1, startY=y1, endX=x2, endY=y2)
        insert("ATTR", parentId=wire, key="NET", value=CONTROL, x=label[0], y=label[1],
               zIndex=581 + 2 * index)
    path.write_bytes("".join(kept).encode())


def instantiate(parent, directory, *, color):
    """Write a new worktree from a pinned parent. Never edit its source in place."""
    _require(parent.is_file() and not parent.is_symlink(), "缺少源工程")
    revision = "R4" if color else "R3"
    folder = "Reader-" + ("Color" if color else "Mono")
    dest = directory / folder
    project = dest / (folder + ".eprj3")
    _require(not dest.resolve().is_relative_to(parent.resolve().parent), "不要在输入工程内生成")
    inventory = files(parent)
    dest.mkdir(parents=True, exist_ok=False)
    for rel, checksum in inventory.items():
        if rel == parent.name:
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(parent.parent / rel, target)
        _require(fingerprint(target) == checksum, "源文件在复制期间有变动")
    index = report.read(parent)
    index.update(name=folder, content="MorningNewsReaderAgent · " + revision)
    # Desktop 4.1.148 rewrites the index without a final LF on close. Match its
    # format at creation so capture can still demand byte-identical inputs.
    with project.open("xb") as stream:
        stream.write(json.dumps(index, indent=2, ensure_ascii=False, allow_nan=False).encode())
    old = "V2" if color else "R3"
    new = "H4" if color else "V2"
    for path in dest.rglob("*.esch2"):
        text = path.read_text(encoding="utf-8")
        tag = TITLE[:-2] + old
        _require(text.count(tag) == 1, "图签版本不是预期值")
        path.write_bytes(text.replace(tag, TITLE[:-2] + new).encode())
    board = dest / PCB
    text = board.read_bytes()
    marker = ("MORNING / " + old).encode()
    _require(text.count(marker) == 1, "PCB 丝印版本不符")
    board.write_bytes(text.replace(marker, ("MORNING / " + new).encode()))
    if color:
        _patch_sheet(dest / SHEET4)
    _require(files(parent) == inventory, "输入工程发生变更")
    return project



def sync(project, out):
    """Transfer only the two allowed contacts, cut the old branch and rebuild copper."""
    project = project.resolve()
    target = native._identity(project, native._fingerprints(project))
    target.update(delta=NEW, trace=TRACE, cut=BRANCH)
    version, prior = native._preflight()
    _require(version.startswith("4.1.148."), "自动改线只验证过 4.1.148，请使用匹配版或离线回放")
    try:
        opened = native._cli("open", "--path", str(project), "--mode", "offline", "--headless", "true")
    except Exception:
        native._recover_open(project, prior)
        raise
    _require(native._owned_session(opened, project, prior), "专用会话身份不符")
    session = str(opened["sessionId"])
    uncertain = False
    try:
        mode = native._cli("mode", "query", "--session", session)
        _require(mode["status"] == "alive" and mode["mode"] == opened["mode"] == "OFFLINE",
                 "未处于专用离线会话")
        script = native._READY + Path(__file__).with_name("route.js").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as temp:
            data = native._invoke(session, Path(temp), target, script)
    except RuntimeError as err:
        if "超时" in str(err) or "TIMEOUT" in str(err):
            uncertain = True
            raise RuntimeError(f"同步超时，须核实专用会话 {session}，不可重复写入") from err
        raise
    finally:
        if not uncertain:
            native._close(session)
    data.update(bridge_version=version, session_closed=True)
    report.write(out / "sync.json", data)
    _require(data["imported"] and data["saved"] and data["top"] == 3 and data["drc"] == "passed"
             and not data["errors"] and not data["ratlines"], "同步未通过，请核对 sync.json")
    return data



def evaluate(folder, checks, nets, color):
    """Reconstruct the complete contact map and validate firmware before exporting."""
    from . import display, firmware, review

    controls = display.read_controls(folder / "display.yaml")
    expected_controls = {"enable": 14, **({"pwr": 21} if color else {})}
    _require(controls == expected_controls and nets["gpio_nets"].get("14") == "EPD_EN",
             "受控供电配置或原网络变化")
    panel = report.read(folder / "panel.json")
    _require(panel["power"] == ("independent" if color else "shared"), "电源控制规格不符")
    baseline = expected(color)
    _require(nets["pins"] == len(baseline) == 231 and not nets["differences"], "双网表差异")
    for k, v in nets["connector"].items():
        _require(baseline["J3." + k] == v["net"], "J3 网络与目标不一致")
    result = review.evaluate(nets, checks, firmware.read_pins(folder / "display.yaml"),
                             report.read(folder / "harness.json"), panel, controls=controls)
    _require(result["verdict"] == "MATCH", "供电、接线、固件或 DRC 待确认 " + str(result["findings"][:2]))
    return dict(result, power_controls=controls, pins=nets["pins"], nets=nets["nets"])


def expected(color):
    data = report.read(ROOT / "examples/r3/snapshot/schematic.net")
    pins = {comp["props"]["Designator"] + "." + number: pin["net"]
            for comp in data["components"].values() for number, pin in comp["pinInfoMap"].items()}
    if color:
        for key, (old, new) in NEW.items():
            _require(pins[key] == old, "参考引脚变化")
            pins[key] = new
    return pins


def gate(project, folder, evidence, color, export, build):
    from . import locks, netlists

    def approve(checks, nets):
        _require(build.get("status") == "compiled" and
                 build["source_sha256"] == fingerprint(folder / "display.yaml"), "编译输入有变化")
        locks.verify(TEMPLATE, project.parent, color=color)
        evaluate(folder, checks, nets, color)
        return True

    checks = native.capture(project, evidence, export=export, approve=approve, attachments=True,
                            expected=expected(color))
    _require(checks["session_closed"] and not checks.get("export_skipped"), "原生流程未完成")
    nets = netlists.compare(evidence / "schematic.net", evidence / "pcb.net", mcu="U1", connector="J3")
    return evaluate(folder, checks, nets, color)
