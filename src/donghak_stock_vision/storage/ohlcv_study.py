"""A finite OHLCV feature-mask study on the sealed R16 research population."""

import hashlib
import os
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.predictive_signals import NAMES
from donghak_stock_vision.models.adaptive_experience import describe, training_population
from donghak_stock_vision.models.experiment import (
    Candidate,
    estimator_bytes,
    fit_candidate,
    predict_candidate,
)
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import distribution_experience as previous
from donghak_stock_vision.storage.adaptive_experience_fitting import rss_mib
from donghak_stock_vision.storage.adaptive_experience_report import spent
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.experience_replay import advise, clock, eligible, sample
from donghak_stock_vision.storage.experience_replay_journal import GENESIS, Journal, journal
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_checkpoint import verified_estimator
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.signal_confirmation import stats
from donghak_stock_vision.storage.signal_confirmation_source import origin
from donghak_stock_vision.storage.signal_discovery_report import breakdown, paired, rows_for

PLAN = "ohlcv-study.json"
AMOUNT_FEATURES = frozenset(
    {
        "relative_value10",
        "value_change",
        "value_ma_ratio",
        "close_location_value_flow",
        "turnover_impact_regime",
    }
)
FEATURES = tuple(name for name in NAMES if name not in AMOUNT_FEATURES)
POSITIONS = tuple(NAMES.index(name) for name in FEATURES)
ARMS = {"ohlcv": 0.0, "ohlcv_experience": 0.05}
HORIZONS = (1, 5)
CONTROLS = ("rf", "combined", "new_only")
SEED = 42
MAX_SECONDS = 240
DESIGN = dict(
    horizons=list(HORIZONS),
    arms=ARMS,
    controls=list(CONTROLS),
    features=list(FEATURES),
    experience_role="r16_selection_mature_disjoint_intervals",
    evaluation_role="r16_previously_exposed_evaluation",
    seed=SEED,
    fit_limit=4,
    max_seconds=MAX_SECONDS,
    gemma_limit=1,
    strict_pit=False,
    independent=False,
)


def project(row: Sample) -> Sample:
    require(len(row.values) == len(NAMES), "ohlcv_sealed_vector_width")
    return replace(
        row,
        values=tuple(row.values[index] for index in POSITIONS),
        input_hash=digest([row.input_hash, FEATURES]),
    )


def register(root: Path, pin: Path, r18_root: Path, r18_pin: Path) -> dict[str, Any]:
    require(
        root.is_absolute()
        and root.resolve() == root
        and not root.exists()
        and pin.is_absolute()
        and pin.resolve() == pin
        and not pin.is_relative_to(root)
        and pin.parent.stat().st_mode & 0o077 == 0
        and not pin.exists()
        and not custody.head_path(pin).exists(),
        "ohlcv_new_private_output",
    )
    source, source_pin = previous.checked(r18_root, r18_pin)
    with (
        journal(r18_root, source_pin) as source_log,
        origin(source["r16_origin"]) as (retained, original, _),
    ):
        custody.verify_receipt(r18_pin, source_log)
        require(
            bool(source_log.get("complete"))
            and not retained["protected_final_test_read"]
            and not retained["protected_q3_read"]
            and retained["source_pin"] == source["source_pin"]
            and retained["features"] == list(NAMES)
            and all(model["seed"] == SEED for model in source["models"].values()),
            "ohlcv_original_development_only",
        )
        document = FrozenJSON.freeze(
            dict(
                design=DESIGN,
                r18_root=str(r18_root),
                r18_pin_file=str(r18_pin),
                r18_pin=source_pin,
                r18_head=source_log.head,
                r16_pin=original.plan,
                r16_head=original.head,
                source_pin=source["source_pin"],
                training_pin=source["training_pin"],
                evaluation_start=retained["evaluation_start"],
                evaluation_end=retained["evaluation_end"],
                registered_at=clock(),
                code=provenance(),
            )
        )
    root.mkdir(mode=0o700)
    write_new(root / PLAN, document.payload_json)
    write_new(pin, document.identifier)
    write_new(custody.head_path(pin), GENESIS)
    return dict(plan=document.identifier, **document.to_dict())


def _fit(
    log: Journal,
    root: Path,
    pin: Path,
    key: str,
    model: dict[str, Any],
    train: list[Sample],
    recent: list[Sample],
    picked: list[dict[str, Any]],
    fraction: float,
    deadline: float,
) -> bool:
    if key in log.get("fit"):
        return True
    checkpoint = root / f"{key}.pkl"
    if key in log.get("attempt"):
        saved = log.get("checkpoint").get(key)
        require(
            saved is not None and checkpoint.exists(), "ohlcv_fit_interrupted_before_checkpoint"
        )
        assert saved is not None
        verified_estimator(
            checkpoint, saved["sha"], "random_forest", model["versions"], feature_names=FEATURES
        )
        log.append("fit", key, {k: v for k, v in saved.items() if k != "seal"})
        custody.publish_receipt(pin, log)
        return True
    if time.monotonic() + 12 >= deadline:
        return False
    rows, factors = training_population(
        train, recent, picked, "blend" if fraction else "prior", fraction, 1.0
    )
    with previous.fit_lease(log, key, deadline, audit=True) as lease:
        if min(lease.remaining_seconds(), deadline - time.monotonic()) < 8:
            return False
        log.append(
            "attempt",
            key,
            dict(
                at=clock(),
                candidate=model["candidate"],
                experience_ids=[row["evaluation_id"] for row in picked],
                population_pin=digest([row.to_dict() for row in rows]),
                training=describe(rows, recent, factors),
            ),
        )
        custody.publish_receipt(pin, log)
        started = time.monotonic()
        fitted = fit_candidate(
            Candidate(**model["candidate"]),
            rows,
            feature_names=list(FEATURES),
            weight_factors=factors,
            seed=SEED,
        )
        require(lease.remaining_seconds() > 0 and time.monotonic() < deadline, "ohlcv_fit_deadline")
        body = estimator_bytes(fitted)
        fit = dict(sha=hashlib.sha256(body).hexdigest(), seconds=time.monotonic() - started)
        log.append("checkpoint", key, fit)
        custody.publish_receipt(pin, log)
        with os.fdopen(
            os.open(checkpoint, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600),
            "wb",
        ) as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        log.append("fit", key, fit)
        custody.publish_receipt(pin, log)
    return True


def _score(
    log: Journal, original: Journal, root: Path, horizon: int, model: dict[str, Any]
) -> None:
    key = str(horizon)
    if key in log.get("result"):
        return
    rows = rows_for(original, "evaluation", horizon)
    inputs = [
        project(
            sample(
                row["ticker"],
                row["input_day"],
                tuple(original.sealed_forecast(row["prediction_id"])["features"]),
            )
        )
        for row in rows
    ]
    for arm in ARMS:
        trial = f"h{horizon}-{arm}"
        estimator = verified_estimator(
            root / f"{trial}.pkl",
            log.get("fit")[trial]["sha"],
            "random_forest",
            model["versions"],
            feature_names=FEATURES,
        )
        scores = predict_candidate(Candidate(**model["candidate"]), estimator, inputs)
        for row, score in zip(rows, scores, strict=True):
            row["scores"] = row["scores"] | {arm: score}
    names = [*CONTROLS, *ARMS]
    forecast_ids = [row["prediction_id"] for row in rows]
    log.append(
        "result",
        key,
        stats(rows, names)
        | dict(
            by_regime={k: v for k, v in breakdown(rows, names).items() if not k[0].isdigit()},
            uncertainty={arm: paired(rows, names, arm) for arm in ARMS},
            scores={name: [row["scores"][name] for row in rows] for name in ARMS},
            original_forecast_ids=forecast_ids,
            scored_rows=len(inputs),
            source_status=dict(Counter(row["status"] for row in rows)),
            scope="previously_exposed_historical_replay",
        ),
    )


def run(root: Path, pin: Path, *, gemma: bool = False) -> dict[str, Any]:
    identity = read_pin(pin)
    plan = pinned_document(root / PLAN, identity, 128 * 1024)
    require(
        root.is_absolute()
        and root.resolve() == root
        and root.stat().st_mode & 0o077 == 0
        and not pin.is_relative_to(root)
        and plan["design"] == DESIGN,
        "ohlcv_study_contract",
    )
    code = provenance()
    require(
        plan.get("code", {}).get("implementation_hash") == code["implementation_hash"]
        and plan["code"]["versions"] == code["versions"],
        "ohlcv_code_or_runtime_changed",
    )
    ancestor, parent_pin = previous.checked(Path(plan["r18_root"]), Path(plan["r18_pin_file"]))
    require(parent_pin == plan["r18_pin"], "ohlcv_r18_pin")
    reason = resource_reason(root, probe())
    require(reason is None, reason or "ohlcv_resources")
    began = time.monotonic()
    with (
        lock(root, ".ohlcv-study.lock"),
        lock(Path(plan["r18_root"]).parent, ".autonomous-heavy-work.lock"),
        journal(root, identity, write=True) as output,
        origin(ancestor["r16_origin"]) as (retained, original, original_root),
    ):
        custody.verify_receipt(pin, output)
        require(
            original.plan == plan["r16_pin"] and original.head == plan["r16_head"], "ohlcv_r16_pin"
        )
        if gemma:
            require(len(output.get("result")) == len(HORIZONS), "ohlcv_benchmark_required")
            selection = rows_for(original, "selection", 5)
            advise(
                output, retained, eligible(selection, plan["evaluation_start"], 5), "ohlcv-h5-next"
            )
            custody.publish_receipt(pin, output)
            return _report(plan, output)
        budget = MAX_SECONDS - spent(output)
        if len(output.get("result")) == len(HORIZONS) or budget < 10:
            return _report(plan, output)
        slot = str(len(output.get("invocation_started")))
        output.append("invocation_started", slot, dict(at=clock(), seconds=budget))
        try:
            bank = previous.training_bank(ancestor, original_root)
            for horizon in HORIZONS:
                model = ancestor["models"][str(horizon)]
                pairs = eligible(
                    rows_for(original, "selection", horizon), plan["evaluation_start"], horizon
                )
                train = [project(row) for row in bank[horizon]]
                recent = [
                    project(
                        sample(
                            row["ticker"],
                            row["input_day"],
                            tuple(original.sealed_forecast(row["prediction_id"])["features"]),
                            row,
                        )
                    )
                    for row in pairs
                ]
                require(
                    all(row["target"] < plan["evaluation_start"] for row in pairs)
                    and len({row.label for row in recent}) == 2,
                    "ohlcv_mature_selection_window",
                )
                complete = all(
                    _fit(
                        output,
                        root,
                        pin,
                        f"h{horizon}-{arm}",
                        model,
                        train,
                        recent if fraction else [],
                        pairs if fraction else [],
                        fraction,
                        began + budget,
                    )
                    for arm, fraction in ARMS.items()
                )
                if not complete:
                    break
                require(time.monotonic() < began + budget, "ohlcv_evaluation_deadline")
                _score(output, original, root, horizon, model)
        finally:
            output.append(
                "invocation_done",
                slot,
                dict(seconds=time.monotonic() - began, peak_rss_mib=rss_mib()),
            )
            custody.publish_receipt(pin, output)
        return _report(plan, output)


def _report(plan: dict[str, Any], output: Journal) -> dict[str, Any]:
    return dict(
        plan=output.plan,
        head=output.head,
        source_pin=plan["source_pin"],
        registered_at=plan["registered_at"],
        fits=output.get("fit"),
        attempts=output.get("attempt"),
        results={
            h: {k: v for k, v in row.items() if k not in ("scores", "original_forecast_ids")}
            for h, row in output.get("result").items()
        },
        invocations=output.get("invocation_done"),
        leases=output.get("lease_closed"),
        gemma=output.get("gemma"),
        gemma_attempts=len(output.get("gemma_started")),
    )


def report(root: Path, pin: Path) -> dict[str, Any]:
    identity = read_pin(pin)
    plan = pinned_document(root / PLAN, identity, 128 * 1024)
    require(plan["design"] == DESIGN, "ohlcv_study_contract")
    with journal(root, identity) as output:
        custody.verify_receipt(pin, output)
        return _report(plan, output)
