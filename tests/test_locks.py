"""Mutation tests for R3 lock checks. Inputs are metadata only, not usable CAD libraries."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from newsagent import locks


def _segment(a, b, name="EPD_3V3", width=16):
    return {"partitionId": "", "groupId": 0, "netName": name, "layerId": 1,
            "startX": a[0], "startY": a[1], "endX": b[0], "endY": b[1],
            "width": width, "locked": False}


def _fixture():
    pads = {f'["PAD_NET","{ref}","{n}","{physical}"]': {"padNet": net} for ref, n, physical, net in (
        ("display", "1", "supply", "EPD_3V3"), ("display", "9", "switch", "EPD_3V3"),
        ("module", "23", "control", ""), ("module", "1", "a", "GND"), ("module", "1", "b", "GND"))}
    lines = {uid: _segment(a, b) for uid, a, b in
             zip(locks._SPUR_IDS, locks._SPUR, locks._SPUR[1:])}
    lines["feed"] = _segment((2250, 1106.855), locks._SPUR[0])
    return {
        "COMPONENT": {"display": {"x": 123, "angle": 90, "layerId": 1, "locked": False},
                      "module": {"x": 42, "angle": 0, "layerId": 1, "locked": True}},
        "ATTR": {"d": {"key": "Designator", "value": "J3", "layerId": 3, "parentId": "display"},
                 "u": {"key": "Designator", "value": "U1", "layerId": 3, "parentId": "module"}},
        "NET": {'["NET","EPD_3V3"]': {"retLine": True}},
        "PAD_NET": pads, "LINE": lines,
        "POLY": {"outline": {"polyType": "BOARD_OUTLINE", "path": [0, 10, 20]}},
        "REGION": {"rf": {"regionType": "PROHIBIT", "locked": True, "layerId": 12,
                          "prohibitType": ["TRACK", "COPPER", "FILL", "PLANE"]}},
        "PAD": {"mount": {"plated": False, "hole": {"width": 125.984}}},
        "VIA": {"feed": {"netName": "EPD_3V3", "centerX": 2283.145}},
        "POUR": {"ground": {"netName": "GND", "layerId": 15}},
        "POURED": {"ground": {"pourFill": [{"id": "old", "path": [[1, 2], [3, 4]]}]}},
        "STRING": {"label": {"text": "R3", "layerId": 3}},
    }


def _color(old):
    board = deepcopy(old)
    for uid in locks._SPUR_IDS:
        del board["LINE"][uid]
    points = ((2625, 1461.697), (2625, 1360), (2676.855, 1308.145), (2676.855, 1166.772))
    for i, (start, end) in enumerate(zip(points, points[1:])):
        board["LINE"][f"added{i}"] = _segment(start, end, "EPD_PWR", 8)
    for key in ('["PAD_NET","display","9","switch"]', '["PAD_NET","module","23","control"]'):
        board["PAD_NET"][key]["padNet"] = "EPD_PWR"
    board["NET"]['["NET","EPD_PWR"]'] = {"retLine": True}
    return board


class LockTest(unittest.TestCase):
    def setUp(self):
        self.old = _fixture()

    def verify(self, new, color=True):
        with patch.object(locks, "_records", side_effect=[self.old, new]), \
                patch.object(locks, "_symbols", return_value={}):
            return locks.verify(Path("before"), Path("after"), color=color)

    def test_real_r3_bindings(self):
        folder = Path(__file__).resolve().parents[1] / "designs" / "R3" / "MorningNews-R3"
        result = locks.verify(folder, folder, color=False)
        self.assertEqual((result["symbols"], result["components"], result["pads"]), (59, 59, 239))
        self.assertEqual((result["mounting_holes"], result["keepouts"]), (4, 1))
        self.assertEqual((result["tracks_before"], result["vias"]), (502, 89))
        board = locks._records(folder)
        change = next(attr for attr in board["ATTR"].values() if attr["key"] == "Footprint")
        change["value"] = "mismatch"
        with self.assertRaisesRegex(ValueError, "封装绑定"):
            locks._symbols(folder, board)

    def test_color_delta(self):
        result = self.verify(_color(self.old))
        self.assertEqual((result["removed_tracks"], result["added_tracks"]), (5, 3))
        self.assertEqual(result["pads"], 5)
        self.assertEqual(result["pad_changes"], {"J3.9": ["EPD_3V3", "EPD_PWR"],
                                                  "U1.23": ["", "EPD_PWR"]})
        json.dumps(result)

    def test_reject_crossover(self):
        with self.assertRaises(ValueError):
            self.verify(_color(self.old), color=False)
        with self.assertRaises(ValueError):
            self.verify(deepcopy(self.old))

    def test_does_not_count_silk_as_copper(self):
        candidate = deepcopy(self.old)
        candidate["STRING"]["label"]["text"] = "V1"
        candidate["POURED"]["ground"]["pourFill"][0].update(id="new", path=[[3, 4], [1, 2]])
        self.assertEqual(self.verify(candidate, color=False)["silkscreen_changes"], 1)
        candidate["STRING"]["label"]["layerId"] = 1
        with self.assertRaisesRegex(ValueError, "STRING"):
            self.verify(candidate, color=False)

    def test_reject_copper_and_placement_edits(self):
        for kind, ident, edit in [
            ("COMPONENT", "display", {"x": 124}), ("COMPONENT", "module", {"angle": 180}),
            ("COMPONENT", "module", {"locked": False}), ("COMPONENT", "display", {"layerId": 2}),
            ("VIA", "feed", {"centerX": 2284}), ("PAD", "mount", {"plated": True}),
            ("REGION", "rf", {"prohibitType": ["TRACK"]}), ("REGION", "rf", {"locked": False}),
            ("POLY", "outline", {"path": [0, 10, 19]}), ("POUR", "ground", {"layerId": 2}),
            ("POURED", "ground", {"pourFill": [{"path": [[1, 9], [3, 4]]}]}),
            ("LINE", "feed", {"endY": 1100}), ("LINE", "added1", {"width": 7}),
            ("LINE", "added2", {"layerId": 2}), ("LINE", "added0", {"netName": "GND"}),
        ]:
            with self.subTest(kind=kind, ident=ident, edit=edit):
                new = _color(self.old)
                new[kind][ident].update(edit)
                with self.assertRaisesRegex(ValueError, kind):
                    self.verify(new)

    def test_spur_and_duplicate_segment(self):
        for ident, segment in (("old", self.old["LINE"][locks._SPUR_IDS[0]]),
                               ("double", self.old["LINE"]["feed"])):
            new = _color(self.old)
            new["LINE"][ident] = segment
            with self.assertRaisesRegex(ValueError, "LINE"):
                self.verify(new)

    def test_j3_pin_1_and_repeated_ground_pad(self):
        for key in ('["PAD_NET","display","1","supply"]', '["PAD_NET","module","1","b"]'):
            new = _color(self.old)
            new["PAD_NET"][key]["padNet"] = "EPD_PWR"
            with self.assertRaisesRegex(ValueError, "PAD_NET"):
                self.verify(new)

    def test_only_board_partition_counts(self):
        def record(kind, ident, props, ticket=1):
            return json.dumps(dict(type=kind, id=ident, ticket=ticket)) + "||" + json.dumps(props) + "|\n"
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "pcb").mkdir()
            (folder / "index.eprj3").write_text(json.dumps(
                {"format": "folder", "profile": {"pcbs": {"b": {"uuid": "b"}}}}), encoding="utf-8")
            pcb = folder / "pcb" / "b.epcb2"
            board = record("DOCHEAD", "", {"docType": "PCB", "uuid": "b"})
            library = record("DOCHEAD", "", {"docType": "FOOTPRINT", "uuid": "f"})
            pcb.write_text(library + record("LINE", "non-board", {}) + board +
                           record("LINE", "trace", {"width": 8, "zIndex": 3}, ticket=50) + library,
                           encoding="utf-8")
            self.assertEqual(locks._records(folder)["LINE"], {"trace": {"width": 8}})
            pcb.write_text(board + board, encoding="utf-8")
            with self.assertRaises(ValueError):
                locks._records(folder)
