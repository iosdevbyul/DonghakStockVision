"""Command line interface. JSON goes to stdout; UTC logs go to stderr."""

import argparse
import json
import logging
import sqlite3
import time
from dataclasses import asdict
from datetime import date
from pathlib import Path

import httpx
from dotenv import load_dotenv

from donghak_stock_vision.config.settings import Settings
from donghak_stock_vision.data.schema import validate_range, validate_ticker
from donghak_stock_vision.ingestion.market import KRXMarketPipeline
from donghak_stock_vision.ingestion.pipeline import CollectionResult, Pipeline
from donghak_stock_vision.providers.base import MarketDataProvider
from donghak_stock_vision.providers.fake import FakeProvider
from donghak_stock_vision.providers.http import RequestGate, RetryingHTTP
from donghak_stock_vision.providers.krx import KRXProvider
from donghak_stock_vision.storage.sqlite import SQLiteStore


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        description="DonghakStockVision 2.0 — market data and signal analysis"
    )
    root.add_argument("--db", type=Path, help="SQLite path; overrides DSV_DB_PATH")
    sub = root.add_subparsers(dest="command", required=True)
    for name in ("collect", "update", "query"):
        command = sub.add_parser(name)
        if name == "collect":
            universe = command.add_mutually_exclusive_group(required=True)
            universe.add_argument("--tickers", nargs="+")
            universe.add_argument(
                "--all", action="store_true", help="collect every KRX market row per date"
            )
        else:
            command.add_argument("--tickers", nargs="+", required=True)
        command.add_argument("--start", type=date.fromisoformat, required=True)
        command.add_argument("--end", type=date.fromisoformat, required=True)
        if name != "query":
            command.add_argument("--provider", choices=("krx", "fake"), default="krx")
            command.add_argument("--market", choices=("KOSPI", "KOSDAQ", "KONEX"))
        if name == "update":
            command.add_argument("--overlap-days", type=int, default=7)
    sub.add_parser("validate")
    from donghak_stock_vision.learning_cli import add_commands

    add_commands(sub)
    from donghak_stock_vision.real_market_dataset_cli import add_commands as add_real_dataset

    add_real_dataset(sub)
    from donghak_stock_vision.real_model_evaluation_cli import add_commands as add_real_evaluation

    add_real_evaluation(sub)
    from donghak_stock_vision.shadow_prediction_cli import add_commands as add_shadow

    add_shadow(sub)
    from donghak_stock_vision.direction_shadow_cli import add_commands as add_direction

    add_direction(sub)
    from donghak_stock_vision.experience_replay_cli import add_commands as add_experience_replay

    add_experience_replay(sub)
    from donghak_stock_vision.signal_confirmation_cli import add_commands as add_confirmation

    add_confirmation(sub)
    from donghak_stock_vision.autonomous_cli import add_commands as add_autonomous

    add_autonomous(sub)
    from donghak_stock_vision.memory_guided_cli import add_commands as add_memory

    add_memory(sub)
    from donghak_stock_vision.decision_cli import add_commands as add_decisions

    add_decisions(sub)
    from donghak_stock_vision.backtest_cli import add_commands as add_backtest

    add_backtest(sub)
    from donghak_stock_vision.historical_cli import add_commands as add_historical

    add_historical(sub)
    from donghak_stock_vision.forward_capture_cli import add_commands as add_capture

    add_capture(sub)
    from donghak_stock_vision.market_data_cli import add_commands as add_market_data

    add_market_data(sub)
    from donghak_stock_vision.market_storage_cli import add_commands as add_market_storage

    add_market_storage(sub)
    from donghak_stock_vision.krx_scheduler_cli import add_commands as add_scheduler

    add_scheduler(sub)
    from donghak_stock_vision.krx_backfill_cli import add_commands as add_backfill

    add_backfill(sub)
    from donghak_stock_vision.daily_research_cli import add_commands as add_daily_research

    add_daily_research(sub)
    from donghak_stock_vision.forward_signal_cli import add_commands as add_forward_signal

    add_forward_signal(sub)
    from donghak_stock_vision.paper_trade_cli import add_commands as add_paper_trade

    add_paper_trade(sub)
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    logging.Formatter.converter = time.gmtime
    logging.basicConfig(level=logging.INFO, format="%(asctime)sZ %(levelname)s %(message)s")
    offline_real_training = args.command == "train" and (
        getattr(args, "real_market_source", False)
        or getattr(args, "research_source_contract", "receipt_archive_v1") != "receipt_archive_v1"
    )
    if (
        args.command
        not in (
            "daily-research",
            "autonomous-research",
            "memory-research",
            "krx-backfill",
            "real-market-dataset",
            "real-model-evaluation",
            "shadow-prediction",
            "direction-shadow",
            "experience-replay",
            "signal-confirmation",
            "experience-distribution",
            "continuous-research",
            "investment-research",
            "production-research",
            "prospective-validation",
            "research-challenger",
        )
        and not offline_real_training
        and not (args.command == "krx-scheduler" and args.action == "availability")
    ):
        load_dotenv(Path.cwd() / ".env", override=False)
    store = None
    try:
        if offline_real_training:
            from donghak_stock_vision.learning_cli import run as run_real_training

            if args.db is None:
                raise ValueError("explicit_real_market_database_required")
            return run_real_training(args, args.db)
        if args.command == "krx-backfill":
            from donghak_stock_vision.krx_backfill_cli import run as run_backfill

            return run_backfill(args)
        if args.command == "daily-research":
            from donghak_stock_vision.daily_research_cli import run as run_daily_research

            if args.db is not None:
                raise ValueError("daily_research_uses_explicit_sources")
            return run_daily_research(args)
        if args.command == "krx-scheduler":
            from donghak_stock_vision.krx_scheduler_cli import run as run_scheduler

            return run_scheduler(args)
        if args.command == "market-storage":
            from donghak_stock_vision.market_storage_cli import run as run_market_storage

            return run_market_storage(args)
        if args.command == "paper-trade":
            from donghak_stock_vision.paper_trade_cli import run as run_paper_trade

            return run_paper_trade(args)
        if args.command == "forward-signal":
            from donghak_stock_vision.forward_signal_cli import run as run_forward_signal

            return run_forward_signal(args)
        if args.command == "market-data":
            from donghak_stock_vision.market_data_cli import run as run_market_data

            return run_market_data(args)
        if args.command == "forward-capture":
            from donghak_stock_vision.forward_capture_cli import run as run_capture

            return run_capture(args)
        if args.command == "backtest-input":
            from donghak_stock_vision.historical_cli import run as run_historical

            return run_historical(args)
        if args.command == "backtest":
            from donghak_stock_vision.backtest_cli import run as run_backtest

            return run_backtest(args)
        if args.command == "memory-research":
            from donghak_stock_vision.memory_guided_cli import run as run_memory

            return run_memory(args)
        if args.command == "autonomous-research":
            from donghak_stock_vision.autonomous_cli import run_command

            return run_command(args)
        if args.command in (
            "signal-confirmation",
            "research-challenger",
            "experience-distribution",
            "continuous-research",
            "investment-research",
            "production-research",
            "prospective-validation",
        ):
            from donghak_stock_vision.signal_confirmation_cli import run as run_confirmation

            if args.db is not None:
                raise ValueError("research_uses_explicit_sources")
            return run_confirmation(args)
        if args.command == "experience-replay":
            from donghak_stock_vision.experience_replay_cli import run as run_experience_replay

            if args.db is not None:
                raise ValueError("r14_replay_uses_explicit_sources")
            return run_experience_replay(args)
        if args.command == "direction-shadow":
            from donghak_stock_vision.direction_shadow_cli import run as run_direction

            return run_direction(args)
        if args.command == "shadow-prediction":
            from donghak_stock_vision.shadow_prediction_cli import run as run_shadow

            return run_shadow(args)
        if args.command == "real-model-evaluation":
            from donghak_stock_vision.real_model_evaluation_cli import run as run_real_evaluation

            return run_real_evaluation(args)
        if args.command == "real-market-dataset":
            from donghak_stock_vision.real_market_dataset_cli import run as run_real_dataset

            return run_real_dataset(args)
        all_market = args.command == "collect" and args.all
        if all_market and args.provider != "krx":
            raise ValueError("--all is only supported with --provider krx")
        settings = Settings.from_env()
        path = args.db or settings.db_path
        if args.command in {"decide", "decisions"}:
            from donghak_stock_vision.decision_cli import run as run_decision

            return run_decision(args, path)
        if args.command in {"train", "evaluate", "infer", "signals"}:
            from donghak_stock_vision.learning_cli import run

            return run(args, path)
        if args.command != "validate":
            validate_range(args.start, args.end)
            for ticker in args.tickers or []:
                validate_ticker(ticker)
        if args.command in {"query", "validate"} and not path.is_file():
            raise ValueError("database does not exist; collect data first")
        if args.command in {"collect", "update"} and args.provider == "krx":
            if not settings.api_key.strip():
                raise ValueError(
                    "KRX_API_KEY and KRX service approval required; use --provider fake"
                )
        store = SQLiteStore(path)
        if args.command == "validate":
            issues = store.check_integrity()
            print(json.dumps({"valid": not issues, "issues": issues}))
            return 1 if issues else 0
        if args.command == "query":
            bars = [
                bar.to_dict()
                for ticker in dict.fromkeys(args.tickers)
                for bar in store.read(ticker, args.start, args.end)
            ]
            print(json.dumps(bars, ensure_ascii=False))
            return 0
        with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
            provider: MarketDataProvider
            if args.provider == "fake":
                if args.market and args.market != "KOSPI":
                    raise ValueError("fake fixture only supports KOSPI")
                provider = FakeProvider()
            else:
                gate = RequestGate(path, settings.request_interval, settings.daily_request_limit)
                provider = KRXProvider(
                    settings.api_key, RetryingHTTP(client, gate), args.market or settings.market
                )
            result: CollectionResult
            if all_market:
                assert isinstance(provider, KRXProvider)
                result = KRXMarketPipeline(provider, store).collect(args.start, args.end)
            else:
                result = Pipeline(provider, store).collect(
                    args.tickers,
                    args.start,
                    args.end,
                    incremental=args.command == "update",
                    overlap_days=getattr(args, "overlap_days", 7),
                )
        print(json.dumps(asdict(result)))
        return 1 if result.failed else 0
    except ValueError as error:
        logging.getLogger(__name__).error("configuration_or_validation_error: %s", error)
        return 2
    except (OSError, sqlite3.Error):
        logging.getLogger(__name__).error("storage_or_filesystem_error")
        return 2
    finally:
        if store is not None:
            store.close()
