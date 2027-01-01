"""Exercise the real pre-export electrical checks on offline netlist fixtures."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from newsagent import display, native, netlists, reader, report, wishes


SNAPSHOT = reader.ROOT / "examples/r3/snapshot"


class WishGateTests(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(TemporaryDirectory()))
        self.checks = report.read(SNAPSHOT / "checks.json")

    def paired(self, color, pcb_color=None):
        """Apply only the two specified changes to disposable snapshot copies."""
        if pcb_color is None:
            pcb_color = color
        for name, changed in (("schematic.net", color), ("pcb.net", pcb_color)):
            doc = report.read(SNAPSHOT / name)
            if changed:
                for ref, pin in (("U1", "23"), ("J3", "9")):
                    doc["components"][ref]["pinInfoMap"][pin]["net"] = "EPD_PWR"
            (self.out / name).write_text(json.dumps(doc), encoding="utf-8")
        return netlists.compare(self.out / "schematic.net", self.out / "pcb.net",
                                mcu="U1", connector="J3")

    def test_expected_changes_only_the_two_contacts(self):
        mono = reader.expected(False)
        self.assertEqual(231, len(mono))
        self.assertEqual(("EPD_3V3", "EPD_3V3", ""), (mono["J3.1"], mono["J3.9"], mono["U1.23"]))
        self.assertEqual({**mono, "U1.23": "EPD_PWR", "J3.9": "EPD_PWR"}, reader.expected(True))

    def test_both_variants_match_their_actual_firmware(self):
        for color in (False, True):
            with self.subTest(color=color):
                folder = self.out / ("color" if color else "mono")
                if color:
                    display.adapt(wishes.FIXTURE, folder, pwr_gpio=21)
                else:
                    display.baseline(wishes.FIXTURE, folder)
                result = reader.evaluate(folder, self.checks, self.paired(color), color)
                self.assertEqual(("MATCH", 231), (result["verdict"], result["pins"]))
                self.assertEqual({"enable": 14, "pwr": 21} if color else {"enable": 14},
                                 result["power_controls"])

    def test_color_rejects_old_pcb_and_old_supply(self):
        display.adapt(wishes.FIXTURE, self.out, pwr_gpio=21)
        with self.assertRaisesRegex(RuntimeError, "双网表差异"):
            reader.evaluate(self.out, self.checks, self.paired(True, pcb_color=False), True)
        with self.assertRaisesRegex(RuntimeError, "J3 网络"):
            reader.evaluate(self.out, self.checks, self.paired(False), True)

    def test_wrong_power_gpio_cannot_pass_with_matching_netlists(self):
        display.adapt(wishes.FIXTURE, self.out, pwr_gpio=21)
        path = self.out / "display.yaml"
        path.write_bytes(path.read_bytes().replace(b"GPIO21", b"GPIO17"))
        with self.assertRaisesRegex(RuntimeError, "受控供电"):
            reader.evaluate(self.out, self.checks, self.paired(True), True)

    def test_even_matching_netlists_cannot_change_unrelated_contacts(self):
        capture = {"schDrc": [], "pcbDrc": {"state": "passed", "failedItems": 0, "totalCount": 0,
                                            "violations": [], "groups": []},
                   "rat": {"total": 0, "items": [], "hasMore": False}}
        for field, name in (("schNet", "schematic.net"), ("pcbNet", "pcb.net")):
            doc = report.read(SNAPSHOT / name)
            doc["projectId"] = "offline-test"
            doc["components"]["C1"]["pinInfoMap"]["1"]["net"] = "GND"
            capture[field] = json.dumps(doc)
        with patch.object(native, "_invoke", return_value=capture) as invoke:
            with self.assertRaisesRegex(RuntimeError, "目标端点表"):
                native._collect("fixture", self.out, {"expected": reader.expected(False)},
                                True, None, "U1", "J3")
            invoke.assert_called_once()
