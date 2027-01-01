"""Read physical SPI/display pins and optionally compile a trusted ESPHome fixture."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import yaml


def _mapping(node: yaml.Node, section: str) -> dict[str, yaml.Node]:
    if not isinstance(node, yaml.MappingNode) or node.tag != "tag:yaml.org,2002:map":
        raise ValueError(f"{section} 需要直接定义的 YAML 映射。")
    result = {}
    for key, value in node.value:
        if not isinstance(key, yaml.ScalarNode) or key.tag != "tag:yaml.org,2002:str":
            raise ValueError(f"{section} 不支持合并或复合键。")
        if key.value in result:
            raise ValueError(f"{section} 在第 {key.start_mark.line + 1} 行出现重复配置。")
        result[key.value] = value
    return result


def _single(node: yaml.Node, section: str) -> dict[str, yaml.Node]:
    if isinstance(node, yaml.SequenceNode):
        if len(node.value) != 1 or node.tag != "tag:yaml.org,2002:seq":
            raise ValueError(f"仅支持一个 {section} 实例，请先明确所用设备。")
        node = node.value[0]
    return _mapping(node, section)


def read_pins(path: Path) -> dict:
    """Extract literal GPIOs without resolving !secret, !include, or ESPHome code."""
    data = Path(path).read_bytes()
    if len(data) > 1024 * 1024:
        raise ValueError("固件 YAML 超过 1 MiB。")
    try:
        tree = yaml.compose(data, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError):
        # PyYAML diagnostics can include an unredacted line from the input.
        raise ValueError("固件 YAML 无法解析，请在本地检查文件。") from None
    root = _mapping(tree, "固件")
    if "packages" in root:
        raise ValueError("暂不合并 packages，请提供已展开的无凭据配置。")
    pins = {}
    for section, fields in (
        ("spi", {"clk_pin": "clk", "mosi_pin": "mosi"}),
        ("display", {"cs_pin": "cs", "dc_pin": "dc", "reset_pin": "rst", "busy_pin": "busy"}),
    ):
        if section not in root:
            continue
        cfg = _single(root[section], section)
        for field, role in fields.items():
            if field not in cfg:
                continue
            value = cfg[field]
            if isinstance(value, yaml.MappingNode):
                spec = _mapping(value, f"{section}.{field}")
                if set(spec) - {"number", "inverted", "mode", "allow_other_uses",
                                "drive_strength", "ignore_pin_validation_error"}:
                    raise ValueError(f"{field} 仅支持主控直连 GPIO。")
                value = spec.get("number")
            if not isinstance(value, yaml.ScalarNode) or value.tag not in {
                "tag:yaml.org,2002:str", "tag:yaml.org,2002:int"
            }:
                raise ValueError(f"{field} 需要显式 GPIO 编号。")
            match = re.fullmatch(r"(?:GPIO)?(0|[1-9][0-9]{0,2})", value.value, re.ASCII | re.I)
            if not match:
                raise ValueError(f"{field} 不是可识别的 GPIO 字面量。")
            pins[role] = {"gpio": int(match[1]), "line": value.start_mark.line + 1}
    return pins


def compile_firmware(path: Path, out: Path) -> dict:
    """Compile one trusted, standalone YAML in a new folder. Never invokes upload."""
    try:
        compiler_version = version("esphome")
    except PackageNotFoundError as exc:
        raise RuntimeError("ESPHome 未安装，请在当前 Python 环境安装编译依赖。") from exc
    out = Path(out).resolve()
    try:
        out.mkdir(parents=True, exist_ok=True)
        source = Path(path).read_bytes()
        # A private working tree also prevents stale artifacts from passing a new run.
        work = out / "compile"
        work.mkdir()
        (work / "input.yaml").write_bytes(source)
    except OSError as exc:
        raise RuntimeError("无法复制固件输入或编译目录已被使用，请选择新的输出目录。") from exc

    # Avoid forwarding credentials and unrelated settings to the toolchain.
    allowed = {
        "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TMPDIR", "TMP", "TEMP",
        "LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE", "LANG", "LC_ALL", "PLATFORMIO_CORE_DIR",
        "GIT_CEILING_DIRECTORIES", "VIRTUAL_ENV", "XDG_CACHE_HOME", "IDF_TOOLS_PATH",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(PYTHONUTF8="1", ESPHOME_DATA_DIR=str(work / "data"))
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    command = [sys.executable, "-B", "-m", "esphome", "compile", "input.yaml"]
    try:
        with (out / "compile.log").open("xb") as log:
            result = subprocess.run(
                command, cwd=work, env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, timeout=1800, check=False,
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("无法启动编译或编译超时，请检查本地 compile.log。") from exc
    if result.returncode:
        raise RuntimeError(f"ESPHome 编译失败（退出码 {result.returncode}），请检查本地 compile.log。")
    images = list((work / "data" / "build").rglob("firmware.factory.bin"))
    if len(images) != 1 or not images[0].stat().st_size:
        raise RuntimeError("未找到唯一且非空的 firmware.factory.bin，不采信编译结果。")
    summary = {
        "status": "compiled",
        "compiler": "ESPHome",
        "version": compiler_version,
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "firmware_sha256": hashlib.sha256(images[0].read_bytes()).hexdigest(),
        "firmware_bytes": images[0].stat().st_size,
        "board_tested": False,
    }
    with (out / "build-check.json").open("x", encoding="utf-8") as report:
        json.dump(summary, report, indent=2)
        report.write("\n")
    return summary
