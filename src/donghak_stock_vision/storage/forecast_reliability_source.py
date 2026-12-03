"""Bounded source inventory and the sealed R11.1 comparison."""

from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, timestamp
from donghak_stock_vision.data.snapshot import snapshot_bars
from donghak_stock_vision.features.price_patterns import windows
from donghak_stock_vision.features.relative_strength import build_peer_features
from donghak_stock_vision.models import forecast_reliability as policy
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import price_pattern_study as r111
from donghak_stock_vision.storage import regime_research_sources as r10
from donghak_stock_vision.storage.adaptive_research_evaluation import FACTS
from donghak_stock_vision.storage.failure_feedback_source import _snapshot
from donghak_stock_vision.storage.krx_backfill import read_pin
from donghak_stock_vision.storage.price_pattern_fit import Window
from donghak_stock_vision.storage.price_pattern_sources import _models

BASELINES = (
    "rf",
    "r11_relative",
    "lr_relative_price",
    "mixed20",
    "hist_price_pattern",
    "prior",
    "momentum",
    "reversion",
)
R111_HEADLINE = {"1": "lr_relative_price", "5": "mixed20"}


def restore(root: Path, old_pin: Path) -> tuple[dict[str, Any], dict[int, dict[str, Any]]]:
    pin = read_pin(old_pin)
    previous = r111._checked_sources(root, pin)
    attempts = oof._records(root, "price_pattern_attempt")
    audit = list(oof._records(root, "price_pattern_audit").values())
    models = list(oof._records(root, "oof_checkpoint").values())
    results = {
        v["horizon"]: v | dict(result_id=k)
        for k, v in oof._records(root, "price_pattern_result").items()
    }
    require(
        len(audit) == len(attempts) == 1
        and len(models) == 27
        and set(results) == {1, 5}
        and audit[0]["attempt"] in attempts
        and audit[0]["returncode"] == 0
        and not audit[0]["reason"]
        and audit[0]["compute_reservation"]["release_confirmed"]
        and all(v["plan"] == pin and v["attempt"] == audit[0]["attempt"] for v in results.values())
        and all(all(v[k] is False for k in r3.FLAGS) for v in results.values()),
        "forecast_parent_execution_binding",
    )
    _models(root, models)
    return previous, results


def context(previous: dict[str, Any]) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    signal, _ = r10.prior(previous["source_request"])
    old, frozen, origin = r10.source(signal["request"])
    require(
        frozen["plan_id"] == previous["r8_plan"]
        and origin["sources"][0] == previous["train_source"],
        "forecast_source_lineage",
    )
    return old, frozen, origin


def prepare(
    origin: dict[str, Any],
    registered: str,
    *,
    full_training_owners: bool = False,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, list[dict[str, Any]]]],
    list[str],
    dict[Any, Any],
    dict[str, Any],
]:
    cohorts = (origin["training_tickers"]["16"], origin["training_tickers"]["24"][16:])
    require(
        len(cohorts[0]) == 16 and len(cohorts[1]) == 8 and not set(cohorts[0]) & set(cohorts[1]),
        "forecast_cohort_binding",
    )
    if full_training_owners:
        approved = tuple(
            sorted(set(s["tickers"]) - set(s["heldout_tickers"])) for s in origin["sources"]
        )
        require(
            len(approved) == 2
            and len(approved[0]) == len(approved[1]) == 16
            and set(approved[0]) == set(cohorts[0])
            and set(cohorts[1]) <= set(approved[1])
            and not set(approved[0]) & set(approved[1]),
            "forecast_expanded_training_owner",
        )
        cohorts = (approved[0], approved[1])
    snapshots, caches, observed = [], [], []
    price: dict[tuple[str, str], dict[int, Window]] = {}
    at = timestamp(registered)
    for i, tickers in enumerate(cohorts):
        snap, days = _snapshot(origin["sources"][i], "train", tickers)
        snapshots.append(snap)
        caches.append(research_v2.prepare_features(snap))
        observed.append(days)
        for t in snap["rows"]:
            price.update(
                {(t, day): v for day, v in windows(snapshot_bars(snap, t), snap, at).items()}
            )
    require(observed[0] == observed[1], "forecast_cross_cohort_sessions")
    combined: dict[str, list[dict[str, Any]]] = caches[0] | caches[1]
    require(
        all(
            timestamp(v["available_at"]) <= at
            for rows in combined.values()
            for v in rows
            if "values" in v
        ),
        "forecast_feature_availability",
    )
    peer = build_peer_features(combined)
    features: dict[Any, Any] = {}
    for k, entries in price.items():
        if k not in peer:
            continue
        relative, _ = peer[k]
        out = {}
        for group, n in (("single", 20), ("multi", 60)):
            vec = policy.embedding(entries, relative, multi=group == "multi")
            if vec is not None:
                out[group] = (vec, entries[n][2])
        features[k] = out
    return (
        snapshots,
        caches,
        observed[0],
        features,
        dict(
            sessions=len(observed[0]),
            first=observed[0][0],
            last=observed[0][-1],
            tickers=[len(t) for t in cohorts],
            bars=[sum(map(len, s["rows"].values())) for s in snapshots],
        ),
    )


def assert_fold(
    saved: list[dict[str, Any]],
    actual: list[dict[str, Any]],
    *,
    keys: tuple[str, ...] = FACTS,
) -> None:
    require(
        len(saved) == len(actual)
        and all(
            all(a[k] == b[k] for k in keys) and a["scores"]["rf"] == b["scores"]["rf"]
            for a, b in zip(saved, actual, strict=True)
        ),
        "forecast_baseline_population",
    )


def admissible(s: Sample, spec: dict[str, Any]) -> bool:
    day = s.trading_date.isoformat()
    end = s.label_end.isoformat() if s.label_end else ""
    return bool(
        end
        and end < spec["training_end_exclusive"]
        and all(end < lo or day > hi for lo, hi in spec["prior_embargoes"])
    )
