"""Offline acceptance tests through the public wish CLI, including host-plan validation."""

from contextlib import redirect_stderr, redirect_stdout
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from newsagent import cli, reader


FIRST = "帮我设计一台 ESP32-S3 桌面晨报阅读器，7.5 英寸电子纸，电池、Type-C 充电、Wi-Fi 和蓝牙。"
SECOND = "换为7.5英寸彩色屏，保留USB、按键、板框和安装孔。"
THIRD = "保留功能和型号，帮我降低采购成本，按9块主板比较。"
MODEL = "fixture-only/no-model-call"


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inventory(folder):
    return {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*") if p.is_file()}


def plan_for(request, action):
    return {"request_id": request["request_id"], "action": action,
            "quantity": request["data"]["quantity"], "locks": request["data"]["locks"].copy(),
            "reason": "保留原有器件与板框，只应用获准的改动。", "unresolved": []}


class WishTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        for name in ("native._cli", "native.capture", "reader.sync", "reader.gate",
                     "firmware.compile_firmware", "model_api.ask", "model_api.build_opener"):
            self.enterContext(patch("newsagent." + name, side_effect=AssertionError(name)))

    def invoke(self, expected, task, *args):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = cli.main(["wish", task, *map(str, args)])
        self.assertEqual(result, expected, stderr.getvalue() or stdout.getvalue())
        if expected:
            self.assertTrue(stderr.getvalue())
        return stdout.getvalue()

    def success(self, dest, task, *args):
        self.invoke(0, task, *args, "--out", dest)
        state = read(dest / "state.json")
        self.assertIs(state["complete"], True)
        self.assertIs(state["production_release"], False)
        self.assertNotIn("checks", state)
        self.assertNotIn("artifacts", state)
        self.assertFalse((dest / "eda").exists())
        self.assertTrue((dest / "report.md").is_file())
        self.assertEqual(state["files"], inventory((dest / state["project"]).parent))
        for filename, expected in state["support"].items():
            self.assertEqual(digest(dest / filename), expected)
        return state

    def reject(self, name, task, *args):
        dest = self.root / name
        self.invoke(3, task, *args, "--out", dest)
        self.assertFalse((dest / "state.json").exists())
        self.assertFalse((dest / "eda").exists())
        self.assertFalse(any(dest.rglob("plots.zip")))
        self.assertFalse(any(dest.rglob("*.eprj3")))
        if dest.exists():
            self.assertIs(read(dest / "error.json")["usable"], False)

    def test_three_wishes_preserve_sources_and_cost_only_changes_order(self):
        original = inventory(reader.TEMPLATE)
        r4 = reader.ROOT / "designs/R4/Reader-Color"
        replay = inventory(r4)
        first, second, third = [self.root / name for name in ("黑白", "color", "cost")]
        a = self.success(first, FIRST)
        self.assertEqual((a["variant"], a["mode"], a["build"]["status"]), ("mono", "reference", "skipped"))
        self.assertIsNone(a["parent_id"])
        self.assertEqual(a["display"]["model"], "7.50inv2")
        self.assertEqual(a["display"]["controls"], {"enable": 14})
        self.assertEqual(a["locks"]["pad_changes"], {})
        self.assertEqual(a["locks"]["tracks_after"], 502)
        mono = inventory(first)
        b = self.success(second, SECOND, "--previous", first)
        self.assertEqual(b["parent_id"], digest(first / "state.json"))
        self.assertEqual((b["variant"], b["mode"], b["build"]["status"]), ("color", "reference", "skipped"))
        self.assertEqual(b["display"]["model"], "Waveshare-7.5in-H")
        self.assertEqual(b["display"]["controls"], {"enable": 14, "pwr": 21})
        self.assertEqual(b["locks"]["pad_changes"], {"J3.9": ["EPD_3V3", "EPD_PWR"],
                                                       "U1.23": ["", "EPD_PWR"]})
        self.assertEqual(b["locks"]["tracks_after"], 500)
        for key, count in {"components": 59, "pads": 239, "mounting_holes": 4, "vias": 89}.items():
            self.assertEqual(a["locks"][key], count)
            self.assertEqual(b["locks"][key], count)
        self.assertEqual(b["files"][reader.PCB.as_posix()], replay[reader.PCB.as_posix()])
        with (second / "library.csv").open(encoding="utf-8-sig", newline="") as f:
            endpoints = {row["位号"]: row["引脚与设计网络"].split(" | ") for row in csv.DictReader(f)}
        self.assertEqual(len(endpoints), 59)
        self.assertIn("1=EPD_3V3", endpoints["J3"])
        self.assertIn("9=EPD_PWR", endpoints["J3"])
        self.assertIn("23=EPD_PWR", endpoints["U1"])
        color = inventory(second)
        c = self.success(third, THIRD, "--previous", second)
        self.assertEqual(c["parent_id"], digest(second / "state.json"))
        self.assertEqual((c["variant"], c["mode"], c["action"]), ("color", "procurement", "cost"))
        self.assertEqual(c["files"], b["files"])
        self.assertEqual(c["support"], b["support"])
        pricing = c["pricing"]
        self.assertEqual((pricing["status"], pricing["boards"], pricing["priced"], pricing["parts"]),
                         ("PARTIAL", 9, 32, 39))
        self.assertEqual((pricing["baseline"], pricing["optimized"], pricing["savings"]),
                         ("115.4472", "111.6810", "3.7662"))
        self.assertIsNone(pricing["order_total"])
        self.assertTrue((third / "procurement/comparison.csv").is_file())
        self.assertEqual(inventory(second), color)
        self.assertEqual(inventory(first), mono)
        self.assertEqual(inventory(reader.TEMPLATE), original)
        self.assertEqual(inventory(r4), replay)

    def test_describe_and_explicit_plan_chain(self):
        previous = []
        for action, task in (("mono", FIRST), ("color", SECOND), ("cost", THIRD)):
            dest = self.root / action
            request = json.loads(self.invoke(0, task, *previous, "--describe", "--out", dest))
            self.assertFalse(dest.exists())
            self.assertIn(action, request["data"]["allowed"])
            plan = plan_for(request, action)
            filename = write(self.root / (action + ".json"), plan)
            data = self.success(dest, task, *previous, "--plan", filename, "--model", MODEL)
            self.assertEqual(data["model"], MODEL)
            self.assertEqual(data["plan"], plan)
            self.assertEqual(read(dest / "request.json"), request)
            self.assertEqual(read(dest / "plan.json"), plan)
            previous = ["--previous", dest]

    def test_forged_or_unresolved_plan(self):
        req = json.loads(self.invoke(0, FIRST, "--describe"))
        valid = plan_for(req, "mono")
        for i, mutation in enumerate((
            {"request_id": "different"}, {"action": "color"}, {"action": "../other"},
            {"quantity": True}, {"quantity": 2}, {"unresolved": ["需要独立供电"]},
            {"locks": valid["locks"][1:]}, {"locks": valid["locks"] + ["board"]},
            {"locks": dict.fromkeys(valid["locks"], False)}, {"reason": "   "},
            {"command": "export"}, {"export": True},
        )):
            with self.subTest(mutation=mutation):
                path = write(self.root / "host.json", {**valid, **mutation})
                self.reject(f"blocked-{i}", FIRST, "--plan", path, "--model", MODEL)
        path = write(self.root / "valid.json", valid)
        self.reject("no-model", FIRST, "--plan", path)
        self.reject("no-plan", FIRST, "--model", MODEL)
        self.reject("stale", FIRST + "请保留充电功能", "--plan", path, "--model", MODEL)

    def test_incompatible_hardware_and_export_guards(self):
        for i, task in enumerate(("使用双片选彩屏", "换成 1024×600 彩色屏", "换为7.5英寸彩色屏，不改板",
                                  "做一台 10.3 英寸阅读器", "阅读器改成 STM32", "阅读器直接投板", THIRD)):
            with self.subTest(task=task):
                self.reject(f"unsupported-{i}", task)
        self.reject("offline-export", FIRST, "--export")
        self.reject("unplanned", FIRST, "--live", "--compile", "--export")
        request = json.loads(self.invoke(0, FIRST, "--describe"))
        plan = write(self.root / "p.json", plan_for(request, "mono"))
        self.reject("no-build", FIRST, "--plan", plan, "--model", MODEL, "--live", "--export")
        self.reject("no-live", FIRST, "--plan", plan, "--model", MODEL, "--compile", "--export")

    def test_host_cannot_override_the_single_chip_select_limit(self):
        task = "改为需要双片选的彩屏，保留 J3。"
        previous = self.root / "single"
        self.success(previous, FIRST)
        request = json.loads(self.invoke(0, task, "--describe", "--previous", previous))
        # A schema-valid host answer still cannot make a second chip-select available.
        plan = write(self.root / "dual.json", plan_for(request, "color"))
        self.reject("dual", task, "--previous", previous, "--plan", plan, "--model", MODEL)

    def test_plan_is_bound_to_a_specific_parent_and_kit(self):
        previous = self.root / "mono"
        state = self.success(previous, FIRST)
        request = json.loads(self.invoke(0, SECOND, "--describe", "--previous", previous))
        plan = write(self.root / "color.json", plan_for(request, "color"))
        # Same variant, different parent record. A decision for another run must expire.
        write(previous / "state.json", {**state, "created": "2026-01-01T00:00:00+00:00"})
        self.reject("stale-parent", SECOND, "--previous", previous, "--plan", plan, "--model", MODEL)
        # Rewriting the local inventory must not permit an unrecognized baseline.
        project = previous / state["project"]
        with project.open("ab") as f:
            f.write(b"\n")
        write(previous / "state.json", {**state, "files": inventory(project.parent)})
        self.reject("wrong-kit", SECOND, "--previous", previous)

    def test_wrong_parent_and_edited_inputs(self):
        previous = self.root / "parent"
        prior = ["--previous", previous]
        self.reject("missing", SECOND, *prior)
        state = self.success(previous, FIRST)
        saved = inventory(previous)
        self.invoke(3, SECOND, *prior, "--out", previous / "nested")
        self.invoke(3, SECOND, *prior, "--out", previous)
        self.assertEqual(inventory(previous), saved)
        self.reject("quantity", THIRD, *prior, "--quantity", "12")
        self.reject("repeat", FIRST, *prior)
        self.reject("cost-export", THIRD, *prior, "--export")
        for i, change in enumerate(({"family": "other"}, {"complete": False}, {"variant": "color"})):
            other = self.root / f"wrong-{i}"
            shutil.copytree(previous, other)
            write(other / "state.json", {**state, **change})
            self.reject(f"rev-{i}", SECOND, "--previous", other)
        for i, name in enumerate(("display.yaml", "library.csv", state["project"])):
            broken = self.root / f"broken-{i}"
            shutil.copytree(previous, broken)
            with (broken / name).open("ab") as stream:
                stream.write(b"\n")
            self.reject(f"modified-{i}", SECOND, "--previous", broken)
        self.assertEqual(inventory(previous), saved)
