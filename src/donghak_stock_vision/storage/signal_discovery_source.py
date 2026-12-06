"""R16 scope from two existing owners and the sealed R14/R15 studies."""

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.data.research_calendar import excluded_dates
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.features.predictive_signals import NAMES
from donghak_stock_vision.features.predictive_signals import VERSION as FEATURES
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.models.signal_discovery import DESIGN
from donghak_stock_vision.storage import adaptive_experience_plan as r15
from donghak_stock_vision.storage.adaptive_experience_source import (
    market_days,
    qualify_original,
    restore,
    verify_head,
)
from donghak_stock_vision.storage.experience_replay import clock
from donghak_stock_vision.storage.experience_replay_journal import GENESIS, journal
from donghak_stock_vision.storage.experience_replay_source import stage as seal_prices
from donghak_stock_vision.storage.failure_feedback_source import (
    RANGES,
    _snapshot,
    samples,
    source_owner,
)
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.predictive_research import _plan
from donghak_stock_vision.storage.shadow_prediction import _calendar

VERSION = "r16_signal_discovery_v1"
ORIGINAL = "training-owners.json"
LIMITS = dict(
    seconds_per_invocation=240,
    total_seconds=480,
    fit_per_horizon=8,
    gemma_per_horizon=1,
    max_rss_mib=850,
)


def selection_calendar(request: dict[str, Any], july: list[str]) -> tuple[list[str], str]:
    states, raw_pin = _calendar(request, maximum_months=5)
    for entry in request["closures"]:
        fields(entry, "day official_reference")
        require(
            states.get(entry["day"]) == "session"
            and entry["official_reference"].startswith(
                ("https://astro.kasi.re.kr/", "https://www.mpm.go.kr/")
            ),
            "r16_selection_holiday_evidence",
        )
        states[entry["day"]] = "holiday"
    first, last = date(2023, 8, 1), date(2023, 12, 28)
    require(
        all(
            (first + timedelta(days=n)).isoformat() in states
            for n in range((last - first).days + 1)
        ),
        "r16_selection_calendar_gap",
    )
    return (
        july
        + [d for d, state in sorted(states.items()) if state == "session" and d <= "2023-12-28"],
        digest([raw_pin, request["closures"], july]),
    )


def _price_rows(
    owner: dict[str, Any],
    split: str,
    chosen: list[str],
    days: list[str],
    start: str,
) -> dict[str, list[dict[str, Any]]]:
    if not chosen:
        return {}
    require(set(chosen) <= set(owner["tickers"]), "r16_price_owner_scope")
    snapshot, _ = _snapshot(owner, split, chosen)
    sessions = set(days)
    incomplete = excluded_dates(snapshot)
    quality = snapshot["quality"]
    rows = {}
    for t, seq in snapshot["rows"].items():
        flags = set(snapshot["unavailable_dates"][t]) | incomplete
        if quality and t in quality["coverage"]:
            flags.update(quality["coverage"][t]["excluded_dates"])
        rows[t] = [r for r in seq if r["trading_date"] >= start and r["trading_date"] not in flags]
    require(
        all(
            r["provider"] == "krx"
            and r["market"] == "KOSPI"
            and r["adjustment"] == "unadjusted"
            and r["ticker"] == ticker
            and r["trading_date"] in sessions
            for ticker, seq in rows.items()
            for r in seq
        ),
        "r16_price_or_official_calendar_conflict",
    )
    return rows


def inspect(request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    fields(
        request,
        "version r3_root r3_plan_pin r15_root r15_plan_pin r15_head calendars closures gemma",
    )
    require(request["version"] == VERSION, "r16_request_version")
    r3_pin = read_pin(Path(request["r3_plan_pin"]))
    original = _plan(Path(request["r3_root"]), r3_pin)
    owners = [source_owner(item) for item in original["sources"]]
    require(owners == original["sources"] and len(owners) == 2, "r16_r3_source_owner")
    train = [sorted(set(o["tickers"]) - set(o["heldout_tickers"])) for o in owners]
    evaluate = [o["heldout_tickers"] for o in owners]
    train_tickers = sorted(t for group in train for t in group)
    eval_tickers = sorted(t for group in evaluate for t in group)
    selection = sorted(original["development_tickers"])
    require(
        len(set(train_tickers)) == len(train_tickers) == 32
        and len(set(eval_tickers)) == len(eval_tickers) == 8
        and not set(train_tickers) & set(eval_tickers)
        and len(selection) == 8
        and set(selection) <= set(train[1])
        and all(
            o["original_final_test"]["end"] < RANGES["evaluation_context"]["start"] for o in owners
        ),
        "r16_training_evaluation_disjoint",
    )

    previous, prior_pin = r15.load(Path(request["r15_root"]), Path(request["r15_plan_pin"]))
    with journal(Path(request["r15_root"]), prior_pin) as j:
        r15.verify_receipt(Path(request["r15_plan_pin"]), j)
        require(j.head == request["r15_head"] and "final" in j.get("complete"), "r16_r15_head")
    replay, replay_pin, _, replay_root = restore(previous["request"])
    with journal(replay_root, replay_pin) as j:
        verify_head(j, previous["request"]["replay_head"])
    require(
        set(replay["request"]["tickers"]) < set(eval_tickers)
        and replay["request"]["prior_source"] in owners,
        "r16_replay_source_binding",
    )
    old_days, old_calendar = market_days(previous["request"])
    select_days, select_pin = selection_calendar(
        request, [d for d in old_days if d.startswith("2023-07")]
    )
    days = dict(
        training=[d for d in old_days if d <= RANGES["train"]["end"]],
        selection=select_days,
        evaluation=replay["days"],
    )
    inputs, brief = {}, {}
    retained: dict[str, list[dict[str, Any]]] = {"1": [], "5": []}
    rejects: Counter[str] = Counter()
    all_prices: dict[str, list[dict[str, Any]]] = {}
    full_index = {d: i for i, d in enumerate(old_days)}
    for scope, roles, headings in (
        ("training", train, "train"),
        ("selection", [[], selection], "calibration"),
        ("evaluation", evaluate, "evaluation"),
    ):
        cohort = {}
        for owner, names in zip(owners, roles, strict=True):
            series = _price_rows(owner, headings, names, days[scope], days[scope][0])
            cohort.update(series)
            if scope == "training":
                by_ticker = {
                    t: {b["trading_date"]: DailyBar.from_dict(b) for b in seq}
                    for t, seq in series.items()
                }
                for h in (1, 5):
                    for row in samples(owner, "train", horizon=h, tickers=names):
                        release = qualify_original(
                            row, h, old_days, full_index, by_ticker[row.ticker]
                        )
                        if release is None:
                            rejects[str(h)] += 1
                        else:
                            retained[str(h)].append(
                                dict(
                                    sample=row.to_dict(),
                                    original_id=digest(row.to_dict()),
                                    release=release,
                                )
                            )
        for ticker, records in cohort.items():
            all_prices.setdefault(ticker, []).extend(records)
        inputs[scope] = sorted(cohort)
        brief[scope] = dict(
            sessions=len(days[scope]),
            observations=sum(map(len, cohort.values())),
            tickers=sorted(cohort),
            first=days[scope][0],
            through=days[scope][-1],
            per_ticker={
                t: dict(observed=len(rows), longest_contiguous=longest(days[scope], rows))
                for t, rows in cohort.items()
            },
        )
    bank = FrozenJSON.freeze(dict(training=retained, excluded=dict(rejects)))
    plan = dict(
        version=VERSION,
        registered_at=clock(),
        request=request,
        r3_plan=r3_pin,
        r15_plan=prior_pin,
        r14_plan=replay_pin,
        source_pin=digest([o["source_pin"] for o in owners]),
        owner_pins=[
            {k: o[k] for k in ("plan_pin", "dataset_id", "snapshot_id", "source_pin")}
            for o in owners
        ],
        calendar_pins=dict(
            training=old_calendar, selection=select_pin, evaluation=replay["calendar_pin"]
        ),
        days=days,
        tickers=inputs,
        inventory=brief,
        bank_pin=bank.identifier,
        training_rows={h: len(v) for h, v in retained.items()},
        features=list(NAMES),
        feature_version=FEATURES,
        model_refs=replay["baseline_models"],
        evaluation_start="2025-09-01",
        evaluation_end="2026-06-18",
        selection_start="2023-08-01",
        selection_end="2023-12-28",
        versions=provenance()["versions"],
        limits=LIMITS,
        design=DESIGN,
        adapted_tickers=evaluate[1],
        protected_final_test_read=False,
        protected_q3_read=False,
        independent_validation=False,
        pit_qualified=False,
    )
    return plan, all_prices, bank.to_dict()


def longest(days: list[str], rows: list[dict[str, Any]]) -> int:
    observed = {r["trading_date"] for r in rows if r["volume"] > 0}
    run = maximum = 0
    for day in days:
        run = run + 1 if day in observed else 0
        maximum = max(maximum, run)
    return maximum


def stage(request: dict[str, Any], root: Path, pin: Path) -> dict[str, Any]:
    require(not r15.head_path(pin).exists(), "r16_existing_head")
    plan, rows, bank = inspect(request)
    # The existing replay owner seals the price archive separately from the journal.
    value = seal_prices(root, pin, plan, rows)
    write_new(root / ORIGINAL, FrozenJSON.freeze(bank).payload_json)
    write_new(r15.head_path(pin), GENESIS)
    return dict(plan=value, inventory=plan["inventory"], training_rows=plan["training_rows"])


def load(root: Path, pin: Path) -> tuple[dict[str, Any], str]:
    from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
    from donghak_stock_vision.storage.experience_replay_source import PLAN

    require(
        root.is_absolute()
        and root.resolve() == root
        and root.is_dir()
        and root.stat().st_mode & 0o077 == 0
        and not pin.is_relative_to(root),
        "r16_private_root",
    )
    owner = read_pin(pin)
    plan = pinned_document(root / PLAN, owner, 512 * 1024)
    require(
        plan["version"] == VERSION
        and plan["features"] == list(NAMES)
        and plan["feature_version"] == FEATURES
        and plan["limits"] == LIMITS
        and plan["design"] == DESIGN
        and plan["versions"] == provenance()["versions"]
        and not plan["protected_final_test_read"]
        and not plan["protected_q3_read"],
        "r16_plan_binding",
    )
    return plan, owner
