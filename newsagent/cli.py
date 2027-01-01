"""Run the portable Skill tools from a checkout with Python 3.11+."""
import argparse
import json
import platform
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, firmware, native, netlists, planner, report, review

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "examples" / "r3"
if (Path(__file__).parent / "examples/r3").is_dir():
    BASE = Path(__file__).parent / "examples/r3"
EXIT = {"MATCH": 0, "BLOCK": 1, "REVIEW": 2}


def parser():
    ap = argparse.ArgumentParser(prog="morning-agent", description="核对电子纸接口、双网表和固件")
    sub = ap.add_subparsers(dest="command", required=True)
    w = sub.add_parser("wish", help="从自然语言建立 R3 阅读器、改彩屏或降本")
    w.add_argument("task", help="产品需求或对上一版的修改要求")
    w.add_argument("--previous", type=Path, help="上次许愿的输出目录")
    w.add_argument("--quantity", type=int)
    w.add_argument("--quotes", type=Path)
    w.add_argument("--live", action="store_true", help="原生读写专用副本并复验")
    w.add_argument("--compile", action="store_true")
    w.add_argument("--export", action="store_true")
    w.add_argument("--describe", action="store_true", help="打印当前宿主的决策输入，不写工程")
    w.add_argument("--plan", type=Path)
    w.add_argument("--model")
    w.add_argument("--out", type=Path)
    costs = sub.add_parser("cost", help="按同料号报价计算采购成本")
    costs.add_argument("--library", type=Path, required=True)
    costs.add_argument("--quotes", type=Path)
    costs.add_argument("--quantity", type=int, default=1)
    costs.add_argument("--out", type=Path, required=True)
    prepare = sub.add_parser("prepare", help="把任务和规格交给当前宿主模型")
    run = sub.add_parser("review", help="运行工程审查，默认只读快照，不连接模型")
    for p in (prepare, run):
        p.add_argument("--case", choices=list("ABCD"), type=str.upper)
        for field in ("firmware", "panel", "harness"):
            p.add_argument("--" + field, type=Path)
        p.add_argument("--task", help="自然语言要求，避免包含敏感信息")
    source = run.add_mutually_exclusive_group()
    source.add_argument("--project", type=Path, help="在专用副本执行原生检查")
    source.add_argument("--snapshot", type=Path, help="含双网表与 checks.json 的目录")
    mode = run.add_mutually_exclusive_group()
    mode.add_argument("--plan", type=Path, help="宿主依据 prepare 返回的计划文件")
    mode.add_argument("--provider", choices=["deepseek", "openai"], help="明确选择后联网，可能计费")
    run.add_argument("--model", help="模型名或实际版本，宿主未知时请明确注明")
    run.add_argument("--compile", action="store_true", help="只编译可信配置，构建可能联网")
    run.add_argument("--export", action="store_true", help="通过全部检查后导出供复核")
    run.add_argument("--previous", type=Path, help="上次 report.json")
    run.add_argument("--out", type=Path, required=True, help="新的运行目录")
    explain = sub.add_parser("explain", help="核对宿主解释并单独保存，不修改检查结果")
    explain.add_argument("--run", type=Path, required=True)
    explain.add_argument("--answer", type=Path, required=True)
    return ap


def inputs(a):
    if not a.case and not (a.panel and a.harness and a.task and a.firmware):
        raise ValueError("选择 --case 或提供 --panel --harness --task --firmware")
    preset = report.read(BASE / "cases.json")[a.case] if a.case else {}
    files = {"panel": a.panel or BASE / preset["panel"],
             "harness": a.harness or BASE / "harness.json",
             "firmware": a.firmware or BASE / preset["firmware"]}
    task = a.task or preset["task"]
    hashes = {k: planner.digest(v.read_bytes()) for k, v in files.items()}
    panel, harness = report.read(files["panel"]), report.read(files["harness"])
    review.validate(harness, panel)
    return files, hashes, panel, harness, planner.request(task, harness, panel)


def get_plan(a, req):
    if bool(a.provider or a.plan) != bool(a.model and a.model.strip()):
        raise ValueError("模型方式需同时给出 --model 及 --plan 或 --provider")
    if a.plan:
        return planner.validate(report.read(a.plan), req), dict(mode="host", name=a.model)
    if a.provider:
        plan, meta = planner.consult(req, a.provider, a.model)
        return planner.validate(plan, req), dict(mode="api", provider=a.provider, name=a.model, planning=meta)
    return None, dict(mode="offline")


def _check_stable(files, hashes):
    if any(planner.digest(v.read_bytes()) != hashes[k] for k, v in files.items()):
        raise ValueError("审查期间输入发生变化，请重新检查")


def run(a, argv, staging=None):
    if a.export and not (a.project and a.compile and (a.plan or a.provider)):
        raise ValueError("导出需原生工程、本次编译及有效模型计划")
    if not (a.case or a.project or a.snapshot):
        raise ValueError("自定义任务需选择工程或快照")
    files, hashes, panel, harness, req = inputs(a)
    previous = report.read(a.previous) if a.previous else None
    fw = firmware.read_pins(files["firmware"])
    plan, model = get_plan(a, req)
    out = a.out
    if plan:
        report.write(out / "plan.json", plan)
    report.write(out / "request.json", req)
    build = firmware.compile_firmware(files["firmware"], out) if a.compile else {"status": "未执行"}
    if a.compile and (build.get("status") != "compiled" or build["source_sha256"] != hashes["firmware"]):
        raise RuntimeError("编译产物与固件输入不符")
    selectors = {key: harness[key] for key in ("mcu", "connector")}

    def approve(checks, nets):
        _check_stable(files, hashes)
        result = review.evaluate(nets, checks, fw, harness, panel, plan)
        return result["verdict"] == "MATCH"

    if a.project:
        folder = (staging or out) / "eda"
        checks = native.capture(a.project, folder, export=a.export, approve=approve, **selectors)
        source = "原生检查 · " + a.project.stem
    else:
        folder = a.snapshot or BASE / "snapshot"
        checks = report.read(folder / "checks.json")
        source = "离线快照 · " + str(checks.get("captured_on", "日期未提供"))
    raw = {k: folder / k for k in ("schematic.net", "pcb.net", "checks.json")}
    hashes.update({k: planner.digest(v.read_bytes()) for k, v in raw.items()})
    nets = netlists.compare(raw["schematic.net"], raw["pcb.net"], **selectors)
    _check_stable({**files, **raw}, hashes)
    result = review.evaluate(nets, checks, fw, harness, panel, plan)
    export = dict(status="未请求")
    if a.export:
        if result["verdict"] == "MATCH":
            if checks.get("export_skipped") or not checks.get("crc_ok") or not checks.get("session_closed"):
                raise RuntimeError("缺少有效导出或会话关闭证据")
            export = dict(status="已导出供复核", sha256={
                file: planner.digest((folder / file).read_bytes()) for file in ("bom.csv", "plots.zip")})
        else:
            if not checks.get("export_skipped"):
                raise RuntimeError("导出状态矛盾，禁止使用本次产物")
            export = dict(status="已阻止")
    # Leave detailed, potentially private native diagnostics in the local run directory.
    safe = {k: v for k, v in checks.items() if k not in ("schematic_details", "pcb_details", "rat_details")}
    data = dict(schema=1, version=__version__, python=platform.python_version(),
                timestamp=datetime.now(timezone.utc).isoformat(), command=["python", "-m", "newsagent", *argv],
                case=a.case, source=source, sheet=harness["sheet"], firmware=files["firmware"].name,
                task=req["data"]["task"], panel=panel["name"], reference=panel["source"], model=model,
                request_id=req["request_id"], plan=plan, build=build, netlist=nets, checks=safe,
                sha256=hashes, export=export, exit=EXIT[result["verdict"]], **result)
    if previous is not None:
        data["delta"] = report.delta(previous, data)
    if plan:
        question = planner.diagnosis_request(data)
        report.write(out / "question.json", question)
        if a.provider:
            answer, meta = planner.consult(question, a.provider, a.model)
            data["diagnosis"] = planner.validate_diagnosis(answer, question)
            model["diagnosis"] = meta
    report.write(out / "report.json", data)
    text = report.markdown(data)
    with (out / "report.md").open("x", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if staging:
        folder.rename(out / "eda")
    print(text)
    return data["exit"]


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if argv is None and hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    args = sys.argv[1:] if argv is None else list(argv)
    a = parser().parse_args(args)
    started = False
    try:
        if a.command == "cost":
            from .cost import optimize
            result = optimize(a.library, a.quantity, a.out, a.quotes)
            print(result["status"], a.out / "cost.md")
            return 0
        if a.command == "wish":
            from . import wishes
            if not a.describe:
                if not a.out or (a.previous and a.out.resolve().is_relative_to(a.previous.resolve())):
                    raise ValueError("请使用上版以外的新 --out 目录")
                a.out.mkdir(parents=True, exist_ok=False)
                started = True
            return wishes.run(a)
        if a.command == "prepare":
            print(json.dumps(inputs(a)[-1], ensure_ascii=False, indent=2))
            return 0
        if a.command == "explain":
            data = report.read(a.run / "report.json")
            if data["model"]["mode"] != "host":
                raise ValueError("仅宿主计划运行接受外部解释")
            req = planner.diagnosis_request(data)
            answer = planner.validate_diagnosis(report.read(a.answer), req)
            report.write(a.run / "diagnosis.json", {"model": data["model"], **answer})
            print(answer["analysis"])
            return 0
        if a.project and a.out.resolve().is_relative_to(a.project.resolve().parent):
            raise ValueError("输出目录须在工程目录之外")
        a.out.mkdir(parents=True, exist_ok=False)
        started = True
        if a.export:
            with tempfile.TemporaryDirectory(dir=a.out, prefix=".pending-") as temp:
                return run(a, args, Path(temp))
        return run(a, args)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError,
            RecursionError, KeyboardInterrupt) as exc:
        reason = str(exc) or type(exc).__name__
        if started:
            try:
                report.write(a.out / "error.json", dict(status="ERROR", message=reason, exit=3,
                                                        usable=False))
            except OSError:
                pass
        print(f"ERROR · {reason}。本次运行无效，禁止使用本次产物。", file=sys.stderr)
        return 3
