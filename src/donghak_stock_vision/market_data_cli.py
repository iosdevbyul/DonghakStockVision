"""Read-only descriptive market analytics, isolated from collection and strategy execution."""

import argparse
import gzip
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.historical_readiness import CalendarMonthSource
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.research_split import ExplicitResearchSplit
from donghak_stock_vision.storage.market_analytics import analyze_market_data, validate_access


def add_commands(sub: Any) -> None:
    group = sub.add_parser(
        "market-data", help="market analytics and private supplemental collection"
    )
    views = group.add_subparsers(dest="market_view", required=True)
    views.add_parser("providers", help="provider capabilities and permission status")
    for name in ("collect", "bars", "quotes", "coverage", "collection-status", "compare"):
        cmd = views.add_parser(name)
        cmd.add_argument("--root", type=Path, required=True)
        if name in ("collect", "bars"):
            cmd.add_argument("--source", default="aikstockdata")
            cmd.add_argument("--interval", default="1d")
        if name == "collect":
            cmd.add_argument("--listing", action="append", help="repeat TICKER:MARKET (max six)")
        if name in ("bars", "quotes", "compare"):
            cmd.add_argument("--ticker", required=name == "compare")
        if name in ("bars", "compare"):
            cmd.add_argument("--start", type=date.fromisoformat, required=name == "compare")
            cmd.add_argument("--end", type=date.fromisoformat, required=name == "compare")
        if name == "bars":
            cmd.add_argument("--as-of", type=datetime.fromisoformat)
            cmd.add_argument("--limit", type=int, default=100)
            cmd.add_argument("--offset", type=int, default=0)
        if name == "compare":
            cmd.add_argument("--krx-root", type=Path, required=True)
            cmd.add_argument("--record", action="store_true")
    for name in ("summary", "history", "quality", "sma-analysis"):
        cmd = views.add_parser(name)
        cmd.add_argument("--db", dest="market_db", type=Path, required=True)
        cmd.add_argument("--db-sha256", required=True)
        cmd.add_argument("--symbol", required=True)
        cmd.add_argument("--start", type=date.fromisoformat, required=True)
        cmd.add_argument("--end", type=date.fromisoformat, required=True)
        cmd.add_argument("--market", choices=("KOSPI", "KOSDAQ", "KONEX"), default="KOSPI")
        cmd.add_argument("--data-origin", choices=("local_krx", "synthetic"), required=True)
        cmd.add_argument("--split", type=Path, required=True)
        cmd.add_argument("--split-pin", required=True)
        cmd.add_argument("--max-rows", type=int, default=1250)
        cmd.add_argument("--calendar-source", type=Path)
        cmd.add_argument("--calendar-raw", type=Path)
        cmd.add_argument("--calendar-pin")
        if name == "sma-analysis":
            cmd.add_argument("--fast", type=int, required=True)
            cmd.add_argument("--slow", type=int, required=True)
            cmd.add_argument("--partition", choices=("training", "tuning"), required=True)


def _supplemental(args: argparse.Namespace) -> int:
    from donghak_stock_vision.providers.supplemental import PROVIDERS
    from donghak_stock_vision.storage.supplemental_market import (
        DEFAULT_LISTINGS,
        bars,
        collect,
        collection_status,
        compare,
        coverage,
        record_comparison,
    )

    view = args.market_view
    result: Any
    if view == "providers":
        result = PROVIDERS
    elif view == "collect":
        result = collect(
            args.root,
            args.listing or list(DEFAULT_LISTINGS),
            source=args.source,
            interval=args.interval,
        )
    elif view == "bars":
        result = bars(
            args.root,
            ticker=args.ticker,
            source=args.source,
            interval=args.interval,
            start=args.start,
            end=args.end,
            as_of=args.as_of,
            limit=args.limit,
            offset=args.offset,
        )
    elif view == "quotes":
        result = bars(args.root, ticker=args.ticker, latest=True)
    elif view == "coverage":
        result = coverage(args.root)
    elif view == "collection-status":
        result = collection_status(args.root)
    else:
        result = compare(
            args.root, args.krx_root, ticker=args.ticker, start=args.start, end=args.end
        )
        if args.record:
            result["report_sha256"] = record_comparison(args.root, result)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0


def run(args: argparse.Namespace) -> int:
    if args.market_view not in ("summary", "history", "quality", "sma-analysis"):
        return _supplemental(args)
    require(
        args.split.is_file() and args.split.stat().st_size <= 256 * 1024,
        "bounded_split_file_required",
    )
    metadata = json.loads(args.split.read_text())
    split = ExplicitResearchSplit.from_dict(metadata.get("split", metadata))
    validate_access(args.symbol, args.start, args.end, split, args.split_pin, args.max_rows)
    if args.market_view == "sma-analysis":
        from donghak_stock_vision.storage.historical_sma import validate_sma_access

        validate_sma_access(
            args.symbol,
            args.start,
            args.end,
            split,
            args.split_pin,
            args.partition,
            args.fast,
            args.slow,
            args.max_rows,
            args.market,
        )
    calendars: tuple[CalendarMonthSource, ...] = ()
    configured = (
        args.calendar_source is not None,
        args.calendar_raw is not None,
        args.calendar_pin is not None,
    )
    require(all(configured) or not any(configured), "complete_calendar_source_raw_pin_required")
    if all(configured):
        require(args.calendar_source.stat().st_size <= 256 * 1024, "calendar_metadata_limit")
        source = json.loads(args.calendar_source.read_text())
        source = source.get("calendar_source", source)
        opener = gzip.open if args.calendar_raw.suffix == ".gz" else open
        with opener(args.calendar_raw, "rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        require(len(raw) <= 1024 * 1024, "calendar_raw_limit")
        calendars = (CalendarMonthSource(raw, FrozenJSON.freeze(source), args.calendar_pin),)
    if args.market_view == "sma-analysis":
        from donghak_stock_vision.storage.historical_sma import analyze_historical_sma

        report = analyze_historical_sma(
            args.market_db,
            args.symbol,
            args.start,
            args.end,
            expected_sha256=args.db_sha256,
            split=split,
            split_pin=args.split_pin,
            partition=args.partition,
            data_origin=args.data_origin,
            fast=args.fast,
            slow=args.slow,
            max_rows=args.max_rows,
            market=args.market,
            calendars=calendars,
        )
        print(report.payload_json)
        return 0
    report = analyze_market_data(
        args.market_db,
        args.symbol,
        args.start,
        args.end,
        expected_sha256=args.db_sha256,
        split=split,
        split_pin=args.split_pin,
        data_origin=args.data_origin,
        market=args.market,
        view=args.market_view,
        max_rows=args.max_rows,
        calendars=calendars,
    )
    print(report.payload_json)
    return 0
