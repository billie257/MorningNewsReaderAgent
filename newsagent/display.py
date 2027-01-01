"""Turn the approved R3 fixture into standalone ESPHome screen bring-up tests."""

import hashlib
from pathlib import Path
import re

import yaml

from . import firmware, report


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
if (Path(__file__).parent / "examples/wishes").is_dir():
    EXAMPLES = Path(__file__).parent / "examples"
R3 = EXAMPLES / "r3"
H_PANEL = EXAMPLES / "wishes" / "display" / "hat-h.json"
H_DRIVER = "Waveshare-7.5in-H"
PINS = {"clk": 7, "mosi": 9, "cs": 10, "dc": 11, "rst": 12, "busy": 13}


class _Loader(yaml.SafeLoader):
    """Reject duplicate keys rather than silently taking the last power config."""

    def construct_mapping(self, node, deep=False):
        firmware._mapping(node, "屏幕配置")
        return super().construct_mapping(node, deep)


def _load(data):
    if len(data) > 1024 * 1024:
        raise ValueError("屏幕配置超过 1 MiB")
    try:
        config = yaml.load(data, Loader=_Loader)
    except (yaml.YAMLError, RecursionError):
        raise ValueError("屏幕样例需要独立 YAML，不能含凭据引用或外部文件") from None
    if not isinstance(config, dict):
        raise ValueError("屏幕配置应为映射")
    return config


def read_controls(path: Path) -> dict:
    """Read literal, active-high startup controls from our power_supply schema."""
    config = _load(Path(path).read_bytes())
    supplies = config.get("power_supply")
    if not isinstance(supplies, list) or len(supplies) not in (1, 2):
        raise ValueError("应配置 EPD_EN 及可选 PWR")
    controls = {}
    for item in supplies:
        if not isinstance(item, dict) or item.get("enable_on_boot") is not True:
            raise ValueError("屏幕电源未启用")
        name = item.get("id")
        if name not in ("epd_enable", "epd_pwr"):
            raise ValueError("未知屏幕供电配置")
        key = name.removeprefix("epd_")
        m = re.fullmatch(r"GPIO(0|[1-9][0-9]?)", str(item.get("pin")))
        if not m or key in controls or int(m[1]) in controls.values():
            raise ValueError("屏幕供电 GPIO 重复或无法识别")
        if (item.get("setup_priority") != (1200 if key == "enable" else 1100)
                or item.get("enable_time") != "30ms"):
            raise ValueError("屏幕电源必须按 VCC、PWR、SPI 顺序启动")
        controls[key] = int(m[1])
    if "enable" not in controls:
        raise ValueError("未配置主板 EPD_EN")
    displays = config.get("display")
    if not isinstance(displays, list) or len(displays) != 1 or not isinstance(displays[0], dict):
        raise ValueError("需要唯一的屏幕驱动配置")
    driver = displays[0]
    expected = ("epaper_spi", H_DRIVER) if "pwr" in controls else ("waveshare_epaper", "7.50inv2")
    if (driver.get("platform"), driver.get("model")) != expected:
        raise ValueError("实际驱动与屏幕供电方案不符")
    if driver.get("busy_pin") != {"number": "GPIO13", "inverted": True}:
        raise ValueError("BUSY 必须接 GPIO13 且低电平为忙")
    return controls


def _supply(role, gpio, priority):
    return dict(id="epd_" + role, pin=f"GPIO{gpio}", enable_on_boot=True,
                setup_priority=priority, enable_time="30ms")


def _pattern(color):
    # The old mono driver draws set pixels in black, epaper_spi uses RGB.
    black, white = ("Color::BLACK", "Color::WHITE") if color else ("COLOR_ON", "COLOR_OFF")
    bars = [black, white, "Color(255, 255, 0)", "Color(255, 0, 0)"] if color else [black, white]
    lines = [f"it.fill({white});", f"it.rectangle(0, 0, 800, 480, {black});",
             f"it.filled_rectangle(20, 20, 40, 20, {black});"]
    width = 760 // len(bars)
    for i, tint in enumerate(bars):
        x = 20 + width * i
        lines.append(f"it.filled_rectangle({x}, 60, {width}, 400, {tint});")
        lines.append(f"it.rectangle({x}, 60, {width}, 400, {black});")
    return "\n".join(lines)


class _Dumper(yaml.SafeDumper):
    pass


def _string(dumper, value):
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|" if "\n" in value else None)


_Dumper.add_representer(str, _string)


def _generate(source, out, pwr_gpio):
    color = pwr_gpio is not None
    raw = Path(source).read_bytes()
    config = _load(raw)
    # Use only the reviewed shape of the public fixture, even when that file
    # itself was edited locally. No user-provided lambda or build flag survives.
    expected = {
        "esphome": {"name": "r3-check", "min_version": "2026.12.0", "compile_process_limit": 4},
        "esp32": {"variant": "esp32s3", "flash_size": "16MB", "framework": {"type": "esp-idf"}},
        "psram": {"mode": "octal", "speed": "80MHz"},
        "spi": {"clk_pin": "GPIO7", "mosi_pin": "GPIO9"},
        "display": [{
            "platform": "waveshare_epaper", "id": "panel", "model": "7.50inv2",
            "cs_pin": "GPIO10", "dc_pin": "GPIO11", "reset_pin": "GPIO12",
            "busy_pin": {"number": "GPIO13", "inverted": True}, "update_interval": "never",
        }],
    }
    if config != expected or config["display"][0]["busy_pin"]["inverted"] is not True:
        raise ValueError("仅接受仓库 R3 7.50inv2 基准配置，请先修复差异")
    panel = report.read(H_PANEL if color else R3 / "panels" / "mono.json")
    harness = report.read(R3 / "harness.json")
    config["esphome"].update(name="epd-h" if color else "epd-v2", on_boot=[{
        "priority": -100, "then": [{"delay": "1s"}, {"component.update": "panel"}],
    }])
    config["power_supply"] = [_supply("enable", 14, 1200)]
    driver, = config["display"]
    if color:
        config["power_supply"].append(_supply("pwr", pwr_gpio, 1100))
        driver.update(platform="epaper_spi", model=H_DRIVER, data_rate="4MHz", spi_mode="MODE0")
    driver["lambda"] = _pattern(color)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "display.yaml"
    if any((out / name).exists() for name in ("display.yaml", "panel.json", "harness.json")):
        raise FileExistsError("屏幕输出已存在，请指定新目录")
    with path.open("x", encoding="utf-8", newline="\n") as f:
        yaml.dump(config, f, Dumper=_Dumper, sort_keys=False)
    controls = read_controls(path)
    pins = firmware.read_pins(path)
    if {k: p["gpio"] for k, p in pins.items()} != PINS:
        raise ValueError("R3 屏幕接口发生变化")
    report.write(out / "panel.json", panel)
    report.write(out / "harness.json", harness)
    return dict(platform=driver["platform"], model=driver["model"], controls=controls,
                source_sha256=hashlib.sha256(raw).hexdigest(),
                firmware_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                board_tested=False)


def baseline(source: Path, out: Path) -> dict:
    """Use the original R3 monochrome driver with load switch enabled."""
    return _generate(source, out, None)


def adapt(source: Path, out: Path, *, pwr_gpio: int) -> dict:
    """Generate the HAT (H) test for the dedicated U1.23 to J3.9 design only."""
    if type(pwr_gpio) is not int or pwr_gpio != 21:
        raise ValueError("本方案仅支持从 U1.23 经 GPIO21 独立驱动 PWR")
    return _generate(source, out, pwr_gpio)
