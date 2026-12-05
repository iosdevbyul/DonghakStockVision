"""Prepare private, bounded R14 prices from an existing pinned KRX study."""

import os
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.storage.direction_shadow import model_reference
from donghak_stock_vision.storage.failure_feedback_source import RANGES, _snapshot, source_owner
from donghak_stock_vision.storage.krx_backfill import write_new
from donghak_stock_vision.storage.real_market_training import _quiescent
from donghak_stock_vision.storage.research_studies import _file_sha256
from donghak_stock_vision.storage.shadow_prediction import _calendar

VERSION = "r14_experience_replay_v1"
PRICES = "source.sqlite3"
PLAN = "plan.json"


def prepare(request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    fields(
        request,
        "version prior_source baseline_models calendars closures tickers horizons start end "
        "max_predictions retrain_sessions gemma",
    )
    require(request["version"] == VERSION, "r14_request_version")
    scope = RANGES["evaluation"]
    start, end = request["start"], request["end"]
    require(
        scope["start"] <= start <= end <= scope["end"],
        "r14_outside_approved_development",
    )
    require(
        request["horizons"] in ([1], [5], [1, 5])
        and type(request["max_predictions"]) is int
        and 1 <= request["max_predictions"] <= 3200
        and type(request["retrain_sessions"]) is int
        and 20 <= request["retrain_sessions"] <= 200,
        "r14_replay_bounds",
    )
    owner = source_owner(request["prior_source"])
    tickers = request["tickers"]
    require(
        type(tickers) is list
        and 1 <= len(tickers) <= 8
        and tickers == sorted(set(tickers))
        and set(tickers) <= set(owner["heldout_tickers"]),
        "r14_unapproved_tickers",
    )
    context_start = RANGES["evaluation_context"]["start"]
    require(
        owner["original_final_test"]["end"] < context_start
        and date.fromisoformat(scope["end"]) < date(2026, 7, 1),
        "r14_sealed_window",
    )
    raw, calendar_pin = _calendar(request, maximum_months=12)
    for item in request["closures"]:
        fields(item, "day official_reference")
        day = item["day"]
        require(
            context_start <= day <= scope["end"]
            and raw.get(day) == "session"
            and item["official_reference"].startswith(
                (
                    "https://www.kasa.go.kr/",
                    "https://global.krx.co.kr/",
                    "https://open.krx.co.kr/",
                )
            ),
            "r14_calendar_closure_evidence",
        )
        raw[day] = "holiday"
    a, b = date.fromisoformat(context_start), date.fromisoformat(scope["end"])
    require(
        all((a + timedelta(days=n)).isoformat() in raw for n in range((b - a).days + 1)),
        "r14_calendar_missing_days",
    )
    days = sorted(
        day
        for day, status in raw.items()
        if context_start <= day <= scope["end"] and status == "session"
    )
    anchors = [i for i, day in enumerate(days) if start <= day <= end]
    require(
        bool(anchors)
        and anchors[-1] + max(request["horizons"]) + 2 < len(days)
        and len(anchors) * len(tickers) * len(request["horizons"]) <= request["max_predictions"],
        "r14_incomplete_calendar_or_prediction_budget",
    )
    models = {
        str(h): model_reference(
            request["baseline_models"][str(h)], datetime.now(UTC), load_checkpoint=False
        )
        for h in request["horizons"]
    }
    require(
        all(
            m["fit_end"] < context_start
            and m["config"]["goal"]["horizon"] == int(h)
            and m["config"]["mask"] == "v2_legacy"
            and m["config"]["candidate"]["family"] == "random_forest"
            for h, m in models.items()
        ),
        "r14_baseline_training_overlap",
    )
    # Import is separate from simulation. A pinned price owner is staged without labels.
    snapshot, _ = _snapshot(owner, "evaluation", tickers)
    rows = snapshot["rows"]
    for ticker in tickers:
        for value in rows[ticker]:
            bar = DailyBar.from_dict(value)
            require(
                bar.ticker == ticker
                and bar.provider == "krx"
                and bar.market == "KOSPI"
                and bar.adjustment == "unadjusted"
                and bar.trading_date.isoformat() in days,
                "r14_price_source_or_calendar_conflict",
            )
    _quiescent(Path(owner["root"]) / "experiments.sqlite3", owner["database_sha256"])
    from donghak_stock_vision.storage.autonomous_research import clock

    return (
        dict(
            version=VERSION,
            request=request,
            source_pin=owner["source_pin"],
            dataset_id=owner["dataset_id"],
            snapshot_id=owner["snapshot_id"],
            rows_sha=digest(rows),
            calendar_pin=digest([calendar_pin, request["closures"]]),
            days=days,
            anchors=anchors,
            baseline_models=models,
            registered_at=clock(),
            unavailable_dates=snapshot["unavailable_dates"],
            quality=(snapshot["quality"] or {"coverage": {}}) | {"sessions": days},
            session_basis="verified_sessions",
            research_calendar=snapshot.get("research_calendar"),
            protected_final_test_read=False,
            protected_q3_read=False,
            pit_qualified=False,
            independent_validation=False,
        ),
        rows,
    )


def stage(
    root: Path, pin_path: Path, plan: dict[str, Any], rows: dict[str, list[dict[str, Any]]]
) -> str:
    require(
        all(p.is_absolute() and p.resolve() == p and not p.exists() for p in (root, pin_path))
        and not pin_path.is_relative_to(root)
        and pin_path.parent.is_dir()
        and pin_path.parent.stat().st_mode & 0o077 == 0,
        "r14_new_private_output_required",
    )
    root.mkdir(mode=0o700)
    prices = root / PRICES
    os.close(os.open(prices, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(prices)) as db, db:
        db.execute("CREATE TABLE bars (ticker TEXT, day TEXT, value TEXT, PRIMARY KEY(ticker,day))")
        db.executemany(
            "INSERT INTO bars VALUES(?,?,?)",
            (
                (ticker, row["trading_date"], FrozenJSON.freeze(row).payload_json)
                for ticker, series in rows.items()
                for row in series
            ),
        )
    value = FrozenJSON.freeze(plan | {"archive_sha": _file_sha256(prices)})
    write_new(root / PLAN, value.payload_json)
    write_new(pin_path, value.identifier)
    return value.identifier
