"""Read a saved single-board folder through a dedicated offline JLCEDA session."""

import base64
from collections.abc import Callable
from copy import deepcopy
import csv
import hashlib
import io
import json
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import zipfile

from .netlists import _unique_object, compare


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _cli(*args):
    exe = shutil.which("lceda-pro")
    _require(exe, "找不到 lceda-pro，请将专业版 CLI 加入 PATH")
    cmd = args[0]
    try:
        result = subprocess.run(
            [exe, *args], capture_output=True, timeout=330 if cmd == "invoke" else 90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        reply = json.loads(result.stdout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"lceda-pro {cmd} 超时，执行状态未知，禁止自动重试") from exc
    except ValueError as exc:
        raise RuntimeError(f"lceda-pro {cmd} 返回格式错误") from exc
    if result.returncode or reply.get("ok") is not True or "value" not in reply:
        error = reply.get("error") or {}
        raise RuntimeError(f"lceda-pro {cmd} 失败 ({result.returncode}) "
                           f"{error.get('code', '')} {str(error.get('message', ''))[:250]}")
    return reply["value"]


def _fingerprints(project):
    """Use only the saved index, schematics, configuration and PCB."""
    root = project.parent
    files = {}
    todo = [project, root / "sch", root / "pcb"]
    while todo:
        path = todo.pop()
        meta = path.lstat()
        _require(not (stat.S_ISLNK(meta.st_mode)
                      or getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
                 "工程不支持符号链接或联接点")
        if stat.S_ISDIR(meta.st_mode):
            todo.extend(path.iterdir())
        elif path.suffix.lower() in {".eprj3", ".esch2", ".epcb2", ".ecfg", ".evar"}:
            _require(stat.S_ISREG(meta.st_mode) and (meta.st_size or path.suffix == ".evar"), "工程文件无效或为空")
            with path.open("rb") as stream:
                files[path.relative_to(root)] = hashlib.file_digest(stream, "sha256").hexdigest()
    return files


def _identity(project, files):
    doc = json.loads(project.read_bytes())
    profile = doc["profile"]
    _require(doc.get("format") == "folder" and doc["name"] == project.stem,
             "仅支持文件名与工程名一致的文件夹型 .eprj3")
    _require(len(profile["pcbs"]) == len(profile["schematics"]) == 1 and profile["sheets"],
             "仅支持单板、单原理图、至少一页的工程")
    sch, = profile["schematics"].values()
    pcb, = profile["pcbs"].values()
    pages = list(profile["sheets"].values())
    _require(sch["board"] == pcb["board"] and all(p["schematic_uuid"] == sch["uuid"] for p in pages),
             "原理图、图页与 PCB 不属于同一设计")
    _require(sum(f.suffix == ".epcb2" for f in files) == 1 and
             sum(f.suffix == ".esch2" for f in files) == len(pages), "工程图页文件数量不匹配")
    return {"project": doc["name"], "schematic": sch["name"], "pcb": pcb["uuid"],
            "pages": [p["uuid"] for p in pages]}


def _copper(path, uuid):
    """Read the saved PCB only. Disregard layer records embedded in library footprints."""
    active = False
    used = set()
    with path.open(encoding="utf-8-sig") as board:
        for line in board:
            if not line.startswith(('{"type":"DOCHEAD"', '{"type":"LAYER"')):
                continue
            header, body = line.rstrip("\r\n").removesuffix("|").split("||", 1)
            record = json.loads(body)
            if json.loads(header)["type"] == "DOCHEAD":
                active = record.get("docType") == "PCB" and record.get("uuid") == uuid
            elif active and record.get("use") is True:
                layer = record["layerId"]
                if layer in (1, 2) or 15 <= layer <= 46:
                    used.add(layer)
    _require({1, 2} <= used, "无法核对已启用的 PCB 铜层")
    return [".GTL", ".GBL"] + [f".G{i - 14}" for i in sorted(used) if i >= 15]


_READY = r"""
function check(valid, label) {
    if (!valid) throw new Error(label);
}
const editor = eda.dmt_EditorControl;
await eda.dmt_Project.waitForReady();
const schematic = eda.dmt_Schematic;
let pages = await schematic.getAllSchematicPagesInfo();
for (let step = 0; pages?.length !== target.pages.length && step < 45; step++) {
    await new Promise(done => setTimeout(done, 600));
    pages = await schematic.getAllSchematicPagesInfo();
}
const project = await eda.dmt_Project.getCurrentProjectInfo();
const drawings = await schematic.getAllSchematicsInfo();
const boards = await eda.dmt_Pcb.getAllPcbsInfo();
check([target.project, '/' + target.project].includes(project?.name) &&
      drawings?.length === 1 && drawings[0].name === target.schematic &&
      boards?.length === 1 && boards[0].uuid === target.pcb &&
      pages?.length === target.pages.length &&
      target.pages.every(id => pages.some(p => p.uuid === id)), 'project identity mismatch');
const ready = await eda.sch_SourceDocument.waitForPersistReady({
    projectId: drawings[0].parentProjectUuid, timeoutMs: 60000
});
check(ready?.ok === true, 'schematic persistence timeout');
async function select(id, board) {
    const tab = await editor.openDocument(id);
    await editor.activateDocument(tab);
    check(await editor.waitForDocumentReady(tab, 30000), 'document not ready');
    const active = board ? await eda.dmt_Pcb.getCurrentPcbInfo()
                         : await schematic.getCurrentSchematicPageInfo();
    check(active?.uuid === id, 'wrong document');
    return tab;
}
async function consistent() {
    const state = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 60000});
    check(state?.ok === true, 'inconsistent schematics');
}
for (const id of target.pages) {
    await select(id, false);
    await consistent();
}
const schDrc = await eda.sch_Drc.check(true, false, true);
check(Array.isArray(schDrc), 'missing schematic DRC');
await consistent();
const schNet = await (await eda.sch_ManufactureData.getNetlistFile('schematic', 'JLCEDA')).text();
const boardTab = await select(target.pcb, true);
"""
_CHECK = _READY + r"""
const pcbDrc = await eda.pcb_Drc.checkDetailed({includeGroups: true});
let batch = await eda.pcb_Document.getRatlines();
const rat = {items: [...batch.items], total: batch.total, hasMore: batch.hasMore};
const cursors = new Set();
while (batch.hasMore === true) {
    const cursor = batch.nextCursor;
    check(cursor && !cursors.has(cursor) && rat.items.length < rat.total, 'invalid ratline cursor');
    cursors.add(cursor);
    batch = await eda.pcb_Document.getRatlines({cursor});
    check(batch.total === rat.total && batch.items.length, 'changed ratline list');
    rat.items.push(...batch.items);
    rat.hasMore = batch.hasMore;
}
const pcbNet = await (await eda.pcb_ManufactureData.getNetlistFile('board', 'JLCEDA')).text();
return {ok: true, schDrc, pcbDrc, rat, schNet, pcbNet};
"""

_ENCODE = r"""
const active = await eda.dmt_Pcb.getCurrentPcbInfo();
if (active?.uuid !== target.pcb) throw new Error('wrong PCB selected');
async function encode(file) {
    if (!file?.size) throw new Error('empty export');
    const bytes = new Uint8Array(await file.arrayBuffer());
    let result = '';
    for (let i = 0; i < bytes.length; i += 12000) {
        result += btoa(String.fromCharCode(...bytes.subarray(i, i + 12000)));
    }
    return result;
}
const data = eda.pcb_ManufactureData;
"""
_EXPORT = _ENCODE + r"""
const bom = await encode(await data.getBomFile('bom', 'csv'));
const plots = await encode(await data.getGerberFile());
return {ok: true, bom, plots};
"""


def _invoke(session, work, target, script):
    path = work / "read.js"
    path.write_text("const target = " + json.dumps(target) + ";\n" + script, encoding="utf-8")
    value = _cli("invoke", "--session", session, "--code-file", str(path), "--timeout", "300000")
    _require(isinstance(value, dict) and value.get("ok") is True, "EDA 未返回有效的业务结果")
    return value


def _net(raw):
    doc = json.loads(raw, object_pairs_hook=_unique_object)
    pins, props = {}, {}
    for component in doc["components"].values():
        part = component["props"]
        ref = part["Designator"]
        _require(isinstance(ref, str) and ref.strip() and ref == ref.strip() and ref not in props,
                 "位号无效或重复")
        props[ref] = part
        _require(component["pinInfoMap"], f"{ref} 缺少引脚")
        for key, pin in component["pinInfoMap"].items():
            _require(key and key == pin["number"] and isinstance(pin["net"], str), "引脚或网络名无效")
            pins[ref, key] = pin["net"]
    _require(pins and doc["projectId"], "网表无引脚或工程标识")
    return doc["projectId"], pins, props


def _bom(data, props):
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    text = data.decode(encoding)
    delimiter = "\t" if "\t" in text.partition("\n")[0] else ","
    rows = list(csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter))
    refs = []
    for row in rows:
        group = [v.strip() for v in row["Designator"].split(",")]
        _require(all(group) and len(group) == int(row["Quantity"]), "BOM 数量与位号不符")
        refs.extend(group)
    expected = {ref for ref, p in props.items() if p.get("Add into BOM") != "no"}
    _require(refs and len(refs) == len(set(refs)) and set(refs) == expected, "BOM 位号集合不符")
    return {"bom_rows": len(rows), "bom_parts": len(refs)}


def _plots(data, copper):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = [i for i in archive.infolist() if not i.is_dir()]
        _require(all(i.file_size for i in entries) and
                 len(entries) == len({i.filename.lower() for i in entries}), "光绘包有空文件或重名")
        layers = {Path(i.filename).suffix.upper() for i in entries}
        missing = set(copper).union({".GKO", ".DRL"}) - layers
        _require(not missing, f"缺少 PCB 铜层、板框或钻孔 {sorted(missing)}")
        _require(archive.testzip() is None, "光绘 ZIP CRC 校验失败")
        names = sorted(i.filename for i in entries)
    return {"plot_files": len(entries), "plot_extensions": sorted(layers),
            "copper_layers": copper, "plot_names": names, "crc_ok": True}


def _collect(session, work, target, export, approve, mcu, connector):
    value = _invoke(session, work, target, _CHECK)
    sch, pcb, rat = value["schDrc"], value["pcbDrc"], value["rat"]
    _require(isinstance(sch, list) and isinstance(pcb["state"], str) and
             all(type(n) is int and n >= 0 for n in
                 (pcb["failedItems"], pcb["totalCount"], rat["total"])), "原生检查数据不完整")
    _require(isinstance(pcb["violations"], list) and
             (pcb["state"] != "passed" or not (pcb["violations"] or pcb["failedItems"] or
              pcb["totalCount"] or any(g["count"] for g in pcb["groups"]))), "PCB DRC 状态矛盾")
    _require(rat["hasMore"] is False and isinstance(rat["items"], list) and
             len(rat["items"]) == rat["total"], "飞线列表不完整")
    checks = {"schematic_drc": len(sch), "pcb_state": pcb["state"], "pcb_errors": pcb["failedItems"],
              "ratlines": rat["total"], "schematic_details": sch, "pcb_details": pcb, "rat_details": rat}
    sch_id, sch_pins, sch_parts = _net(value["schNet"])
    pcb_id, pcb_pins, pcb_parts = _net(value["pcbNet"])
    _require(sch_id == pcb_id, "两份网表工程标识不符")
    if "expected" in target:
        for pins in (sch_pins, pcb_pins):
            _require({f"{r}.{p}": v for (r, p), v in pins.items()} == target["expected"],
                     "工程与目标端点表存在意外差异，拒绝导出")
    outputs = {"schematic.net": value["schNet"].encode(), "pcb.net": value["pcbNet"].encode()}
    if export:
        clean = not sch and pcb["state"] == "passed" and rat["total"] == 0
        matched = sch_pins == pcb_pins and sch_parts.keys() == pcb_parts.keys()
        if approve is not None:
            # Keep staging files outside the editor's two-way synchronized project folder.
            for name, payload in outputs.items():
                (work / name).write_bytes(payload)
            nets = compare(work / "schematic.net", work / "pcb.net", mcu=mcu, connector=connector)
            accepted = approve(deepcopy(checks), nets)
            if accepted is not True or not clean or not matched:
                checks["export_skipped"] = True
                return checks, outputs
        _require(clean, "原生检查未通过，禁止制造导出")
        _require(matched, "原理图与 PCB 位号或引脚网络不一致，禁止制造导出")
        data = _invoke(session, work, target, _EXPORT)
        outputs["bom.csv"] = base64.b64decode(data["bom"], validate=True)
        outputs["plots.zip"] = base64.b64decode(data["plots"], validate=True)
        checks.update(_bom(outputs["bom.csv"], pcb_parts))
        checks.update(_plots(outputs["plots.zip"], target["copper"]))
    return checks, outputs


def _preflight():
    doctor = _cli("doctor")
    mode = _cli("mode", "query")
    listing = _cli("session", "list")
    if doctor.get("connected") is not True:
        # A mode query may wake the service. Never open a design without a live bridge.
        doctor = _cli("doctor")
    _require(doctor.get("connected") is True and doctor.get("versionMatch") is True
             and doctor.get("bridgeVersion"), "EDA 服务未连接或 CLI 与桥接版本不符")
    _require(mode.get("mode") in {"ONLINE", "HALF_OFFLINE", "OFFLINE"}, "无法确认当前 EDA 模式")
    return doctor["bridgeVersion"], {str(s["sessionId"]) for s in listing}


def _close(session):
    closed = _cli("session", "close", "--session", session, "--destroy", "true")
    _require(str(closed["sessionId"]) == session and closed["status"] == "closed",
             "专用会话未确认关闭")
    _require(all(str(x["sessionId"]) != session or x["status"] == "closed"
                 for x in _cli("session", "list")), "专用会话仍在运行")


def _owned_session(record, copy, prior):
    return (record.get("sessionId") and str(record["sessionId"]) not in prior
            and record.get("headless") is True and record.get("path")
            and Path(record["path"]).resolve() == copy)


def _recover_open(copy, prior):
    """An open timeout can leave a live session without returning its ID."""
    owned = [item for item in _cli("session", "list")
             if item.get("origin") == "cli" and _owned_session(item, copy, prior)]
    if len(owned) != 1:
        return False
    if owned[0]["status"] == "alive":
        _close(str(owned[0]["sessionId"]))
        return True
    return owned[0]["status"] == "closed"


def _capture(project, out, export, approve, mcu, connector, attachments=False, expected=None):
    _require(project.suffix.lower() == ".eprj3" and project.stem not in {".", ".."} and
             project.is_file() and not project.is_symlink(),
             "请选择已保存的 .eprj3 工程文件")
    project, out = project.resolve(), out.resolve()
    _require(not out.is_relative_to(project.parent) and
             (not out.exists() or (out.is_dir() and not any(out.iterdir()))),
             "输出必须是原工程外的新目录或空目录")
    before = _fingerprints(project)
    target = _identity(project, before)
    if expected is not None:
        target["expected"] = expected
    if export:
        pcb = next(p for p in before if p.suffix == ".epcb2")
        target["copper"] = _copper(project.parent / pcb, target["pcb"])
    version, prior = _preflight()
    work = Path(tempfile.mkdtemp(prefix="newsagent-")).resolve()
    copy = work / project.stem / project.name
    safe_to_remove = True
    try:
        for rel in before:
            dst = copy.parent / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(project.parent / rel, dst)
        _require(_fingerprints(copy) == before, "副本与源工程不一致")
        safe_to_remove = False
        try:
            opened = _cli("open", "--path", str(copy), "--mode", "offline", "--headless", "true")
        except Exception:
            safe_to_remove = _recover_open(copy, prior)
            raise
        _require(_owned_session(opened, copy, prior), "无法证明专用会话归属，未接管")
        session = str(opened["sessionId"])
        try:
            mode = _cli("mode", "query", "--session", session)
            _require(mode["status"] == "alive" and mode["mode"] == opened["mode"] == "OFFLINE",
                     "无法确认专用会话离线运行")
            checks, outputs = _collect(session, work, target, export, approve, mcu, connector)
            if attachments:
                script = _ENCODE + """
const pcbTab = await eda.dmt_EditorControl.openDocument(target.pcb);
await eda.dmt_EditorControl.activateDocument(pcbTab);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(pcbTab, 30000))) throw Error('PCB not ready');
await eda.pcb_Document.zoomToBoardOutline();
await new Promise(r=>setTimeout(r,700));
const board = await encode(await eda.dmt_EditorControl.getCurrentRenderedAreaImage(pcbTab));
const picks = target.placement ? await encode(await data.getPickAndPlaceFile('positions','csv','mm')) : null;
const page = await eda.dmt_EditorControl.openDocument(target.pages[0]);
await eda.dmt_EditorControl.activateDocument(page);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(page,30000)) ||
    (await eda.dmt_Schematic.getCurrentSchematicPageInfo())?.uuid !== target.pages[0] ||
    !(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:60000}))?.ok)
    throw Error('schematic not ready');
const sheets = await encode(await eda.sch_ManufactureData.getPngFile('sheets', {width:3000}));
return {ok:true,board,picks,sheets};
"""
                extra = _invoke(session, work, dict(target, placement="plots.zip" in outputs), script)
                outputs["board.png"] = base64.b64decode(extra["board"], validate=True)
                outputs["sheets.zip"] = base64.b64decode(extra["sheets"], validate=True)
                _require(outputs["board.png"].startswith(b"\x89PNG"), "PCB 图格式错误")
                with zipfile.ZipFile(io.BytesIO(outputs["sheets.zip"])) as archive:
                    _require(archive.testzip() is None and
                             sum(n.lower().endswith(".png") for n in archive.namelist()) == len(target["pages"]),
                             "图页预览不完整")
                if "plots.zip" in outputs:
                    positions = base64.b64decode(extra["picks"], validate=True)
                    _require(len(positions.decode("utf-16" if positions.startswith(b"\xff\xfe")
                                                  else "utf-8-sig").splitlines()) > 1, "贴片坐标为空")
                    outputs["placement.csv"] = positions
        finally:
            _close(session)
            safe_to_remove = True
        _require(_fingerprints(copy) == before == _fingerprints(project),
                 "检查期间工程或副本内容发生变化，结果作废")
    except Exception as exc:
        if not safe_to_remove:
            raise RuntimeError(f"{exc}。未确认会话已结束，保留副本 {work}，请检查 session list") from exc
        raise
    finally:
        if safe_to_remove:
            shutil.rmtree(work)
    checks.update(bridge_version=version, mode="OFFLINE", session_closed=True,
                  source_sha256={p.as_posix(): v for p, v in before.items()})
    outputs["checks.json"] = (json.dumps(checks, indent=2, ensure_ascii=False) + "\n").encode()
    out.mkdir(parents=True, exist_ok=True)
    for name, data in outputs.items():
        with (out / name).open("xb") as stream:
            stream.write(data)
        _require((out / name).read_bytes() == data, f"{name} 落盘校验失败")
    return checks


def capture(project: Path, out: Path, *, export: bool = False,
            approve: Callable[[dict, dict], bool] | None = None,
            mcu: str = "U1", connector: str = "J3", attachments: bool = False, expected=None) -> dict:
    """Save both native netlists and checks. Optional approve(checks, nets) runs before export."""
    try:
        _require(type(export) is bool, "export 必须是布尔值")
        return _capture(Path(project), Path(out), export, approve, mcu, connector, attachments, expected)
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"EDA 采集失败，{exc}") from exc
