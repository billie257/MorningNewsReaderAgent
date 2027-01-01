"""Read the fixed R3 EasyEDA Pro positive Gerber / Excellon export offline.

Geometry routines adapted from the project's original R3 CAM audit. All
calculations use mm. A true projection_clear is not a production sign-off.
"""
from collections import Counter
from datetime import datetime
import hashlib
import io
import math
from pathlib import Path
import re
import zipfile
import zlib


COPPER = ("Gerber_TopLayer.GTL", "Gerber_InnerLayer1.G1",
          "Gerber_InnerLayer2.G2", "Gerber_BottomLayer.GBL")
OUTLINE = "Gerber_BoardOutlineLayer.GKO"
PTH = "Drill_PTH_Through.DRL"
NPTH = "Drill_NPTH_Through.DRL"
VIA = "Drill_PTH_Through_Via.DRL"
DRILLS = (PTH, NPTH, VIA)
MIL, EPS = .0254, 1e-9
ZONES = {"U1_projection": (2145, 2209, 2855, 2500), "all_layer_keepout": (1540, 2200, 3460, 2500),
         "left": (1540, 2200, 2145, 2500), "right": (2855, 2200, 3460, 2500),
         "lower_margin": (2145, 2200, 2855, 2209)}


def require(ok, context):
    if not ok:
        raise ValueError(context)


def corners(r):
    a, b, c, d = r
    return [(a, b), (c, b), (c, d), (a, d)]


def nearest(p, r):
    return (min(max(p[0], r[0]), r[2]), min(max(p[1], r[1]), r[3]))


def on_segment(p, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    if dx == dy == 0:
        return a
    u = min(1, max(0, ((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy)))
    return a[0]+dx*u, a[1]+dy*u


def line(a, b, r):
    # Closed segment vs closed rectangle. Include crossings with all four sides.
    candidates = [a, b]+[on_segment(c, a, b) for c in corners(r)]
    for i in [0, 1]:
        if a[i] == b[i]:
            continue
        for edge in (r[i], r[i+2]):
            t = (edge-a[i])/(b[i]-a[i])
            if 0 <= t <= 1:
                candidates.append((a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1])))
    return min((math.dist(p, nearest(p, r)), p) for p in candidates)


def polygon(points, r):
    # Includes containment even when no edge touches the query rectangle.
    best = (math.inf, None)
    x, y = r[:2]
    inside = False
    for a, b in zip(points, points[1:]+points[:1]):
        if (a[1] > y) != (b[1] > y) and x < a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]):
            inside = not inside
        best = min(best, line(a, b, r))
    return (0, (x, y)) if inside else best


def ccw(a, b, c, r):
    # Arc candidates: endpoints, extrema, side crossings and radial corner projections.
    def angle(p):
        return math.atan2(p[1] - c[1], p[0] - c[0])
    start = angle(a)
    span = math.tau if a == b else (angle(b)-start) % math.tau
    radius = math.dist(a, c)
    require(radius > 0, "zero arc")
    candidates = [a, b]
    angles = [0, math.pi/2, math.pi, 3*math.pi/2]+[angle(p) for p in corners(r)]
    for x in r[0::2]:
        if abs(x-c[0]) <= radius:
            q = math.acos((x-c[0])/radius)
            angles.extend([q, -q])
    for y in r[1::2]:
        if abs(y-c[1]) <= radius:
            q = math.asin((y-c[1])/radius)
            angles.extend([q, math.pi-q])
    for q in angles:
        if (q-start) % math.tau <= span+1e-12:
            candidates.append((c[0]+radius*math.cos(q), c[1]+radius*math.sin(q)))
    return min((math.dist(p, nearest(p, r)), p) for p in candidates)


def distance(item, r):
    kind, points, radius, meta = item
    if kind == "polygon":
        d, p = polygon(points, r)
    elif kind == "arc":
        d, p = ccw(*points, r)
    else:
        d, p = line(*points, r)
    q = nearest(p, r)
    # Sweep a disc of the aperture radius; obrounds are capsules too.
    if d > 0:
        p = tuple(x+(y-x)*min(radius/d, 1) for x, y in zip(p, q))
    return max(0, d-radius), p, q


def gerber(name, raw):
    """Recognize the exact positive, metric, unrotated dialect emitted for R3."""
    data = raw.decode("ascii").strip().splitlines()
    layer = name.removeprefix("Gerber_").split(".")[0]
    require(data and data[0] == f"G04 Layer: {layer}*" and data[-1] == "M02*", name)
    required = ("%MOMM*%", "%FSLAX45Y45*%", "G75*", "M02*",
                "G04 Scale: 100 percent, Rotated: No, Reflected: No*")
    require(all(data.count(mark) == 1 for mark in required), f"Gerber 单位、坐标或方向不符 {name}")
    items, aps, macros = [], {}, {}
    path = ap = last = section = None
    for no, s in enumerate(data, 1):
        where = f"{name} 第 {no} 行"
        if not s or s in required:
            continue
        if s.startswith("G04 ") and s.endswith("*") and "*" not in s[:-1]:
            if s.endswith(" Start*"):
                require(section is None and s.split()[1] in ("Copper", "Pad", "Via", "Track", "Rect"), where)
                section = s.split()[1]
                last = ap = None
            if s.endswith(" End*"):
                require(section == s.split()[1] and path is None, where)
                section = None
            continue
        if m := re.fullmatch(r"%AM(\w+)\*4,1,(\d+),([0-9.,-]+)\*%", s):
            a = list(map(float, m[3].split(",")))
            require(m[1] not in macros and int(m[2]) >= 3 and all(map(math.isfinite, a))
                    and a[-1] == 0 and len(a) == 2*int(m[2])+3 and a[:2] == a[-3:-1], where)
            macros[m[1]] = list(zip(a[:-1:2], a[1:-1:2]))
            continue
        if m := re.fullmatch(r"%ADD(\d+)(\w+)(?:,([\d.X]+))?\*%", s):
            shape = m[2]
            sizes = list(map(float, m[3].split("X"))) if m[3] else []
            require(m[1] not in aps and all(0 < v < 100 for v in sizes)
                    and ((shape in macros and not sizes)
                         or (shape == "C" and len(sizes) == 1)
                         or (shape in ("O", "R") and len(sizes) == 2)), where)
            aps[m[1]] = shape, sizes
            continue
        if m := re.fullmatch(r"G54D(\d+)\*", s):
            ap = m[1]
            require(ap in aps and path is None, where)
            continue
        if s == "G36*":
            require(path is None and section == "Copper", where)
            path, first = [], no
            continue
        if s == "G37*":
            require(path and len(path) > 3 and path[0] == path[-1], where)
            items.append(("polygon", path, 0, dict(section=section, kind="region", line=first,
                                                   end_line=no, edges=len(path) - 1)))
            path = None
            continue
        m = re.fullmatch(r"G0([13])X(-?\d{1,9})Y(-?\d{1,9})(?:I(-?\d{1,9})J(-?\d{1,9}))?D0([123])\*", s)
        require(m and section is not None and (m[1] == "3") == (m[4] is not None)
                and (m[1] == "1" or m[6] == "1"), f"不支持的光绘指令 {where}")
        p = (int(m[2])/1e5, int(m[3])/1e5)
        prev, last = last, p
        if path is not None:
            require(m[1] == "1" and m[6] == ("1" if path else "2"), where)
            path.append(p)
            continue
        if m[6] == "2":
            continue
        require(ap in aps, where)
        t, w = aps[ap]
        meta = dict(section=section, line=no, aperture="D"+ap, shape=t, size_mm=w)
        if m[6] == "3":
            x, y = p
            meta.update(kind="flash", center_mm=p)
            if t == "C":
                items.append(("capsule", (p, p), w[0]/2, meta))
            elif t == "R":
                a, b = w[0]/2, w[1]/2
                items.append(("polygon", corners((x-a, y-b, x+a, y+b)), 0, meta))
            elif t == "O":
                a, b = (w[0]-min(w))/2, (w[1]-min(w))/2
                items.append(("capsule", ((x-a, y-b), (x+a, y+b)), min(w)/2, meta))
            else:
                items.append(("polygon", [(x+a, y+b) for a, b in macros[t]], 0, meta))
            continue
        require(prev is not None and t == "C", where)
        meta.update(start_mm=prev, end_mm=p)
        if m[1] == "1":
            meta["kind"] = "line"
            items.append(("capsule", (prev, p), w[0]/2, meta))
        else:
            center = (prev[0]+int(m[4])/1e5, prev[1]+int(m[5])/1e5)
            error = abs(math.dist(center, prev) - math.dist(center, p))
            require(error < .000011, where)
            meta.update(kind="arc", radius_mismatch_mm=error)
            items.append(("arc", (prev, p, center), w[0]/2 + error, meta))
    require(path is None and section is None and items, name)
    return items


def holes(name, raw):
    tools, key, points = {}, None, []
    data = raw.decode("ascii").strip().splitlines()
    typ = "NON_PLATED" if name == NPTH else "PLATED"
    header = ("M48", "METRIC,LZ,0000.00000", "%", "G05", "G90", "M30")
    require(data and data[0] == ";TYPE="+typ and data[-1] == "M30"
            and [s for s in data if s in header] == list(header), name)
    decimal = r"(\d{1,4}(?:\.\d{1,5})?)"
    xy = "X" + decimal + "Y" + decimal
    for no, s in enumerate(data, 1):
        if not s or s.startswith(";") or s in header:
            continue
        where = f"{name} 第 {no} 行"
        if m := re.fullmatch(r"T(\d+)C"+decimal, s):
            require(m[1] not in tools and float(m[2]) > 0, where)
            tools[m[1]] = float(m[2])
        elif m := re.fullmatch(r"T(\d+)", s):
            key = m[1]
            require(key in tools, where)
        else:
            m = re.fullmatch(xy + "(?:G85" + xy + ")?", s)
            require(m and key in tools and no > data.index("G90")+1, where)
            a = (float(m[1]), float(m[2]))
            b = (float(m[3]), float(m[4])) if m[3] else a
            points.append(("capsule", (a, b), tools[key]/2,
                           dict(file=name, line=no, tool="T"+key, diameter_mm=tools[key],
                                start_mm=a, end_mm=b, npth=name == NPTH)))
    require(points, name)
    return points


def report(items, rect, drills):
    measured, hits = [], []
    for item in items:
        gap, p, q = distance(item, rect)
        meta = item[3]
        if gap <= EPS:
            match = [h[3] for h in drills if h[3]["npth"] and meta["kind"] == "flash"
                     and meta["shape"] == "C" and item[1] == h[1] and item[2] == h[2]]
            hits.append(dict(**meta, exact_npth=match))
            if match:
                continue
        measured.append((gap, meta, p, q))
    require(measured, "未找到可核验的铜图元")
    gap, meta, p, q = min(measured, key=lambda v: v[0])
    witness = min(math.dist(p, on_segment(p, *h[1])) - h[2] for h in drills)
    return dict(raw_intersections=len(hits), details=hits, raw_gap_mm=0 if hits else gap,
                intersections_excluding_exact_npth=sum(not hit["exact_npth"] for hit in hits),
                nearest_excluding_exact_npth=dict(gap_mm=gap, gap_mil=gap/MIL, edge_mm=p,
                    zone_mm=q, edge_to_nearest_drill_mm=witness, source=meta))


def _batch(files):
    """One native export may straddle a whole-second boundary between files."""
    versions, times = set(), []
    for name in (OUTLINE, *COPPER, *DRILLS):
        head, end = (";EasyEDA Pro Client v", "") if name in DRILLS else ("G04 EasyEDA Pro v", "*")
        headers = [line for line in files[name].decode("ascii").splitlines() if line.startswith(head)]
        require(len(headers) == 1, f"导出头缺失或重复 {name}")
        found = re.fullmatch(re.escape(head) + r"(\d+(?:\.\d+)+), (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)"
                             + re.escape(end), headers[0])
        require(found, f"导出头无效 {name}")
        versions.add(found[1])
        times.append(datetime.strptime(found[2], "%Y-%m-%d %H:%M:%S"))
        if name == OUTLINE:
            stamp = headers[0]
    require(len(versions) == 1 and (max(times) - min(times)).total_seconds() <= 1,
            f"光绘与钻孔导出批次不同 {sorted(versions)} {min(times)} 至 {max(times)}")
    return stamp


def _decode_archive(binary):
    with zipfile.ZipFile(io.BytesIO(binary)) as z:
        entries = z.infolist()
        names = z.namelist()
        require(len(entries) <= 64 and sum(i.file_size for i in entries) <= 16*1024**2,
                "超出 R3 单板光绘包范围")
        require(len(set(n.casefold() for n in names)) == len(names), "光绘文件名重复")
        need = {*COPPER, *DRILLS, OUTLINE}
        relevant = {n for n in names if n.upper().endswith((".GKO", ".GTL", ".GBL", ".DRL"))
                    or re.search(r"\.G\d+$", n, re.I)}
        require(relevant == need, "R3 板框、四铜层或三份钻孔清单不符")
        require(z.testzip() is None, "光绘 CRC 校验失败")
        files = {name: z.read(name) for name in need}
    stamp = _batch(files)
    outline = gerber(OUTLINE, files[OUTLINE])
    contour = [(0, 0), (0, 63.5), (91.44, 63.5), (91.44, 0), (0, 0)]
    require([item[1] for item in outline] == list(zip(contour, contour[1:]))
            and all(item[3]["kind"] == "line" for item in outline), "板框与 R3 不符")
    return files, stamp


def _drills(files):
    by_file = {name: holes(name, files[name]) for name in DRILLS}
    # EasyEDA exports via through-holes again in a separate file.
    shapes = {name: Counter((h[1], h[2]) for h in entries) for name, entries in by_file.items()}
    require(shapes[VIA] <= shapes[PTH], "过孔与金属化通孔清单不一致")
    require(all(count == 1 for shape in shapes.values() for count in shape.values()), "单份钻孔文件内存在重复孔")
    require(len(by_file[PTH]) >= 98 and len(by_file[VIA]) >= 89 and len(by_file[NPTH]) >= 6,
            "钻孔数少于已核验 R3 基线")
    drills = by_file[PTH] + by_file[NPTH]
    counts = {name: len(entries) for name, entries in by_file.items()}
    counts["physical"] = len(drills)
    return drills, counts


def _check_layer(name, items, counts):
    kinds = Counter(item[3]["section"] for item in items)
    require(kinds["Pad"] >= (243 if name == COPPER[0] else 13)
            and kinds["Via"] == counts[VIA] and kinds["Track"] > 0, f"光绘内容不完整 {name}")
    if name == COPPER[1]:
        require(any(item[3]["kind"] == "region" for item in items), "缺内层 1 地铜区域")
    if name == COPPER[0]:
        # Anchor to the module's two long pad rows. The board outline alone
        # would not detect an unrelated layout or a displaced module.
        pads = {m["center_mm"] for _, _, _, m in items
                if m["kind"] == "flash" and m["section"] == "Pad" and m["shape"] == "R"}
        anchors = {(x, (3840701 + 127000*i)/1e5) for x in (54.74995, 72.25005) for i in range(14)}
        require(anchors <= pads, "U1 焊盘位置与固定 R3 投影不符")


def _tidy(x):
    if isinstance(x, float):
        return round(x, 9)
    if isinstance(x, dict):
        return {k: _tidy(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_tidy(v) for v in x]
    return x


def check(plots: Path) -> dict:
    """Inspect exported copper and drill geometry, rejecting unrecognized input."""
    plots = Path(plots)
    require(plots.stat().st_size <= 16*1024**2, "超出 R3 光绘包大小限制")
    binary = plots.read_bytes()
    try:
        files, stamp = _decode_archive(binary)
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error) as exc:
        raise ValueError("无法完整读取光绘 ZIP") from exc
    drills, counts = _drills(files)
    boxes = {key: tuple(x*MIL for x in box) for key, box in ZONES.items()}
    layers, totals = {}, {}
    for name in COPPER:
        raw = files[name]
        items = gerber(name, raw)
        _check_layer(name, items, counts)
        layers[name] = dict(sha256=hashlib.sha256(raw).hexdigest(),
                            objects=Counter(o[3]["kind"] for o in items),
                            max_arc_radial_allowance_mm=max(o[3].get("radius_mismatch_mm", 0) for o in items),
                            zones={k: report(items, r, drills) for k, r in boxes.items()})
    for key, rect in boxes.items():
        results = [layer["zones"][key] for layer in layers.values()]
        totals[key] = dict(
            raw_intersections=sum(z["raw_intersections"] for z in results),
            intersections_excluding_exact_npth=sum(z["intersections_excluding_exact_npth"] for z in results),
            min_gap_excluding_exact_npth_mm=min(z["nearest_excluding_exact_npth"]["gap_mm"] for z in results),
            drills=[h[3] for h in drills if distance(h, rect)[0] <= EPS])
    projection = totals["U1_projection"]
    clear = not (projection["raw_intersections"] or projection["drills"])
    whole = totals["all_layer_keepout"]
    expected_hole = (87.757, 59.817)
    expected = [h for h in whole["drills"] if h["npth"] and h["start_mm"] == h["end_mm"] == expected_hole
                and h["diameter_mm"] == 3.19999]
    blocked = (not clear or whole["intersections_excluding_exact_npth"] > 0
               or len(expected) != len(whole["drills"]) or len(expected) > 1)
    notes = ["限 R3 固定范围的标称 CAM 几何复核，不能据此签核生产。未读取 EDA 内的禁布规则。",
             "边界相切计入命中。仅单列与非金属化圆孔精确同心同径的圆闪图元。"]
    if expected:
        notes.append("右侧扩展区与右上安装孔相交。复核钻孔对位公差和紧固件。")
    if blocked:
        notes.append("发现投影命中或扩展区未排除的铜或孔，请按层和文件行号复查。")
    notes.append("仍需检查天线下方基材、屏背板、电池、外壳，并实测射频。")
    return _tidy(dict(status="BLOCK" if blocked else "REVIEW", projection_clear=clear,
                      source_zip_sha256=hashlib.sha256(binary).hexdigest(), source_size=len(binary),
                      export=stamp, board_mil=[0, 0, 3600, 2500], closed_boxes_mil_xyxy=ZONES,
                      drill_counts=counts, summary=totals, layers=layers, notes=notes))
