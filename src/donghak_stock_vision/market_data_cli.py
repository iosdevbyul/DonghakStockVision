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
    trendline = views.add_parser(
        "trendline-candidates", help="read-only unqualified trendline and SMA20 candidates"
    )
    trendline.add_argument("--official-db", type=Path, required=True)
    trendline.add_argument("--start", type=date.fromisoformat, required=True)
    trendline.add_argument("--end", type=date.fromisoformat, required=True)
    trendline.add_argument(
        "--calendar",
        action="append",
        required=True,
        nargs=3,
        type=Path,
        metavar=("KIND_RAW", "KIND_SOURCE", "INDEPENDENT_PIN"),
    )
    migration = views.add_parser("migration-status")
    migration.add_argument("--root", type=Path, required=True)
    migration.add_argument("--krx-root", type=Path, required=True)
    migration.add_argument("--start", type=date.fromisoformat, required=True)
    migration.add_argument("--end", type=date.fromisoformat, required=True)
    migration.add_argument("--candidate-proof", type=Path)
    migration.add_argument("--candidate-proof-pin", type=Path)
    migration.add_argument("--file-proof", type=Path)
    migration.add_argument("--file-proof-pin", type=Path)
    migration.add_argument("--output", type=Path)
    for name in ("public-daily-capture", "official-file-import", "market-file-compare"):
        cmd = views.add_parser(name)
        cmd.add_argument("--root", type=Path, required=True)
        cmd.add_argument("--start", type=date.fromisoformat, required=True)
        cmd.add_argument("--end", type=date.fromisoformat, required=True)
        cmd.add_argument(
            "--calendar",
            action="append",
            required=True,
            nargs=3,
            type=Path,
            metavar=("KIND_RAW", "KIND_SOURCE", "INDEPENDENT_PIN"),
        )
        if name == "public-daily-capture":
            cmd.add_argument("--catalog", type=Path, required=True)
            cmd.add_argument("--catalog-sha256", required=True)
            cmd.add_argument("--execute", action="store_true")
            cmd.add_argument("--confirm-operator-authorization", action="store_true")
        elif name == "official-file-import":
            cmd.add_argument("--grant", type=Path, required=True)
            cmd.add_argument("--grant-pin-file", type=Path, required=True)
            cmd.add_argument("--inbox", type=Path, help="private full-market CSV folder")
            cmd.add_argument("--prior-db", type=Path, help="read-only KRX whole-market archive")
        else:
            cmd.add_argument("--krx-root", type=Path, required=True)
            cmd.add_argument(
                "--adapter", choices=("aikstockdata_daily_csv", "krx_manual_csv"), required=True
            )
            cmd.add_argument("--receipt", action="append", required=True, help="YYYY-MM-DD:PIN")
            cmd.add_argument("--output", type=Path)
    scan = views.add_parser("official-inbox", help="preview private KRX CSV hashes offline")
    scan.add_argument("--root", type=Path, required=True)
    scan.add_argument("--inbox", type=Path, required=True)
    scan.add_argument("--prior-db", type=Path)
    public = views.add_parser(
        "continuous-public", help="capture published daily prices for both markets"
    )
    public.add_argument("--root", type=Path, required=True)
    public.add_argument("--start", type=date.fromisoformat, required=True)
    public.add_argument("--calendar-root", type=Path, required=True)
    public.add_argument("--calendar-pins", type=Path, required=True)
    public.add_argument("--confirm-operator-authorization", action="store_true")
    public.add_argument("--official-db", type=Path)
    prices = views.add_parser("price-inventory", help="query receipted price stores read only")
    prices.add_argument("--profile", type=Path, required=True)
    prices.add_argument("--start", type=date.fromisoformat, required=True)
    prices.add_argument("--end", type=date.fromisoformat, required=True)
    prices.add_argument("--ticker")
    prices.add_argument("--market", choices=("KOSPI", "KOSDAQ"))
    prices.add_argument("--limit", type=int, default=100)
    for name in ("candidate-capture", "candidate-compare"):
        cmd = views.add_parser(name)
        cmd.add_argument("--root", type=Path, required=True)
        cmd.add_argument("--grant", type=Path, required=True)
        cmd.add_argument("--grant-pin-file", type=Path, required=True)
        if name == "candidate-capture":
            cmd.add_argument("--ticker", required=True)
            cmd.add_argument("--execute", action="store_true")
            cmd.add_argument("--confirm-operator-authorization", action="store_true")
        else:
            cmd.add_argument("--krx-root", type=Path, required=True)
            cmd.add_argument("--receipt", required=True, action="append", help="TICKER:PIN")
            cmd.add_argument("--output", type=Path)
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


def _migration(args: argparse.Namespace) -> int:
    from donghak_stock_vision.storage import provider_migration as migration
    from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
    from donghak_stock_vision.storage.krx_backfill import read_pin

    if args.market_view == "candidate-capture":
        require(
            args.execute == args.confirm_operator_authorization,
            "candidate_requires_explicit_network_and_operator_confirmation",
        )
        result = migration.capture(
            args.root,
            args.grant,
            args.grant_pin_file,
            args.ticker,
            execute=args.execute,
        )
    elif args.market_view == "candidate-compare":
        keys = [item.split(":", 1) for item in args.receipt]
        require(all(len(entry) == 2 for entry in keys), "candidate_receipt_argument")
        receipts = {key[0]: key[1] for key in keys}
        require(len(receipts) == len(keys), "candidate_duplicate_receipt")
        result = migration.candidate_report(
            args.root,
            args.grant,
            args.grant_pin_file,
            args.krx_root,
            receipts,
        )
    else:
        require(
            bool(args.candidate_proof) == bool(args.candidate_proof_pin),
            "candidate_comparison_document_and_pin_required",
        )
        candidate = (
            pinned_document(
                args.candidate_proof, read_pin(args.candidate_proof_pin), migration.STATUS_LIMIT
            )
            if args.candidate_proof
            else None
        )
        require(
            bool(args.file_proof) == bool(args.file_proof_pin),
            "file_comparison_document_and_pin_required",
        )
        file_proof = (
            pinned_document(args.file_proof, read_pin(args.file_proof_pin), migration.STATUS_LIMIT)
            if args.file_proof
            else None
        )
        result = migration.status(
            args.root,
            args.krx_root,
            args.start,
            args.end,
            candidate=candidate,
            file_proof=file_proof,
        )
    if getattr(args, "output", None):
        result = result | {"publication_pin": migration.publish_status(result, args.output)}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return int(str(result.get("state", "")).startswith("BLOCKED"))


def _market_files(args: argparse.Namespace) -> int:
    from donghak_stock_vision.storage import market_data_files as files
    from donghak_stock_vision.storage.provider_migration import publish_status

    calendar = files.sessions(
        [tuple(reference) for reference in args.calendar], args.start, args.end
    )
    if args.market_view == "public-daily-capture":
        require(
            args.execute == args.confirm_operator_authorization, "public_file_network_confirmation"
        )
        result = files.capture_public(
            args.root, args.catalog, args.catalog_sha256, calendar, execute=args.execute
        )
    elif args.market_view == "official-file-import":
        if args.inbox is not None:
            from donghak_stock_vision.storage.official_intake import import_folder

            result = import_folder(
                args.root,
                args.inbox,
                args.grant,
                args.grant_pin_file,
                calendar,
                prior=args.prior_db,
            )
        else:
            require(args.prior_db is None, "prior_db_requires_inbox")
            result = files.import_official(args.root, args.grant, args.grant_pin_file, calendar)
    else:
        keys = [item.split(":", 1) for item in args.receipt]
        require(all(len(entry) == 2 for entry in keys), "market_file_receipt_argument")
        receipts = {date.fromisoformat(key[0]): key[1] for key in keys}
        require(len(receipts) == len(keys), "market_file_duplicate_receipt")
        result = files.compare_files(
            args.root, args.krx_root, args.adapter, args.start, args.end, calendar, receipts
        )
        if args.output:
            result = result | {"publication_pin": publish_status(result, args.output)}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return int(result.get("state") == "PARTIAL" or result.get("error") is not None)


def run(args: argparse.Namespace) -> int:
    if args.market_view == "trendline-candidates":
        from donghak_stock_vision.storage.trendline_candidates import scan

        candidate_report = scan(
            args.official_db,
            args.start,
            args.end,
            [tuple(ref) for ref in args.calendar],
        )
        print(json.dumps(candidate_report, ensure_ascii=False, allow_nan=False))
        return 0
    if args.market_view == "official-inbox":
        from donghak_stock_vision.storage.official_intake import preview

        print(json.dumps(preview(args.root, args.inbox, args.prior_db), ensure_ascii=False))
        return 0
    if args.market_view == "continuous-public":
        from donghak_stock_vision.storage.continuous_prices import official_fallback
        from donghak_stock_vision.storage.continuous_prices import run as capture_public_prices

        require(args.confirm_operator_authorization, "public_file_network_confirmation")
        result = capture_public_prices(
            args.root, args.start, args.calendar_root, args.calendar_pins
        )
        if args.official_db and (result.get("missing") or result["state"] == "CATALOG_FAILED"):
            result["fallback"] = official_fallback(args.official_db)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return int(result["state"] in ("PARTIAL", "CATALOG_FAILED"))
    if args.market_view == "price-inventory":
        from donghak_stock_vision.storage.price_inventory import query

        rows = query(
            args.profile,
            args.start,
            args.end,
            ticker=args.ticker,
            market=args.market,
            limit=args.limit,
        )
        print(json.dumps(rows, ensure_ascii=False, allow_nan=False))
        return 0
    if args.market_view in ("public-daily-capture", "official-file-import", "market-file-compare"):
        return _market_files(args)
    if args.market_view in ("migration-status", "candidate-capture", "candidate-compare"):
        return _migration(args)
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
