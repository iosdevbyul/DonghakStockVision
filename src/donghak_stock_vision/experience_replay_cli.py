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


def run(args: argparse.Namespace) -> int:
    from donghak_stock_vision.backtest.data import FrozenJSON
    from donghak_stock_vision.backtest.validation import require
    from donghak_stock_vision.storage import experience_replay as engine
    from donghak_stock_vision.storage.experience_replay_journal import journal
    from donghak_stock_vision.storage.experience_replay_source import prepare, stage
    from donghak_stock_vision.storage.krx_backfill import read_pin

    if args.action in ("inspect", "plan"):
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
