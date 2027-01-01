import contextlib
import io
import shutil
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from newsagent import cli, firmware, netlists, planner, report, review


class GateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.harness = report.read(cli.BASE / "harness.json")
        self.panel = report.read(cli.BASE / "panels/mono.json")
        self.fw = firmware.read_pins(cli.BASE / "firmware/morning.yaml")
        self.snap = cli.BASE / "snapshot"
        self.checks = report.read(self.snap / "checks.json")
        self.nets = netlists.compare(self.snap / "schematic.net", self.snap / "pcb.net",
                                     mcu="U1", connector="J3")

    def result(self):
        return review.evaluate(self.nets, self.checks, self.fw, self.harness, self.panel)

    def test_unknown_power_driver_and_shared_pin(self):
        self.panel["power"] = "independent"
        pwr = self.nets["connector"]["9"]
        pwr.update(net="EPD_MOSI", gpio=9)
        self.assertEqual(self.result()["verdict"], "BLOCK")
        pwr.update(net="ENABLE", gpio=8)
        self.assertEqual(self.result()["verdict"], "REVIEW")

    def test_both_netlists_can_agree_but_break_usb(self):
        self.nets["gpio_nets"]["19"] = "CHANGED"
        self.assertEqual(self.result()["findings"][0]["code"], "PROTECTED_NET")
        self.assertEqual(self.result()["verdict"], "BLOCK")

    def test_conflicting_board_details(self):
        self.checks["pcb_details"] = dict(state="passed", failedItems=0, totalCount=1)
        with self.assertRaises(ValueError):
            self.result()

    def test_late_failure_suppresses_manufacturing_files(self):
        def compile_ok(path, out):
            return dict(status="compiled", source_sha256=planner.digest(path.read_bytes()))

        def fake_native(project, folder, *, export, approve, **kwargs):
            self.assertTrue(export)
            self.assertTrue(approve(self.checks, self.nets))
            shutil.copytree(self.snap, folder)
            for filename in ("bom.csv", "plots.zip"):
                (folder / filename).write_bytes(b"test")
            return dict(self.checks, session_closed=True, crc_ok=True)

        task = report.read(cli.BASE / "cases.json")["A"]["task"]
        req = planner.request(task, self.harness, self.panel)
        plan = dict(request_id=req["request_id"], steps=list(review.STEPS),
                    aliases={k: review.ROLES[k] for k in self.harness["pins"].values()},
                    cs_count=1, power="shared")
        out = self.root / "run"
        args = ["review", "--case", "A", "--project", str(self.root / "reader/index.eprj3"),
                "--compile", "--export", "--provider", "openai", "--model", "mock",
                "--out", str(out)]
        with (patch("newsagent.cli.native.capture", side_effect=fake_native) as capture,
              patch("newsagent.cli.firmware.compile_firmware", side_effect=compile_ok),
              patch("newsagent.planner.consult", side_effect=[(plan, {}), RuntimeError("model failure")]),
              contextlib.redirect_stderr(io.StringIO())):
            self.assertEqual(cli.main(args), 3)
        capture.assert_called_once()
        self.assertFalse(list(out.rglob("plots.zip")))
        self.assertFalse(list(out.rglob("bom.csv")))
        self.assertEqual(report.read(out / "error.json")["usable"], False)


if __name__ == "__main__":
    unittest.main()
