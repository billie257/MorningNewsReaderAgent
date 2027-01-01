"""Recheck public evidence offline without replaying an LLM or a board build."""
import hashlib
from pathlib import Path
import unittest
from zipfile import ZipFile

from newsagent import cli, firmware, netlists, planner, report, review
from tools.package_skill import FILES


ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / "evidence" / "v0.1"


class PublicRecords(unittest.TestCase):
    def test_distributed_skill_matches_current_sources(self):
        with ZipFile(ROOT / "packages/morning-news-reader-agent.zip") as package:
            names = {"morning-news-reader-agent/" + filename for filename in FILES}
            self.assertEqual(set(package.namelist()), names)
            self.assertEqual(len(names), len(package.namelist()))
            for filename in FILES:
                self.assertEqual(package.read("morning-news-reader-agent/" + filename),
                                 (ROOT / filename).read_bytes().replace(b"\r\n", b"\n"), filename)

    def test_verify_input_hashes_and_recompute_findings(self):
        for case in "ABCD":
            with self.subTest(case=case):
                folder = RECORDS / case
                record = report.read(folder / "report.json")
                args = cli.parser().parse_args(record["command"][3:])
                files, hashes, panel, harness, req = cli.inputs(args)
                self.assertEqual(args.case, case)
                self.assertEqual(record["request_id"], req["request_id"])
                for name, sha in hashes.items():
                    self.assertEqual(record["sha256"][name], sha)
                plan = planner.validate(record["plan"], req)
                snap = cli.BASE / "snapshot"
                nets = netlists.compare(snap / "schematic.net", snap / "pcb.net",
                                        mcu=harness["mcu"], connector=harness["connector"])
                self.assertEqual(record["netlist"], nets)
                checks = record["checks"]
                if args.project:
                    self.assertTrue(checks["session_closed"])
                    board = ROOT / "designs/R3/MorningNews-R3"
                    self.assertEqual(len(checks["source_sha256"]), 8)
                    for name, expected in checks["source_sha256"].items():
                        target = (board / name).resolve()
                        self.assertTrue(target.is_relative_to(board.resolve()))
                        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), expected)
                    self.assertEqual(record["build"]["source_sha256"], hashes["firmware"])
                    self.assertEqual(record["build"]["status"], "compiled")
                else:
                    for name in ("schematic.net", "pcb.net", "checks.json"):
                        self.assertEqual(planner.digest((snap / name).read_bytes()), record["sha256"][name])
                actual = review.evaluate(nets, checks, firmware.read_pins(files["firmware"]),
                                         harness, panel, plan)
                for key, expected in actual.items():
                    self.assertEqual(record[key], expected)
                self.assertEqual(record["exit"], cli.EXIT[actual["verdict"]])
                answer = report.read(folder / "diagnosis.json")
                self.assertEqual(answer.pop("model"), record["model"])
                planner.validate_diagnosis(answer, planner.diagnosis_request(record))
                self.assertEqual((folder / "report.md").read_text("utf-8"), report.markdown(record))

    def test_gate_and_repair(self):
        a = report.read(RECORDS / "A/report.json")
        b = report.read(RECORDS / "B/report.json")
        self.assertEqual(b["export"]["status"], "已阻止")
        self.assertTrue(b["checks"]["export_skipped"])
        self.assertEqual(a["delta"], report.delta(b, a))
        self.assertEqual(a["export"]["status"], "已导出供复核")
        self.assertTrue(a["checks"]["crc_ok"])
        self.assertEqual(set(a["export"]["sha256"]), {"bom.csv", "plots.zip"})
