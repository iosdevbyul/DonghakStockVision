"""Traceable R15 candidate fitting and restoration under the shared compute lease."""

import hashlib
import os
import resource
import time
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.research import FEATURES_V2
from donghak_stock_vision.models import adaptive_experience as policy
from donghak_stock_vision.models.autonomous import masked
from donghak_stock_vision.models.experiment import (
    Candidate,
    estimator_bytes,
    fit_candidate,
    predict_candidate,
)
from donghak_stock_vision.storage.experience_replay import clock, coordinator, eligible, sample
from donghak_stock_vision.storage.experience_replay_journal import Journal
from donghak_stock_vision.storage.research_checkpoint import verified_estimator


def bank_at(
    original: Journal, day: str, h: int, stored: dict[str, Any]
) -> tuple[list[Sample], list[Sample], list[dict[str, Any]]]:
    prior = [Sample.from_dict(r["sample"]) for r in stored["rows"] if r["release"] < day]
    matured = eligible(list(original.get("experience").values()), day, h)
    selected = []
    rows = []
    for m in matured:
        f = original.sealed_forecast(m["prediction_id"])
        require(
            m["forecast_seal"] == f["seal"]
            and m["feature_hash"] == f["feature_hash"]
            and m["source_pin"] == f["source_pin"]
            and digest(f["features"]) == f["feature_hash"],
            "r15_original_experience_seal",
        )
        selected.append(
            m
            | dict(
                scores=m["scores"]
                | ({"r14_lr": m["scores"]["candidate"]} if "candidate" in m["scores"] else {})
            )
        )
        rows.append(sample(m["ticker"], m["input_day"], tuple(f["features"]), m))
    return prior, rows, selected


def rss_mib() -> float:
    import sys

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (
        1024**2 if sys.platform == "darwin" else 1024
    )


def fit_id(h: int, day: str, name: str) -> str:
    return digest(["r15_scoped_fit", h, day, name])


def fit(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    h: int,
    day: str,
    choice: dict[str, Any],
    bank: tuple[list[Sample], list[Sample], list[dict[str, Any]]],
    deadline: float,
) -> str | None:
    key = fit_id(h, day, choice["id"])
    if key in log.get("fit"):
        return key
    if key in log.get("fit_started"):
        if key not in log.get("fit_failed"):
            log.append("fit_failed", key, dict(reason="interrupted_after_reservation", at=clock()))
        return None
    require(
        sum(r["horizon"] == h for r in log.get("fit_started").values())
        < plan["budget"]["fits"][str(h)],
        "r15_fit_budget",
    )
    require(deadline - time.monotonic() >= 22, "r15_pause_budget")
    require(rss_mib() <= plan["budget"]["peak_rss_mib"], "r15_process_rss_limit")
    prior, recent, selected = bank
    req = plan["request"]
    rows, factors = policy.training_population(
        prior,
        recent,
        selected,
        choice["data"],
        req["experience_mass"],
        req["false_positive_multiplier"],
    )
    sample_sha = digest([digest(s.to_dict()) for s in rows])
    counters = policy.describe(rows, recent, factors)
    config = Candidate(**choice["candidate"])
    path = root / f"model-{key}.pkl"
    client = coordinator()
    with client.reserve_compute_lease("dsv-r15-failure-driven-fit") as lease:
        require(
            min(lease.remaining_seconds(), deadline - time.monotonic()) >= 7, "r15_pause_budget"
        )
        log.append(
            "fit_started",
            key,
            dict(
                horizon=h,
                day=day,
                choice=choice,
                training=counters,
                sample_sha=sample_sha,
                experience_ids=[m["evaluation_id"] for m in selected]
                if choice["data"] != "prior"
                else [],
                experience_anchors=sorted({m["entry"] for m in selected})
                if choice["data"] != "prior"
                else [],
                weight_sha=digest(factors),
                source_pin=plan["inventory"]["source_pin"],
                started_at=clock(),
            ),
        )
        began = time.monotonic()
        try:
            fitted = fit_candidate(
                config,
                masked(rows, choice["mask"]),
                feature_names=list(FEATURES_V2),
                weight_factors=factors,
            )
        except ValueError as error:
            log.append("fit_failed", key, dict(reason=str(error), at=clock()))
            return None
        elapsed = time.monotonic() - began
        require(
            min(lease.remaining_seconds(), deadline - time.monotonic()) > 0,
            "r15_fit_budget_elapsed",
        )
    model = estimator_bytes(fitted)
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "wb"
    ) as out:
        out.write(model)
        out.flush()
        os.fsync(out.fileno())
    log.append(
        "fit",
        key,
        dict(
            model_id=digest([log.plan, key, sample_sha]),
            model_sha=hashlib.sha256(model).hexdigest(),
            fit_seconds=elapsed,
            peak_rss_mib=rss_mib(),
            finished_at=clock(),
        ),
    )
    return key


class Scorer:
    def __init__(self, root: Path, plan: dict[str, Any], log: Journal) -> None:
        self.root, self.plan, self.log = root, plan, log
        self.models: dict[str, tuple[Candidate, Any]] = {}

    def score(self, key: str, row: Sample) -> float:
        if key not in self.models:
            training = self.log.get("fit_started")[key]
            result = self.log.get("fit")[key]
            candidate = Candidate(**training["choice"]["candidate"])
            model = verified_estimator(
                self.root / f"model-{key}.pkl",
                result["model_sha"],
                candidate.family,
                self.plan["environment"],
            )
            self.models[key] = candidate, model
        model_config, model = self.models[key]
        return predict_candidate(model_config, model, [row])[0]
