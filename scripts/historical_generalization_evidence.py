"""Audit fixed checkpoints and experience transitions using the pinned R17 and OHLCV studies."""

import argparse
import hashlib
import json
import time
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.features.predictive_signals import NAMES
from donghak_stock_vision.models.experiment import Candidate, predict_candidate
from donghak_stock_vision.models.linear import sigmoid
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import distribution_experience as r18
from donghak_stock_vision.storage import ohlcv_study as ohlcv
from donghak_stock_vision.storage import signal_confirmation_source as r17
from donghak_stock_vision.storage.adaptive_experience_fitting import rss_mib
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.distribution_experience_report import interval
from donghak_stock_vision.storage.experience_replay import clock, sample
from donghak_stock_vision.storage.experience_replay_journal import Journal, journal
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_checkpoint import verified_estimator
from donghak_stock_vision.storage.signal_confirmation import stats
from donghak_stock_vision.storage.signal_discovery_report import breakdown, rows_for

SCORES = (
    "rf",
    "fixed",
    "combined",
    "ohlcv",
    "prior",
    "always_up",
    "always_down",
    "momentum",
    "mean_reversion",
)
TRANSITIONS = ("both_correct", "lost", "corrected", "both_wrong")
FEATURES = ("volatility10", "relative_volume10", "relative_value10")


def bound(store: Journal, pin: Path) -> None:
    custody.verify_receipt(pin, store)
    require(store.head == read_pin(custody.head_path(pin)), "transfer_head_must_be_current")


def file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def transfer(
    history: Journal,
    original: Journal,
    earlier: dict[str, Any],
    old_root: Path,
    ohlcv_root: Path,
    new: Journal,
    plan: dict[str, Any],
    h: int,
) -> dict[str, Any]:
    epoch = earlier["models"][str(h)]
    arms = plan["models"][str(h)]
    rows = [r | {} for r in history.get("experience").values() if r["horizon"] == h]
    require(
        epoch["training_window"][-1] < min(r["input_day"] for r in rows)
        and earlier["baseline"][str(h)]["fit_end"] < min(r["input_day"] for r in rows)
        and set(epoch["training_tickers"]).isdisjoint({r["ticker"] for r in rows}),
        "transfer_training_chronology_and_tickers",
    )
    base = original.get("fit_started")[f"h{h}-combined"]
    fit = original.get("fit")[f"h{h}-combined"]
    require(
        fit["model_sha"] == arms["combined"]
        and base["candidate"] == epoch["candidate"]
        and base["mask"] == "combined"
        and base["source_pin"] == epoch["source_pin"]
        and not base["experience_ids"]
        and new.get("fit")[f"h{h}-ohlcv"]["sha"] == arms["ohlcv"],
        "transfer_checkpoint_provenance",
    )
    estimator = Candidate(**epoch["candidate"])
    combined = verified_estimator(
        old_root / f"h{h}-combined.pkl",
        arms["combined"],
        "random_forest",
        epoch["versions"],
        feature_names=NAMES,
    )
    reduced = verified_estimator(
        ohlcv_root / f"h{h}-ohlcv.pkl",
        arms["ohlcv"],
        "random_forest",
        epoch["versions"],
        feature_names=ohlcv.FEATURES,
    )
    values = [
        sample(
            r["ticker"],
            r["input_day"],
            tuple(history.sealed_forecast(r["prediction_id"])["features"]),
        )
        for r in rows
    ]
    projected = [ohlcv.project(s) for s in values]
    for row, source, score_a, score_b in zip(
        rows,
        values,
        predict_candidate(estimator, combined, values),
        predict_candidate(estimator, reduced, projected),
        strict=True,
    ):
        momentum = sigmoid(source.values[2] / source.values[4])
        row["scores"] = row["scores"] | dict(
            combined=score_a,
            ohlcv=score_b,
            momentum=momentum,
            mean_reversion=1 - momentum,
        )
    return stats(rows, list(SCORES)) | dict(
        scored=len(rows),
        by_regime_period=breakdown(rows, list(SCORES)),
        uncertainty={key: interval(rows, key, "rf") for key in ("fixed", "combined", "ohlcv")},
        predictions=[
            dict(
                original_prediction=r["prediction_id"],
                combined=r["scores"]["combined"],
                ohlcv=r["scores"]["ohlcv"],
            )
            for r in rows
        ],
    )


def experience_transitions(
    original: Journal,
    new: Journal,
    bank: list[Any],
    h: int,
) -> dict[str, Any]:
    rows = rows_for(original, "evaluation", h)
    result = new.get("result")[str(h)]
    require(
        result["original_forecast_ids"] == [r["prediction_id"] for r in rows],
        "transition_same_original_rows",
    )
    train = np.asarray([ohlcv.project(row).values for row in bank])
    low, mid, high = np.quantile(train, [0.25, 0.5, 0.75], axis=0)
    groups: dict[str, list[dict[str, Any]]] = {key: [] for key in TRANSITIONS}
    for row, basic, learned in zip(
        rows,
        result["scores"]["ohlcv"],
        result["scores"]["ohlcv_experience"],
        strict=True,
    ):
        if row["status"] != "binary":
            continue
        f = history_features(original, row)
        values = np.asarray(f)[list(ohlcv.POSITIONS)]
        distance = float(
            np.mean(np.minimum(np.abs(values - mid) / np.maximum(high - low, 1e-8), 5))
        )
        old_ok, new_ok = int(basic >= 0.5) == row["label"], int(learned >= 0.5) == row["label"]
        key = {
            (True, True): "both_correct",
            (True, False): "lost",
            (False, True): "corrected",
            (False, False): "both_wrong",
        }[old_ok, new_ok]
        groups[key].append(
            dict(
                evidence=row["evaluation_id"],
                ticker=row["ticker"],
                label=row["label"],
                regimes=row["regimes"],
                basic=basic,
                learned=learned,
                feature_distance=distance,
                **{name: f[NAMES.index(name)] for name in FEATURES},
            )
        )
    return {
        name: dict(
            rows=len(group),
            labels=dict(Counter(r["label"] for r in group)),
            tickers=dict(Counter(r["ticker"] for r in group)),
            regimes=dict(Counter(tag for r in group for tag in r["regimes"])),
            median={
                key: median(r[key] for r in group)
                for key in (*FEATURES, "basic", "learned", "feature_distance")
            }
            if group
            else {},
            median_base_margin=median(abs(r["basic"] - 0.5) for r in group) if group else None,
            evidence=digest([r["evidence"] for r in group]),
        )
        for name, group in groups.items()
    }


def history_features(log: Journal, row: dict[str, Any]) -> list[float]:
    values: list[float] = log.sealed_forecast(row["prediction_id"])["features"]
    require(len(values) == len(NAMES), "transition_original_vector")
    return values


def run(
    r18_root: Path,
    r18_pin: Path,
    ohlcv_root: Path,
    ohlcv_pin: Path,
    output: Path,
    pins: Path,
) -> dict[str, Any]:
    began = time.monotonic()
    parent, parent_pin = r18.checked(r18_root, r18_pin)
    ref = parent["request"]
    prior_root, prior_pin_file = Path(ref["r17_root"]), Path(ref["r17_pin"])
    earlier, earlier_pin = r17.checked(prior_root, prior_pin_file)
    projection_pin = read_pin(ohlcv_pin)
    projection = pinned_document(ohlcv_root / ohlcv.PLAN, projection_pin, 128 * 1024)
    old_root = Path(parent["r16_origin"]["r16_root"])
    require(
        not earlier["protected_final_test_read"]
        and not earlier["protected_q3_read"]
        and earlier["exposure"] == "previously_exposed_older_owner_cross_validation"
        and projection["r18_pin"] == parent_pin
        and projection["r16_head"] == parent["r16_origin"]["r16_head"]
        and not pins.is_relative_to(output),
        "transfer_authorized_development",
    )
    plan = FrozenJSON.freeze(
        dict(
            earlier_plan=earlier_pin,
            earlier_head=ref["r17_head"],
            earlier_tickers=earlier["tickers"],
            earlier_range=earlier["design"],
            source_pins=[o["source"] for o in earlier["owners"]],
            dataset_pins=[o["dataset"] for o in earlier["owners"]],
            projection=projection_pin,
            projection_head=read_pin(custody.head_path(ohlcv_pin)),
            original_head=projection["r16_head"],
            scope=earlier["exposure"],
            independent=False,
            concepts=SCORES,
            horizon=[1, 5],
            threshold=0.5,
            neutral_bps=20,
            registered_at=clock(),
            models={
                str(h): dict(
                    rf=earlier["baseline"][str(h)]["sha256"],
                    fixed=earlier["models"][str(h)]["sha"],
                    combined=file_sha(old_root / f"h{h}-combined.pkl"),
                    ohlcv=file_sha(ohlcv_root / f"h{h}-ohlcv.pkl"),
                )
                for h in (1, 5)
            },
        )
    )
    output.mkdir(mode=0o700)
    write_new(output / "plan.json", plan.payload_json)
    write_new(pins / "transfer-plan.pin", plan.identifier)
    with (
        journal(prior_root, earlier_pin) as prior_log,
        r17.origin(parent["r16_origin"]) as (_, original, _),
        journal(ohlcv_root, projection_pin) as ohlcv_log,
    ):
        bound(prior_log, prior_pin_file)
        bound(ohlcv_log, ohlcv_pin)
        require(
            prior_log.head == ref["r17_head"]
            and ohlcv_log.head == plan.to_dict()["projection_head"],
            "transfer_verified_lineage",
        )
        bank = r18.training_bank(parent, old_root)
        results = {
            str(h): dict(
                transfer=transfer(
                    prior_log, original, earlier, old_root, ohlcv_root, ohlcv_log, plan.to_dict(), h
                ),
                transitions=experience_transitions(original, ohlcv_log, bank[h], h),
            )
            for h in (1, 5)
        }
    evidence = FrozenJSON.freeze(
        dict(
            plan=plan.identifier,
            results=results,
            elapsed=time.monotonic() - began,
            rss_mib=rss_mib(),
            new_fits=0,
            independent=False,
        )
    )
    write_new(output / "analysis.json", evidence.payload_json)
    write_new(pins / "transfer-analysis.pin", evidence.identifier)
    return dict(
        plan=plan.identifier, report=evidence.identifier, seconds=evidence.to_dict()["elapsed"]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("r18-root", "r18-pin", "ohlcv-root", "ohlcv-pin", "output", "pins"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            run(
                args.r18_root, args.r18_pin, args.ohlcv_root, args.ohlcv_pin, args.output, args.pins
            )
        )
    )


if __name__ == "__main__":
    main()
