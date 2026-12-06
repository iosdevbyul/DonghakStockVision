"""Verify R14 ownership and bind the older R3 bank to the same session contract."""

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import fields, require, sha
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.data.schema import SEOUL, DailyBar
from donghak_stock_vision.features.research import FEATURES_V2
from donghak_stock_vision.models.research_v2 import direction_label
from donghak_stock_vision.storage.experience_replay import checked, dates, simulated
from donghak_stock_vision.storage.experience_replay_journal import Journal, Prices, journal
from donghak_stock_vision.storage.experience_replay_source import PRICES
from donghak_stock_vision.storage.failure_feedback_source import (
    RANGES,
    _snapshot,
    samples,
    source_owner,
)
from donghak_stock_vision.storage.shadow_prediction import _calendar

VERSION = "r15_adaptive_experience_v1"
R14_FORECASTS = 1142


def restore(request: dict[str, Any]) -> tuple[dict[str, Any], str, Prices, Path]:
    root = Path(request["replay_root"])
    plan, pin = checked(root, Path(request["replay_plan_pin"]))
    require(
        plan["request"]["horizons"] == [1, 5]
        and plan["protected_final_test_read"] is False
        and plan["protected_q3_read"] is False,
        "r15_replay_scope",
    )
    return plan, pin, Prices(root / PRICES, plan["archive_sha"]), root


def verify_head(log: Journal, expected: str) -> None:
    require(
        log.head == sha(expected)
        and len(log.get("forecast")) == len(log.get("experience")) == R14_FORECASTS
        and len(log.get("fit")) == 4
        and all(digest(row["checkpoint"]) == row["model_sha"] for row in log.get("fit").values()),
        "r15_original_replay_binding",
    )


def market_days(request: dict[str, Any]) -> tuple[list[str], str]:
    raw, pin = _calendar(request, maximum_months=19)
    for closure in request["closures"]:
        fields(closure, "day official_reference")
        day = closure["day"]
        require(
            raw.get(day) == "session"
            and closure["official_reference"].startswith(
                (
                    "https://astro.kasi.re.kr/",
                    "https://global.krx.co.kr/",
                    "https://kind.krx.co.kr/",
                    "https://www.kasi.re.kr/",
                    "https://www.mpm.go.kr/",
                )
            ),
            "r15_training_calendar_closure_evidence",
        )
        raw[day] = "holiday"
    start = date.fromisoformat(RANGES["train"]["start"])
    end = date(2023, 7, 7)
    require(
        all((start + timedelta(days=n)).isoformat() in raw for n in range((end - start).days + 1)),
        "r15_training_calendar_gap",
    )
    return sorted(d for d, state in raw.items() if state == "session"), digest(
        [pin, request["closures"]]
    )


def qualify_original(
    row: Sample,
    h: int,
    days: list[str],
    indexes: dict[str, int],
    prices: dict[str, DailyBar],
) -> str | None:
    """Return simulation release only for a verified complete original R12-style interval."""
    day = row.trading_date.isoformat()
    require(day in indexes and len(row.values) == len(FEATURES_V2), "r15_original_feature_binding")
    index = indexes[day]
    entry, outcomes, release = dates(days, index, h)
    if (
        row.anchor_at.astimezone(SEOUL).date().isoformat() != entry
        or [d.isoformat() for d in row.label_sessions] != outcomes
    ):
        return None
    interval = days[index : index + h + 2]
    if any(d not in prices or prices[d].volume <= 0 for d in interval):
        return None
    observed = [prices[d] for d in interval]
    require(
        row.label_available_at == max(b.collected_at for b in observed)
        and row.label_start is not None
        and row.label_start.isoformat() == outcomes[0]
        and row.label == direction_label(observed[1].close, observed[-1].close),
        "r15_original_label_or_availability_binding",
    )
    return release


def original_bank(plan: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    owner = source_owner(plan["request"]["prior_source"])
    tickers = sorted(set(owner["tickers"]) - set(owner["heldout_tickers"]))
    snapshot, observed = _snapshot(owner, "train", tickers)
    days, calendar = market_days(request)
    require(set(observed) <= set(days), "r15_original_calendar_conflicts_with_market")
    indexes = {d: i for i, d in enumerate(days)}
    prices: dict[str, dict[str, DailyBar]] = {}
    for ticker, records in snapshot["rows"].items():
        bars = list(map(DailyBar.from_dict, records))
        require(
            all(
                b.market == "KOSPI"
                and b.provider == "krx"
                and b.adjustment == "unadjusted"
                and b.ticker == ticker
                and b.trading_date.isoformat() in indexes
                for b in bars
            ),
            "r15_original_price_source",
        )
        prices[ticker] = {b.trading_date.isoformat(): b for b in bars}
    panels = {}
    for h in (1, 5):
        cohort = samples(owner, "train", horizon=h)
        bank: list[dict[str, Any]] = []
        excluded: Counter[str] = Counter()
        for row in cohort:
            release = qualify_original(row, h, days, indexes, prices[row.ticker])
            if release is None:
                excluded["nonmatching_exchange_sessions"] += 1
                continue
            data = row.to_dict()
            bank.append(dict(sample=data, sample_id=digest(data), release=release))
        require(
            bool(bank) and max(r["release"] for r in bank) < plan["request"]["start"],
            "r15_original_overlap",
        )
        panels[str(h)] = dict(
            rows=bank,
            excluded=dict(excluded),
            original_rows=len(cohort),
            recorded_label_availability=[
                min(r["sample"]["label_available_at"] for r in bank),
                max(r["sample"]["label_available_at"] for r in bank),
            ],
            first_simulated_release=simulated(min(r["release"] for r in bank), 8).isoformat(),
            last_simulated_release=simulated(max(r["release"] for r in bank), 8).isoformat(),
        )
    return dict(
        version=VERSION,
        source_pin=owner["source_pin"],
        dataset_id=owner["dataset_id"],
        calendar_pin=calendar,
        tickers=tickers,
        evaluation_tickers=owner["heldout_tickers"],
        panels=panels,
    )


def pinned_document(path: Path, pin: str, maximum: int) -> dict[str, Any]:
    require(
        path.is_absolute()
        and path.resolve() == path
        and path.is_file()
        and path.stat().st_mode & 0o077 == 0
        and path.stat().st_nlink == 1
        and 0 < path.stat().st_size <= maximum,
        "r15_private_document_bound",
    )
    doc = FrozenJSON(path.read_text())
    require(doc.identifier == pin, "r15_document_pin")
    return doc.to_dict()


def inspect(request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], str]:
    fields(
        request,
        "version replay_root replay_plan_pin replay_head calendars closures gemma "
        "experience_mass false_positive_multiplier",
    )
    require(
        request["version"] == VERSION
        and type(request["experience_mass"]) is float
        and 0.1 <= request["experience_mass"] <= 0.5
        and type(request["false_positive_multiplier"]) is float
        and 1.0 < request["false_positive_multiplier"] <= 3.0,
        "r15_request_policy",
    )
    plan, pin, _, root = restore(request)
    with journal(root, pin) as log:
        verify_head(log, request["replay_head"])
    return original_bank(plan, request), plan, pin
