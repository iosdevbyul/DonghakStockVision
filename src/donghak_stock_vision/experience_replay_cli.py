"""Run a pinned, offline R14 historical replay or inspect its journal."""

import argparse
import json
from pathlib import Path
from typing import Any


def add_commands(sub: Any) -> None:
    command = sub.add_parser("experience-replay")
    actions = command.add_subparsers(dest="action", required=True)
    for name in ("inspect", "plan", "run", "resume", "report", "memory"):
        p = actions.add_parser(name)
        if name in ("inspect", "plan"):
            p.add_argument("--request", type=Path, required=True)
            p.add_argument("--request-pin", type=Path, required=True)
        if name != "inspect":
            p.add_argument("--root", type=Path, required=True)
            p.add_argument("--plan-pin", type=Path, required=True)
        if name in ("run", "resume"):
            p.add_argument("--seconds", type=int, default=240)
            p.add_argument("--until")
        if name == "memory":
            p.add_argument("--horizon", type=int, choices=(1, 5))
            p.add_argument("--state", choices=("all", "pending", "released"), default="all")
            p.add_argument("--offset", type=int, default=0)
            p.add_argument("--limit", type=int, default=20)

    adaptive = actions.add_parser("adaptive")
    research = adaptive.add_subparsers(dest="adaptive_action", required=True)
    for name in ("inspect", "plan", "run", "resume", "report", "memory"):
        p = research.add_parser(name)
        if name in ("inspect", "plan"):
            p.add_argument("--request", type=Path, required=True)
            p.add_argument("--request-pin", type=Path, required=True)
        if name != "inspect":
            p.add_argument("--root", type=Path, required=True)
            p.add_argument("--plan-pin", type=Path, required=True)
        if name in ("run", "resume"):
            p.add_argument("--seconds", type=int, default=240)
            p.add_argument("--until")
        if name == "memory":
            p.add_argument("--horizon", type=int, choices=(1, 5))
            p.add_argument(
                "--kind",
                choices=(
                    "forecast",
                    "experience",
                    "fit_started",
                    "selection",
                    "champion",
                    "round",
                ),
                default="experience",
            )
            p.add_argument("--offset", type=int, default=0)
            p.add_argument("--limit", type=int, default=20)

    signals = actions.add_parser("signals")
    signal_actions = signals.add_subparsers(dest="signal_action", required=True)
    for name in ("inspect", "plan", "run", "resume", "report"):
        p = signal_actions.add_parser(name)
        if name in ("inspect", "plan"):
            p.add_argument("--request", type=Path, required=True)
            p.add_argument("--request-pin", type=Path, required=True)
        if name != "inspect":
            p.add_argument("--root", type=Path, required=True)
            p.add_argument("--plan-pin", type=Path, required=True)
        if name in ("run", "resume"):
            p.add_argument("--seconds", type=int, default=240)
            p.add_argument("--until")

    ohlcv = actions.add_parser("ohlcv-study")
    stages = ohlcv.add_subparsers(dest="ohlcv_action", required=True)
    for name in ("plan", "run", "gemma", "report"):
        p = stages.add_parser(name)
        p.add_argument("--root", type=Path, required=True)
        p.add_argument("--plan-pin", type=Path, required=True)
        if name == "plan":
            p.add_argument("--r18-root", type=Path, required=True)
            p.add_argument("--r18-pin", type=Path, required=True)


def run(args: argparse.Namespace) -> int:
    from donghak_stock_vision.backtest.data import FrozenJSON
    from donghak_stock_vision.backtest.validation import require
    from donghak_stock_vision.storage import experience_replay as engine
    from donghak_stock_vision.storage.experience_replay_journal import journal
    from donghak_stock_vision.storage.experience_replay_source import prepare, stage
    from donghak_stock_vision.storage.krx_backfill import read_pin

    if args.action == "ohlcv-study":
        from donghak_stock_vision.storage import ohlcv_study

        if args.ohlcv_action == "plan":
            output = ohlcv_study.register(args.root, args.plan_pin, args.r18_root, args.r18_pin)
        elif args.ohlcv_action == "report":
            output = ohlcv_study.report(args.root, args.plan_pin)
        else:
            output = ohlcv_study.run(args.root, args.plan_pin, gemma=args.ohlcv_action == "gemma")
    elif args.action == "signals":
        from donghak_stock_vision.storage import signal_discovery_source as discovery
        from donghak_stock_vision.storage.adaptive_experience_plan import verify_receipt
        from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
        from donghak_stock_vision.storage.signal_discovery_replay import run as run_signals
        from donghak_stock_vision.storage.signal_discovery_report import report as signal_report

        if args.signal_action in ("inspect", "plan"):
            signal_request = pinned_document(args.request, read_pin(args.request_pin), 64 * 1024)
            if args.signal_action == "inspect":
                signal_plan, _, _ = discovery.inspect(signal_request)
                output = dict(
                    inventory=signal_plan["inventory"], training_rows=signal_plan["training_rows"]
                )
            else:
                output = discovery.stage(signal_request, args.root, args.plan_pin)
        elif args.signal_action in ("run", "resume"):
            output = run_signals(args.root, args.plan_pin, args.seconds, args.until)
        else:
            signal_plan, signal_pin = discovery.load(args.root, args.plan_pin)
            with journal(args.root, signal_pin) as log:
                verify_receipt(args.plan_pin, log)
                output = signal_report(log, signal_plan)
    elif args.action == "adaptive":
        from donghak_stock_vision.storage import adaptive_experience_plan as plans
        from donghak_stock_vision.storage.adaptive_experience import run as adaptive_run
        from donghak_stock_vision.storage.adaptive_experience_report import report
        from donghak_stock_vision.storage.adaptive_experience_source import inspect, pinned_document

        if args.adaptive_action in ("inspect", "plan"):
            adaptive_request = pinned_document(args.request, read_pin(args.request_pin), 64 * 1024)
            output = (
                plans.inventory(*inspect(adaptive_request))
                if args.adaptive_action == "inspect"
                else plans.stage(adaptive_request, args.root, args.plan_pin)
            )
        elif args.adaptive_action in ("run", "resume"):
            output = adaptive_run(args.root, args.plan_pin, args.seconds, args.until)
        else:
            plan, pin = plans.load(args.root, args.plan_pin)
            with journal(args.root, pin) as log:
                plans.verify_receipt(args.plan_pin, log)
                if args.adaptive_action == "report":
                    output = report(log, plan)
                else:
                    require(0 <= args.offset and 1 <= args.limit <= 100, "r15_memory_page")
                    records = [
                        dict(id=key, **row)
                        for key, row in log.get(args.kind).items()
                        if args.horizon is None or row["horizon"] == args.horizon
                    ]
                    output = dict(
                        total=len(records), items=records[args.offset : args.offset + args.limit]
                    )
    elif args.action in ("inspect", "plan"):
        require(
            args.request.is_file() and args.request.stat().st_size <= 64 * 1024, "r14_request_bound"
        )
        request = FrozenJSON(args.request.read_text())
        require(request.identifier == read_pin(args.request_pin), "r14_request_pin")
        plan, rows = prepare(request.to_dict())
        output = dict(
            tickers={ticker: len(series) for ticker, series in rows.items()},
            calendar_sessions=len(plan["days"]),
            replay_sessions=len(plan["anchors"]),
            source_pin=plan["source_pin"],
            calendar_pin=plan["calendar_pin"],
        )
        if args.action == "plan":
            output["plan"] = stage(args.root, args.plan_pin, plan, rows)
    elif args.action in ("run", "resume"):
        output = engine.run(args.root, args.plan_pin, args.seconds, args.until)
    else:
        plan, pin = engine.checked(args.root, args.plan_pin)
        with journal(args.root, pin) as log:
            if args.action == "report":
                output = engine.summary(log, plan)
            else:
                require(0 <= args.offset and 1 <= args.limit <= 100, "r14_memory_page")
                experiences = log.get("experience")
                forecasts = [
                    key
                    for key, row in log.get("forecast").items()
                    if (args.horizon is None or row["horizon"] == args.horizon)
                    and (args.state == "all" or (key in experiences) == (args.state == "released"))
                ]
                page = forecasts[args.offset : args.offset + args.limit]
                output = dict(
                    total=len(forecasts),
                    items=[
                        {"prediction": log.sealed_forecast(key), "experience": experiences.get(key)}
                        for key in page
                    ],
                )
    print(json.dumps(output, ensure_ascii=False, allow_nan=False))
    return 0
