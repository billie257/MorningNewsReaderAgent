"""Compare saved R3 board geometry against the approved monochrome or color change.

This is a read-only, revision-specific check. It does not run EDA, infer copper
continuity, validate embedded library geometry or replace native DRC.
"""
from collections import Counter, defaultdict
import json
import math
from pathlib import Path

from .netlists import _unique_object


# Five segments of the old VCC spur. The via and the feed to J3.1 must remain.
_SPUR_IDS = ("104ce05f62c916c3", "2cf9d3a96f981805", "6fbfbbaddaadf045",
             "4c11be6489faa140", "d988bd8b76c5dbe0")
_SPUR = ((2283.145, 1106.855), (2283.145, 1085), (2303.145, 1065),
         (2656.855, 1065), (2676.855, 1085), (2676.855, 1166.772))
_PWR = ((2625, 1461.697), (2625, 1360), (2676.855, 1308.145), (2676.855, 1166.772))
_CHANGES = {"J3.9": ["EPD_3V3", "EPD_PWR"], "U1.23": ["", "EPD_PWR"]}
_UI = {"META", "PRIMITIVE", "CANVAS", "ACTIVE_LAYER", "PREFERENCE", "SILK_OPTS"}


def _require(valid, message):
    if not valid:
        raise ValueError(message)


def _parse(text):
    return json.loads(text, object_pairs_hook=_unique_object)


def _records(folder):
    """Read only the PCB DOCHEAD partition. Other partitions may contain similar primitives."""
    manifests = list(folder.glob("*.eprj3"))
    pcbs = list((folder / "pcb").rglob("*.epcb2"))
    _require(len(manifests) == len(pcbs) == 1, "需要一个文件夹工程索引和一个 PCB 文件")
    index = _parse(manifests[0].read_text(encoding="utf-8-sig"))
    boards = index["profile"]["pcbs"]
    _require(index["format"] == "folder" and len(boards) == 1, "仅核验单 PCB 文件夹工程")
    uuid = next(iter(boards.values()))["uuid"]
    result = defaultdict(dict)
    active = seen = False
    with pcbs[0].open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            raw, sep, body = line.rstrip("\r\n").removesuffix("|").partition("||")
            _require(sep, "PCB 记录缺分隔符")
            header = _parse(raw)
            kind = header["type"]
            if kind == "DOCHEAD":
                info = _parse(body)
                active = info["docType"] == "PCB"
                if active:
                    _require(not seen and info["uuid"] == uuid, "PCB 文档重复或标识与索引不符")
                    seen = True
                continue
            if not active or kind in _UI:
                continue
            ident = header["id"]
            if not body:  # Deleted record, for example the default empty NET rule selector.
                result[kind].pop(ident, None)
                continue
            _require(ident not in result[kind], f"{kind} 图元标识重复")
            value = _parse(body)
            _require(isinstance(value, dict), f"{kind} 内容无效")
            value.pop("zIndex", None)
            result[kind][ident] = value
    _require(seen, "找不到 PCB 实际文档")
    return result


def _stable(value):
    """Order-independent object fields. Ignore floating noise far below a micro-mil."""
    if isinstance(value, dict):
        return tuple(sorted((k, _stable(v)) for k, v in value.items()))
    if isinstance(value, list):
        return tuple(map(_stable, value))
    if type(value) is bool:
        return ("bool", value)
    if isinstance(value, float):
        _require(math.isfinite(value), "非有限数值")
        return round(value, 8)
    return value


def _symbols(folder, board):
    """Cross-check the 59 physical part bindings, excluding power flags and drawing frames."""
    files = list((folder / "sch").rglob("*.esch2"))
    _require(len(files) == 4, "基线应包含四个原理图页")
    devices, symbols, footprints, refs = {}, set(), set(), {}
    for path in [*files, *list((folder / "pcb").rglob("*.epcb2"))]:
        part = page = None
        components, attrs = {}, defaultdict(dict)
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                raw, _, body = line.rstrip("\r\n").removesuffix("|").partition("||")
                if not raw or not body:
                    continue
                header = _parse(raw)
                kind = header["type"]
                if kind == "DOCHEAD":
                    part = _parse(body)
                    category, uid = part["docType"], part["uuid"]
                    if category == "SCH_PAGE":
                        _require(page is None, "单个原理图文件出现重复图页")
                        page = uid
                    elif category == "SYMBOL":
                        symbols.add(uid)
                    elif category == "FOOTPRINT":
                        footprints.add(uid)
                    continue
                _require(part is not None, "缺少文档头")
                if category == "DEVICE" and kind == "META":
                    props = _parse(body).get("attributes", {})
                    link = (props.get("Symbol"), props.get("Footprint"))
                    _require(devices.setdefault(uid, link) == link, "同一器件有不同库绑定")
                elif category == "SCH_PAGE" and kind == "COMPONENT":
                    components[header["id"]] = _parse(body)
                elif category == "SCH_PAGE" and kind == "ATTR":
                    item = _parse(body)
                    attrs[item["parentId"]][item["key"]] = item["value"]
        for cid, item in components.items():
            a = attrs[cid]
            ref = a.get("Designator")
            if not ref:
                continue
            _require(ref not in refs, f"原理图位号重复 {ref}")
            # Also preserve assignment to the original sheet and symbol part.
            refs[ref] = (a["Device"], a["Symbol"], a.get("Footprint"), page,
                         a.get("Unique ID"), item["partId"], item["x"], item["y"],
                         item["rotation"], item["isMirror"])
    board_attrs = defaultdict(dict)
    for attr in board["ATTR"].values():
        board_attrs[attr["parentId"]][attr["key"]] = attr["value"]
    _require(len(refs) == len(board["COMPONENT"]) == 59, "需要与 R3 对应的 59 个带位号器件")
    for cid in board["COMPONENT"]:
        a = board_attrs[cid]
        ref = a["Designator"]
        device, symbol, footprint, *_ = refs[ref]
        base_symbol, base_fp = devices[device]
        # TP1/TP2 inherit the footprint via Device rather than a board ATTR override.
        actual_fp = a.get("Footprint") or base_fp
        _require(a["Device"] == device and symbol == base_symbol and symbol in symbols and
                 actual_fp == (footprint or base_fp) and actual_fp in footprints,
                 f"{ref} 原理图器件与 PCB 封装绑定不一致")
        refs[ref] += (actual_fp,)
    return refs


def _line(item):
    record = item.copy()
    a = record.pop("startX"), record.pop("startY")
    b = record.pop("endX"), record.pop("endY")
    return _stable(record), tuple(sorted((a, b)))


def _tracks(board, revised, color):
    old, new = board["LINE"], revised["LINE"]
    expected = Counter(_line(v) for v in old.values())
    if color:
        def segment(net, width, a, b):
            style = {"partitionId": "", "groupId": 0, "netName": net, "layerId": 1,
                     "width": width, "locked": False}
            return _stable(style), tuple(sorted((a, b)))

        for uid, a, b in zip(_SPUR_IDS, _SPUR, _SPUR[1:]):
            spur = segment("EPD_3V3", 16, a, b)
            _require(uid in old and _line(old[uid]) == spur, f"基线供电支线有误 {uid}")
            _require(uid not in new, f"旧供电支线仍存在 {uid}")
            expected[spur] -= 1
        for a, b in zip(_PWR, _PWR[1:]):
            expected[segment("EPD_PWR", 8, a, b)] += 1
    actual = Counter(_line(v) for v in new.values())
    _require(actual == expected, f"LINE 走线与许可范围不符，少 {(expected-actual).total()} 段，"
                                f"多 {(actual-expected).total()} 段")


def _pads(board):
    refs = {v["parentId"]: v["value"] for v in board["ATTR"].values()
            if v["key"] == "Designator"}
    _require(refs and len(set(refs.values())) == len(refs) and refs.keys() == board["COMPONENT"].keys(),
             "器件位号缺失或重复")
    pads = {}
    for ident, item in board["PAD_NET"].items():
        tag, owner, number, pad = _parse(ident)
        endpoint = f"{refs[owner]}.{number}"
        _require(tag == "PAD_NET" and (endpoint, pad) not in pads and isinstance(item["padNet"], str),
                 f"{endpoint} 焊盘记录不完整")
        pads[endpoint, pad] = item
    return pads


def _verify_pads(board, revised, color):
    old, new = _pads(board), _pads(revised)
    _require(old.keys() == new.keys(), "焊盘编号或同号物理焊盘集合发生变化")
    changes = _CHANGES if color else {}
    seen = set()
    for (endpoint, pad), item in old.items():
        wanted = item.copy()
        if endpoint in {"J3.1", *_CHANGES}:
            seen.add(endpoint)
            initial = "EPD_3V3" if endpoint == "J3.1" else _CHANGES[endpoint][0]
            _require(item["padNet"] == initial, f"基线 {endpoint} 网络不符")
        if endpoint in changes:
            wanted["padNet"] = changes[endpoint][1]
        _require(_stable(new[endpoint, pad]) == _stable(wanted), f"PAD_NET {endpoint} 焊盘 {pad} 变更不符")
    _require(seen == {"J3.1", *_CHANGES}, "缺少 J3.1、J3.9 或 U1.23")
    return len(old)


def _geometry(kind, ident, value):
    """Keep rule, net and layer identities. Compare free primitives by content."""
    data = value.copy()
    if kind == "LAYER":
        data = {k: data[k] for k in ("layerId", "layerType", "use", "locked")}
    elif kind == "REGION":
        data["prohibitType"] = sorted(data["prohibitType"])
    elif kind == "POURED":
        # Fill ids and contour order can change on rebuild. Retain the actual copper.
        fills = []
        for shape in data["pourFill"]:
            fill = shape.copy()
            fill.pop("id", None)
            fill["path"] = sorted(fill["path"], key=repr)
            fills.append(fill)
        data["pourFill"] = sorted(fills, key=repr)
    elif kind == "COMPONENT":
        # Placement must stay bound to the same component, not merely the same set of sites.
        data["componentId"] = ident
    elif kind == "ATTR" and data["layerId"] in (3, 4):
        data = {k: data[k] for k in ("parentId", "key", "value")}
    if kind in {"POLY", "PAD", "VIA", "STRING", "REGION", "ATTR", "COMPONENT"}:
        return _stable(data)
    return ident, _stable(data)


def _inventory(board):
    summary = Counter()
    silk = Counter()
    for kind, items in board.items():
        if kind in {"LINE", "PAD_NET"}:
            continue
        for ident, item in items.items():
            if kind == "STRING" and item["layerId"] in (3, 4):
                silk[_stable(item)] += 1
            else:
                summary[kind, _geometry(kind, ident, item)] += 1
    return summary, silk


def _verify(base, revised, color):
    _require(type(color) is bool, "color 必须为布尔值")
    old, new = _records(base), _records(revised)
    outlines = sum(p.get("polyType") == "BOARD_OUTLINE" for p in old["POLY"].values())
    holes = sum(p.get("hole") is not None and p.get("plated") is False for p in old["PAD"].values())
    keepouts = sum(r.get("regionType") == "PROHIBIT" for r in old["REGION"].values())
    _require(outlines and holes and keepouts and old["VIA"] and old["LINE"] and old["POUR"]
             and old["POURED"], "缺少基线板框、安装孔、禁布区、过孔、走线或覆铜")
    count = _verify_pads(old, new, color)
    symbols = _symbols(base, old)
    _require(symbols == _symbols(revised, new), "原理图符号或器件绑定有变化")
    _tracks(old, new, color)
    expected, before = _inventory(old)
    actual, after = _inventory(new)
    if color:
        # A new named net is needed as well as the two actual pad assignments.
        names = {_parse(ident)[1]: ident for ident in new["NET"]}
        _require("EPD_PWR" in names and "EPD_3V3" in names, "缺少 EPD_PWR 或 EPD_3V3 网络")
        expected["NET", _geometry("NET", names["EPD_PWR"], old["NET"][names["EPD_3V3"]])] += 1
    if expected != actual:
        kinds = sorted({k for k, _ in (expected - actual) + (actual - expected)})
        raise ValueError("超出允许改动的 PCB 对象 " + ", ".join(kinds))
    return dict(ok=True, color=color, outlines=outlines, mounting_holes=holes, keepouts=keepouts,
                components=len(old["COMPONENT"]), symbols=len(symbols), pads=count, vias=len(old["VIA"]),
                tracks_before=len(old["LINE"]), tracks_after=len(new["LINE"]),
                removed_tracks=5 if color else 0, added_tracks=3 if color else 0,
                pad_changes={k: list(v) for k, v in _CHANGES.items()} if color else {},
                pours=len(old["POUR"]), silkscreen_changes=max((before-after).total(), (after-before).total()))


def verify(base: Path, revised: Path, *, color: bool) -> dict:
    """Compare two saved project directories. Raise ValueError on any unapproved change."""
    try:
        return _verify(Path(base), Path(revised), color)
    except (OSError, KeyError, AttributeError, IndexError, TypeError, RecursionError) as exc:
        raise ValueError(f"无法核验已保存 PCB 记录，{exc}") from exc
