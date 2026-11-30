"""Finite R10 relative feature ablation using the original purged folds."""

import json
import os
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.relative_strength import (
    RELATIVE_NAMES,
    augment,
    build_peer_features,
)
from donghak_stock_vision.features.research import FEATURES_V2
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.models import predictive_research as metrics
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.models.experiment import Candidate, predict_candidate
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.autonomous_research import DB, clock, private_root
from donghak_stock_vision.storage.failure_feedback_source import _snapshot, source_owner
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.research_studies import _file_sha256

VERSION = "r10_relative_signal_v1"
SPECIALIST_VERSION = "r10_regime_specialist_v1"
ARMS = ("absolute", "relative_only", "combined")
CANDIDATE = Candidate("r10_fixed_linear", "linear", 1.0, {"solver": "lbfgs", "class_weight": None})
FIT_CEILING = 21
WORKER_SECONDS = 240


def source(request: dict[str, Any]) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    fields(request, "version r8_root r8_pins r9_root r9_pins")
    require(request["version"] == VERSION, "r10_request_version")
    r8_request = dict(
        version="r9_stacking_calibration_request_v1",
        r8_root=request["r8_root"],
        r8_pins=request["r8_pins"],
    )
    old, frozen = r9._frozen(r8_request)
    prior = r9.report(Path(request["r9_root"]), read_pin(Path(request["r9_pins"]) / "plan.pin"))
    require(
        prior["plan"]["request"] == r8_request
        and prior["plan"]["prior_plan_id"] == frozen["plan_id"]
        and len(prior["results"]) == 1
        and len(prior["models"]) == 4
        and all(prior[k] is False for k in r3.FLAGS),
        "r10_prior_binding",
    )
    _, origin = oof._source(frozen["plan"]["request"])
    require([source_owner(s) for s in origin["sources"]] == origin["sources"], "r10_source_owner")
    return old, frozen, origin


def register(request: dict[str, Any], root: Path, pins: Path) -> str:
    specialist = request.get("version") == SPECIALIST_VERSION
    if specialist:
        from donghak_stock_vision.storage import regime_specialist_research

        fields(request, "version r8_root r8_pins r9_root r9_pins signal_root signal_pins")
        previous, _ = regime_specialist_research.prior(request)
        old, frozen, _ = source(previous["request"])
        require(
            Path(request["signal_root"]).parent == old.parent,
            "r10_specialist_source_scope",
        )
    else:
        old, frozen, _ = source(request)
    require(
        root.parent == old.parent
        and all(p.is_absolute() and p.resolve() == p and not p.exists() for p in (root, pins))
        and not root.is_relative_to(pins)
        and not pins.is_relative_to(root),
        "r10_output_scope",
    )
    plan = dict(
        version=SPECIALIST_VERSION if specialist else VERSION,
        request=request,
        r8_plan=frozen["plan_id"],
        source_sha256={str(p): _file_sha256(p) for p in (old / DB, Path(request["r9_root"]) / DB)},
        code=provenance(),
        arms=list(ARMS),
        candidate=CANDIDATE.to_dict(),
        total_fit_ceiling=FIT_CEILING,
        worker_seconds=WORKER_SECONDS,
        evidence_kind="retrospective_development_only",
        **r3.FLAGS,
    )
    if specialist:
        signal_db = Path(request["signal_root"]) / DB
        plan["source_sha256"][str(signal_db)] = _file_sha256(signal_db)
        plan["signal_plan"] = read_pin(Path(request["signal_pins"]) / "plan.pin")
    root.mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    pins.mkdir(mode=0o700)
    fd = os.open(root / DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    pin = oof._put(root, "r10_plan", plan)
    write_new(pins / "plan.pin", pin)
    return pin


def plan_for(root: Path, pin: str) -> dict[str, Any]:
    private_root(root)
    plan = oof._get(root, "r10_plan", pin)
    require(
        plan["version"] in (VERSION, SPECIALIST_VERSION)
        and plan["arms"] == list(ARMS)
        and plan["candidate"] == CANDIDATE.to_dict()
        and plan["total_fit_ceiling"] == FIT_CEILING
        and plan["worker_seconds"] == WORKER_SECONDS
        and all(plan[k] is False for k in r3.FLAGS),
        "r10_plan_binding",
    )
    return plan


def project(rows: list[Sample], arm: str) -> tuple[list[Sample], list[str]]:
    require(arm in ARMS, "r10_arm")
    if arm == "absolute":
        return [replace(s, values=s.values[: len(FEATURES_V2)]) for s in rows], list(FEATURES_V2)
    if arm == "relative_only":
        return [replace(s, values=s.values[len(FEATURES_V2) :]) for s in rows], list(RELATIVE_NAMES)
    return rows, list(FEATURES_V2 + RELATIVE_NAMES)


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
