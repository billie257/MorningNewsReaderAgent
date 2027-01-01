"""Offline same-SKU procurement comparison. No substitutions or orders."""
import csv
from datetime import date
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import re


_LOCAL = Path(__file__).resolve().parent
DEFAULT_QUOTES = _LOCAL / "examples/wishes/cost/quotes.json"
if not DEFAULT_QUOTES.is_file():
    DEFAULT_QUOTES = _LOCAL.parent / "examples/wishes/cost/quotes.json"

_BOM = ("sku", "mpn", "refs", "per_board", "required", "status", "order", "remaining")
_COMPARE = ("sku", "refs", "required", "status", "moq", "multiple", "stock", "base_qty",
            "base_unit", "baseline", "order", "unit", "optimized", "extra_units", "savings",
            "currency", "observed_on", "source")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"报价字段或编号重复 {key}")
        result[key] = value
    return result


def _positive(n):
    return type(n) is int and 0 < n <= 10**12


def _bom(raw, quantity):
    if not _positive(quantity):
        raise ValueError("主板数量须为正整数")
    table = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    fields = {"位号", "立创编号", "制造商型号", "每板采购数量"}
    header = table.fieldnames or []
    if not fields.issubset(header) or len(set(header)) != len(header):
        raise ValueError("器件表缺少必需列或列名重复")
    parts, excluded, seen = {}, [], set()
    for row in table:
        if None in row or None in row.values():
            raise ValueError(f"第 {table.line_num} 行列数不符")
        ref, sku, mpn, count = (row[k].strip() for k in
                                ("位号", "立创编号", "制造商型号", "每板采购数量"))
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", ref) or ref.upper() in seen:
            raise ValueError(f"位号无效或重复 {ref}")
        seen.add(ref.upper())
        if count == "0":
            excluded.append(ref)
            continue
        if not re.fullmatch(r"[1-9][0-9]{0,8}", count) or not re.fullmatch(r"C[0-9]+", sku) or not mpn:
            raise ValueError(f"{ref} 的采购数量、立创编号或型号无效")
        part = parts.setdefault(sku, dict(sku=sku, mpn=mpn, per_board=0, refs=[]))
        if part["mpn"] != mpn:
            raise ValueError(f"{sku} 同一编号对应不同型号")
        part["per_board"] += int(count)
        part["refs"].append(ref)
        part["required"] = part["per_board"] * quantity
    if not parts:
        raise ValueError("没有待采购的器件")
    return parts, excluded


def _quotes(raw, parts):
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    fields = {"supplier", "observed_on", "currency", "unit", "tax", "shipping", "basis", "items"}
    if not isinstance(data, dict) or set(data) != fields or not isinstance(data["items"], dict):
        raise ValueError("报价字段不完整或含未知条件，参照 quotes.json")
    for k in fields - {"items"}:
        if not isinstance(data[k], str) or not data[k].strip():
            raise ValueError(f"报价条件缺失 {k}")
    date.fromisoformat(data["observed_on"])
    if (not re.fullmatch("[A-Z]{3}", data["currency"]) or data["unit"] != "piece"
            or data["tax"] not in ("included", "excluded", "as_displayed")
            or data["shipping"] != "excluded"):
        raise ValueError("仅接受单一币种、按件计价、统一税费条件且不含运费的报价")
    required = {"mpn", "source", "moq", "multiple", "stock", "tiers"}
    for sku, q in data["items"].items():
        if not isinstance(q, dict) or not required <= q.keys() <= required | {"cache_age", "note"}:
            raise ValueError(f"{sku} 报价字段缺失或混入其他条件")
        if not re.fullmatch(r"C[0-9]+", sku) or not isinstance(q["mpn"], str) or not q["mpn"].strip():
            raise ValueError(f"{sku} 缺少有效编号或型号")
        if sku in parts and q["mpn"] != parts[sku]["mpn"]:
            raise ValueError(f"{sku} 报价型号与器件表不一致")
        if not isinstance(q["source"], str) or not q["source"].strip():
            raise ValueError(f"{sku} 缺报价来源")
        if not (_positive(q["moq"]) and _positive(q["multiple"])
                and type(q["stock"]) is int and q["stock"] >= 0):
            raise ValueError(f"{sku} 起订量、购买倍数或库存无效")
        if not isinstance(q["tiers"], list) or not q["tiers"]:
            raise ValueError(f"{sku} 缺阶梯价，未报价时请省略整条记录")
        last = 0
        for tier in q["tiers"]:
            if not isinstance(tier, list) or len(tier) != 2:
                raise ValueError(f"{sku} 阶梯格式无效")
            n, price = tier
            if not _positive(n) or n <= last or (not last and n != q["moq"]):
                raise ValueError(f"{sku} 阶梯须从起订量开始并严格递增")
            if (not isinstance(price, str) or not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,8})?", price)
                    or Decimal(price) <= 0):
                raise ValueError(f"{sku} 单价须为正十进制字符串")
            last = n
    return data


def _price(part, quote):
    if quote is None:
        return dict(part, status="missing", baseline=None, optimized=None, savings=None)
    line = {**part, **quote, "status": "unavailable", "baseline": None, "optimized": None, "savings": None}
    step, stock = quote["multiple"], quote["stock"]
    need = max(part["required"], quote["moq"])
    # All-units pricing makes the first admissible quantity of each tier sufficient.
    candidates = {((max(need, start) + step - 1) // step) * step for start, _ in quote["tiers"]}
    costs = []
    for n in sorted(candidates):
        if n > stock:
            break
        price = next(p for start, p in reversed(quote["tiers"]) if start <= n)
        costs.append((Decimal(price) * n, n, price))
    if not costs:
        return line
    baseline, base_qty, base_unit = costs[0]
    best, order, unit = min(costs)
    line.update(status="priced", base_qty=base_qty, base_unit=base_unit, baseline=str(baseline),
                order=order, unit=unit, optimized=str(best), extra_units=order - base_qty,
                remaining=order - part["required"], savings=str(baseline - best))
    return line


def _csv(path, columns, rows):
    def cell(value):
        if isinstance(value, list):
            return " ".join(value)
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(cell(row.get(key)) for key in columns)


def _markdown(r):
    tax = {"included": "含税", "excluded": "不含税", "as_displayed": "按页面显示，实际税费待核"}[r["tax"]]
    lines = [
        f"# {r['boards']} 块主板的同料号采购比较",
        "",
        f"{r['status']} · {r['priced']}/{r['parts']} 种料可计价 · {r['currency']} / 件",
        "",
        f"取数日期 {r['observed_on']}，{tax}，不含运费。仅比较器件料款。",
        "基准已合并相同料号，并向上补足起订量和购买倍数。只有整行总价降低时才建议多买。",
        "",
    ]
    if r["priced"] and not r["extra_units"]:
        lines += [f"可计价部分基准与建议小计均为 {r['baseline']} {r['currency']}，"
                  "无需额外采购，未发现能降低总价的数量调整。", ""]
    elif r["priced"]:
        lines += [
            f"可计价部分小计从 {r['baseline']} 降至 {r['optimized']}，"
            f"预计节省 {r['savings']} {r['currency']}（{r['savings_pct']}%），"
            f"比基准多买 {r['extra_units']} 件。仅适用于本批采购，单台装配用量不变。", "",
            "| 立创编号 | 位号 | 需求 | 基准数量 × 单价 | 建议数量 × 单价 | 多买 | 节省 |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for row in r["lines"]:
            if row.get("extra_units"):
                lines.append(f"| {row['sku']} | {', '.join(row['refs'])} | {row['required']} | "
                             f"{row['base_qty']} × {row['base_unit']} | {row['order']} × {row['unit']} | "
                             f"{row['extra_units']} | {row['savings']} |")
    if r["status"] != "COMPLETE":
        lines += ["", "**整板采购金额待补。** 以下料号未计入基准和优化，不能据此推算整板降幅。"]
    for key, label in (("missing", "未报价"), ("unavailable", "库存不足"), ("excluded", "每板采购量为零")):
        if r[key]:
            lines.append(f"- {label}　" + "、".join(r[key]))
    lines += ["", "[合并清单](bom.csv) · [逐料号金额与来源](comparison.csv) · [报价及计算记录](cost.json)",
              "", "数据仅供复核。下单前复询实际价格、库存、税费和运费。未更改器件、设计或提交订单。"]
    return "\n".join(lines) + "\n"


def optimize(library: Path, quantity: int, out: Path, quotes: Path | None = None) -> dict:
    """Compare identical SKUs for a fixed number of boards, writing only a fresh output."""
    raw_library = Path(library).read_bytes()
    raw_quotes = (DEFAULT_QUOTES if quotes is None else Path(quotes)).read_bytes()
    try:
        parts, excluded = _bom(raw_library, quantity)
    except csv.Error as exc:
        raise ValueError(f"器件表格式错误 {exc}") from exc
    data = _quotes(raw_quotes, parts)
    prices = data.pop("items")
    lines = [_price(parts[k], prices.get(k)) for k in sorted(parts)]
    priced = [x for x in lines if x["status"] == "priced"]
    status = "COMPLETE" if len(priced) == len(lines) else "PARTIAL" if priced else "UNPRICED"
    result = dict(data, status=status, boards=quantity, parts=len(parts), priced=len(priced),
                  excluded=excluded, lines=lines, baseline=None, optimized=None, savings=None,
                  savings_pct=None, extra_units=None, order_total=None,
                  missing=[x["sku"] for x in lines if x["status"] == "missing"],
                  unavailable=[x["sku"] for x in lines if x["status"] == "unavailable"],
                  sha256={"library": hashlib.sha256(raw_library).hexdigest(),
                          "quotes": hashlib.sha256(raw_quotes).hexdigest()})
    if priced:
        base = sum(Decimal(x["baseline"]) for x in priced)
        best = sum(Decimal(x["optimized"]) for x in priced)
        result.update(baseline=str(base), optimized=str(best), savings=str(base - best),
                      savings_pct=f"{(base - best) * 100 / base:.2f}",
                      extra_units=sum(x["extra_units"] for x in priced),
                      order_total=str(best) if status == "COMPLETE" else None)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("采购比较需要新的空目录")
    _csv(out / "bom.csv", _BOM, lines)
    _csv(out / "comparison.csv", _COMPARE, [{**data, **row} for row in lines])
    (out / "cost.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "cost.md").write_text(_markdown(result), encoding="utf-8")
    return result
