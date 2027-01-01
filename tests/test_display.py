"""No network, toolchain, device or EDA client required."""

import csv
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import yaml

from newsagent import display, firmware, netlists, report, review


R3 = Path(__file__).resolve().parents[1] / "examples" / "r3"
SOURCE = R3 / "firmware" / "morning.yaml"


class DisplayTests(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.out / "display.yaml"

    def check_common(self, result):
        self.assertFalse(result["board_tested"])
        self.assertEqual(result["source_sha256"], hashlib.sha256(SOURCE.read_bytes()).hexdigest())
        self.assertEqual(result["firmware_sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(result["controls"], display.read_controls(self.path))
        self.assertEqual(report.read(self.out / "harness.json"), report.read(R3 / "harness.json"))
        pins = firmware.read_pins(self.path)
        self.assertEqual({name: p["gpio"] for name, p in pins.items()}, {
            "clk": 7, "mosi": 9, "cs": 10, "dc": 11, "rst": 12, "busy": 13,
        })
        cfg = yaml.safe_load(self.path.read_bytes())
        self.assertEqual(set(cfg), {"esphome", "esp32", "psram", "spi", "display", "power_supply"})
        self.assertEqual(cfg["display"][0]["update_interval"], "never")
        self.assertIs(cfg["display"][0]["busy_pin"]["inverted"], True)
        self.assertEqual(cfg["esphome"]["on_boot"][0]["then"][-1], {"component.update": "panel"})
        return cfg["display"][0]

    def review_on_original_board(self):
        snapshot = R3 / "snapshot"
        nets = netlists.compare(snapshot / "schematic.net", snapshot / "pcb.net",
                                mcu="U1", connector="J3")
        return review.evaluate(nets, report.read(snapshot / "checks.json"),
                               firmware.read_pins(self.path), report.read(self.out / "harness.json"),
                               report.read(self.out / "panel.json"))

    def test_original_panel_with_rail(self):
        result = display.baseline(SOURCE, self.out)
        driver = self.check_common(result)
        self.assertEqual((driver["platform"], driver["model"]), ("waveshare_epaper", "7.50inv2"))
        self.assertEqual(result["controls"], {"enable": 14})
        self.assertEqual(self.review_on_original_board()["verdict"], "MATCH")

    def test_continuity_sheet_follows_j3_and_only_changes_pin_nine(self):
        path = R3.parent / "wishes" / "display" / "continuity.csv"
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        pins = report.read(R3 / "harness.json")["pins"]
        sch = report.read(R3 / "snapshot" / "schematic.net")["components"]["J3"]["pinInfoMap"]
        self.assertEqual([row["主板J3"] for row in rows], list(pins))
        for row in rows:
            pin = row["主板J3"]
            self.assertEqual(row["信号"], pins[pin])
            self.assertEqual(row["原板网络"], sch[pin]["net"])
            expected = "EPD_PWR" if pin == "9" else sch[pin]["net"]
            self.assertEqual(row["独立PWR版网络"], expected)
            self.assertEqual(row["Rev2.3参考P2"], pin)

    def test_h_driver_and_required_separate_pwr(self):
        result = display.adapt(SOURCE, self.out, pwr_gpio=21)
        driver = self.check_common(result)
        self.assertEqual((driver["platform"], driver["model"]), ("epaper_spi", "Waveshare-7.5in-H"))
        self.assertEqual((driver["spi_mode"], driver["data_rate"]), ("MODE0", "4MHz"))
        for color in ("Color::WHITE", "Color::BLACK", "Color(255, 255, 0)", "Color(255, 0, 0)"):
            self.assertIn(color, driver["lambda"])
        self.assertEqual(result["controls"], {"enable": 14, "pwr": 21})
        # Merely changing the driver must not let the original shared rail pass.
        result = self.review_on_original_board()
        self.assertEqual(result["verdict"], "BLOCK")
        self.assertIn(("POWER_CONTROL", "J3.9"),
                      {(f["code"], f["location"]) for f in result["findings"]})

    def test_refuse_an_unapproved_or_reserved_gpio(self):
        for gpio in (None, True, "21", 0, 4, 10, 14, 19, 20, 33):
            with self.subTest(gpio=gpio), self.assertRaises(ValueError):
                display.adapt(SOURCE, self.out, pwr_gpio=gpio)
        self.assertFalse(self.path.exists())

    def test_reject_changed_source_without_copying_its_contents(self):
        original = SOURCE.read_text(encoding="utf-8")
        changed = self.out / "input.yaml"
        for text in (original.replace("GPIO10", "GPIO8"), original.replace("inverted: true", "inverted: false"),
                     original + "wifi: {}\n", original + "spi: {}\n", original + "extra: !include other.yaml\n"):
            with self.subTest(), self.assertRaises(ValueError):
                changed.write_text(text, encoding="utf-8")
                display.baseline(changed, self.out)
        self.assertEqual(list(self.out.iterdir()), [changed])

    def test_read_actual_pins_and_reject_ambiguous_or_disabled_rails(self):
        display.adapt(SOURCE, self.out, pwr_gpio=21)
        raw = self.path.read_text(encoding="utf-8")
        self.path.write_text(raw.replace("GPIO21", "GPIO17"), encoding="utf-8")
        self.assertEqual(display.read_controls(self.path), {"enable": 14, "pwr": 17})
        for text in (raw.replace("GPIO21", "GPIO14"), raw.replace("GPIO21", "!secret fn"),
                     raw.replace("epd_pwr", "epd_enable"), raw.replace("1200", "800"),
                     raw.replace("enable_on_boot: true", "enable_on_boot: false"),
                     raw.replace("Waveshare-7.5in-H", "7.50inv2"),
                     raw.replace("inverted: true", "inverted: false"),
                     raw + "power_supply: []\n"):
            with self.subTest(), self.assertRaises(ValueError):
                self.path.write_text(text, encoding="utf-8")
                display.read_controls(self.path)

    def test_do_not_mix_outputs_across_runs(self):
        display.baseline(SOURCE, self.out)
        original = {p.name: p.read_bytes() for p in self.out.iterdir()}
        with self.assertRaises(FileExistsError):
            display.adapt(SOURCE, self.out, pwr_gpio=21)
        self.assertEqual({p.name: p.read_bytes() for p in self.out.iterdir()}, original)


if __name__ == "__main__":
    unittest.main()
