"""Synthetic CAM counterexamples and optional replay of a locally exported ZIP."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from newsagent import rf


ROOT = Path(__file__).resolve().parents[1]
LOCAL = [ROOT / "runs" / name / "eda/plots.zip" for name in ("live1", "live2", "proof1", "proof2", "proof2b")]
RECT = (1, 1, 2, 2)


def sample(commands):
    data = "\n".join(("G04 Layer: TopLayer*", "G04 Scale: 100 percent, Rotated: No, Reflected: No*",
                      "%MOMM*%", "%FSLAX45Y45*%", "%ADD10C,1.0*%", "G75*",
                      "G04 Pad Start*", "G54D10*", commands, "G04 Pad End*", "M02*"))
    return rf.gerber(rf.COPPER[0], data.encode("ascii"))


def drill(xy):
    data = "\n".join((";TYPE=NON_PLATED", "M48", "METRIC,LZ,0000.00000",
                      "T01C1.0", "%", "G05", "G90", "T01", xy, "M30"))
    return rf.holes(rf.NPTH, data.encode("ascii"))


class Geometry(unittest.TestCase):
    def test_region_can_cover_entire_rectangle(self):
        self.assertEqual(0, rf.polygon([(0, 0), (3, 0), (3, 3), (0, 3)], RECT)[0])
        self.assertAlmostEqual(.5, rf.line((0, .5), (3, .5), RECT)[0])

    def test_arc_extremum_and_distinct_chord(self):
        rect = (-.1, .95, .1, 1.05)
        self.assertEqual(0, rf.ccw((1, 0), (-1, 0), (0, 0), rect)[0])
        self.assertGreater(rf.line((1, 0), (-1, 0), rect)[0], .9)
        self.assertGreater(rf.ccw((-1, 0), (1, 0), (0, 0), rect)[0], .9)

    def test_contact_counted_by_aperture_and_slot_radius(self):
        sweep = sample("G01X0Y50000D02*\nG01X300000Y50000D01*")[0]
        slot = drill("X0.0Y0.5G85X3.0Y0.5")[0]
        for item in (sweep, slot):
            self.assertEqual(0, rf.distance(item, RECT)[0])

    def test_only_exact_npth_match_gets_a_separate_result(self):
        items = sample("G01X150000Y150000D03*\nG01X400000Y400000D03*")
        hole = drill("X1.5Y1.5")
        before = rf.report(items, RECT, hole)
        self.assertEqual(1, before["raw_intersections"])
        self.assertEqual(0, before["intersections_excluding_exact_npth"])
        hole[0][3]["npth"] = False
        for case in (hole, drill("X1.5Y1.50001")):
            self.assertEqual(1, rf.report(items, RECT, case)["intersections_excluding_exact_npth"])

    def test_reject_unknown_polarity_and_incomplete_region(self):
        for command in ("%LPC*%", "G02X0Y0I1J1D01*", "G37*", "G54D66*", "G01X0Y0D01*"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                sample(command)

    def test_batch_boundary_and_mixed_exports(self):
        layer = b"G04 EasyEDA Pro v4.1.148, 2027-01-01 23:59:59*"
        drill = b";EasyEDA Pro Client v4.1.148, 2027-01-02 00:00:00"
        files = {k: layer for k in (*rf.COPPER, rf.OUTLINE)}
        files.update({k: drill for k in rf.DRILLS})
        self.assertEqual(layer.decode(), rf._batch(files))
        for bad in (drill.replace(b"00:00:00", b"00:00:01"), drill.replace(b".148", b".149"),
                    drill + b"\n" + drill, b"", b"invalid"):
            with self.subTest(header=bad), self.assertRaises(ValueError):
                rf._batch({**files, rf.PTH: bad})
        with self.assertRaises(ValueError):
            rf._batch({**files, rf.COPPER[1]: layer.replace(b":59*", b":58*")})

    def test_incomplete_zip_is_not_clear(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "test.zip"
            p.write_bytes(b"bad zip")
            with self.assertRaises(ValueError):
                rf.check(p)
            with zipfile.ZipFile(p, "w") as z:
                z.writestr(rf.OUTLINE, b"outline")
            with self.assertRaisesRegex(ValueError, "四铜层"):
                rf.check(p)


@unittest.skipUnless(any(p.is_file() for p in LOCAL), "本地未保留 R3 光绘包")
class RealExports(unittest.TestCase):
    def test_local_exports(self):
        for path in LOCAL:
            if not path.is_file():
                continue
            with self.subTest(name=path):
                r = rf.check(path)
                self.assertEqual(r, json.loads(json.dumps(r, allow_nan=False)))
                self.assertTrue(r["projection_clear"])
                self.assertEqual("REVIEW", r["status"])
                self.assertEqual(104, r["drill_counts"]["physical"])
                self.assertEqual(4, len(r["layers"]))
                proj = r["summary"]["U1_projection"]
                self.assertEqual((0, [], .254), (proj["raw_intersections"], proj["drills"],
                                               proj["min_gap_excluding_exact_npth_mm"]))
                side = r["summary"]["right"]
                self.assertEqual(4, side["raw_intersections"])
                self.assertEqual(1, len(side["drills"]))
                self.assertEqual(0, side["intersections_excluding_exact_npth"])
                self.assertEqual(.0254, side["min_gap_excluding_exact_npth_mm"])

    def test_counterexamples_on_ephemeral_copies(self):
        source = next(p for p in LOCAL if p.is_file())
        with zipfile.ZipFile(source) as z:
            files = {name: z.read(name) for name in z.namelist()}
        changes = [
            (rf.COPPER[-1], b"G04 Track End*", b"G01X6300000Y6000000D01*\nG04 Track End*", False),
            (rf.NPTH, b"M30", b"X63.0Y60.0\nM30", False),
            (rf.NPTH, b"X87.757Y59.817", b"X87.757Y59.81699", True),
            (rf.COPPER[0], b"X5474995Y5491701D03", b"X5474895Y5491701D03", None),
        ]
        with TemporaryDirectory() as tmp:
            for i, (name, old, new, clear) in enumerate(changes):
                self.assertIn(old, files[name])
                tmpzip = Path(tmp) / f"test-{i}.zip"
                with zipfile.ZipFile(tmpzip, "w") as z:
                    for key, raw in files.items():
                        z.writestr(key, raw.replace(old, new, 1) if name == key else raw)
                if clear is None:
                    with self.assertRaisesRegex(ValueError, "U1"):
                        rf.check(tmpzip)
                    continue
                result = rf.check(tmpzip)
                self.assertIs(clear, result["projection_clear"])
                self.assertEqual("BLOCK", result["status"])
