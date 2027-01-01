"""SPI pin facts and build evidence, without network or a real toolchain."""

import hashlib
import json
import os
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from newsagent.firmware import compile_firmware, read_pins


FIXTURES = Path(__file__).resolve().parents[1] / "examples" / "r3" / "firmware"


class FirmwareTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = self.root / "config.yaml"
        self.out = self.root / "result"

    def test_real_fixtures_only_change_cs(self):
        a = FIXTURES / "morning.yaml"
        b = FIXTURES / "cs8.yaml"
        text = a.read_text("utf-8")
        self.assertEqual(text.replace("cs_pin: GPIO10", "cs_pin: GPIO8"), b.read_text("utf-8"))
        pins = read_pins(a)
        self.assertEqual(
            {k: row["gpio"] for k, row in pins.items()},
            {"clk": 7, "mosi": 9, "cs": 10, "dc": 11, "rst": 12, "busy": 13},
        )
        for row in pins.values():
            self.assertIn("GPIO" + str(row["gpio"]), text.splitlines()[row["line"] - 1])
        pins["cs"]["gpio"] = 8
        self.assertEqual(pins, read_pins(b))

    def test_inline_numbers_and_ignored_lambdas(self):
        self.cfg.write_text(
            "wifi:\n  password: !secret wifi\n"
            "spi: [{clk_pin: 7, mosi_pin: 'GPIO9'}]\n"
            "display:\n  busy_pin: {number: 13, inverted: true}\n"
            "  lambda: |-\n    cs_pin: GPIO99\n"
            "# dc_pin: GPIO5\n", "utf-8"
        )
        self.assertEqual(read_pins(self.cfg), {
            "clk": {"gpio": 7, "line": 3},
            "mosi": {"gpio": 9, "line": 3},
            "busy": {"gpio": 13, "line": 5},
        })

    def test_ambiguous_or_unsupported_pins_fail_closed(self):
        for item in (
            "spi: [{clk_pin: 7}, {clk_pin: 8}]",
            "display: {cs_pin: 7, cs_pin: 8}",
            "display: {}\ndisplay: {}",
            "display: !include other.yaml",
            "display: {cs_pin: !secret 7}",
            "display: {cs_pin: {pcf8574: example, number: 0}}",
            "display:\n  cs_pin: ${selected_gpio}",
            "packages: {base: !include other.yaml}",
            "spi: {clk_pin: 07}",
            "spi: [",
        ):
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.cfg.write_text(item, "utf-8")
                read_pins(self.cfg)

    @patch("newsagent.firmware.version", return_value="2026.12.3")
    @patch("newsagent.firmware.subprocess.run")
    def test_compiler_must_produce_nonempty_image(self, run, _version):
        self.cfg.write_text("spi: {clk_pin: GPIO7}\n", "utf-8")
        run.return_value = CompletedProcess([], 0)
        with self.assertRaisesRegex(RuntimeError, "firmware.factory.bin"):
            compile_firmware(self.cfg, self.out)
        self.assertFalse((self.out / "build-check.json").exists())

    @patch("newsagent.firmware.version", return_value="2026.12.3")
    @patch("newsagent.firmware.subprocess.run")
    def test_failed_build_does_not_publish_result(self, run, _version):
        self.cfg.write_text("spi: {clk_pin: GPIO7}\n", "utf-8")
        run.return_value = CompletedProcess([], 1)
        with self.assertRaisesRegex(RuntimeError, "退出码 1"):
            compile_firmware(self.cfg, self.out)
        self.assertFalse((self.out / "build-check.json").exists())

    @patch("newsagent.firmware.version", return_value="2026.12.3")
    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "ignore-me"})
    @patch("newsagent.firmware.subprocess.run")
    def test_compiles_only_private_copy_and_detects_reuse(self, run, _version):
        source = b"spi: {clk_pin: GPIO7}\n"
        self.cfg.write_bytes(source)

        def fake_build(command, *, cwd, env, **kwargs):
            self.assertEqual(command[-3:], ["esphome", "compile", "input.yaml"])
            self.assertNotIn("DEEPSEEK_API_KEY", env)
            self.assertNotEqual(cwd, self.cfg.parent)
            self.assertEqual((cwd / "input.yaml").read_bytes(), source)
            output = Path(env["ESPHOME_DATA_DIR"]) / "build" / "board"
            output.mkdir(parents=True)
            (output / "firmware.factory.bin").write_bytes(b"example")
            return CompletedProcess(command, 0)

        run.side_effect = fake_build
        summary = compile_firmware(self.cfg, self.out)
        self.assertEqual(summary["source_sha256"], hashlib.sha256(source).hexdigest())
        self.assertEqual(summary["firmware_sha256"], hashlib.sha256(b"example").hexdigest())
        self.assertEqual(summary, json.loads((self.out / "build-check.json").read_text("utf-8")))
        with self.assertRaises(RuntimeError):
            compile_firmware(self.cfg, self.out)
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
