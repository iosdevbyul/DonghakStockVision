"""Explicit, offline R17 study and manual research Challenger commands."""

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.krx_backfill import read_pin


def add_commands(sub: Any) -> None:
    study = sub.add_parser("signal-confirmation").add_subparsers(dest="action", required=True)
    for name in ("plan", "run", "report"):
        parser = study.add_parser(name)
        _scope(parser)
        if name == "plan":
            _request_options(parser)
        if name == "run":
            parser.add_argument("--seconds", type=int, default=240)

    distribution = sub.add_parser("experience-distribution").add_subparsers(
        dest="action", required=True
    )
    for name in ("plan", "run", "report"):
        parser = distribution.add_parser(name)
        _scope(parser)
        if name == "plan":
            _request_options(parser)
        if name == "run":
            parser.add_argument("--seconds", type=int, default=240)

    continuous = sub.add_parser("continuous-research").add_subparsers(dest="action", required=True)
    for name in ("plan", "run", "status", "report"):
        parser = continuous.add_parser(name)
        _scope(parser)
        if name == "plan":
            _request_options(parser)
        if name == "run":
            parser.add_argument("--seconds", type=int, default=240)
            parser.add_argument("--pause-after", type=int, choices=(1,))

    investment = sub.add_parser("investment-research").add_subparsers(dest="action", required=True)
    for name in ("plan", "run", "report", "publish"):
        parser = investment.add_parser(name)
        _scope(parser)
        if name == "plan":
            _request_options(parser)
        if name == "run":
            parser.add_argument("--seconds", type=int, default=1800)
            run_mode = parser.add_mutually_exclusive_group()
            run_mode.add_argument("--pause-after", type=int, choices=(1, 2, 3, 4))
            run_mode.add_argument("--sensitivity", action="store_true")
        if name == "publish":
            parser.add_argument("--output", type=Path, required=True)

    production = sub.add_parser("production-research").add_subparsers(dest="action", required=True)
    for name in ("plan", "run", "status", "publish"):
        parser = production.add_parser(name)
        _scope(parser)
        if name == "plan":
            _request_options(parser)
        if name == "run":
            parser.add_argument("--seconds", type=int, default=3600)
            parser.add_argument("--pause", action="store_true")
        if name == "publish":
            parser.add_argument("--output", type=Path, required=True)

    validation = sub.add_parser("prospective-validation").add_subparsers(
        dest="action", required=True
    )
    for name in ("plan", "status"):
        parser = validation.add_parser(name)
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--plan-pin", type=Path, required=True)
        if name == "plan":
            _request_options(parser)
            parser.add_argument("--study", type=Path, required=True)
            parser.add_argument("--study-pin", type=Path, required=True)
            parser.add_argument("--start", type=date.fromisoformat, required=True)
            parser.add_argument("--calendar-document", type=Path)
            parser.add_argument("--calendar-pin", type=Path)
            parser.add_argument("--closures-document", type=Path)
            parser.add_argument("--closures-pin", type=Path)
            parser.add_argument("--supersedes-plan", type=Path)
            parser.add_argument("--supersedes-pin", type=Path)
        else:
            parser.add_argument("--root", type=Path)
            parser.add_argument("--challenger-pin", type=Path)

    forward = sub.add_parser("research-challenger").add_subparsers(dest="action", required=True)
    for name in ("register", "readiness", "preview", "record", "resolve", "report", "publish"):
        parser = forward.add_parser(name)
        _scope(parser)
        if name != "report":
            _request_options(parser, optional=name == "publish")
        if name == "register":
            parser.add_argument("--study", type=Path, required=True)
            parser.add_argument("--study-pin", type=Path, required=True)
            parser.add_argument("--r12-root", type=Path, required=True)
        if name in ("record", "resolve"):
            parser.add_argument("--r12-journal", type=Path, required=True)
            parser.add_argument("--r12-head-pin", type=Path, required=True)
        if name == "publish":
            parser.add_argument("--output", type=Path, required=True)


def _scope(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan-pin", type=Path, required=True)


def _request_options(parser: argparse.ArgumentParser, *, optional: bool = False) -> None:
    parser.add_argument("--request", type=Path, required=not optional)
    parser.add_argument("--request-pin", type=Path, required=not optional)


def _request(args: argparse.Namespace) -> dict[str, Any]:
    return pinned_document(args.request, read_pin(args.request_pin), 128 * 1024)


def run(args: argparse.Namespace) -> int:
    if args.command == "signal-confirmation":
        from donghak_stock_vision.storage import adaptive_experience_plan as custody
        from donghak_stock_vision.storage import signal_confirmation as study
        from donghak_stock_vision.storage import signal_confirmation_source as source
        from donghak_stock_vision.storage.experience_replay_journal import journal

        if args.action == "plan":
            result = source.prepare(_request(args), args.root, args.plan_pin)
        elif args.action == "run":
            result = study.run(args.root, args.plan_pin, args.seconds)
        else:
            plan, identity = source.checked(args.root, args.plan_pin)
            with journal(args.root, identity) as store:
                custody.verify_receipt(args.plan_pin, store)
                result = study.report(store, plan)
    elif args.command == "experience-distribution":
        from donghak_stock_vision.storage import distribution_experience as distribution

        if args.action == "plan":
            result = distribution.register(_request(args), args.root, args.plan_pin)
        elif args.action == "run":
            result = distribution.run(args.root, args.plan_pin, args.seconds)
        else:
            result = distribution.report(args.root, args.plan_pin)
    elif args.command == "continuous-research":
        from donghak_stock_vision.storage import continuous_research as continuous

        if args.action == "plan":
            result = continuous.register(_request(args), args.root, args.plan_pin)
        elif args.action == "run":
            result = continuous.run(args.root, args.plan_pin, args.seconds, args.pause_after)
        else:
            result = continuous.report(args.root, args.plan_pin, detailed=args.action == "report")
    elif args.command == "investment-research":
        from donghak_stock_vision.storage import investment_research as investment

        if args.action == "plan":
            result = investment.register(_request(args), args.root, args.plan_pin)
        elif args.action == "run":
            result = investment.run(
                args.root,
                args.plan_pin,
                args.seconds,
                args.pause_after,
                sensitivity=args.sensitivity,
            )
        elif args.action == "publish":
            result = investment.publish(args.root, args.plan_pin, args.output)
        else:
            result = investment.report(args.root, args.plan_pin)
    elif args.command == "production-research":
        from donghak_stock_vision.storage import continuous_operations as operation

        if args.action == "plan":
            result = operation.register(_request(args), args.root, args.plan_pin)
        elif args.action == "run":
            result = operation.run(args.root, args.plan_pin, args.seconds, pause=args.pause)
        elif args.action == "publish":
            result = operation.publish(args.root, args.plan_pin, args.output)
        else:
            result = operation.report(args.root, args.plan_pin)
    elif args.command == "prospective-validation":
        from donghak_stock_vision.storage import prospective_validation as validation

        if args.action == "plan":
            require(
                bool(args.calendar_document) == bool(args.calendar_pin),
                "r20_planning_calendar_pair_required",
            )
            calendar = (
                (args.calendar_document, args.calendar_pin) if args.calendar_document else None
            )
            require(
                bool(args.closures_document) == bool(args.closures_pin)
                and bool(args.supersedes_plan) == bool(args.supersedes_pin),
                "r20_corrective_plan_references_required",
            )
            result = validation.register(
                args.output,
                args.plan_pin,
                args.study,
                args.study_pin,
                _request(args),
                args.start,
                calendar_reference=calendar,
                closures_reference=(args.closures_document, args.closures_pin)
                if args.closures_document
                else None,
                supersedes_reference=(args.supersedes_plan, args.supersedes_pin)
                if args.supersedes_plan
                else None,
            )
        else:
            result = validation.report(args.output, args.plan_pin, args.root, args.challenger_pin)
    else:
        result = _challenger(args)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


def _challenger(args: argparse.Namespace) -> dict[str, Any]:
    from donghak_stock_vision.storage import challenger_shadow as challenger

    if args.action == "register":
        return challenger.register(
            args.root, args.plan_pin, args.study, args.study_pin, args.r12_root, _request(args)
        )
    if args.action in ("record", "resolve"):
        action = challenger.record if args.action == "record" else challenger.resolve
        return action(args.root, args.plan_pin, _request(args), args.r12_journal, args.r12_head_pin)
    if args.action == "report":
        return challenger.report(args.root, args.plan_pin)
    config, _ = challenger.configuration(args.root, args.plan_pin)
    if args.action == "publish":
        require(bool(args.request) == bool(args.request_pin), "r17_request_and_pin_required")
        status = challenger.readiness(config, _request(args)) if args.request else None
        return challenger.publish(args.root, args.plan_pin, args.output, status)
    return challenger.readiness(config, _request(args), forecast=args.action == "preview")
