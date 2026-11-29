"""Replay retained R8 evidence and run fixed chronological calibration diagnostics."""

import json
import os
import statistics
import time
import uuid
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import Sample, digest, timestamp
from donghak_stock_vision.models import autonomous_strategy as stability
from donghak_stock_vision.models import oof_research as vectors
from donghak_stock_vision.models import predictive_research as metrics
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.models import stacking_calibration as design
from donghak_stock_vision.models.experiment import Candidate, predict_candidate
from donghak_stock_vision.models.failure_feedback import evidence
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage.autonomous_research import DB, clock, private_root
from donghak_stock_vision.storage.failure_feedback_source import outcome_panels
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_checkpoint import verified_estimator
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.research_studies import _file_sha256

VERSION = "r9_stacking_calibration_v1"
PHASES = ("diagnosis", "calibration")
META = oof.META
BALANCED = Candidate(
    "r9_class_balanced", "linear", 1.0, {"solver": "lbfgs", "class_weight": "balanced"}
)
PLATT = Candidate("r9_platt", "linear", 1.0, {"solver": "lbfgs", "class_weight": None})
TIME_SECONDS = 600
WORKER_SECONDS = 60


def _frozen(request: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    root = Path(request["r8_root"])
    pins = Path(request["r8_pins"])
    private_root(root)
    path = root / "execution-bundle/manifest.json"
    require(
        _file_sha256(path) == read_pin(pins / "execution-bundle.pin"),
        "r9_r8_manifest_pin",
    )
    manifest = json.loads(path.read_text())
    report = root / "execution-report.json"
    require(
        manifest["version"] == "oof_execution_bundle_v1"
        and manifest["plan_id"] == read_pin(pins / "plan.pin")
        and _file_sha256(report) == manifest["execution_report_sha256"]
        and _file_sha256(root / DB) == manifest["database_sha256"],
        "r9_r8_source_pin",
    )
    retained = json.loads(report.read_text())
    plan = oof._plan(root, manifest["plan_id"])
    require(
        retained["plan"] == plan
        and plan["code"] == manifest["code"]
        and all(retained[k] is False for k in r3.FLAGS)
        and len(retained["results"]) == 2
        and manifest["checkpoints"]
        == {m["checkpoint"]: m["model_id"] for m in retained["models"].values()},
        "r9_r8_frozen_binding",
    )
    for item, sha256 in manifest["checkpoints"].items():
        p = root / item
        require(
            p.parent == root / "models" and p.resolve() == p and _file_sha256(p) == sha256,
            "r9_r8_checkpoint_sha",
        )
    return root, retained


def _by_horizon(frozen: dict[str, Any], h: int) -> dict[str, Any]:
    return next(v for v in frozen["results"].values() if v["horizon"] == h)


def _oof_panels(
    root: Path,
    frozen: dict[str, Any],
    h: int,
) -> tuple[dict[str, Any], list[tuple[list[Sample], list[dict[str, Any]]]]]:
    plan = frozen["plan"]
    data = oof._get(root, "oof_input", plan["inputs"][str(h)])
    originals = {vectors.key(s): s for s in map(Sample.from_dict, data["train"])}
    result = []
    for fold in plan["folds"][str(h)]:
        fold_id = digest(dict(plan_id=frozen["plan_id"], fold=fold))
        parts = {v["role"]: v for v in frozen["fold_scores"].values() if v["fold_id"] == fold_id}
        require(
            set(parts) == set(vectors.ROLES)
            and all(
                v["validation_population"] == fold["validation_population"] for v in parts.values()
            ),
            "r9_oof_role_coverage",
        )
        rows = parts["rf"]["rows"]
        samples = [originals[r["sample_id"]] for r in rows]
        require(vectors.population(samples) == fold["validation_population"], "r9_oof_population")
        for role in vectors.ROLES:
            values = parts[role]["rows"]
            require(
                all(
                    a["sample_id"] == b["sample_id"]
                    and a["label"] == b["label"]
                    and b["study_plan_id"] == frozen["plan_id"]
                    and b["purged"]
                    and b["embargo_verified"]
                    and timestamp(b["feature_availability_timestamp"])
                    <= timestamp(b["prediction_timestamp"])
                    and timestamp(b["nominal_prediction_cutoff"])
                    < timestamp(b["label_start_timestamp"])
                    for a, b in zip(rows, values, strict=True)
                ),
                "r9_oof_row_contract",
            )
        mapped = {
            role: {r["sample_id"]: r["probability"] for r in parts[role]["rows"]}
            for role in vectors.ROLES
        }
        aligned = vectors.vectors(samples, mapped)
        observations = [
            {
                k: r[k]
                for k in ("sample_id", "ticker", "input_date", "target_date", "label", "regimes")
            }
            for r in rows
        ]
        result.append((aligned, observations))
    return data, result


def register(request: dict[str, Any], root: Path, pins: Path) -> str:
    fields(request, "version r8_root r8_pins")
    require(request["version"] == "r9_stacking_calibration_request_v1", "r9_request_version")
    old, frozen = _frozen(request)
    require(
        old.parent == root.parent
        and old != root
        and all(p.is_absolute() and p.resolve() == p and not p.exists() for p in (root, pins))
        and not pins.is_relative_to(root)
        and not root.is_relative_to(pins),
        "r9_private_output",
    )
    data, stages = _oof_panels(old, frozen, 1)
    stage_roles = design.roles([rows for _, rows in stages], data["sessions"], 1)
    h5_data, h5_panels = _oof_panels(old, frozen, 5)
    h5_anchors = [evidence(rows)["nonoverlapping_calendar_anchors"] for _, rows in h5_panels]
    h5_upper_bound = len(h5_data["sessions"]) // (5 + 2)
    require(h5_upper_bound < 60, "r9_h5_role_feasibility_changed")
    plan = dict(
        version=VERSION,
        request=request,
        code=provenance(),
        registered_at=clock(),
        prior_plan_id=frozen["plan_id"],
        chronological_roles=stage_roles,
        stage_population=[vectors.population(samples) for samples, _ in stages],
        threshold_grid=list(design.THRESHOLDS),
        total_fit_ceiling=4,
        horizon5_state="BLOCKED_THREE_CHRONOLOGICAL_ROLES",
        horizon5_fold_anchors=h5_anchors,
        horizon5_max_disjoint_anchors=h5_upper_bound,
        max_seconds=TIME_SECONDS,
        worker_seconds=WORKER_SECONDS,
        **r3.FLAGS,
    )
    root.mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    pins.mkdir(mode=0o700)
    fd = os.open(root / DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    pin = oof._put(root, "r9_plan", plan)
    write_new(pins / "plan.pin", pin)
    return pin


def _plan(root: Path, pin: str) -> dict[str, Any]:
    private_root(root)
    plan = oof._get(root, "r9_plan", pin)
    require(
        plan["version"] == VERSION
        and plan["total_fit_ceiling"] == 4
        and plan["max_seconds"] == TIME_SECONDS
        and plan["worker_seconds"] == WORKER_SECONDS
        and plan["threshold_grid"] == list(design.THRESHOLDS)
        and all(plan[k] is False for k in r3.FLAGS),
        "r9_plan_binding",
    )
    return plan


def _vectors(samples: list[Sample], score_rows: list[dict[str, Any]]) -> list[Sample]:
    return vectors.vectors(
        samples,
        {role: {r["sample_id"]: r["scores"][role] for r in score_rows} for role in vectors.ROLES},
    )


def _scored(
    samples: list[Sample],
    rows: list[dict[str, Any]],
    extra: dict[str, list[float]],
) -> list[dict[str, Any]]:
    scores = {k: [s.values[i] for s in samples] for i, k in enumerate(vectors.ROLES)}
    scores["equal_weight"] = [(a + b) / 2 for a, b in zip(*scores.values(), strict=True)]
    return r3._scored(rows, scores | extra, 0.5)


def _prev_data(
    frozen: dict[str, Any],
) -> dict[int, tuple[list[Sample], list[dict[str, Any]]]]:
    source, origin = oof._source(frozen["plan"]["request"])
    require(_file_sha256(source / DB) == frozen["plan"]["source_sha256"], "r9_r3_source_pin")
    panels = outcome_panels(
        origin["sources"][1], "calibration", origin["development_tickers"], (1, 5)
    )
    data = {}
    for h, (samples, observations, _) in panels.items():
        result = _by_horizon(frozen, h)
        saved = frozen["predictions"][result["rows_id"]]["rows"]
        ids = [r["sample_id"] for r in observations]
        oof._retained_scores(
            [r | {"scores": {"model": r["scores"]["model"]}} for r in saved], observations, ids
        )
        require(
            [r["sample_id"] for r in saved] == ids
            and vectors.population(samples) == frozen["plan"]["development_populations"][str(h)],
            "r9_dev_population",
        )
        data[h] = (samples, saved)
    return data


def _classes(rows: list[dict[str, Any]]) -> dict[str, Any]:
    up = sum(r["label"] for r in rows)
    return dict(n=len(rows), up=up, down=len(rows) - up, up_rate=up / len(rows) if rows else None)


def _groups(rows: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        for key in [r["ticker"], r["input_date"][:7], *r["regimes"]]:
            groups.setdefault(key, []).append(r)
    return {name: _classes(part) for name, part in sorted(groups.items())}


def _measured(rows: list[dict[str, Any]], arm: str, threshold: float = 0.5) -> dict[str, Any]:
    value = metrics.summary(rows, arm, threshold=threshold)
    value["calibration"] = design.calibration(rows, arm)
    value["distribution"] = design.distribution([r["scores"][arm] for r in rows])
    return value


def _diagnose(root: Path, old: Path, frozen: dict[str, Any], data: dict[int, Any]) -> None:
    output = {}
    for h, (samples, saved) in data.items():
        spec = _by_horizon(frozen, h)
        trial = frozen["trials"][spec["trial_id"]]
        fitted = json.loads((old / trial["checkpoint"]).read_text())
        require(
            fitted["features"] == list(vectors.ROLES)
            and fitted["classes"] == [0, 1]
            and fitted["coefficient"] == spec["coefficients"]
            and fitted["intercept"] == spec["intercept"],
            "r9_original_meta_checkpoint",
        )
        diffs = {}
        for role in vectors.ROLES:
            final = spec["final_components"][role]
            artifact = verified_estimator(
                Path(final["checkpoint"]),
                final["sha256"],
                final["config"]["candidate"]["family"],
                final["versions"],
            )
            scores = r3._predict(final["config"], artifact, samples)
            diffs[role] = max(
                abs(p - r["scores"][role]) for p, r in zip(scores, saved, strict=True)
            )
        composed = predict_candidate(META, fitted, _vectors(samples, saved))
        diffs["stacking"] = max(
            abs(p - r["scores"]["model"]) for p, r in zip(composed, saved, strict=True)
        )
        require(max(diffs.values()) <= 1e-10, "r9_original_prediction_not_reproduced")
        inputs, panels = _oof_panels(old, frozen, h)
        in_sample = [
            _scored(v, r, {"model": predict_candidate(META, fitted, v)}) for v, r in panels
        ]
        pooled = [row for fold in in_sample for row in fold]
        priors = dict(
            base_training=_classes(inputs["observations"]),
            base_training_groups=_groups(inputs["observations"]),
            oof=_classes(pooled),
            oof_groups=_groups(pooled),
            folds=[_classes(f) for f in in_sample],
            development=_classes(saved),
            development_groups=_groups(saved),
            development_blocks={
                str(i + 1): _classes(
                    [r for r in saved if first <= r["input_date"] <= r["target_date"] <= last]
                )
                for i, (first, last) in enumerate(stability.BLOCKS)
            },
        )
        shift = {}
        for role in (*vectors.ROLES, "equal_weight", "model"):
            a = [r["scores"][role] for r in pooled]
            b = [r["scores"][role] for r in saved]
            shift[role] = dict(
                pooled=design.distribution(a),
                development=design.distribution(b),
                fold_distributions=[
                    design.distribution([r["scores"][role] for r in f]) for f in in_sample
                ],
                marginal=design.drift(a, b),
                conditional={
                    str(k): dict(
                        oof=design.distribution(
                            [r["scores"][role] for r in pooled if r["label"] == k]
                        ),
                        development=design.distribution(
                            [r["scores"][role] for r in saved if r["label"] == k]
                        ),
                        distance=design.drift(
                            [r["scores"][role] for r in pooled if r["label"] == k],
                            [r["scores"][role] for r in saved if r["label"] == k],
                        ),
                    )
                    for k in (0, 1)
                },
            )
        by_id = {vectors.key(s): s for s in map(Sample.from_dict, inputs["train"])}
        oof_samples = [by_id[r["sample_id"]] for r in pooled]
        features = {}
        for i, name in enumerate(trial["config"]["goal"]["features"]):
            a = [r.values[i] for r in oof_samples]
            b = [r.values[i] for r in samples]
            sd = statistics.pstdev(a)
            features[name] = dict(
                oof_mean=statistics.fmean(a),
                oof_std=sd,
                dev_mean=statistics.fmean(b),
                standardized_delta=(statistics.fmean(b) - statistics.fmean(a)) / sd if sd else None,
            )
        output[str(h)] = dict(
            replay_max_abs_difference=diffs,
            priors=priors,
            score_shift=shift,
            feature_shift=features,
            evidence_kind="retrospective_development_diagnostics",
            pooled_original_meta="in_sample_descriptive_only",
            original_model=fitted,
            base_failure=spec["failures"],
            folds=[
                dict(priors=_classes(f), groups=_groups(f), evidence=evidence(f)) for f in in_sample
            ],
            development_metrics={key: _measured(saved, key) for key in saved[0]["scores"]},
        )
    oof._put(root, "r9_diagnosis", output)


def _fit(
    root: Path,
    plan: dict[str, Any],
    pin: str,
    role: str,
    candidate: Candidate,
    samples: list[Sample],
    features: list[str],
) -> tuple[Any, dict[str, Any]]:
    identity = digest(dict(plan=pin, role=role, config=candidate.to_dict()))
    model, checkpoint = oof._fit(
        root,
        plan,
        identity,
        1,
        dict(candidate=candidate.to_dict(), features=features),
        samples,
        meta=True,
    )
    require(
        model["features"] == features and len(model["coefficient"]) == len(features),
        "r9_checkpoint_width",
    )
    return model, checkpoint


def _arm_scores(
    samples: list[Sample],
    chrono: Any,
    balanced: Any,
    platt: Any,
    fixed_platt: Any,
    priors: tuple[float, float],
) -> dict[str, list[float]]:
    raw = predict_candidate(META, chrono, samples)
    mean = [statistics.fmean(s.values) for s in samples]
    return dict(
        chrono_stack=raw,
        calibrated_stack=predict_candidate(PLATT, platt, design.transform(samples, raw)),
        prior_corrected=design.prior_adjust(raw, *priors),
        balanced_stack=predict_candidate(BALANCED, balanced, samples),
        calibrated_equal=predict_candidate(PLATT, fixed_platt, design.transform(samples, mean)),
    )


def _panel(
    rows: list[dict[str, Any]],
    arms: dict[str, list[float]],
    threshold: float | None,
    *,
    development: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    originals = {name: [row["scores"][name] for row in rows] for name in rows[0]["scores"]}
    original = {
        k: v for k, v in originals.items() if k in ("rf", "second", "best_single", "equal_weight")
    }
    if development:
        original["original_stack"] = originals["model"]
    scores = original | arms
    if threshold is not None:
        scores["threshold_adjusted"] = arms["chrono_stack"]
    facts = [
        {k: v for k, v in row.items() if k not in ("scores", "correct", "predictions")}
        for row in rows
    ]
    scored = r3._scored(facts, scores, 0.5)
    thresholds = {k: 0.5 for k in scores}
    if threshold is not None:
        thresholds["threshold_adjusted"] = threshold
        for row in scored:
            y = int(row["scores"]["threshold_adjusted"] >= threshold)
            row["predictions"]["threshold_adjusted"] = y
            row["correct"]["threshold_adjusted"] = y == row["label"]
    groups = sorted({r["ticker"] for r in scored})
    times = stability.BLOCKS
    if not development:
        days = sorted({r["input_date"] for r in scored})
        mid = len(days) // 2
        times = ((days[0], days[mid - 1]), (days[mid], max(r["target_date"] for r in scored)))
    summaries = {}
    staged = {}
    for name, t in thresholds.items():
        view = [r | {"scores": {"model": r["scores"][name]}} for r in scored]
        summary = _measured(scored, name, t)
        blocks = stability.partitions(
            view, [groups[::2], groups[1::2]], threshold=t, time_blocks=times
        )
        summaries[name] = summary
        staged[name] = dict(summary=summary, blocks=blocks)
    gates = {k: stability.stable(v, staged["rf"], 1) for k, v in staged.items()}
    compared = {
        f"{k}_vs_{ref}": {
            "recovered": sum(not r["correct"][ref] and r["correct"][k] for r in scored),
            "regressed": sum(r["correct"][ref] and not r["correct"][k] for r in scored),
        }
        for k in thresholds
        if k in arms or k == "threshold_adjusted"
        for ref in ("rf", "equal_weight", "chrono_stack")
    }
    return scored, dict(
        summaries=summaries,
        thresholds=thresholds,
        stability=gates,
        evidence=evidence(scored),
        paired=compared,
        population=digest([r["sample_id"] for r in scored]),
        blocks={k: v["blocks"] for k, v in staged.items()},
    )


def _study(root: Path, old: Path, frozen: dict[str, Any], plan: dict[str, Any], pin: str) -> None:
    inputs, panels = _oof_panels(old, frozen, 1)
    require(
        design.roles([r for _, r in panels], inputs["sessions"], 1) == plan["chronological_roles"]
        and [vectors.population(s) for s, _ in panels] == plan["stage_population"],
        "r9_role_population_changed",
    )
    (meta_train, meta_rows), (cal, cal_facts), (validation, val_facts) = panels
    chrono, chrono_artifact = _fit(root, plan, pin, "chrono", META, meta_train, list(vectors.ROLES))
    balanced, balanced_artifact = _fit(
        root, plan, pin, "balanced", BALANCED, meta_train, list(vectors.ROLES)
    )
    raw_cal = predict_candidate(META, chrono, cal)
    mean_cal = [statistics.fmean(s.values) for s in cal]
    platt, platt_artifact = _fit(
        root, plan, pin, "platt_stack", PLATT, design.transform(cal, raw_cal), ["logit_score"]
    )
    fixed_platt, fixed_artifact = _fit(
        root, plan, pin, "platt_equal", PLATT, design.transform(cal, mean_cal), ["logit_score"]
    )
    priors = (float(_classes(meta_rows)["up_rate"]), float(_classes(cal_facts)["up_rate"]))
    selection = design.threshold_selection(_scored(cal, cal_facts, {"model": raw_cal}))
    frozen_choices = dict(
        fit_ids=[
            a["identity"]
            for a in (chrono_artifact, balanced_artifact, platt_artifact, fixed_artifact)
        ],
        calibration_population=plan["stage_population"][1],
        selection=selection,
        prior_rates=list(priors),
        prior_exploratory=True,
        parameters=dict(chrono=chrono, balanced=balanced, platt=platt, fixed_platt=fixed_platt),
    )
    fit_scope = oof._put(root, "r9_locked_methods", frozen_choices)
    require(not oof._records(root, "r9_evaluation_started"), "r9_evaluation_already_consumed")
    oof._put(root, "r9_evaluation_started", dict(plan_id=pin, methods_id=fit_scope, at=clock()))

    validation_arms = _arm_scores(validation, chrono, balanced, platt, fixed_platt, priors)
    val_rows, val_metrics = _panel(
        _scored(validation, val_facts, {}),
        validation_arms,
        selection["selected"],
        development=False,
    )
    samples, saved = _prev_data(frozen)[1]
    dev_data = _vectors(samples, saved)
    dev_arms = _arm_scores(dev_data, chrono, balanced, platt, fixed_platt, priors)
    dev_rows, dev_metrics = _panel(saved, dev_arms, selection["selected"], development=True)
    rows_ids = {}
    for name, results in (("chronological", val_rows), ("development", dev_rows)):
        rows_ids[name] = oof._put(
            root, "r9_score_rows", dict(scope=name, rows=results, methods_id=fit_scope)
        )
    # Use the established development row/trial contract for the calibrated stack.
    checkpoint = platt_artifact
    study_id = digest(dict(plan=pin, role="calibrated_stack", models=frozen_choices["fit_ids"]))
    projected = [
        row
        | dict(
            scores=row["scores"] | {"model": row["scores"]["calibrated_stack"]},
            predictions=row["predictions"] | {"model": row["predictions"]["calibrated_stack"]},
            correct=row["correct"] | {"model": row["correct"]["calibrated_stack"]},
        )
        for row in dev_rows
    ]
    standard_rows = oof._put(
        root, "predictive_research_rows", dict(experiment_id=study_id, rows=projected)
    )
    trial_id = oof._put(
        root,
        "predictive_research_trial",
        dict(
            experiment_id=study_id,
            model_id=checkpoint["model_id"],
            state="completed",
            config=dict(
                candidate=PLATT.to_dict(),
                goal=research_v2.contract(1),
                mask="chronological_stack_logit",
            ),
            evaluation_population=frozen["plan"]["development_populations"]["1"],
            training_population=checkpoint["training_population"],
            rows_id=standard_rows,
            summary=dev_metrics["summaries"]["calibrated_stack"],
            baselines={
                k: v["metrics"]
                for k, v in dev_metrics["summaries"].items()
                if k != "calibrated_stack"
            },
            parent_experiment=_by_horizon(frozen, 1)["identity"],
            feedback_id=r3.FEEDBACK_ID,
            fit_seconds=checkpoint["fit_seconds"],
        ),
    )
    oof._put(
        root,
        "r9_result",
        dict(
            methods_id=fit_scope,
            rows_ids=rows_ids,
            chronological=val_metrics,
            development=dev_metrics,
            research_trial_id=trial_id,
            horizon5_state=plan["horizon5_state"],
            horizon5_reason="two_qualified_folds_cannot_supply_three_eligible_disjoint_roles",
            **r3.FLAGS,
        ),
    )


def worker(root: Path, pin: str, attempt: str) -> None:
    plan = _plan(root, pin)
    require(plan["code"] == provenance(), "r9_code_changed")
    start = oof._get(root, "r9_attempt", attempt)
    require(start["plan_id"] == pin and start["phase"] in PHASES, "r9_attempt_binding")
    old, frozen = _frozen(plan["request"])
    if start["phase"] == "diagnosis":
        require(not oof._records(root, "r9_diagnosis"), "r9_diagnosis_already_completed")
        _diagnose(root, old, frozen, _prev_data(frozen))
    else:
        require(len(oof._records(root, "r9_diagnosis")) == 1, "r9_no_diagnosis")
        _study(root, old, frozen, plan, pin)


def run(root: Path, pin: str) -> dict[str, Any]:
    from donghak_stock_vision.storage.autonomous_runner import launch

    plan = _plan(root, pin)
    require(plan["code"] == provenance(), "r9_code_changed")
    with lock(root, ".runner.lock"), lock(root.parent, ".autonomous-heavy-work.lock") as fd:
        began = time.monotonic()
        attempts = oof._records(root, "r9_attempt")
        audits = {a["attempt"]: a for a in oof._records(root, "r9_audit").values()}
        charged = sum(
            audits[k]["wall_seconds"] if k in audits else v["allocated_seconds"]
            for k, v in attempts.items()
        )
        for phase in PHASES:
            kind = "r9_diagnosis" if phase == "diagnosis" else "r9_result"
            if oof._records(root, kind):
                continue
            remaining = TIME_SECONDS - charged - (time.monotonic() - began)
            reason = resource_reason(root, probe()) if remaining > 0 else "r9_time_budget"
            if reason:
                return dict(state="BLOCKED", reason=reason, phase=phase)
            duration = min(remaining, WORKER_SECONDS)
            attempt = oof._put(
                root,
                "r9_attempt",
                dict(
                    plan_id=pin,
                    phase=phase,
                    started_at=clock(),
                    allocated_seconds=duration,
                    nonce=uuid.uuid4().hex,
                ),
            )
            audit = launch(
                root,
                pin,
                attempt,
                calibration_research=True,
                reservation_fd=fd,
                timeout_seconds=duration,
            )
            oof._put(root, "r9_audit", audit | dict(attempt=attempt, phase=phase))
            if audit["reason"] or audit["returncode"]:
                return dict(
                    state="BLOCKED",
                    reason=audit["reason"] or "r9_worker_failed",
                    attempt=attempt,
                    phase=phase,
                )
    return dict(state="COMPLETE", horizon5=plan["horizon5_state"])


def report(root: Path, pin: str) -> dict[str, Any]:
    plan = _plan(root, pin)
    models = oof._records(root, "oof_checkpoint")
    for model in models.values():
        path = root / model["checkpoint"]
        require(
            path.parent == root / "models" and _file_sha256(path) == model["model_id"],
            "r9_checkpoint_sha",
        )
    return dict(
        plan_id=pin,
        plan=plan,
        diagnostics=oof._records(root, "r9_diagnosis"),
        results=oof._records(root, "r9_result"),
        methods=oof._records(root, "r9_locked_methods"),
        audits=oof._records(root, "r9_audit"),
        models=models,
        fit_reservations=len(oof._records(root, "oof_fit_started")),
        scores=oof._records(root, "r9_score_rows"),
        **r3.FLAGS,
    )
