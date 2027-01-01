"""Offline checks against immutable quotes and small synthetic edge cases."""
import csv
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest

from newsagent.cost import DEFAULT_QUOTES, optimize


ROOT = Path(__file__).resolve().parents[1]
R3 = ROOT / "designs/R3/review/library.csv"


class Procurement(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        self.library = self.root / "library.csv"
        self.library.write_text("位号,立创编号,制造商型号,每板采购数量\n"
                                "C1,C11,part,1\nC2,C11,part,1\nTP1,,,0\n", encoding="utf-8")
        self.q = {"mpn": "part", "moq": 4, "multiple": 4, "stock": 24,
                  "source": "test", "tiers": [[4, "1.00"], [10, "0.70"], [16, "0.49"]]}
        self.quotes = {"currency": "CNY", "tax": "included", "shipping": "excluded",
                       "unit": "piece", "supplier": "Fixture", "observed_on": "2026-12-31",
                       "basis": "仅测试用虚拟报价", "items": {"C11": self.q}}

    def calculate(self, qty=4):
        path = self.root / "quotes.json"
        path.write_text(json.dumps(self.quotes), encoding="utf-8")
        return optimize(self.library, qty, self.out, path)

    def test_public_example(self):
        r = optimize(R3, 9, self.out)
        self.assertEqual(("PARTIAL", 39, 32), (r["status"], r["parts"], r["priced"]))
        self.assertEqual((55, 495), tuple(sum(x[k] for x in r["lines"]) for k in ("per_board", "required")))
        self.assertEqual(set(r["excluded"]), {"C101", "C102", "TP1", "TP2"})
        self.assertEqual(["C23098", "C302049", "C861454", "C96453"], r["missing"])
        self.assertEqual(["C132554", "C2913202", "C519438"], r["unavailable"])
        self.assertIsNone(r["order_total"])
        self.assertEqual(("115.4472", "111.6810", "3.7662", "3.26", 14),
                         tuple(r[k] for k in ("baseline", "optimized", "savings", "savings_pct", "extra_units")))
        self.assertEqual(35, len(json.loads(DEFAULT_QUOTES.read_bytes())["items"]))
        cap = next(row for row in r["lines"] if row["sku"] == "C2167669")
        self.assertEqual((36, 40, 50, 10, 14), tuple(cap[k] for k in
                         ("required", "base_qty", "order", "extra_units", "remaining")))
        self.assertEqual(r, json.loads((self.out / "cost.json").read_bytes()))
        for name in ("bom.csv", "comparison.csv"):
            with (self.out / name).open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(39, len(rows))
            self.assertTrue(all(not x["order"] for x in rows if x["status"] != "priced"))
        self.assertIn("3.7662", (self.out / "cost.md").read_text(encoding="utf-8"))

    def test_one_board_no_artificial_saving(self):
        r = optimize(R3, 1, self.out)
        self.assertEqual(0, Decimal(r["savings"]))
        self.assertEqual(0, r["extra_units"])

    def test_later_tier_beats_base_when_next_does_not(self):
        r = self.calculate()
        self.assertEqual("COMPLETE", r["status"])
        self.assertEqual("7.84", r["order_total"])
        self.assertEqual("8.00", r["baseline"])
        self.assertEqual("0.16", r["savings"])
        self.assertEqual(8, r["extra_units"])

    def test_bound_by_stock_and_use_aligned_tier(self):
        self.q["stock"] = 13
        self.q["tiers"][1][1] = "0.60"
        row = self.calculate()["lines"][0]
        self.assertEqual((12, "7.20", "0.80"), (row["order"], row["optimized"], row["savings"]))

    def test_equal_cost_favors_less_surplus(self):
        self.q["tiers"][2][1] = "0.50"
        self.assertEqual(8, self.calculate()["lines"][0]["order"])

    def test_no_price_or_short_stock_never_means_free(self):
        self.q["stock"] = 7
        with self.library.open("a", encoding="utf-8") as f:
            f.write("R1,C999,other,1\n")
        r = self.calculate()
        self.assertEqual(("UNPRICED", ["C11"], ["C999"]),
                         (r["status"], r["unavailable"], r["missing"]))
        for f in ("order_total", "baseline", "optimized", "savings", "savings_pct"):
            self.assertIsNone(r[f])

    def test_mixed_terms_bad_tiers_and_inconsistent_model_fail(self):
        for changes in ({"currency": "USD"}, {"shipping": "included"}, {"mpn": "other"},
                        {"stock": True}, {"multiple": 0}, {"moq": 2}, {"tiers": [[4, "0"]]},
                        {"tiers": [[4, "1"], [4, "2"]]}, {"tiers": [[4, "NaN"]]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.quotes["items"]["C11"] = dict(self.q, **changes)
                self.calculate()
        self.assertFalse(self.out.exists())

    def test_duplicate_keys_must_not_hide_prices(self):
        path = self.root / "quotes.json"
        path.write_text('{"items": {}, "items": {}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重复"):
            optimize(self.library, 1, self.out, path)

    def test_no_ambiguous_count_or_destructive_reuse(self):
        for n in (0, -1, True, 2.5):
            with self.subTest(qty=n), self.assertRaises(ValueError):
                self.calculate(n)
        self.calculate()
        with self.assertRaisesRegex(ValueError, "空目录"):
            self.calculate()
        with self.library.open("a", encoding="utf-8") as f:
            f.write("c1,C11,part,1\n")
        with self.assertRaisesRegex(ValueError, "重复"):
            self.calculate()
