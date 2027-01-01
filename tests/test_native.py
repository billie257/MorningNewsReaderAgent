"""Control-flow and file-integrity tests. No EDA service or design library needed."""

import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from newsagent import native


def plots(extensions=("GTL", "GBL", "G1", "G2", "GKO", "DRL")):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for ext in extensions:
            archive.writestr(f"test.{ext}", b"test-payload")
    return buffer.getvalue()


def net(name):
    return json.dumps({"projectId": "sample", "components": {
        "screen": {"props": {"Designator": "J3", "Add into BOM": "yes"},
                   "pinInfoMap": {"5": {"number": "5", "net": name}}},
        "mcu": {"props": {"Designator": "U1", "Add into BOM": "no"},
                "pinInfoMap": {"18": {"number": "18", "name": "GPIO10", "net": "CS"}}}
    }})


class NativeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "results"
        self.work = self.root / "private"
        self.project = self.root / "my example" / "reader.eprj3"
        folder = self.project.parent
        (folder / "sch").mkdir(parents=True)
        (folder / "pcb").mkdir()
        (folder / "sch" / "p.esch2").write_text("page", encoding="utf-8")
        (folder / "sch" / "empty.evar").touch()
        # Only metadata is used by the fake bridge. There are no symbols or footprints.
        (folder / "pcb" / "b.epcb2").write_text(
            '{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"b"}|\n' +
            "".join('{"type":"LAYER"}||{"use":true,"layerId":%d}|\n' % n
                    for n in (1, 2, 15, 16)), encoding="utf-8")
        self.project.write_text(json.dumps({"name": "reader", "format": "folder", "profile": {
            "pcbs": {"b": {"board": "board", "uuid": "b"}},
            "schematics": {"s": {"board": "board", "name": "drawing", "uuid": "s"}},
            "sheets": {"p": {"uuid": "p", "schematic_uuid": "s"}}
        }}), encoding="utf-8")
        self.doctor = {"connected": True, "versionMatch": True, "bridgeVersion": "test"}
        self.raw = {"ok": True, "schNet": net("CS"), "pcbNet": net("CS"), "schDrc": [],
                    "pcbDrc": {"state": "passed", "failedItems": 0, "totalCount": 0,
                               "violations": [], "groups": [{"count": 0}]},
                    "rat": {"hasMore": False, "total": 0, "items": []}}
        self.archive = plots()
        self.bom = "Designator\tQuantity\nJ3\t1\n".encode("utf-16")
        self.session = "dedicated"
        self.closed = []
        self.calls = []
        self.change = None
        self.invocations = 0
        self.enterContext(patch.object(native.tempfile, "mkdtemp", return_value=str(self.work)))
        self.enterContext(patch.object(native, "_cli", side_effect=self.call))

    def call(self, *args):
        self.calls.append(args[0])
        if args[0] == "doctor":
            return self.doctor
        if args[:2] == ("mode", "query"):
            return {"mode": "OFFLINE" if "--session" in args else "HALF_OFFLINE", "status": "alive"}
        if args == ("session", "list"):
            return [{"sessionId": "user", "status": "alive"}]
        if args[0] == "open":
            path = Path(args[args.index("--path") + 1])
            self.assertTrue(path.is_relative_to(self.work))
            self.assertEqual(native._fingerprints(path), native._fingerprints(self.project))
            self.assertEqual(args[-4:], ("--mode", "offline", "--headless", "true"))
            return {"sessionId": self.session, "mode": "OFFLINE", "path": str(path), "headless": True}
        if args[:2] == ("session", "close"):
            self.closed.append(args[3])
            return {"sessionId": args[3], "status": "closed"}
        self.assertEqual(args[:3], ("invoke", "--session", "dedicated"))
        self.invocations += 1
        if self.change:
            self.change()
        if self.invocations == 1:
            return self.raw
        return {"ok": True, "bom": base64.b64encode(self.bom).decode(),
                "plots": base64.b64encode(self.archive).decode()}

    def fail_export(self, reason):
        with self.assertRaisesRegex(RuntimeError, reason):
            native.capture(self.project, self.out, export=True)
        self.assertEqual(self.closed, ["dedicated"])
        self.assertFalse(self.work.exists())
        self.assertFalse(self.out.exists())

    def test_default_not_export(self):
        before = native._fingerprints(self.project)
        checks = native.capture(self.project, self.out)
        self.assertEqual(self.invocations, 1)
        self.assertEqual(self.closed, ["dedicated"])
        self.assertEqual(native._fingerprints(self.project), before)
        self.assertFalse(self.work.exists())
        self.assertEqual({p.name for p in self.out.iterdir()}, {"schematic.net", "pcb.net", "checks.json"})
        self.assertEqual(json.loads((self.out / "checks.json").read_bytes()), checks)
        self.assertTrue(checks["session_closed"])

    def test_explicit_export(self):
        checks = native.capture(self.project, self.out, export=True)
        self.assertEqual(self.invocations, 2)
        self.assertEqual((self.out / "bom.csv").read_bytes(), self.bom)
        self.assertEqual((self.out / "plots.zip").read_bytes(), self.archive)
        self.assertEqual(checks["bom_parts"], 1)
        self.assertEqual(checks["plot_files"], 6)
        self.assertEqual(checks["copper_layers"], [".GTL", ".GBL", ".G1", ".G2"])
        self.assertTrue(checks["crc_ok"])

    def test_export_rereads_both_netlists(self):
        self.raw["pcbNet"] = net("NC")
        self.fail_export("引脚网络")
        self.assertEqual(self.invocations, 1)

    def test_approve_sees_fresh_pin_evidence_before_manufacturing(self):
        def approve(checks, nets):
            self.assertEqual(self.invocations, 1)
            self.assertEqual(nets["connector"]["5"]["gpio"], 10)
            self.assertEqual(checks["ratlines"], 0)
            return True
        result = native.capture(self.project, self.out, export=True, approve=approve)
        self.assertEqual(self.invocations, 2)
        self.assertTrue(result["crc_ok"])

    def test_rejected_export_still_has_check_evidence(self):
        callback = Mock(return_value=False)
        result = native.capture(self.project, self.out, export=True, approve=callback)
        callback.assert_called_once()
        self.assertEqual(self.invocations, 1)
        self.assertTrue(result["export_skipped"])
        self.assertEqual({p.name for p in self.out.iterdir()}, {"schematic.net", "pcb.net", "checks.json"})

    def test_callback_cannot_override_native_checks(self):
        self.raw["schDrc"] = [{"error": "pin"}]
        result = native.capture(self.project, self.out, export=True, approve=lambda *_: True)
        self.assertTrue(result["export_skipped"])
        self.assertEqual(self.invocations, 1)

    def test_failed_native_drc(self):
        self.raw["pcbDrc"].update(state="failed", failedItems=1, totalCount=1, violations=[{}])
        self.fail_export("原生检查")
        self.assertEqual(self.invocations, 1)

    def test_ratlines(self):
        self.raw["rat"].update(total=1, items=[{"net": "CS"}])
        self.fail_export("原生检查")
        self.assertEqual(self.invocations, 1)

    def test_incomplete_ratlines(self):
        self.raw["rat"].update(hasMore=True)
        self.fail_export("列表不完整")
        self.assertEqual(self.invocations, 1)

    def test_business_error_closes_its_session(self):
        self.raw["ok"] = False
        self.fail_export("业务结果")
        self.assertEqual(self.invocations, 1)

    def test_source_changed_during_read(self):
        self.change = lambda: self.project.write_text("changed", encoding="utf-8")
        self.fail_export("内容发生变化")

    def test_session_collision_never_closes_user_session(self):
        self.session = "user"
        with self.assertRaisesRegex(RuntimeError, "会话归属"):
            native.capture(self.project, self.out)
        self.assertFalse(self.invocations)
        self.assertFalse(self.closed)
        self.assertTrue(self.work.exists())

    def test_open_timeout_recover_matching_offline_session_only(self):
        project = self.work / self.project.stem / self.project.name
        orphan = {"sessionId": "ours", "path": str(project), "headless": True,
                  "origin": "cli", "status": "alive"}
        def timeout(*args):
            if args[0] == "open":
                self.calls.append("timeout")
                raise RuntimeError("timeout")
            listed = self.call(*args)
            if args == ("session", "list") and "timeout" in self.calls and not self.closed:
                listed.append(orphan)
            return listed
        with patch.object(native, "_cli", side_effect=timeout):
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                native.capture(self.project, self.out)
        self.assertEqual(self.closed, ["ours"])
        self.assertFalse(self.work.exists())

    def test_bridge_unavailable_no_open(self):
        self.doctor["connected"] = False
        with self.assertRaisesRegex(RuntimeError, "未连接"):
            native.capture(self.project, self.out)
        self.assertNotIn("open", self.calls)

    def test_refuse_output_collision_or_in_place_write(self):
        self.out.mkdir()
        occupied = self.out / "checks.json"
        occupied.write_bytes(b"keep")
        for destination in (self.out, self.project.parent / "results"):
            with self.assertRaisesRegex(RuntimeError, "输出"):
                native.capture(self.project, destination)
        self.assertEqual(occupied.read_bytes(), b"keep")
        self.assertFalse(self.calls)

    def test_csv_grouping_and_dnp(self):
        data = b'Designator,Quantity\n"R1,R2",2\n'
        props = {"R1": {}, "R2": {}, "C1": {"Add into BOM": "no"}}
        self.assertEqual(native._bom(data, props), {"bom_rows": 1, "bom_parts": 2})

    def test_duplicate_bom_ref(self):
        self.bom = b"Designator,Quantity\nJ3,1\nJ3,1\n"
        self.fail_export("BOM")

    def test_incorrect_quantity(self):
        self.bom = b"Designator,Quantity\nJ3,3\n"
        self.fail_export("BOM")

    def test_missing_inner_layer(self):
        self.archive = plots(("GTL", "GBL", "G1", "GKO", "DRL"))
        self.fail_export("G2")

    def test_zip_crc(self):
        self.archive = self.archive.replace(b"test-payload", b"bad!-payload", 1)
        self.fail_export("CRC")
