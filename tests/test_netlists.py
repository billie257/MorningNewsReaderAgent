import json
import tempfile
import unittest
from pathlib import Path

from newsagent.netlists import compare


SNAPSHOT = Path(__file__).resolve().parents[1] / "examples" / "r3" / "snapshot"
SCH = SNAPSHOT / "schematic.net"
PCB = SNAPSHOT / "pcb.net"


class NetlistsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name) / "changed.net"

    def write(self, doc):
        self.temp.write_text(json.dumps(doc), encoding="utf-8-sig")
        return self.temp

    def test_sanitized_r3_pair(self):
        result = compare(SCH, PCB, mcu="U1", connector="J3")
        self.assertEqual([result[k] for k in ("refs", "pins", "connected", "nets")],
                         [59, 231, 198, 44])
        self.assertEqual(result["differences"], [])
        self.assertEqual(result["connector"]["5"],
                         {"net": "EPD_CS_N", "gpio": 10, "mcu_pin": "18"})
        self.assertEqual(result["gpio_nets"]["8"], "")
        self.assertEqual(result["gpio_nets"]["0"], "BOOT_N")
        self.assertIsNone(result["connector"]["10"]["gpio"])
        self.assertEqual(result["connector"]["1"], result["connector"]["9"])

    def test_both_sides_and_missing_nc_are_detected(self):
        doc = json.loads(PCB.read_text(encoding="utf-8"))
        pins = doc["components"]["J3"]["pinInfoMap"]
        del pins["10"]
        pins["5"]["net"] = "WRONG"
        pins["99"] = {"number": "99", "net": ""}
        result = compare(SCH, self.write(doc), mcu="U1", connector="J3")
        self.assertCountEqual(result["differences"], [
            {"ref": "J3", "pin": "5", "schematic": "EPD_CS_N", "pcb": "WRONG"},
            {"ref": "J3", "pin": "10", "schematic": "", "pcb": None},
            {"ref": "J3", "pin": "99", "schematic": None, "pcb": ""},
        ])
        self.assertEqual(result["connector"]["5"]["gpio"], 10)

    def test_non_default_refs_use_designators_and_not_object_ids(self):
        doc = json.loads(SCH.read_text(encoding="utf-8"))
        doc["components"]["U1"]["props"]["Designator"] = "U33"
        doc["components"]["J3"]["props"]["Designator"] = "X12"
        doc["components"]["U1"]["pinInfoMap"]["18"]["name"] = "GPIO10"
        result = compare(self.write(doc), PCB, mcu="U33", connector="X12")
        self.assertEqual(result["connector"]["5"]["gpio"], 10)
        self.assertEqual({d["ref"] for d in result["differences"]},
                         {"U1", "J3", "U33", "X12"})

    def test_duplicate_designator(self):
        doc = json.loads(SCH.read_text(encoding="utf-8"))
        doc["components"]["extra"] = doc["components"]["U1"]
        with self.assertRaisesRegex(ValueError, "U1"):
            compare(self.write(doc), PCB, mcu="U1", connector="J3")

    def test_duplicate_json_key(self):
        self.temp.write_text('{"components":{},"components":{}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "JSON"):
            compare(self.temp, PCB, mcu="U1", connector="J3")

    def test_ambiguous_routes_are_not_guessed(self):
        for name, net in [("IO8", "EPD_CS_N"), ("IO10", "")]:
            with self.subTest(name=name, net=net):
                doc = json.loads(SCH.read_text(encoding="utf-8"))
                doc["components"]["U1"]["pinInfoMap"]["12"].update(name=name, net=net)
                with self.assertRaisesRegex(ValueError, "GPIO"):
                    compare(self.write(doc), PCB, mcu="U1", connector="J3")

    def test_invalid_pin_fields(self):
        for bad in [{"number": "9"}, {"name": None}, {"net": None}, {"net": " "}]:
            with self.subTest(bad=bad):
                doc = json.loads(SCH.read_text(encoding="utf-8"))
                doc["components"]["J3"]["pinInfoMap"]["5"].update(bad)
                with self.assertRaisesRegex(ValueError, "J3.5"):
                    compare(self.write(doc), PCB, mcu="U1", connector="J3")

    def test_wrong_project_not_compared(self):
        doc = json.loads(PCB.read_text(encoding="utf-8"))
        doc["projectId"] = "other"
        with self.assertRaisesRegex(ValueError, "项目"):
            compare(SCH, self.write(doc), mcu="U1", connector="J3")

    def test_missing_or_empty_netlist_fails(self):
        with self.assertRaises(ValueError):
            compare(self.temp, PCB, mcu="U1", connector="J3")
        for doc in [[], {}, {"components": {}}, {"components": {"x": {}}}]:
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                compare(SCH, self.write(doc), mcu="U1", connector="J3")

    def test_bad_target_rejected(self):
        for mcu, connector in [("U1", "U1"), ("U1", "J66"), ("U99", "J3"),
                               ("U1", "C1")]:
            with self.subTest(mcu=mcu, connector=connector), self.assertRaises(ValueError):
                compare(SCH, PCB, mcu=mcu, connector=connector)


if __name__ == "__main__":
    unittest.main()
