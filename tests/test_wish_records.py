"""Check the published evidence chain without assuming a local EDA installation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from newsagent import cost, planner, report


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence/v0.2"


class PublishedWishes(unittest.TestCase):
    def test_parent_plan_and_evidence_chain(self):
        previous = None
        for i, action in enumerate(["mono", "color", "cost"], 1):
            folder = EVIDENCE / str(i)
            state = report.read(folder / "state.json")
            request = report.read(folder / "request.json")
            plan = report.read(folder / "plan.json")
            self.assertTrue(state["complete"])
            self.assertFalse(state["production_release"])
            self.assertEqual(previous, state["parent_id"])
            self.assertEqual(previous, request["data"]["parent_id"])
            self.assertEqual(state["task"], request["data"]["task"])
            self.assertEqual(action, state["action"])
            self.assertEqual(action, plan["action"])
            self.assertEqual(plan, state["plan"])
            self.assertEqual(plan["request_id"], request["request_id"])
            self.assertEqual(plan["request_id"], planner.fingerprint(request["data"]))
            previous = planner.digest((folder / "state.json").read_bytes())

    def test_live_builds_and_contact_changes(self):
        for i in (1, 2):
            folder = EVIDENCE / str(i)
            s = report.read(folder / "state.json")
            self.assertEqual("native", s["mode"])
            self.assertEqual(s["build"], report.read(folder / "build-check.json"))
            self.assertEqual(s["build"]["status"], "compiled")
            self.assertEqual(s["build"]["source_sha256"], s["support"]["display.yaml"])
            self.assertFalse(s["build"]["board_tested"])
            for name, expected in s["support"].items():
                raw = (folder / name).read_bytes()
                if name.endswith(".csv"):
                    raw = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                self.assertEqual(expected, planner.digest(raw), name)
            checks = s["checks"]
            self.assertEqual(s["files"], checks["source_sha256"])
            self.assertTrue(checks["session_closed"])
            self.assertEqual([0, 0, 0], [checks[k] for k in ("schematic_drc", "pcb_errors", "ratlines")])
            self.assertEqual(231, s["electrical"]["pins"])
            self.assertEqual("MATCH", s["electrical"]["verdict"])
            cam = report.read(folder / "antenna.json")
            self.assertEqual(s["artifacts"]["plots.zip"], cam["source_zip_sha256"])
            self.assertEqual("REVIEW", cam["status"])
            self.assertTrue(cam["projection_clear"])
            if i == 2:
                self.assertEqual(s["sync"], report.read(folder / "sync.json"))
                self.assertEqual(set(s["sync"]["changes"]), {"U1.23", "J3.9"})
                self.assertTrue(s["sync"]["session_closed"])
                self.assertEqual(21, s["electrical"]["power_controls"]["pwr"])

    def test_cost_preserves_project_and_can_be_recomputed(self):
        previous = report.read(EVIDENCE / "2/state.json")
        s = report.read(EVIDENCE / "3/state.json")
        for key in ("files", "support"):
            self.assertEqual(previous[key], s[key])
        with TemporaryDirectory() as temp:
            library = Path(temp) / "library.csv"
            raw = (EVIDENCE / "2/library.csv").read_bytes()
            library.write_bytes(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
            actual = cost.optimize(library, 9, Path(temp) / "output")
        self.assertEqual(actual, report.read(EVIDENCE / "3/procurement/cost.json"))
        self.assertEqual(s["pricing"]["status"], "PARTIAL")
        self.assertEqual(s["pricing"]["savings"], "3.7662")
