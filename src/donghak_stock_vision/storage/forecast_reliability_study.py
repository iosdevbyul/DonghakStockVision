"""Registered R11.2 research on existing approved OHLCV and prediction journals."""

import os
import statistics as st
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import Sample, timestamp
from donghak_stock_vision.models import forecast_reliability as policy
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.models.evaluation_evidence import MINIMUM_ANCHORS
from donghak_stock_vision.models.failure_feedback import prior_offset
from donghak_stock_vision.models.linear import sigmoid
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.models.stacking_calibration import logit
from donghak_stock_vision.storage import forecast_reliability_fit as fitting
from donghak_stock_vision.storage import forecast_reliability_source as source
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.adaptive_research_fitting import _paired_prices
from donghak_stock_vision.storage.autonomous_research import DB, clock, private_root
from donghak_stock_vision.storage.krx_backfill import write_new
from donghak_stock_vision.storage.price_pattern_study import _verify_archive
from donghak_stock_vision.storage.research_resources import lock
from donghak_stock_vision.storage.research_studies import _file_sha256

VERSION = "r11_2_forecast_reliability_v1"
WORKER_SECONDS = 240
FIT_CEILING = 25
METHODS = (
    *source.BASELINES,
    "majority",
    "single_equal",
    *policy.WEIGHTS,
    "same_trend",
    *fitting.CLASSES,
    "support_shrink",
    "inner_intercept",
    "return_blend",
)
CATALOG = dict(
    windows=[5, 10, 20, 60],
    feature_groups={k: list(v) for k, v in policy.NAMES.items()},
    fixed_k=policy.FIXED_K,
    max_k=policy.SEARCH_K,
    min_neighbors=policy.MIN_SUPPORT,
    weighting=list(policy.WEIGHTS),
    adaptive_radius_in_scale=1.25,
    adaptive_recency_half_life_days=180,
    logistic=dict(c=1, solver="lbfgs", train_cohorts=[16, 24]),
    inner_fit_fraction=0.65,
    calibration="binary_intercept_with_fixed_slope_from_purged_inner_panel",
    support_shrink_strength=8,
    blend_return_share=0.25,
    returns=dict(ridge=dict(alpha=10.0), huber=dict(alpha=0.01, epsilon=1.35, max_iter=350)),
    followup="huber_after_at_least_30_large_moves_and_higher_ridge_tail_mae",
    threshold=0.5,
    interval_quantiles=[0.1, 0.5, 0.9],
)


def register(request: dict[str, Any], root: Path, pins: Path) -> str:
    fields(request, "version parent_root parent_pin")
    require(request["version"] == VERSION, "forecast_request_version")
    parent = Path(request["parent_root"])
    prior, _ = source.restore(parent, Path(request["parent_pin"]))
    _, _, origin = source.context(prior)
    require(
        root.parent == parent.parent
        and all(p.is_absolute() and p.resolve() == p and not p.exists() for p in (root, pins))
        and not root.is_relative_to(pins)
        and not pins.is_relative_to(root),
        "forecast_output_scope",
    )
    plan = dict(
        version=VERSION,
        request=request,
        registered_at=clock(),
        code=provenance(),
        source_sha256=dict(prior["source_sha256"])
        | {str(parent / DB): _file_sha256(parent / DB)}
        | {str(Path(x["root"]) / DB): x["database_sha256"] for x in origin["sources"]},
        source_identity=[
            {k: x[k] for k in ("source_pin", "dataset_id", "plan_pin")} for x in origin["sources"]
        ],
        r8_plan=prior["r8_plan"],
        catalog=CATALOG,
        worker_seconds=WORKER_SECONDS,
        total_fit_ceiling=FIT_CEILING,
        purpose="exposed_historical_direction_and_all_return",
        **r3.FLAGS,
    )
    root.mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    pins.mkdir(mode=0o700)
    fd = os.open(root / DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    pin = oof._put(root, "forecast_plan", plan)
    write_new(pins / "plan.pin", pin)
    return pin


def checked(root: Path, pin: str, *, archive: Path | None = None) -> dict[str, Any]:
    private_root(root)
    pl = oof._get(root, "forecast_plan", pin)
    require(
        pl["version"] == VERSION
        and pl["catalog"] == CATALOG
        and pl["worker_seconds"] == WORKER_SECONDS
        and pl["total_fit_ceiling"] == FIT_CEILING
        and all(pl[k] is False for k in r3.FLAGS)
        and all(_file_sha256(Path(p)) == v for p, v in pl["source_sha256"].items()),
        "forecast_plan_or_source_changed",
    )
    if archive is None:
        require(pl["code"] == provenance(), "forecast_execution_code_changed")
    else:
        _verify_archive(archive, pl)
    return pl | {"pin": pin}


def _ranges(
    train: list[Sample],
    sessions: list[str],
    h: int,
) -> tuple[list[Sample], list[Sample]]:
    split = policy.split_dates([s.trading_date.isoformat() for s in train], sessions, h)
    if not split:
        return [], []
    end, start = split
    early = [s for s in train if s.label_end and s.label_end.isoformat() < end]
    cal = [s for s in train if s.trading_date.isoformat() >= start]
    require(
        not set(map(fitting.key, early)) & set(map(fitting.key, cal)), "forecast_inner_disjoint"
    )
    return early, cal


def _direction(
    record: dict[str, Any],
    s: Sample,
    analogs: dict[str, Any],
    models: dict[str, dict[tuple[str, str], float]],
    prior: float,
    bias: float | None,
    ridge: dict[tuple[str, str], dict[str, float]],
) -> dict[str, Any]:
    score = {m: record["scores"][m] for m in source.BASELINES}
    direct = {m: record["direct"].get(m, True) for m in source.BASELINES}
    score["majority"] = float(record["scores"]["prior"] >= 0.5)
    direct["majority"] = True
    exponential = analogs["exponential"]
    for m, a in analogs.items():
        score[m] = a["conditional"] if a else score["rf"]
        direct[m] = bool(a)
    for m, values in models.items():
        val = values.get(fitting.key(s))
        score[m] = score["rf"] if val is None else val
        direct[m] = val is not None
    key = fitting.key(s)
    value = score["exponential"]
    score["support_shrink"] = (
        prior + (value - prior) * exponential["effective"] / (exponential["effective"] + 8)
        if exponential
        else score["rf"]
    )
    direct["support_shrink"] = bool(exponential)
    score["inner_intercept"] = (
        sigmoid(logit(value) + bias) if exponential and bias is not None else score["rf"]
    )
    direct["inner_intercept"] = bool(exponential and bias is not None)
    score["return_blend"] = (
        0.75 * value + 0.25 * sigmoid(ridge[key]["mean"] / 0.01)
        if exponential and key in ridge
        else score["rf"]
    )
    direct["return_blend"] = bool(exponential and key in ridge)
    return {
        k: v
        for k, v in record.items()
        if k
        in (
            "sample_id",
            "ticker",
            "input_date",
            "reference_date",
            "target_date",
            "reference_price",
            "actual_price",
            "actual_return",
            "label",
            "motif",
            "regimes",
        )
    } | dict(
        scores=score,
        direct=direct,
        effective=exponential["effective"] if exponential else None,
        distance=exponential["distance"] if exponential else None,
        disagreement=abs(value - score["multi24"]) if exponential and direct["multi24"] else None,
        market_trend=score["same_trend"] if direct["same_trend"] else None,
        correct={m: int(p >= 0.5) == s.label for m, p in score.items()},
    )


def _panel(
    root: Path,
    plan: dict[str, Any],
    h: int,
    spec: dict[str, Any],
    base: list[Sample],
    prior_rows: list[dict[str, Any]],
    wide: list[Sample],
    outcomes: dict[str, float],
    layout: fitting.Features,
    sessions: list[str],
    cohort: set[str],
) -> tuple[dict[str, Any], tuple[list[Sample], list[Sample], list[Sample]]]:
    i = spec["fold"]
    train24 = [s for s in wide if source.admissible(s, spec)]
    train16 = [s for s in train24 if s.ticker in cohort]
    valid = [
        s
        for s in wide
        if s.ticker in cohort
        and s.label_end
        and spec["start"] <= s.trading_date.isoformat()
        and s.label_end.isoformat() <= spec["end"]
    ]
    valid_by = {design.key(s): s for s in valid}
    require(
        {design.key(s) for s in base} == {design.key(s) for s in valid if s.label is not None}
        and len(valid) == len(valid_by),
        "forecast_neutral_reconstruction_binding",
    )
    early, inner = _ranges(train24, sessions, h)
    rank_models = {
        m: fitting.classification(
            root, plan, h, i, m, train24 if m == "multi24" else train16, base, layout
        )
        for m in fitting.CLASSES
    }
    plain = fitting.library(train24, layout, outcomes, "single")
    nested_library = fitting.library(early, layout, outcomes, "multi")
    layered = fitting.library(train24, layout, outcomes, "multi")
    query = {
        q: {a.sample_id: a for a in fitting.library(valid, layout, {}, q)}
        for q in ("single", "multi")
    }
    scale = fitting.distance_scale(nested_library or layered, plan["registered_at"])
    windows = {
        "single": fitting.distances(plain, list(query["single"].values()), plan["registered_at"]),
        "multi": fitting.distances(layered, list(query["multi"].values()), plan["registered_at"]),
        "trend": fitting.distances(
            layered, list(query["multi"].values()), plan["registered_at"], trend=True
        ),
    }
    dictionaries = {
        k: {a.sample_id: a for a in v} for k, v in (("single", plain), ("multi", layered))
    }
    inside = {a.sample_id: a for a in nested_library}
    inner_points = fitting.library([s for s in inner if s.label is not None], layout, {}, "multi")
    matches = fitting.distances(nested_library, inner_points, plan["registered_at"])
    calibration = []
    for q in inner_points:
        a = policy.summarize(
            matches[q.sample_id], inside, q.sample.trading_date, "exponential", scale
        )
        if a:
            calibration.append((int(q.sample.label == 1), a["conditional"]))
    bias = None
    if (
        len(calibration) >= 100
        and min(sum(y == label for y, _ in calibration) for label in (0, 1)) >= 20
    ):
        bias = prior_offset([y for y, _ in calibration], [p for _, p in calibration])
        oof._put(
            root,
            "forecast_calibration",
            dict(
                plan=plan["pin"],
                horizon=h,
                fold=i,
                offset=bias,
                n=len(calibration),
                fit_population=design.population(early),
                calibration_population=design.population(inner),
            ),
        )
    ridge = fitting.regression(root, plan, h, i, "ridge", early, inner, valid, layout, outcomes)
    expected = fitting.mean_return([outcomes[design.key(s)] for s in train24])
    conditional_prior = st.fmean(s.label == 1 for s in train24 if s.label is not None)
    original = {r["sample_id"]: r for r in prior_rows}
    directional, magnitude = [], []
    for sid, s in valid_by.items():
        analogs = {
            m: policy.summarize(
                windows["multi"].get(sid), dictionaries["multi"], s.trading_date, m, scale
            )
            for m in policy.WEIGHTS
        }
        analogs["single_equal"] = policy.summarize(
            windows["single"].get(sid), dictionaries["single"], s.trading_date, "equal", scale
        )
        analogs["same_trend"] = policy.summarize(
            windows["trend"].get(sid), dictionaries["multi"], s.trading_date, "exponential", scale
        )
        if sid in original:
            require(
                s.label_available_at is not None
                and timestamp(plan["registered_at"]) >= s.label_available_at,
                "forecast_eval_availability",
            )
            directional.append(
                _direction(original[sid], s, analogs, rank_models, conditional_prior, bias, ridge)
            )
        a = analogs["exponential"]
        own = ridge.get(fitting.key(s))
        magnitude.append(
            dict(
                sample_id=sid,
                ticker=s.ticker,
                input_date=s.trading_date.isoformat(),
                target_date=s.label_end.isoformat() if s.label_end else None,
                actual_return=outcomes[sid],
                label=s.label,
                direct=dict(return_mean=True, return_analog=bool(a), ridge=bool(own)),
                returns=dict(
                    return_mean=expected, return_analog=a or expected, ridge=own or expected
                ),
            )
        )
    return dict(
        fold=i,
        spec=spec,
        direction=directional,
        full_returns=magnitude,
        training_16=len(train16),
        training_24=len(train24),
        eligible_single_24=len(plain),
        eligible_multi_24=len(layered),
        inner_train=len(early),
        inner_cal=len(inner),
        inner_first=min((s.trading_date.isoformat() for s in inner), default=None),
        inner_train_final_outcome=max(
            (s.label_end.isoformat() for s in early if s.label_end), default=None
        ),
        calibrator=bias,
        calibration_predictions=len(calibration),
        distance_scale=scale,
    ), (early, inner, valid)


def _study(
    root: Path,
    plan: dict[str, Any],
    h: int,
    old: Path,
    frozen: dict[str, Any],
    reference: dict[str, Any],
    snapshots: list[dict[str, Any]],
    caches: list[dict[str, Any]],
    sessions: list[str],
    layout: fitting.Features,
    parent_lineage: dict[str, Any],
) -> None:
    all_samples, outcomes = [], {}
    for snap, cache in zip(snapshots, caches, strict=True):
        samples, values, _ = research_v2.build(snap, h, feature_cache=cache, include_neutral=True)
        all_samples.extend(samples)
        outcomes.update(values)
    raw, panels = r9._oof_panels(old, frozen, h)
    original = list(map(Sample.from_dict, raw["train"]))
    cohort = set(snapshots[0]["rows"])
    require(
        set(map(design.key, original))
        == {design.key(s) for s in all_samples if s.ticker in cohort and s.label is not None},
        "forecast_retained_training_population",
    )
    archived = {x["sample_id"]: x for x in raw["observations"]}
    require(
        all(outcomes[k] == v["actual_return"] for k, v in archived.items()),
        "forecast_actual_returns_binding",
    )
    folds = design.folds(sessions, original, h)
    require([v for v, _, _ in folds] == frozen["plan"]["folds"][str(h)], "forecast_outer_fold_pin")
    reports, populations = [], []
    for i, (spec, _, test) in enumerate(folds):
        vectors, rows = panels[i]
        comparison = _paired_prices(r9._scored(vectors, rows, {}), test, archived)
        baseline = reference["folds"][i]["rows"]
        source.assert_fold(baseline, comparison)
        panel, split_population = _panel(
            root, plan, h, spec, test, baseline, all_samples, outcomes, layout, sessions, cohort
        )
        reports.append(panel)
        populations.append(split_population)
    served = [r for f in reports for r in f["full_returns"] if r["direct"]["ridge"]]
    tail = [r for r in served if abs(r["actual_return"]) >= 0.02]
    body = [r for r in served if abs(r["actual_return"]) < 0.02]
    require(len(tail) >= 30 and bool(body), "forecast_followup_insufficient_failure_rows")

    def mae(rows: list[dict[str, Any]]) -> float:
        return st.fmean(abs(r["actual_return"] - r["returns"]["ridge"]["mean"]) for r in rows)

    tail_mae, body_mae = mae(tail), mae(body)
    require(tail_mae > body_mae, "forecast_preregistered_tail_trigger_unmet")
    diagnosis = oof._put(
        root,
        "forecast_diagnosis",
        dict(
            plan=plan["pin"],
            horizon=h,
            tail=len(tail),
            body=len(body),
            tail_mae=tail_mae,
            body_mae=body_mae,
            exposure="all_initial_development_folds",
            candidate="huber",
            populations=[f["spec"]["validation_population"] for f in reports],
        ),
    )
    performed = 0
    for panel, (early, cal, valid) in zip(reports, populations, strict=True):
        follow = fitting.regression(
            root, plan, h, panel["fold"], "huber", early, cal, valid, layout, outcomes
        )
        performed += bool(follow)
        for row in panel["full_returns"]:
            value = follow.get((row["ticker"], row["input_date"]))
            row["direct"]["huber"] = value is not None
            row["returns"]["huber"] = value or row["returns"]["return_mean"]
    require(performed > 0, "forecast_followup_missing")
    oof._put(
        root,
        "forecast_result",
        dict(
            plan=plan["pin"],
            horizon=h,
            folds=reports,
            diagnosis=diagnosis,
            parent_result=reference["result_id"],
            lineage=parent_lineage,
            archive_returns=len(all_samples),
            archive_neutral=sum(s.label is None for s in all_samples),
            **r3.FLAGS,
        ),
    )


def worker(root: Path, pin: str, attempt: str) -> None:
    pl = checked(root, pin)
    require(
        oof._get(root, "forecast_attempt", attempt)["plan"] == pin
        and not oof._records(root, "forecast_result"),
        "forecast_attempt_binding",
    )
    request = pl["request"]
    prior, references = source.restore(Path(request["parent_root"]), Path(request["parent_pin"]))
    old, frozen, origin = source.context(prior)
    a, b, sessions, layout, summary = source.prepare(origin, pl["registered_at"])
    require(
        len(sessions) // 21 < MINIMUM_ANCHORS and "20" not in frozen["plan"]["folds"],
        "forecast_h20_requires_separate_plan",
    )
    oof._put(
        root, "forecast_inventory", summary | dict(plan=pin, h20_upper_bound=len(sessions) // 21)
    )
    for h in (1, 5):
        _study(
            root,
            pl,
            h,
            old,
            frozen,
            references[h],
            a,
            b,
            sessions,
            layout,
            dict(
                r8_plan=frozen["plan_id"],
                r11_1_plan=references[h]["plan"],
                references=references[h]["references"],
            ),
        )
    checked(root, pin)


def run(root: Path, pin: str) -> dict[str, Any]:
    from donghak_stock_vision.storage.autonomous_runner import launch

    checked(root, pin)
    with lock(root, ".runner.lock"), lock(root.parent, ".autonomous-heavy-work.lock") as fd:
        with lock(root, ".worker.lock"):
            pass
        require(not oof._records(root, "forecast_attempt"), "forecast_no_duplicate_attempt")
        attempt = oof._put(root, "forecast_attempt", dict(plan=pin, started_at=clock()))
        try:
            audit = launch(
                root,
                pin,
                attempt,
                forecast_reliability=True,
                reservation_fd=fd,
                timeout_seconds=WORKER_SECONDS,
            )
        except Exception as error:
            reason = str(error)
            audit = dict(
                returncode=None,
                reason=reason if reason.isidentifier() else type(error).__name__,
                compute_reservation=dict(release_confirmed=False),
            )
        oof._put(root, "forecast_audit", audit | dict(attempt=attempt, at=clock()))
    return report(root, pin)


def report(root: Path, pin: str, *, archive: Path | None = None) -> dict[str, Any]:
    from donghak_stock_vision.storage.forecast_reliability_report import read

    return read(root, checked(root, pin, archive=archive), METHODS) | {
        "reporting_code": provenance()
    }
