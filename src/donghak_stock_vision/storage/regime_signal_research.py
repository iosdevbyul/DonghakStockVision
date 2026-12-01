"""Finite R10 relative feature ablation using the original purged folds."""

import json
import uuid
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.relative_strength import augment, build_peer_features
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.models import predictive_research as metrics
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.models.experiment import predict_candidate
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.autonomous_research import clock
from donghak_stock_vision.storage.failure_feedback_source import _snapshot
from donghak_stock_vision.storage.krx_backfill import write_new
from donghak_stock_vision.storage.regime_research_contract import (
    ARMS,
    CANDIDATE,
    SPECIALIST_VERSION,
    WORKER_SECONDS,
    project,
)
from donghak_stock_vision.storage.regime_research_contract import (
    VERSION as VERSION,
)
from donghak_stock_vision.storage.regime_research_contract import (
    plan_for as plan_for,
)
from donghak_stock_vision.storage.regime_research_contract import (
    register as register,
)
from donghak_stock_vision.storage.regime_research_contract import (
    source as source,
)
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.research_studies import _file_sha256


def study_horizon(root: Path, plan: dict[str, Any], pin: str, h: int) -> None:
    old, frozen, origin = source(plan["request"])
    require(frozen["plan_id"] == plan["r8_plan"], "r10_r8_plan_changed")
    train_snapshot, _ = _snapshot(origin["sources"][0], "train", origin["training_tickers"]["16"])
    dev_snapshot, _ = _snapshot(origin["sources"][1], "calibration", origin["development_tickers"])
    train_peer = build_peer_features(research_v2.prepare_features(train_snapshot))
    dev_peer = build_peer_features(research_v2.prepare_features(dev_snapshot))
    data, _ = r9._oof_panels(old, frozen, h)
    original = [Sample.from_dict(s) for s in data["train"]]
    folds = design.folds(data["sessions"], original, h)
    require([spec for spec, _, _ in folds] == frozen["plan"]["folds"][str(h)], "r10_fold_pin")
    dev, saved = r9._prev_data(frozen)[h]
    by_id = {r["sample_id"]: r for r in data["observations"]}
    fold_results = []
    for index, (_, train, valid) in enumerate(folds):
        observations = [by_id[design.key(s)] for s in valid]
        fold_results.append(
            fit_panel(
                root,
                plan,
                pin,
                h,
                str(index),
                augment(train, train_peer),
                augment(valid, train_peer),
                observations,
            )
        )
    dev_result = fit_panel(
        root,
        plan,
        pin,
        h,
        "development",
        augment(original, train_peer),
        augment(dev, dev_peer),
        saved,
    )
    require(
        all(_file_sha256(Path(p)) == sha for p, sha in plan["source_sha256"].items()),
        "r10_source_changed",
    )
    oof._put(
        root,
        "r10_result",
        dict(horizon=h, folds=fold_results, development=dev_result, **r3.FLAGS),
    )


def fit_panel(
    root: Path,
    plan: dict[str, Any],
    pin: str,
    h: int,
    role: str,
    train: list[Sample],
    valid: list[Sample],
    observations: list[dict[str, Any]],
) -> dict[str, Any]:
    require(
        all(
            s.label_end is not None and s.label_end < min(v.trading_date for v in valid)
            for s in train
        )
        and len(valid) == len(observations)
        and all(
            s.ticker == r["ticker"]
            and s.label == r["label"]
            and s.trading_date.isoformat() == r["input_date"]
            for s, r in zip(valid, observations, strict=True)
        ),
        "r10_fit_scope",
    )
    scores = {}
    models = {}
    for arm in ARMS:
        training, names = project(train, arm)
        evaluation, _ = project(valid, arm)
        config = dict(candidate=CANDIDATE.to_dict(), features=names)
        identity = digest(dict(plan=pin, horizon=h, role=role, arm=arm))
        model, checkpoint = oof._fit(root, plan, identity, h, config, training, meta=True)
        scores[arm] = predict_candidate(CANDIDATE, model, evaluation)
        models[arm] = checkpoint
    rows = r3._scored(observations, scores, 0.5)
    return dict(
        role=role,
        models=models,
        rows=rows,
        summaries={arm: metrics.summary(rows, arm) for arm in ARMS},
        feature_increment=metrics.compare(
            rows,
            {arm: metrics.summary(rows, arm) for arm in ARMS},
            "absolute",
            "combined",
            h,
        ),
    )


def worker(root: Path, pin: str, attempt: str) -> None:
    plan = plan_for(root, pin)
    require(plan["code"] == provenance(), "r10_code_changed")
    start = oof._get(root, "r10_attempt", attempt)
    require(start["plan_id"] == pin and start["horizon"] in (1, 5), "r10_attempt_binding")
    require(
        not any(
            v["horizon"] == start["horizon"] for v in oof._records(root, "r10_result").values()
        ),
        "r10_horizon_already_completed",
    )
    if plan["version"] == SPECIALIST_VERSION:
        from donghak_stock_vision.storage import regime_specialist_research

        regime_specialist_research.study(root, plan, pin, start["horizon"])
    else:
        study_horizon(root, plan, pin, start["horizon"])


def run(root: Path, pin: str) -> dict[str, Any]:
    from donghak_stock_vision.storage.autonomous_runner import launch

    plan = plan_for(root, pin)
    require(plan["code"] == provenance(), "r10_code_changed")
    with lock(root, ".runner.lock"), lock(root.parent, ".autonomous-heavy-work.lock") as fd:
        with lock(root, ".worker.lock"):
            pass
        for h in (1, 5):
            if any(v["horizon"] == h for v in oof._records(root, "r10_result").values()):
                continue
            require(
                not any(v["horizon"] == h for v in oof._records(root, "r10_attempt").values()),
                "r10_previous_attempt_requires_review",
            )
            reason = resource_reason(root, probe())
            if reason:
                return dict(state="BLOCKED", reason=reason)
            attempt = oof._put(
                root,
                "r10_attempt",
                dict(plan_id=pin, horizon=h, started_at=clock(), nonce=uuid.uuid4().hex),
            )
            audit = launch(
                root,
                pin,
                attempt,
                regime_research=True,
                reservation_fd=fd,
                timeout_seconds=WORKER_SECONDS,
            )
            oof._put(root, "r10_audit", audit | dict(attempt=attempt, horizon=h))
            if audit["reason"] or audit["returncode"]:
                return dict(state="BLOCKED", reason=audit["reason"] or "r10_worker_failed")
    return dict(state="COMPLETE")


def report(root: Path, pin: str) -> dict[str, Any]:
    plan = plan_for(root, pin)
    models = oof._records(root, "oof_checkpoint")
    for model in models.values():
        path = root / model["checkpoint"]
        require(
            path.parent == root / "models" and _file_sha256(path) == model["model_id"],
            "r10_checkpoint_sha",
        )
    result = dict(
        plan=plan,
        plan_id=pin,
        models=models,
        results=oof._records(root, "r10_result"),
        audits=oof._records(root, "r10_audit"),
        **r3.FLAGS,
    )
    write_new(root / "signal-report.json", json.dumps(result, allow_nan=False))
    return result
