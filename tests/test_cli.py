"""Offline CLI integration tests. E/F mutate temporary snapshots only."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from newsagent import cli


BASE = Path(__file__).resolve().parents[1] / "examples" / "r3"
CS_PATH = "U1.18 → EPD_CS_N → J3.5"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def mono_plan(request):
    return {
        "request_id": request["request_id"],
        "steps": ["power", "selects", "wiring"],
        "aliases": {"VCC": "vcc", "GND": "gnd", "DIN": "mosi", "SCLK": "clk",
                    "CS": "cs", "DC": "dc", "RST": "rst", "BUSY": "busy", "PWR": "pwr"},
        "cs_count": 1, "power": "shared",
    }


def explain_cs(request):
    return {
        "request_id": request["request_id"], "verdict": "BLOCK", "codes": ["GPIO_MISMATCH"],
        "analysis": "J3.5 对应 GPIO10，请将固件片选从 GPIO8 改回 GPIO10 后复验。",
    }


class CliTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        for name in ("native.capture", "firmware.compile_firmware", "model_api.build_opener"):
            self.enterContext(patch("newsagent." + name, side_effect=AssertionError(name)))
        self.ask = self.enterContext(patch(
            "newsagent.model_api.ask", side_effect=AssertionError("Unexpected API call")
        ))

    def invoke(self, expected, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main([str(a) for a in args])
        self.assertEqual(code, expected, err.getvalue() or out.getvalue())
        if expected == 3:
            self.assertIn("ERROR", err.getvalue())
        return out.getvalue()

    def review(self, name, case, expected, *args):
        out = self.root / name
        text = self.invoke(expected, "review", "--case", case, "--out", out, *args)
        if expected == 3:
            error = read(out / "error.json")
            self.assertEqual(error["exit"], 3)
            self.assertIs(error["usable"], False)
            self.assertFalse((out / "report.json").exists())
            return error
        result = read(out / "report.json")
        self.assertEqual(result["exit"], expected)
        self.assertEqual(result["verdict"], ("MATCH", "BLOCK", "REVIEW")[expected])
        self.assertEqual(result["case"], case)
        self.assertEqual(result["build"]["status"], "未执行")
        self.assertEqual(result["export"]["status"], "未请求")
        self.assertEqual(text.strip(), (out / "report.md").read_text("utf-8").strip())
        self.assertIn(result["verdict"], text)
        for issue in result["findings"]:
            self.assertIn(issue["code"], text)
        return result

    def test_a_baseline(self):
        result = self.review("baseline", "A", 0)
        self.assertEqual(result["model"]["mode"], "offline")
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["netlist"]["differences"], [])
        self.assertEqual(result["netlist"]["pins"], 231)
        self.assertEqual(result["selects"], {"required": 1, "available": 1})
        self.assertEqual(len(result["trace"]), 6)
        for row in result["trace"]:
            self.assertIsNotNone(row["board_gpio"])
            self.assertEqual(row["board_gpio"], row["firmware_gpio"])
        self.ask.assert_not_called()

    def test_b_and_repair_with_previous(self):
        bad = self.review("bad", "B", 1)
        self.assertEqual(bad["netlist"]["differences"], [])
        issue, = bad["findings"]
        self.assertEqual((issue["code"], issue["location"]), ("GPIO_MISMATCH", CS_PATH))
        cs, = [t for t in bad["trace"] if t["signal"] == "cs"]
        self.assertEqual((cs["board_gpio"], cs["firmware_gpio"]), (10, 8))
        lines = (BASE / "firmware" / "cs8.yaml").read_text("utf-8").splitlines()
        self.assertEqual(lines[cs["line"] - 1].strip(), "cs_pin: GPIO8")
        self.assertIn("GPIO10", issue["fix"])
        fixed = self.review("fixed", "A", 0, "--previous", self.root / "bad" / "report.json")
        self.assertEqual(fixed["delta"], {
            "resolved": ["GPIO_MISMATCH @ " + CS_PATH], "remaining": [], "new": [],
            "changed_inputs": ["firmware"],
        })
        self.assertEqual([t for t in bad["trace"] if t["signal"] != "cs"],
                         [t for t in fixed["trace"] if t["signal"] != "cs"])

    def test_c_second_select_is_required_but_example_gpio_is_optional(self):
        result = self.review("color", "C", 1)
        self.assertEqual(result["netlist"]["differences"], [])
        self.assertEqual(result["selects"], {"required": 2, "available": 1})
        issues = {i["code"]: i for i in result["findings"]}
        self.assertEqual({k: i["level"] for k, i in issues.items()}, {
            "MISSING_CS": "block", "EXAMPLE_PIN": "info", "POWER_UNVERIFIED": "review",
        })
        self.assertEqual(issues["MISSING_CS"]["location"], "J3.5")
        self.assertIn("GPIO9", issues["EXAMPLE_PIN"]["evidence"])
        self.assertIn("EPD_MOSI", issues["EXAMPLE_PIN"]["evidence"])

    def test_d_missing_power_evidence(self):
        result = self.review("uncertain", "D", 2)
        issue, = result["findings"]
        self.assertEqual((issue["code"], issue["location"]), ("POWER_UNVERIFIED", "J3.9"))
        pins = result["netlist"]["connector"]
        self.assertEqual(pins["1"]["net"], pins["9"]["net"])

    def test_e_only_schematic_changed(self):
        snapshot = shutil.copytree(BASE / "snapshot", self.root / "E")
        sch = snapshot / "schematic.net"
        doc = read(sch)
        doc["components"]["J3"]["pinInfoMap"]["5"]["net"] = "CS_TEST_OPEN"
        save(sch, doc)
        result = self.review("desynced", "A", 1, "--snapshot", snapshot)
        self.assertEqual(result["netlist"]["differences"], [
            {"ref": "J3", "pin": "5", "schematic": "CS_TEST_OPEN", "pcb": "EPD_CS_N"},
        ])
        issues = {i["code"]: i for i in result["findings"]}
        self.assertEqual(issues["NET_MISMATCH"]["location"], "J3.5")
        self.assertNotIn("GPIO_MISMATCH", issues)
        fixed = self.review("synced", "A", 0, "--previous", self.root / "desynced/report.json")
        self.assertEqual(fixed["delta"]["changed_inputs"], ["schematic.net"])
        self.assertIn("NET_MISMATCH @ J3.5", fixed["delta"]["resolved"])

    def test_f_ratline_blocks_even_when_logical_nets_match(self):
        snapshot = shutil.copytree(BASE / "snapshot", self.root / "F")
        checks = snapshot / "checks.json"
        save(checks, {**read(checks), "ratlines": 1})
        result = self.review("open", "A", 1, "--snapshot", snapshot)
        self.assertEqual(result["netlist"]["differences"], [])
        issue, = result["findings"]
        self.assertEqual((issue["code"], issue["level"]), ("RATLINES", "block"))
        fixed = self.review("routed", "A", 0, "--previous", self.root / "open/report.json")
        self.assertEqual(fixed["delta"]["changed_inputs"], ["checks.json"])
        self.assertEqual(fixed["delta"]["resolved"], ["RATLINES @ PCB"])

    def test_missing_or_invalid_inputs_are_errors(self):
        snapshot = shutil.copytree(BASE / "snapshot", self.root / "invalid")
        checks = snapshot / "checks.json"
        save(checks, {**read(checks), "ratlines": False})
        for name, args in (
            ("invalid-count", ("--snapshot", snapshot)),
            ("missing", ("--snapshot", self.root / "absent")),
            ("bad-report", ("--previous", checks)),
            ("missing-model", ("--provider", "openai")),
            ("export-offline", ("--export",)),
        ):
            with self.subTest(name=name):
                self.review(name, "A", 3, *args)
        self.ask.assert_not_called()

    def test_existing_output_is_never_replaced(self):
        original = self.review("used", "A", 0)
        out = self.root / "used"
        self.invoke(3, "review", "--case", "B", "--out", out)
        self.assertEqual(read(out / "report.json"), original)
        self.assertFalse((out / "error.json").exists())

    def test_host_plan_must_be_complete_and_bound_to_request(self):
        plan = mono_plan(json.loads(self.invoke(0, "prepare", "--case", "A")))
        for name, changes in (
            ("unauthorized", {"command": "export"}),
            ("missing-step", {"steps": ["wiring", "selects"]}),
            ("repeated-step", {"steps": ["wiring", "power", "power"]}),
            ("extra-step", {"steps": ["power", "selects", "wiring", "export"]}),
            ("stale", {"request_id": "other"}),
            ("unrecognized", {"aliases": {**plan["aliases"], "CS": "other"}}),
            ("boolean", {"cs_count": True}),
        ):
            with self.subTest(name=name):
                path = save(self.root / "invalid.json", {**plan, **changes})
                self.review(name, "A", 3, "--model", "mock", "--plan", path)

    def test_schema_valid_plan_cannot_override_engineering_evidence(self):
        plan = mono_plan(json.loads(self.invoke(0, "prepare", "--case", "A")))
        for key, value in (("cs_count", 2), ("power", "unknown"),
                           ("aliases", {**plan["aliases"], "CS": "dc", "DC": "cs"})):
            with self.subTest(key=key):
                path = save(self.root / "conflict.json", {**plan, key: value})
                result = self.review(key, "A", 2, "--model", "mock", "--plan", path)
                self.assertEqual([i["code"] for i in result["findings"]], ["SPEC_CONFLICT"])
                self.assertEqual(result["selects"]["required"], 1)

    def test_host_explanation_cannot_change_report(self):
        req = json.loads(self.invoke(0, "prepare", "--case", "B"))
        path = save(self.root / "plan.json", mono_plan(req))
        result = self.review("host", "B", 1, "--model", "mock", "--plan", path)
        run = self.root / "host"
        question = read(run / "question.json")
        answer = explain_cs(question)
        answer_path = self.root / "answer.json"
        for bad in ({"verdict": "MATCH"}, {"codes": []}, {"request_id": "old"},
                    {"analysis": "没有引用任何证据位置"}):
            with self.subTest(bad=bad):
                self.invoke(3, "explain", "--run", run, "--answer", save(answer_path, {**answer, **bad}))
                self.assertFalse((run / "diagnosis.json").exists())
        self.invoke(0, "explain", "--run", run, "--answer", save(answer_path, answer))
        self.assertEqual(read(run / "diagnosis.json")["analysis"], answer["analysis"])
        self.assertEqual(read(run / "report.json"), result)
        self.ask.assert_not_called()

    def test_mock_api_runs_planning_then_explanation(self):
        def simulate(messages, *, provider, model):
            self.assertEqual((provider, model), ("deepseek", "test-alias"))
            self.assertEqual([m["role"] for m in messages], ["system", "user"])
            req = json.loads(messages[1]["content"])
            self.assertEqual(set(req), {"request_id", "data"})
            if self.ask.call_count == 1:
                self.assertEqual(set(req["data"]), {"task", "module", "specification", "contacts", "roles"})
                reply = mono_plan(req)
            else:
                self.assertEqual(set(req["data"]), {"verdict", "selects", "trace", "findings", "task"})
                self.assertEqual(req["data"]["verdict"], "BLOCK")
                reply = explain_cs(req)
            return {"reply": reply, "model": "test-version", "usage": {"total_tokens": 23}}

        self.ask.side_effect = simulate
        result = self.review("api", "B", 1, "--provider", "deepseek", "--model", "test-alias")
        self.assertEqual(self.ask.call_count, 2)
        self.assertEqual(result["steps"], ["power", "selects", "wiring"])
        self.assertEqual(result["model"]["mode"], "api")
        for stage in ("planning", "diagnosis"):
            self.assertEqual(result["model"][stage], {
                "model": "test-version", "usage": {"total_tokens": 23},
            })
        self.assertEqual(result["diagnosis"], explain_cs(read(self.root / "api/question.json")))

    def test_unavailable_api_does_not_silently_fall_back(self):
        self.ask.side_effect = RuntimeError("mock provider unavailable")
        self.review("failed", "A", 3, "--provider", "openai", "--model", "mock")
        self.ask.assert_called_once()


if __name__ == "__main__":
    unittest.main()
