"""Finite OOF generation from the existing R3 historical sources and model owners."""

import json
import os
import statistics
import sys
import time
import uuid
from contextlib import closing
from datetime import UTC, date, datetime
from datetime import time as clock_time
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import Sample, digest, timestamp
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.models import autonomous_strategy as stability
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.models import predictive_research as metrics
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.models.autonomous import direction_baselines
from donghak_stock_vision.models.experiment import (
    Candidate,
    estimator_bytes,
    fit_candidate,
    predict_candidate,
)
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import direction_ensemble
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage.analysis import AnalysisStore, ReadOnlyAnalysisStore
from donghak_stock_vision.storage.autonomous_research import DB, clock, private_root
from donghak_stock_vision.storage.failure_feedback_source import (
    _bind_outcomes,
    _snapshot,
    outcome_panels,
    source_owner,
)
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_checkpoint import verified_estimator
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.research_studies import _file_sha256

VERSION = "oof_research_plan_v1"
HORIZON_SECONDS = 300
WORKER_SECONDS = 60
META = Candidate("oof_stacking_lr", "linear", 1.0, {"solver": "lbfgs", "class_weight": None})
SECOND = {1: ("v2_c10.0_lbfgs_balanced", "v2_weekly"), 5: (r3.HIST, "v2_legacy")}


def _put(root: Path, kind: str, value: dict[str, Any]) -> str:
    with closing(AnalysisStore(root / DB)) as store:
        return store.put(kind, value)


def _records(root: Path, kind: str) -> dict[str, dict[str, Any]]:
    with closing(ReadOnlyAnalysisStore(root / DB)) as store:
        return dict(store.all(kind))


def _get(root: Path, kind: str, key: str) -> dict[str, Any]:
    with closing(ReadOnlyAnalysisStore(root / DB)) as store:
        return store.get(kind, key)


def _source(request: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    path = Path(request["r3_root"])
    pin = read_pin(Path(request["r3_plan_pin_file"]))
    return path, r3._plan(path, pin)


def _archive(origin: dict[str, Any]) -> tuple[dict[str, Any], list[str], dict[str, str]]:
    snapshot, sessions = _snapshot(origin["sources"][0], "train", origin["training_tickers"]["16"])
    features = research_v2.prepare_features(snapshot)
    available = {
        f"{ticker}/{entry['date']}": entry["available_at"]
        for ticker, bars in features.items()
        for entry in bars
        if "values" in entry
    }
    return {"snapshot": snapshot, "features": features}, sessions, available


def register(request: dict[str, Any], root: Path, pins: Path) -> str:
    fields(request, "version r3_root r3_plan_pin_file comparisons")
    require(request["version"] == "oof_research_request_v1", "oof_request_version")
    source, origin = _source(request)
    require(
        root.parent == source.parent
        and all(p.is_absolute() and p.resolve() == p and not p.exists() for p in (root, pins))
        and not pins.is_relative_to(root)
        and not root.is_relative_to(pins)
        and [source_owner(s) for s in origin["sources"]] == origin["sources"]
        and not set(origin["training_tickers"]["16"]) & set(origin["development_tickers"]),
        "oof_source_or_output_scope",
    )
    fields(request["comparisons"], "1 5")
    require(
        all(
            set(x) == {"rf", "second", "best", "previous_ensemble"}
            for x in request["comparisons"].values()
        ),
        "oof_comparator_scope",
    )
    with closing(ReadOnlyAnalysisStore(source / DB)) as reader:
        prior = [v for _, v in reader.all("predictive_research_trial")]
    development = {
        str(h): r3._control(prior, h)["evaluation_population"] for h in design.FOLD_SESSIONS
    }
    cached, days, available = _archive(origin)
    inputs = {}
    for h in design.FOLD_SESSIONS:
        train = r3._train(origin, h)[16]
        excluded: dict[tuple[str, str], str] = {}
        rebuilt, returns, _ = research_v2.build(
            cached["snapshot"], h, feature_cache=cached["features"], excluded_inputs=excluded
        )
        _, observations, _ = _bind_outcomes(
            cached["snapshot"],
            days,
            origin["training_tickers"]["16"],
            train,
            rebuilt,
            returns,
            excluded,
        )
        prepared = design.folds(days, train, h)
        inputs[str(h)] = dict(
            full_population=design.population(train),
            train=[r.to_dict() for r in train],
            observations=observations,
            available=available,
            folds=[f for f, _, _ in prepared],
            sessions=days,
        )
    root.mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    pins.mkdir(mode=0o700)
    fd = os.open(root / DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    input_ids = {h: _put(root, "oof_input", v) for h, v in inputs.items()}
    config = {
        str(h): dict(
            rf=r3._candidate_configuration(h, 16, r3.RF, "v2_legacy"),
            second=r3._candidate_configuration(h, 16, *SECOND[h]),
        )
        for h in design.FOLD_SESSIONS
    }
    plan = dict(
        version=VERSION,
        request=request,
        registered_at=clock(),
        code=provenance(),
        source_sha256=_file_sha256(source / DB),
        inputs=input_ids,
        configurations=config,
        development_populations=development,
        sources=origin["sources"],
        folds={h: v["folds"] for h, v in inputs.items()},
        horizon_seconds=HORIZON_SECONDS,
        worker_seconds=WORKER_SECONDS,
        total_fit_ceiling=sum(2 * len(x["folds"]) + 1 for x in inputs.values()),
        meta_candidate=META.to_dict(),
        evidence_kind="historical_purged_oof",
        **r3.FLAGS,
    )
    pin = _put(root, "oof_plan", plan)
    write_new(pins / "plan.pin", pin)
    return pin


def _plan(root: Path, pin: str) -> dict[str, Any]:
    private_root(root)
    plan = _get(root, "oof_plan", pin)
    require(
        plan["version"] == VERSION
        and plan["horizon_seconds"] == HORIZON_SECONDS
        and plan["worker_seconds"] == WORKER_SECONDS
        and plan["total_fit_ceiling"] == 12
        and all(plan[k] is False for k in r3.FLAGS),
        "oof_plan_binding",
    )
    return plan


def _one(root: Path, kind: str, identity: str) -> dict[str, Any] | None:
    entries = [v for v in _records(root, kind).values() if v["identity"] == identity]
    require(len(entries) <= 1, "oof_duplicate_artifact")
    return entries[0] if entries else None


def _fit(
    root: Path,
    plan: dict[str, Any],
    identity: str,
    h: int,
    config: dict[str, Any],
    train: list[Sample],
    *,
    meta: bool = False,
    projected: bool = False,
) -> tuple[Any, dict[str, Any]]:
    prior = _one(root, "oof_checkpoint", identity)
    candidate = Candidate(**config["candidate"])
    started = timestamp(clock())
    require(
        all(
            row.label_available_at is not None and row.label_available_at <= started
            for row in train
        ),
        "oof_training_label_not_available",
    )
    if prior is not None:
        require(
            prior["config"] == config and prior["training_population"] == design.population(train),
            "oof_checkpoint_exact_binding",
        )
        path = root / prior["checkpoint"]
        require(_file_sha256(path) == prior["model_id"], "oof_checkpoint_integrity")
        model = (
            json.loads(path.read_text())
            if meta
            else verified_estimator(
                path,
                prior["model_id"],
                candidate.family,
                plan["code"]["versions"],
                **({"feature_names": tuple(config["features"])} if projected else {}),
            )
        )
        return model, prior
    require(_one(root, "oof_fit_started", identity) is None, "oof_unsigned_fit")
    require(
        len(_records(root, "oof_fit_started")) < plan["total_fit_ceiling"],
        "oof_global_fit_ceiling",
    )
    _put(
        root, "oof_fit_started", dict(identity=identity, horizon=h, started_at=started.isoformat())
    )
    began = time.monotonic()
    artifact: dict[str, Any]
    if meta or projected:
        require(not (meta and projected), "oof_checkpoint_projection_conflict")
        model = fit_candidate(
            candidate, train, feature_names=config.get("features", list(design.ROLES))
        )
        if meta:
            body = json.dumps(model, sort_keys=True, allow_nan=False)
            path = root / "models" / f"{identity}.json"
            write_new(path, body)
            artifact = dict(checkpoint=str(path.relative_to(root)), model_id=_file_sha256(path))
        else:
            artifact = r3._checkpoint(root, identity, estimator_bytes(model))
    else:
        model, artifact = r3._fit(root, plan, config, train, design.population(train), {}, identity)
    value = dict(
        identity=identity,
        horizon=h,
        training_population=design.population(train),
        started_at=started.isoformat(),
        fit_seconds=time.monotonic() - began,
        finished_at=clock(),
        config=config,
        **artifact,
    )
    _put(root, "oof_checkpoint", value)
    return model, value


def _fold(
    root: Path,
    plan: dict[str, Any],
    pin: str,
    data: dict[str, Any],
    h: int,
    index: int,
    train: list[Sample],
    valid: list[Sample],
) -> None:
    observations = {x["sample_id"]: x for x in data["observations"]}
    conf = plan["configurations"][str(h)]
    binding = plan["folds"][str(h)][index]
    fold_id = digest(dict(plan_id=pin, fold=binding))
    for role in design.ROLES:
        config = conf[role]
        identity = digest(dict(fold=fold_id, config=config))
        if _one(root, "oof_fold_scores", identity) is not None:
            continue
        model, checkpoint = _fit(root, plan, identity, h, config, train)
        score_at = timestamp(clock())
        scores = r3._predict(config, model, valid)
        rows = []
        for sample, probability in zip(valid, scores, strict=True):
            sid = design.key(sample)
            observed = observations[sid]
            available = data["available"][f"{sample.ticker}/{sample.trading_date.isoformat()}"]
            require(
                timestamp(available) <= score_at
                and sample.label_start is not None
                and sample.anchor_at < timestamp(_session_clock(sample.label_start)),
                "oof_feature_or_outcome_clock",
            )
            rows.append(
                observed
                | dict(
                    feature_availability_timestamp=available,
                    prediction_timestamp=score_at.isoformat(),
                    nominal_prediction_cutoff=sample.anchor_at.isoformat(),
                    label_start_timestamp=_session_clock(sample.label_start),
                    label_end_timestamp=_session_clock(sample.label_end),
                    actual_label_available_at=sample.label_available_at.isoformat()
                    if sample.label_available_at
                    else None,
                    probability=probability,
                    fold_id=fold_id,
                    horizon=h,
                    experiment_id=identity,
                    model_id=checkpoint["model_id"],
                    checkpoint_sha256=checkpoint["model_id"],
                    training_population=checkpoint["training_population"],
                    source_pin=plan["sources"][0]["source_pin"],
                    dataset_pin=plan["sources"][0]["dataset_id"],
                    source_plan_pin=plan["sources"][0]["plan_pin"],
                    study_plan_id=pin,
                    purged=True,
                    embargo_verified=True,
                    pit_qualified=False,
                )
            )
        _put(
            root,
            "oof_fold_scores",
            dict(
                identity=identity,
                role=role,
                fold_id=fold_id,
                horizon=h,
                validation_population=binding["validation_population"],
                rows=rows,
                summary=metrics.summary(
                    r3._scored(
                        [observations[design.key(s)] for s in valid], {"model": scores}, 0.5
                    ),
                    "model",
                ),
            ),
        )


def _session_clock(value: date | None) -> str:
    require(value is not None, "oof_label_clock_missing")
    assert value is not None
    return datetime.combine(value, clock_time(15, 30), SEOUL).isoformat()


def _retained(
    ref: dict[str, Any],
    origin_train: str,
    development: str,
    plan: dict[str, Any],
    expected: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    model = direction_ensemble._member(ref, datetime.now(UTC), True)
    ln = model["lineage"]
    require(
        (expected is None or model["config"] == expected)
        and (expected is None or ln["training_population"] == origin_train)
        and ln["evaluation_population"] == development
        and ln["source_owners"]
        == [
            {key: s[key] for key in ("source_pin", "dataset_id", "plan_pin")}
            for s in plan["sources"]
        ],
        "oof_retained_comparator_binding",
    )
    rows = _get(Path(ref["root"]), "predictive_research_rows", ln["development_rows_id"])
    return model, rows["rows"]


def _retained_scores(
    rows: list[dict[str, Any]], observations: list[dict[str, Any]], by_id: list[str]
) -> list[float]:
    indexed = {r["sample_id"]: r for r in rows}
    require(len(indexed) == len(rows) and set(indexed) == set(by_id), "oof_retained_row_population")
    require(
        all(
            all(indexed[o["sample_id"]][key] == value for key, value in o.items())
            for o in observations
        ),
        "oof_retained_price_label_binding",
    )
    return [float(indexed[k]["scores"]["model"]) for k in by_id]


def _meta(
    root: Path,
    plan: dict[str, Any],
    pin: str,
    data: dict[str, Any],
    h: int,
    folds: list[tuple[dict[str, Any], list[Sample], list[Sample]]],
) -> None:
    scores: dict[str, dict[str, float]] = {role: {} for role in design.ROLES}
    originals = []
    component_ids = []
    for binding, _, valid in folds:
        originals.extend(valid)
        fold_id = digest(dict(plan_id=pin, fold=binding))
        for role in design.ROLES:
            identity = digest(dict(fold=fold_id, config=plan["configurations"][str(h)][role]))
            set_ = _one(root, "oof_fold_scores", identity)
            require(
                set_ is not None
                and set_["validation_population"] == design.population(valid)
                and [r["sample_id"] for r in set_["rows"]] == [design.key(v) for v in valid],
                "oof_missing_fold_scores",
            )
            assert set_ is not None
            scores[role].update((r["sample_id"], r["probability"]) for r in set_["rows"])
            component_ids.append(identity)
    meta_train = design.vectors(originals, scores)
    cfg = dict(
        candidate=plan["meta_candidate"], goal=research_v2.contract(h), mask="fixed_base_scores"
    )
    identity = digest(dict(plan=pin, h=h, role="stacking", inputs=component_ids))
    model, checkpoint = _fit(root, plan, identity, h, cfg, meta_train, meta=True)

    source, origin = _source(plan["request"])
    require(_file_sha256(source / DB) == plan["source_sha256"], "oof_r3_source_changed")
    dev, observations, excluded = outcome_panels(
        origin["sources"][1], "calibration", origin["development_tickers"], (h,)
    )[h]
    require(
        design.population(dev) == plan["development_populations"][str(h)]
        and not set(origin["training_tickers"]["16"]) & {x.ticker for x in dev}
        and max(r.label_end for r in originals if r.label_end is not None)
        < min(r.trading_date for r in dev),
        "oof_outer_development_overlap",
    )
    ids = [o["sample_id"] for o in observations]
    ref = plan["request"]["comparisons"][str(h)]
    conf = plan["configurations"][str(h)]
    retained = {}
    components = {}
    for role in design.ROLES:
        m, rows = _retained(
            ref[role], data["full_population"], design.population(dev), plan, conf[role]
        )
        components[role] = _retained_scores(rows, observations, ids)
        retained[role] = m
    best, rows = _retained(ref["best"], data["full_population"], design.population(dev), plan)
    values = dict(components, best_single=_retained_scores(rows, observations, ids))
    if previous := ref["previous_ensemble"]:
        ensemble = direction_ensemble.resolve(
            previous["reference"], datetime.now(UTC), load_checkpoint=False
        )
        require(
            ensemble["ensemble_id"] == previous["ensemble_id"]
            and ensemble["sha256"] == previous["configuration_sha256"],
            "oof_previous_fixed_binding",
        )
        fixed = [
            _retained_scores(
                _retained(v["reference"], data["full_population"], design.population(dev), plan)[1],
                observations,
                ids,
            )
            for v in ensemble["reference"]["members"]
        ]
        weights = [v["weight_bps"] for v in ensemble["config"]["members"]]
        values["previous_fixed"] = [
            direction_ensemble.average(weights, list(row)) for row in zip(*fixed, strict=True)
        ]
    values["equal_weight"] = [(a + b) / 2 for a, b in zip(*components.values(), strict=True)]
    values.update(direction_baselines(dev, [Sample.from_dict(r) for r in data["train"]]))
    meta_dev = design.vectors(
        dev, {k: dict(zip(ids, v, strict=True)) for k, v in components.items()}
    )
    require(
        _one(root, "oof_evaluation_started", identity) is None, "oof_evaluation_already_consumed"
    )
    _put(root, "oof_evaluation_started", dict(identity=identity, horizon=h, started_at=clock()))
    values["model"] = predict_candidate(META, model, meta_dev)
    scored = r3._scored(observations, values, 0.5)
    summary = metrics.summary(scored, "model")
    rf = [r | {"scores": {"model": r["scores"]["rf"]}} for r in scored]
    groups = sorted(origin["development_tickers"])
    candidate = dict(
        summary=summary, blocks=stability.partitions(scored, [groups[::2], groups[1::2]])
    )
    control = dict(
        summary=metrics.summary(rf, "model"),
        blocks=stability.partitions(rf, [groups[::2], groups[1::2]]),
    )
    rows_id = _put(root, "predictive_research_rows", dict(experiment_id=identity, rows=scored))
    trial = dict(
        experiment_id=identity,
        model_id=checkpoint["model_id"],
        checkpoint=checkpoint["checkpoint"],
        config=cfg,
        state="completed",
        summary=summary,
        evaluation_population=design.population(dev),
        training_population=design.population(meta_train),
        rows_id=rows_id,
        baselines={k: metrics.summary(scored, k)["metrics"] for k in values if k != "model"},
        feedback_id=r3.FEEDBACK_ID,
        parent_experiment=retained["rf"]["experiment_id"],
        fit_seconds=checkpoint["fit_seconds"],
        blocks=candidate["blocks"],
    )
    trial_id = _put(root, "predictive_research_trial", trial)
    errors = [[not r["correct"][k] for r in scored] for k in design.ROLES]
    correlation = statistics.correlation(*errors) if all(len(set(e)) == 2 for e in errors) else None
    failure = dict(
        error_correlation=correlation,
        shared_base_errors=sum(all(e) for e in zip(*errors, strict=True)),
        base_disagreements=sum(len(set(e)) == 2 for e in zip(*errors, strict=True)),
        stacking_recovered_shared_errors=sum(
            all(not r["correct"][role] for role in design.ROLES) and r["correct"]["model"]
            for r in scored
        ),
        paired={k: _paired(scored, k) for k in values if k != "model"},
    )
    _put(
        root,
        "oof_result",
        dict(
            identity=identity,
            horizon=h,
            trial_id=trial_id,
            rows_id=rows_id,
            best_experiment_id=best["experiment_id"],
            final_components=retained,
            previous_ensemble=ref["previous_ensemble"],
            meta_training_rows=len(meta_train),
            coefficients=model["coefficient"],
            intercept=model["intercept"],
            fit_seconds=checkpoint["fit_seconds"],
            standardization=dict(mean=model["mean"], scale=model["scale"]),
            stability=stability.stable(candidate, control, h),
            excluded=excluded,
            failures=failure,
            fold_components=component_ids,
            evidence_kind=plan["evidence_kind"],
        ),
    )


def _paired(rows: list[dict[str, Any]], reference: str) -> dict[str, int]:
    return dict(
        recovered=sum(not r["correct"][reference] and r["correct"]["model"] for r in rows),
        regressed=sum(r["correct"][reference] and not r["correct"]["model"] for r in rows),
        both_wrong=sum(not (r["correct"][reference] or r["correct"]["model"]) for r in rows),
    )


def worker(root: Path, pin: str, attempt: str) -> None:
    def offline(event: str, _args: tuple[Any, ...]) -> None:
        if event.startswith("socket."):
            raise RuntimeError("oof_network_forbidden")

    sys.addaudithook(offline)
    plan = _plan(root, pin)
    require(plan["code"] == provenance(), "oof_code_changed")
    claimed = _get(root, "oof_attempt", attempt)
    require(claimed["plan_id"] == pin, "oof_attempt_binding")
    h, step = claimed["horizon"], claimed["step"]
    require(
        h in design.FOLD_SESSIONS
        and 0 <= step <= len(plan["folds"][str(h)])
        and not any(
            (v["horizon"], v["step"]) == (h, step) for v in _records(root, "oof_completed").values()
        ),
        "oof_unapproved_or_completed_step",
    )
    data = _get(root, "oof_input", plan["inputs"][str(h)])
    prepared = design.folds(data["sessions"], [Sample.from_dict(x) for x in data["train"]], h)
    require([x[0] for x in prepared] == plan["folds"][str(h)], "oof_fold_population_changed")
    if step == len(prepared):
        _meta(root, plan, pin, data, h, prepared)
    else:
        _, train, valid = prepared[step]
        _fold(root, plan, pin, data, h, step, train, valid)
    _put(root, "oof_completed", dict(horizon=h, step=step))


def run(root: Path, pin: str) -> dict[str, Any]:
    from donghak_stock_vision.storage.autonomous_runner import launch

    plan = _plan(root, pin)
    require(plan["code"] == provenance(), "oof_code_changed")
    with lock(root, ".runner.lock"), lock(root.parent, ".autonomous-heavy-work.lock") as fd:
        finished = set((v["horizon"], v["step"]) for v in _records(root, "oof_completed").values())
        attempts = _records(root, "oof_attempt")
        audits = _records(root, "oof_audit")
        audited = {v["attempt"]: v for v in audits.values()}
        for h in design.FOLD_SESSIONS:
            began = time.monotonic()
            charged = sum(
                audited[k]["charged_seconds"] if k in audited else v["allocated_seconds"]
                for k, v in attempts.items()
                if v["horizon"] == h
            )
            for step in range(len(plan["folds"][str(h)]) + 1):
                if (h, step) in finished:
                    continue
                remaining = HORIZON_SECONDS - charged - (time.monotonic() - began)
                why = resource_reason(root, probe()) if remaining > 0 else "oof_time_budget"
                if why is not None:
                    return dict(state="BLOCKED", reason=why, horizon=h, step=step)
                allocated = min(remaining, WORKER_SECONDS)
                attempt = _put(
                    root,
                    "oof_attempt",
                    dict(
                        plan_id=pin,
                        horizon=h,
                        step=step,
                        allocated_seconds=allocated,
                        started_at=clock(),
                        nonce=uuid.uuid4().hex,
                    ),
                )
                started = time.monotonic()
                value = launch(
                    root,
                    pin,
                    attempt,
                    oof_research=True,
                    reservation_fd=fd,
                    timeout_seconds=allocated,
                )
                _put(
                    root,
                    "oof_audit",
                    value
                    | dict(
                        attempt=attempt,
                        horizon=h,
                        step=step,
                        charged_seconds=time.monotonic() - started,
                    ),
                )
                if value["reason"] or value["returncode"]:
                    return dict(
                        state="BLOCKED",
                        reason=value["reason"] or "oof_worker_failed",
                        horizon=h,
                        step=step,
                        attempt=attempt,
                    )
    return dict(state="COMPLETE")


def report(root: Path, pin: str) -> dict[str, Any]:
    plan = _plan(root, pin)
    models = _records(root, "oof_checkpoint")
    results = _records(root, "oof_result")
    trials = _records(root, "predictive_research_trial")
    rows = _records(root, "predictive_research_rows")
    folds = _records(root, "oof_fold_scores")
    registrations = {}
    by_identity = {m["identity"]: m for m in models.values()}
    require(len(by_identity) == len(models), "oof_duplicate_checkpoint")
    for model in models.values():
        path = root / model["checkpoint"]
        require(
            path.resolve() == path
            and path.parent == root / "models"
            and _file_sha256(path) == model["model_id"],
            "oof_checkpoint_integrity",
        )
    for fold in folds.values():
        checkpoint = by_identity[fold["identity"]]
        require(
            len({r["sample_id"] for r in fold["rows"]}) == len(fold["rows"])
            and all(
                r["fold_id"] == fold["fold_id"]
                and r["model_id"] == checkpoint["model_id"]
                and r["checkpoint_sha256"] == checkpoint["model_id"]
                and r["training_population"] == checkpoint["training_population"]
                and r["study_plan_id"] == pin
                and r["purged"]
                and r["embargo_verified"]
                for r in fold["rows"]
            ),
            "oof_score_lineage",
        )
    for result in results.values():
        model = by_identity[result["identity"]]
        trial = trials[result["trial_id"]]
        require(
            trial["model_id"] == model["model_id"]
            and trial["rows_id"] == result["rows_id"]
            and rows[result["rows_id"]]["experiment_id"] == model["identity"]
            and all(k in by_identity for k in result["fold_components"]),
            "oof_result_model_binding",
        )
        payload = json.loads((root / model["checkpoint"]).read_text())
        require(
            payload["features"] == list(design.ROLES)
            and payload["classes"] == [0, 1]
            and payload["coefficient"] == result["coefficients"]
            and payload["intercept"] == result["intercept"]
            and payload["n_train"] == result["meta_training_rows"],
            "oof_meta_readback",
        )
        config = dict(
            version="oof_stacking_offline_contract_v1",
            plan_id=pin,
            horizon=result["horizon"],
            meta_experiment_id=result["identity"],
            meta_checkpoint_sha256=model["model_id"],
            meta_features=list(design.ROLES),
            components=[
                {
                    k: result["final_components"][role][k]
                    for k in ("experiment_id", "sha256", "lineage")
                }
                for role in design.ROLES
            ],
            coefficients=payload["coefficient"],
            intercept=payload["intercept"],
            standardization=result["standardization"],
            training_population=trial["training_population"],
            fold_experiment_ids=result["fold_components"],
            r5_eligible=False,
            **r3.FLAGS,
        )
        registrations[str(result["horizon"])] = config | {"configuration_sha256": digest(config)}
    return dict(
        plan_id=pin,
        plan=plan,
        audits=_records(root, "oof_audit"),
        fit_reservations=len(_records(root, "oof_fit_started")),
        models=models,
        fold_scores=folds,
        results=results,
        trials=trials,
        predictions=rows,
        r5_registration="stacking_requires_a_separate_contract",
        offline_stacking=registrations,
        **r3.FLAGS,
    )
