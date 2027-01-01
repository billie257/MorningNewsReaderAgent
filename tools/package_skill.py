"""Create a portable, reproducible Skill ZIP from an explicit allowlist."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import argparse

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    "SKILL.md", "LICENSE", "requirements.txt",
    *("newsagent/" + name + ".py" for name in (
        "__init__", "__main__", "cli", "firmware", "model_api", "native", "netlists",
        "planner", "report", "review", "reader", "display", "wishes", "locks", "cost", "rf")),
    "newsagent/route.js", "examples/wishes/cost/quotes.json",
    "examples/wishes/display/hat-h.json", "examples/wishes/display/continuity.csv",
    "designs/R3/kit.json", "designs/R3/review/library.csv",
    "designs/R4/Reader-Color/pcb/PCB1.epcb2",
    *("designs/R3/MorningNews-R3/" + name for name in (
        "MorningNews-R3.eprj3", "pcb/PCB1.epcb2", "sch/MorningNews/MorningNews.ecfg",
        "sch/MorningNews/MorningNews.evar", "sch/MorningNews/01 Type-C.esch2",
        "sch/MorningNews/02 Battery.esch2", "sch/MorningNews/03 Power.esch2",
        "sch/MorningNews/04 MCU and EPD.esch2")),
    *("examples/r3/" + name for name in (
        "cases.json", "harness.json", "firmware/morning.yaml", "firmware/cs8.yaml",
        "panels/mono.json", "panels/color.json", "panels/unspecified.json",
        "snapshot/schematic.net", "snapshot/pcb.net", "snapshot/checks.json")),
]


def package(out):
    out.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(out, "x") as archive:
        for name in sorted(FILES):
            info = ZipInfo(f"morning-news-reader-agent/{name}")
            info.external_attr = 0o100644 << 16
            data = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
            archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(out) as archive:
        if archive.testzip() or len(archive.namelist()) != len(FILES):
            raise RuntimeError("ZIP 校验失败")
    print(sha256(out.read_bytes()).hexdigest(), out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path, help="New .zip file")
    package(parser.parse_args().output)
