"""R11.3 fits on the authorized training owners with fixed historical evaluation."""

import os
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import Sample, timestamp
from donghak_stock_vision.models import forecast_reliability as forecast
from donghak_stock_vision.models import historical_scale as policy
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.models.evaluation_evidence import MINIMUM_ANCHORS
from donghak_stock_vision.models.failure_feedback import readout
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import forecast_reliability_fit as fitting
from donghak_stock_vision.storage import forecast_reliability_source as source
from donghak_stock_vision.storage import forecast_reliability_study as parent_study
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.adaptive_research_fitting import _paired_prices
from donghak_stock_vision.storage.autonomous_research import DB, clock, private_root
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.price_pattern_sources import _models
from donghak_stock_vision.storage.price_pattern_study import _verify_archive
from donghak_stock_vision.storage.research_resources import lock
from donghak_stock_vision.storage.research_studies import _file_sha256

VERSION = "r11_3_authorized_historical_scale_v1"
FIT_CEILING = 60
WORKER_SECONDS = 240
CATALOG: dict[str, Any] = dict(
    training_ticker_counts=[24, 32],
    evaluation_tickers=16,
    ticker_holdout=4,
    fixed_windows=list(policy.WINDOWS),
    window_rule="observed_days_before_outer_training_cutoff",
    fits=dict(c=1.0, solver="lbfgs", class_weight=None, balanced_followup="balanced"),
    returns=parent_study.CATALOG["returns"],
    analog_k=12,
    analog_weights="equal",
    peer_universe=32,
    pooled_prior_weight=40,
    threshold=0.5,
    followup="either_class_recall_below_0.5_or_paired_balanced_accuracy_below_24",
    individual_fit_limit=2,
    label_scope="original_retained_binary_and_reconstructed_neutral",
    evidence_scope="exposed_retrospective_no_new_dates",
)


def _parent(request: dict[str, Any]) -> tuple[dict[str, Any], dict[int, dict[str, Any]]]:
    root = Path(request["parent_root"])
    pinned = read_pin(Path(request["parent_pin"]))
    plan = parent_study.checked(root, pinned, archive=Path(request["parent_archive"]))
    audit = list(oof._records(root, "forecast_audit").values())
    models = list(oof._records(root, "oof_checkpoint").values())
    records = oof._records(root, "forecast_result")
    results = {v["horizon"]: v | dict(result_id=k) for k, v in records.items()}
    require(
        len(results) == len(records) == 2
        and set(results) == {1, 5}
        and len(models) == 15
        and len(audit) == 1
        and audit[0]["returncode"] == 0
        and not audit[0]["reason"]
        and audit[0]["compute_reservation"]["release_confirmed"]
        and all(
            v["plan"] == pinned and all(v[k] is False for k in r3.FLAGS) for v in results.values()
        ),
        "historical_scale_parent_binding",
    )
    _models(root, models)
    return plan, results


def register(request: dict[str, Any], root: Path, pins: Path) -> str:
    fields(request, "version parent_root parent_pin parent_archive")
    require(request["version"] == VERSION, "historical_scale_request_version")
    prior, _ = _parent(request)
    parent = Path(request["parent_root"])
    require(
        root.parent == parent.parent
        and all(p.is_absolute() and p.resolve() == p and not p.exists() for p in (root, pins))
        and not root.is_relative_to(pins)
        and not pins.is_relative_to(root),
        "historical_scale_output_scope",
    )
    plan = dict(
        version=VERSION,
        request=request,
        registered_at=clock(),
        code=provenance(),
        source_sha256=dict(prior["source_sha256"]) | {str(parent / DB): _file_sha256(parent / DB)},
        source_identity=prior["source_identity"],
        r8_plan=prior["r8_plan"],
        catalog=CATALOG,
        total_fit_ceiling=FIT_CEILING,
        worker_seconds=WORKER_SECONDS,
        **r3.FLAGS,
    )
    root.mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    pins.mkdir(mode=0o700)
    fd = os.open(root / DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    pin = oof._put(root, "historical_scale_plan", plan)
    write_new(pins / "plan.pin", pin)
    return pin


def checked(root: Path, pin: str, *, archive: Path | None = None) -> dict[str, Any]:
    private_root(root)
    plan = oof._get(root, "historical_scale_plan", pin)
    require(
        plan["version"] == VERSION
        and plan["catalog"] == CATALOG
        and plan["total_fit_ceiling"] == FIT_CEILING
        and plan["worker_seconds"] == WORKER_SECONDS
        and all(plan[k] is False for k in r3.FLAGS)
        and all(_file_sha256(Path(k)) == v for k, v in plan["source_sha256"].items()),
        "historical_scale_plan_or_source_changed",
    )
    if archive is None:
        require(plan["code"] == provenance(), "historical_scale_code_binding")
    else:
        _verify_archive(archive, plan)
    return plan | {"pin": pin}


def _analog(
    train: dict[str, list[Sample]],
    valid: list[Sample],
    layout: fitting.Features,
    returns: dict[str, float],
    registered: str,
) -> dict[str, dict[str, Any]]:
    queries = fitting.library(valid, layout, {}, "single")
    merged = {}
    for name, samples in train.items():
        candidates = fitting.library(samples, layout, returns, "single")
        raw = fitting.distances(candidates, queries, registered, same_ticker=name == "analog_same")
        library = {a.sample_id: a for a in candidates}
        data = {}
        for q in queries:
            match = raw[q.sample_id]
            value = forecast.summarize(match, library, q.sample.trading_date, "equal", 1.0)
            if value is not None:
                assert match is not None
                selected = [library[x] for x in match["ids"][: forecast.FIXED_K]]
                data[q.sample_id] = value | dict(
                    matched_tickers=len({a.sample.ticker for a in selected}),
                    matched_dates=len({a.sample.trading_date for a in selected}),
                )
        merged[name] = data
    return merged


def _return_fit(
    root: Path,
    plan: dict[str, Any],
    h: int,
    i: int,
    name: str,
    train: list[Sample],
    valid: list[Sample],
    layout: fitting.Features,
    returns: dict[str, float],
    sessions: list[str],
) -> dict[tuple[str, str], dict[str, float]]:
    early, cal = parent_study._ranges(train, sessions, h)
    model = "ridge" if name.startswith("ridge") else "huber"
    return fitting.regression(
        root, plan, h, i, model, early, cal, valid, layout, returns, variant=name
    )


def _point(baseline: dict[str, float], estimate: float) -> dict[str, float]:
    return baseline | {"mean": estimate}


def _initial(
    root: Path,
    plan: dict[str, Any],
    h: int,
    spec: dict[str, Any],
    train: list[Sample],
    valid: list[Sample],
    old: dict[str, Any],
    layout: fitting.Features,
    returns: dict[str, float],
    sessions: list[str],
    roster: dict[str, list[str]],
) -> dict[str, Any]:
    i = spec["fold"]
    held = set(roster["holdout"])
    by16 = set(roster["16"])
    by24 = set(roster["24"])
    tr16 = [s for s in train if s.ticker in by16]
    tr24 = [s for s in train if s.ticker in by24]
    members = {
        "original24": tr24,
        "expanded32": train,
        "heldout": policy.split_tickers(train, held),
    }
    members.update(
        {
            f"short{n}": policy.last_sessions(train, sessions, spec["training_end_exclusive"], n)
            for n in policy.WINDOWS
        }
    )
    require(not held & {s.ticker for s in members["heldout"]}, "historical_scale_heldout_labels")
    binary = [s for s in valid if s.label is not None]
    targets = {q: [s for s in binary if q != "heldout" or s.ticker in held] for q in members}
    feature_rows = {k for k, v in layout.items() if "multi" in v}
    projected = {m: policy.eligible_training(rows, feature_rows) for m, rows in members.items()}
    scores: dict[str, dict[tuple[str, str], float]] = {}
    fit_alias = {}
    # Identical date windows use the already fitted full-scope predictions.
    for name, pop in members.items():
        if name.startswith("short") and projected[name] == projected["expanded32"]:
            scores[name] = scores["expanded32"]
            fit_alias[name] = "expanded32"
        else:
            scores[name] = fitting.classification(
                root, plan, h, i, name, pop, targets[name], layout
            )
    adjusted = policy.pooled_priors(train)
    scores["pooled"] = {
        k: policy.pooled_score(v, adjusted[k[0]])
        for k, v in scores["expanded32"].items()
        if k[0] in adjusted
    }
    scores["individual"] = {}
    tested_individual = 0
    eligible_individual = 0
    for t in roster["16"]:
        rows = [
            s
            for s in train
            if s.ticker == t and s.label is not None and "multi" in layout.get(fitting.key(s), {})
        ]
        stats = policy.scope(rows)
        if stats["labels"] >= 200 and stats["sessions"] >= 40 and stats["nonoverlap"] >= 20:
            eligible_individual += 1
            if tested_individual < CATALOG["individual_fit_limit"]:
                outcome = fitting.classification(
                    root,
                    plan,
                    h,
                    i,
                    f"individual_{t}",
                    rows,
                    [s for s in binary if s.ticker == t],
                    layout,
                )
                tested_individual += bool(outcome)
                scores["individual"].update(outcome)
    analog = _analog(
        dict(analog_same=tr16, analog16=tr16, analog24=tr24, analog32=train),
        valid,
        layout,
        returns,
        plan["registered_at"],
    )
    regression = {
        m: _return_fit(
            root,
            plan,
            h,
            i,
            m,
            tr24 if m.endswith("24") else train,
            valid,
            layout,
            returns,
            sessions,
        )
        for m in policy.REGRESSORS
    }
    v24 = fitting.mean_return([returns[design.key(x)] for x in tr24])
    v32 = fitting.mean_return([returns[design.key(x)] for x in train])
    nr = {
        "zero": _point(v32, 0.0),
        "train_mean24": v24,
        "train_median24": _point(v24, v24["median"]),
        "train_mean32": v32,
        "train_median32": _point(v32, v32["median"]),
    }
    stored = {r["sample_id"]: r for r in old["direction"]}
    prior_returns = {r["sample_id"]: r for r in old["full_returns"]}
    direction, all_returns = [], []
    for s in valid:
        sid = design.key(s)
        key = fitting.key(s)
        real = returns[sid]
        require(
            sid in prior_returns
            and prior_returns[sid]["actual_return"] == real
            and prior_returns[sid]["label"] == s.label,
            "historical_scale_return_join",
        )
        ret = nr.copy()
        applied = dict.fromkeys(nr, True)
        for m in policy.ANALOGS:
            val = analog[m].get(sid)
            ret[m] = val or v32
            applied[m] = val is not None
        for m in policy.REGRESSORS:
            val = regression[m].get(key)
            ret[m] = val or (v24 if m.endswith("24") else v32)
            applied[m] = val is not None
        all_returns.append(
            dict(
                sample_id=sid,
                ticker=s.ticker,
                input_date=key[1],
                actual_return=real,
                label=s.label,
                direct=applied,
                returns=ret,
            )
        )
        if s.label is None:
            continue
        old_row = stored[sid]
        probs = {m: old_row["scores"][m] for m in policy.DIRECTION_REFERENCES}
        direct = {m: old_row["direct"][m] for m in policy.DIRECTION_REFERENCES}
        for m, forecasts in scores.items():
            val = forecasts.get(key)
            probs[m] = probs["rf"] if val is None else val
            direct[m] = val is not None
        for m in policy.ANALOGS:
            val = analog[m].get(sid)
            probs[m] = val["conditional"] if val else probs["rf"]
            direct[m] = val is not None
        direction.append(
            {k: v for k, v in old_row.items() if k not in ("scores", "direct", "correct")}
            | dict(
                scores=probs,
                direct=direct,
                correct={k: int(v >= 0.5) == s.label for k, v in probs.items()},
                is_heldout=s.ticker in held,
            )
        )
    require(
        len(direction) == len(stored) and len(all_returns) == len(prior_returns),
        "historical_scale_fold_length",
    )
    return dict(
        fold=i,
        spec=spec,
        direction=direction,
        full_returns=all_returns,
        scope={m: policy.scope(rows) for m, rows in projected.items()},
        eligible_individual=eligible_individual,
        trained_individual=tested_individual,
        fit_alias=fit_alias,
        return_train24=policy.scope(tr24),
        return_train32=policy.scope(train),
    )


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
    roster: dict[str, list[str]],
) -> None:
    wide, returns = [], {}
    for snap, cache in zip(snapshots, caches, strict=True):
        samples, outcomes, _ = research_v2.build(snap, h, feature_cache=cache, include_neutral=True)
        wide.extend(samples)
        returns.update(outcomes)
    observed, panels = r9._oof_panels(old, frozen, h)
    frozen_train = list(map(Sample.from_dict, observed["train"]))
    facts = {x["sample_id"]: x for x in observed["observations"]}
    base = set(roster["16"])
    require(
        set(map(design.key, frozen_train))
        == {design.key(x) for x in wide if x.ticker in base and x.label is not None}
        and all(returns[k] == v["actual_return"] for k, v in facts.items()),
        "historical_scale_outcomes_binding",
    )
    specs = design.folds(sessions, frozen_train, h)
    require(
        [s for s, _, _ in specs] == frozen["plan"]["folds"][str(h)], "historical_scale_same_folds"
    )
    folds = []
    populations = []
    for i, (spec, _, binary) in enumerate(specs):
        v, obs = panels[i]
        canonical = _paired_prices(r9._scored(v, obs, {}), binary, facts)
        retained = reference["folds"][i]
        saved = {r["sample_id"]: r for r in retained["direction"]}
        source.assert_fold([saved[r["sample_id"]] for r in canonical], canonical)
        valid = [
            s
            for s in wide
            if s.ticker in base
            and s.label_end
            and spec["start"] <= s.trading_date.isoformat()
            and s.label_end.isoformat() <= spec["end"]
        ]
        train = [s for s in wide if source.admissible(s, spec)]
        at = timestamp(plan["registered_at"])
        require(
            all(s.label_available_at and s.label_available_at <= at for s in train + valid)
            and max(s.label_end for s in train if s.label_end) < min(s.trading_date for s in valid),
            "historical_scale_label_cutoff",
        )
        folds.append(
            _initial(root, plan, h, spec, train, valid, retained, layout, returns, sessions, roster)
        )
        populations.append((train, binary))
    common = [
        r
        for f in folds
        for r in f["direction"]
        if r["direct"]["expanded32"] and r["direct"]["original24"]
    ]
    a, b = (readout(common, k) for k in ("original24", "expanded32"))
    require(bool(common), "historical_scale_no_paired_models")
    triggered = (
        min(b["recall"], b["down_recall"]) < 0.5 or b["balanced_accuracy"] < a["balanced_accuracy"]
    )
    diagnosis = oof._put(
        root,
        "historical_scale_diagnosis",
        dict(
            plan=plan["pin"],
            horizon=h,
            exposure="all_initial_development_folds",
            shared=len(common),
            original=a,
            expanded=b,
            followup="balanced32" if triggered else None,
        ),
    )
    for f, (training, binary) in zip(folds, populations, strict=True):
        updated = (
            fitting.classification(
                root, plan, h, f["fold"], "balanced32", training, binary, layout, balanced=True
            )
            if triggered
            else {}
        )
        for r in f["direction"]:
            p = updated.get((r["ticker"], r["input_date"]))
            r["direct"]["balanced32"] = p is not None
            r["scores"]["balanced32"] = r["scores"]["rf"] if p is None else p
            r["correct"]["balanced32"] = int(r["scores"]["balanced32"] >= 0.5) == r["label"]
    oof._put(
        root,
        "historical_scale_result",
        dict(
            plan=plan["pin"],
            horizon=h,
            folds=folds,
            parent_result=reference["result_id"],
            diagnosis=diagnosis,
            eligibility=dict(
                rows=policy.scope(wide),
                outcomes_by_cohort={
                    n: policy.scope([s for s in wide if s.ticker in cohort])
                    for n, cohort in roster.items()
                    if n != "holdout"
                },
            ),
            **r3.FLAGS,
        ),
    )


def worker(root: Path, pin: str, attempt: str) -> None:
    plan = checked(root, pin)
    require(
        oof._get(root, "historical_scale_attempt", attempt)["plan"] == pin
        and not oof._records(root, "historical_scale_result"),
        "historical_scale_attempt_binding",
    )
    parent, results = _parent(plan["request"])
    p = parent["request"]
    r111, _ = source.restore(Path(p["parent_root"]), Path(p["parent_pin"]))
    old, frozen, origin = source.context(r111)
    require(frozen["plan_id"] == plan["r8_plan"], "historical_scale_source_binding")
    a, b, sessions, layout, inventory = source.prepare(
        origin, plan["registered_at"], full_training_owners=True
    )
    require(
        len(sessions) // 21 < MINIMUM_ANCHORS and "20" not in frozen["plan"]["folds"],
        "historical_scale_h20_requires_separate_scope",
    )
    roster = {n: sorted(origin["training_tickers"][n]) for n in ("16", "24")}
    roster["32"] = sorted({t for snap in a for t in snap["rows"]})
    roster["holdout"] = roster["16"][::4]
    require(
        len(roster["32"]) == 32
        and set(roster["24"]) <= set(roster["32"])
        and len(roster["holdout"]) == 4,
        "historical_scale_roster_binding",
    )
    oof._put(
        root,
        "historical_scale_inventory",
        inventory
        | dict(
            plan=pin,
            h20_upper_bound=len(sessions) // 21,
            heldout=roster["holdout"],
        ),
    )
    for h in (1, 5):
        _study(root, plan, h, old, frozen, results[h], a, b, sessions, layout, roster)
    checked(root, pin)


def run(root: Path, pin: str) -> dict[str, Any]:
    from donghak_stock_vision.storage.autonomous_runner import launch

    checked(root, pin)
    with lock(root, ".runner.lock"), lock(root.parent, ".autonomous-heavy-work.lock") as fd:
        with lock(root, ".worker.lock"):
            pass
        require(
            not oof._records(root, "historical_scale_attempt"), "historical_scale_duplicate_run"
        )
        attempt = oof._put(root, "historical_scale_attempt", dict(plan=pin, started_at=clock()))
        try:
            audit = launch(
                root,
                pin,
                attempt,
                historical_scale=True,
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
        oof._put(root, "historical_scale_audit", audit | dict(attempt=attempt, at=clock()))
    return report(root, pin)


def report(root: Path, pin: str, *, archive: Path | None = None) -> dict[str, Any]:
    from donghak_stock_vision.storage.historical_scale_report import read

    return read(root, checked(root, pin, archive=archive)) | dict(reporting_code=provenance())
