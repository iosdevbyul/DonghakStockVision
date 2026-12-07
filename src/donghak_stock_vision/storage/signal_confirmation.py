"""Bounded actual model confirmation using the R16 and older held-out replay owners."""

import hashlib
import os
import time
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from random import Random
from statistics import fmean, median
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features import predictive_signals as signal
from donghak_stock_vision.features.research import FEATURES_V2
from donghak_stock_vision.models.adaptive_experience import (
    binary,
    compact,
    evidence,
    passes,
    training_population,
)
from donghak_stock_vision.models.experiment import (
    Candidate,
    estimator_bytes,
    fit_candidate,
    predict_candidate,
)
from donghak_stock_vision.models.stock_generalization import regime
from donghak_stock_vision.signals.dataset import sample_weights
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import signal_confirmation_source as source
from donghak_stock_vision.storage.adaptive_experience_fitting import rss_mib
from donghak_stock_vision.storage.adaptive_experience_report import comparison, spent
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.experience_replay import clock, dates, eligible, released, sample
from donghak_stock_vision.storage.experience_replay_journal import Journal, Prices, journal
from donghak_stock_vision.storage.experience_replay_source import PRICES, stage
from donghak_stock_vision.storage.krx_backfill import read_pin
from donghak_stock_vision.storage.research_checkpoint import verified_estimator
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.signal_discovery_fit import frames, reserve_client
from donghak_stock_vision.storage.signal_discovery_report import rows_for

GROUPS = tuple(signal.GROUPS)
VARIANTS = {
    **{f"without_{g}": tuple(k for k in GROUPS if k != g) for g in GROUPS},
    **{f"only_{g}": (g,) for g in GROUPS},
}
METRICS = (
    "accuracy",
    "balanced_accuracy",
    "pr_auc_ap",
    "brier_score",
    "fpr",
    "recall",
    "down_recall",
)
BASELINES = ("rf", "prior", "always_up", "always_down", "fixed")


def masked(samples: list[Sample], groups: tuple[str, ...]) -> list[Sample]:
    indexes = {signal.NAMES.index(k) for g in groups for k in signal.GROUPS[g]}
    return [
        replace(s, values=tuple(v if i in indexes else 0.0 for i, v in enumerate(s.values)))
        for s in samples
    ]


def restore_model(model: dict[str, Any]) -> Any:
    return verified_estimator(
        Path(model["checkpoint"]),
        model["sha"],
        "random_forest",
        model["versions"],
        feature_names=signal.NAMES,
    )


def rescore(
    rows: list[dict[str, Any]], model: Any, spec: dict[str, Any], groups: tuple[str, ...] = GROUPS
) -> list[float]:
    observations = [sample(r["ticker"], r["input_day"], tuple(r["features"])) for r in rows]
    return predict_candidate(Candidate(**spec), model, masked(observations, groups)) if rows else []


def original_scope(
    log: Journal, h: int, role: str, model: Any, config: dict[str, Any]
) -> list[dict[str, Any]]:
    rows = rows_for(log, role, h, with_features=True)
    scores = rescore(rows, model, config)
    require(
        all(a == r["scores"]["new_only"] for a, r in zip(scores, rows, strict=True)),
        "r17_r16_score_reproduction",
    )
    return [r | dict(scores=r["scores"] | {"fixed": a}) for r, a in zip(rows, scores, strict=True)]


def earlier(
    output: Journal,
    root: Path,
    pin: Path,
    plan: dict[str, Any],
    configs: dict[str, Any],
    fixed: dict[int, Any],
    deadline: float,
) -> None:
    if "earlier" in output.get("phase"):
        return
    work = root / "earlier-prices"
    price_pin = pin.with_name("earlier-prices.pin")
    if not price_pin.exists():
        stage(
            work,
            price_pin,
            dict(owner=output.plan, day_range=plan["design"]),
            source.historical_rows(plan),
        )
    projected = pinned_document(work / "plan.json", read_pin(price_pin), 64 * 1024)
    require(projected["owner"] == output.plan, "r17_earlier_archive_owner")
    prices = Prices(work / PRICES, projected["archive_sha"])
    timeline = dict(days={"cross": plan["days"]}, tickers={"cross": plan["tickers"]})
    baseline = {
        h: verified_estimator(Path(m["checkpoint"]), m["sha256"], "random_forest", m["versions"])
        for h in (1, 5)
        for m in [plan["baseline"][str(h)]]
    }
    pending: defaultdict[str, list[str]] = defaultdict(list)
    for k, row in output.get("forecast").items():
        if k not in output.get("experience"):
            pending[row["available_day"]].append(k)
    for i, day, features, rejected in frames(prices, timeline, "cross"):
        if day < plan["design"]["start"] or day in output.get("step"):
            continue
        if time.monotonic() >= deadline:
            return
        for key in pending[day]:
            released(output, prices, key, day, detailed=True)
        vectors = [sample(t, day, tuple(r["values"])) for t, r in features.items()]
        legacy = [
            replace(s, values=s.values[:8] + (0.0,) * (len(FEATURES_V2) - 8)) for s in vectors
        ]
        for h, model in fixed.items():
            if i + h + 2 >= len(plan["days"]) or not features:
                continue
            entry, outcomes, available = dates(plan["days"], i, h)
            baseline_model = plan["baseline"][str(h)]
            control = predict_candidate(
                Candidate(**baseline_model["config"]["candidate"]), baseline[h], legacy
            )
            challenge = predict_candidate(
                Candidate(**configs[str(h)]["candidate"]), model, masked(vectors, GROUPS)
            )
            for j, (ticker, features_row) in enumerate(features.items()):
                key = digest([output.plan, "earlier", ticker, h, day])
                if key in output.get("forecast"):
                    continue
                output.append(
                    "forecast",
                    key,
                    dict(
                        ticker=ticker,
                        horizon=h,
                        input_day=day,
                        entry=entry,
                        target=outcomes[-1],
                        outcome_sessions=outcomes,
                        available_day=available,
                        recorded_at=clock(),
                        features=features_row["values"],
                        feature_hash=features_row["pin"],
                        regimes=regime(vectors[j]),
                        models={
                            "fixed": {
                                "id": configs[str(h)]["model_id"],
                                "sha": configs[str(h)]["sha"],
                            },
                            "rf": {
                                "id": baseline_model["experiment_id"],
                                "sha": baseline_model["sha256"],
                            },
                        },
                        source_pin=digest([o["source"] for o in plan["owners"]]),
                        scores=dict(
                            rf=control[j],
                            fixed=challenge[j],
                            prior=baseline_model["baseline"],
                            always_up=1.0,
                            always_down=0.0,
                        ),
                    ),
                )
                pending[available].append(key)
        output.append(
            "step", day, dict(ready=len(features), excluded=dict(Counter(rejected.values())))
        )
    prices.verify()
    require(len(output.get("forecast")) == len(output.get("experience")), "r17_earlier_pending")
    output.append("phase", "earlier", dict(at=clock()))


def learning_bank(parent: Path, spec: dict[str, Any]) -> list[Sample]:
    cache = pinned_document(
        parent / "feature-training.json", spec["training_bank_pin"], 40 * 1024**2
    )
    result = list(map(Sample.from_dict, cache["1"]))
    require(
        len(result) == spec["training_rows"]
        and digest([digest(s.to_dict()) for s in result]) == spec["training_sample_sha"],
        "r17_same_training_population",
    )
    return result


def fit_variants(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    parent: Path,
    original: Journal,
    prior: dict[str, Any],
    deadline: float,
) -> None:
    spec = plan["models"]["1"]
    base = learning_bank(parent, spec)
    epoch = original.get("fit_started")["h1-experienced"]["day"]
    pool = [
        r for r in rows_for(original, "evaluation", 1) if r["ticker"] in prior["adapted_tickers"]
    ]
    picked = eligible(pool, epoch, 1)
    recorded = original.get("fit_started")["h1-experienced"]["experience_ids"]
    require([r["evaluation_id"] for r in picked] == recorded, "r17_experience_population")
    addition = [
        sample(
            r["ticker"],
            r["input_day"],
            tuple(original.sealed_forecast(r["prediction_id"])["features"]),
            r,
        )
        for r in picked
    ]
    config = Candidate(**spec["candidate"])
    jobs = (
        [(name, groups, 42, 0.0) for name, groups in VARIANTS.items()]
        + [(f"seed_{s}", GROUPS, s, 0.0) for s in source.DESIGN["seeds"]]
        + [
            ("exp_05", GROUPS, 42, 0.05),
            ("exp_20", GROUPS, 42, 0.20),
            ("exp_20_balanced", GROUPS, 42, 0.20),
        ]
    )
    for name in log.get("fit_started").keys() - log.get("fit").keys() - log.get("fit_issue").keys():
        destination = root / f"{name}.pkl"
        receipt = log.get("checkpoint_ready").get(name)
        if receipt is not None and destination.exists():
            verified_estimator(
                destination,
                receipt["sha"],
                "random_forest",
                spec["versions"],
                feature_names=signal.NAMES,
            )
            log.append("fit", name, {k: v for k, v in receipt.items() if k != "seal"})
        else:
            log.append("fit_issue", name, dict(reason="interrupted_unsealed_fit", at=clock()))
    remaining = [item for item in jobs if item[0] not in log.get("fit_started")]
    for offset in range(0, len(remaining), 4):
        if deadline - time.monotonic() < 35:
            return
        with reserve_client(deadline).reserve_compute_lease("dsv-r17-confirmation") as lease:
            for name, groups, seed, mass in remaining[offset : offset + 4]:
                if min(lease.remaining_seconds(), deadline - time.monotonic()) < 8:
                    return
                require(
                    name not in log.get("fit_started")
                    and len(log.get("fit_started")) < source.DESIGN["fit_limit"],
                    "r17_fit_interrupted_or_budget",
                )
                train, factors = (
                    training_population(base, addition, picked, "blend", mass, 2.0)
                    if mass
                    else (base, None)
                )
                if name == "exp_20_balanced":
                    assert factors is not None
                    weights = sample_weights(train, factors=factors)
                    start = len(base)
                    old_mass = sum(
                        w for s, w in zip(base, weights[:start], strict=True) if s.label == 1
                    ) / sum(weights[:start])
                    new_pos = sum(
                        w for s, w in zip(addition, weights[start:], strict=True) if s.label == 1
                    )
                    new_neg = sum(weights[start:]) - new_pos
                    adjustment = {
                        1: old_mass * sum(weights[start:]) / new_pos,
                        0: (1 - old_mass) * sum(weights[start:]) / new_neg,
                    }
                    factors = factors[:start] + [
                        v * adjustment[int(s.label or 0)]
                        for v, s in zip(factors[start:], addition, strict=True)
                    ]
                weights = sample_weights(train, factors=factors)
                old_n = len(base)
                class_weights = Counter(s.label for s in train)
                effective = [
                    w * len(train) / (2 * class_weights[s.label])
                    for s, w in zip(train, weights, strict=True)
                ]
                total = sum(effective)
                log.append(
                    "fit_started",
                    name,
                    dict(
                        groups=list(groups),
                        seed=seed,
                        experience_mass=mass,
                        n=len(train),
                        started_at=clock(),
                        base_sample_sha=spec["training_sample_sha"],
                        candidate=spec["candidate"],
                        new_rows=len(addition) if mass else 0,
                        experience_ids=recorded if mass else [],
                        training_day=epoch if mass else "2023-07-03",
                        anchor_count=len({r["entry"] for r in picked}) if mass else 0,
                        new_pre_class_weight_mass=sum(weights[old_n:]) / sum(weights),
                        new_effective_weight_mass=sum(effective[old_n:]) / total,
                        class_effective_mass={
                            str(i): sum(
                                w for s, w in zip(train, effective, strict=True) if s.label == i
                            )
                            / total
                            for i in (0, 1)
                        },
                    ),
                )
                t = time.monotonic()
                model = fit_candidate(
                    config,
                    masked(train, groups),
                    feature_names=list(signal.NAMES),
                    weight_factors=factors,
                    seed=seed,
                )
                wall = time.monotonic() - t
                require(lease.remaining_seconds() > 0, "r17_compute_lease_elapsed")
                body = estimator_bytes(model)
                checkpoint = dict(sha=hashlib.sha256(body).hexdigest(), seconds=wall, at=clock())
                log.append("checkpoint_ready", name, checkpoint)
                path = root / f"{name}.pkl"
                with os.fdopen(
                    os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600), "wb"
                ) as stream:
                    stream.write(body)
                    stream.flush()
                    os.fsync(stream.fileno())
                log.append("fit", name, checkpoint)
    if "fit" not in log.get("phase"):
        log.append("phase", "fit", dict(at=clock()))


def uncertainty(rows: list[dict[str, Any]], baseline: str) -> dict[str, Any]:
    """Circular moving blocks on independently spaced date anchors."""
    anchors = set(evidence(rows)["calendar_dates"])
    by_date: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["input_day"] in anchors:
            by_date[r["input_day"]].append(r)
    units = [g for _, g in sorted(by_date.items())]
    n = len(units)
    width = max(2, int(n**0.5) + 1)
    outcomes: defaultdict[str, list[float]] = defaultdict(list)
    rng = Random(source.DESIGN["bootstrap_seed"])
    if n >= 4:
        for _ in range(source.DESIGN["bootstrap_repetitions"]):
            blocks: list[list[dict[str, Any]]] = []
            while len(blocks) < n:
                start = rng.randrange(n)
                blocks.extend(units[(start + k) % n] for k in range(width))
            batch = [r for peers in blocks[:n] for r in peers]
            paired_by_ticker: defaultdict[str, list[int]] = defaultdict(list)
            for row in batch:
                paired_by_ticker[row["ticker"]].append(
                    int((row["scores"]["fixed"] >= 0.5) == row["label"])
                    - int((row["scores"][baseline] >= 0.5) == row["label"])
                )
            outcomes["equal_ticker_accuracy"].append(
                fmean(fmean(v) for v in paired_by_ticker.values())
            )
            a, b = compact(batch, baseline), compact(batch, "fixed")
            for m in METRICS:
                if a[m] is not None and b[m] is not None:
                    outcomes[m].append(b[m] - a[m])
    ci = {}
    for m, items in outcomes.items():
        ordered = sorted(items)
        ci[m] = [ordered[int(0.025 * len(ordered))], ordered[int(0.975 * len(ordered))]]
    return dict(
        anchors=n, block=width, intervals=ci, replicates=source.DESIGN["bootstrap_repetitions"]
    )


def stats(rows: list[dict[str, Any]], names: list[str]) -> dict[str, Any]:
    all_rows = binary(rows, *names)
    seen = sorted({r["ticker"] for r in all_rows})
    by_ticker = {
        t: {k: compact([r for r in all_rows if r["ticker"] == t], k) for k in names} for t in seen
    }
    return comparison(rows, names) | dict(
        equal_ticker_accuracy={
            k: fmean(v[k]["accuracy"] for v in by_ticker.values()) for k in names
        }
        if seen
        else {},
        by_ticker=by_ticker,
        status=dict(Counter(r["status"] for r in rows)),
    )


def group_permute(rows: list[dict[str, Any]], fixed: Any, spec: dict[str, Any]) -> dict[str, Any]:
    subset = binary(rows, "fixed")
    if not subset or len({r["label"] for r in subset}) < 2:
        return {}
    by_ticker: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in subset:
        by_ticker[r["ticker"]].append(r)
    result = {}
    base = compact(subset, "fixed")
    for g, features in signal.GROUPS.items():
        indexes = {signal.NAMES.index(n) for n in features}
        shuffled = []
        for ticker in sorted(by_ticker):
            series = sorted(by_ticker[ticker], key=lambda r: r["input_day"])
            for i, r in enumerate(series):
                donor = series[(i + len(series) // 2) % len(series)]
                shuffled.append(
                    r
                    | dict(
                        features=tuple(
                            donor["features"][j] if j in indexes else v
                            for j, v in enumerate(r["features"])
                        )
                    )
                )
        scored = rescore(shuffled, fixed, spec["candidate"])
        changed = [r | dict(scores={"permuted": p}) for r, p in zip(shuffled, scored, strict=True)]
        new = compact(changed, "permuted")
        result[g] = dict(
            permuted=new,
            ap_loss=base["pr_auc_ap"] - new["pr_auc_ap"],
            mdi_group=sum(float(fixed.feature_importances_[i]) for i in indexes),
        )
    return result


def evaluate(
    log: Journal, root: Path, plan: dict[str, Any], original: Journal, fixed: dict[int, Any]
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for h in (1, 5):
        config = plan["models"][str(h)]["candidate"]
        old = original_scope(original, h, "evaluation", fixed[h], config)
        earlier_rows = [
            r | dict(features=log.get("forecast")[k]["features"])
            for k, r in log.get("experience").items()
            if r["horizon"] == h
        ]
        result[str(h)] = dict(
            reproduced=len(old),
            same=stats(old, list(BASELINES)),
            earlier=stats(earlier_rows, list(BASELINES)),
        )
        for name, rows in (("same", old), ("earlier", earlier_rows)):
            full = binary(rows, *BASELINES)
            result[str(h)][name]["rf_uncertainty"] = uncertainty(full, "rf")
            result[str(h)][name]["down_uncertainty"] = uncertainty(full, "always_down")
            metrics = result[str(h)][name]["models"]
            result[str(h)][name]["direction_gate"] = passes(metrics["fixed"], metrics["rf"])
        if h != 1:
            continue
        first = original_scope(original, 1, "selection", fixed[1], config)
        result["permutation"] = group_permute(first, fixed[1], plan["models"]["1"])
        combined: dict[str, Any] = {}
        for role, fit in log.get("fit").items():
            recipe = log.get("fit_started")[role]
            model = verified_estimator(
                root / f"{role}.pkl",
                fit["sha"],
                "random_forest",
                plan["models"]["1"]["versions"],
                feature_names=signal.NAMES,
            )
            for segment, base_rows in (("same", old), ("earlier", earlier_rows)):
                subset = [
                    r
                    for r in base_rows
                    if not recipe["experience_mass"]
                    or (segment == "same" and r["input_day"] >= recipe["training_day"])
                ]
                if not subset:
                    continue
                values = rescore(subset, model, config, tuple(recipe["groups"]))
                read = [
                    r | dict(scores=r["scores"] | {role: p})
                    for r, p in zip(subset, values, strict=True)
                ]
                metrics = stats(read, ["rf", "fixed", role])
                joint = binary(read, "fixed", role)
                if not joint:
                    combined.setdefault(role, {})[segment] = metrics
                    continue
                metrics["agreement"] = fmean(
                    (r["scores"]["fixed"] >= 0.5) == (r["scores"][role] >= 0.5) for r in joint
                )
                probabilities = sorted(r["scores"][role] for r in joint)
                metrics["score_summary"] = [
                    probabilities[0],
                    median(probabilities),
                    probabilities[-1],
                ]
                metrics["mean_score_move"] = fmean(
                    r["scores"][role] - r["scores"]["fixed"] for r in joint
                )
                combined.setdefault(role, {})[segment] = metrics
        result["variants"] = combined
        start = original.get("fit_started")["h1-experienced"]["day"]
        same = [r for r in old if r["input_day"] >= start]
        result["r16_experience"] = stats(same, ["rf", "selected", "experienced"])
        for name, rows in (
            ("archived_selection", first),
            ("fixed_development", old),
            ("earlier_heldout", earlier_rows),
        ):
            result["1"].setdefault("regimes", {})[name] = {
                tag: stats([r for r in rows if tag in r["regimes"]], ["rf", "fixed"])["models"]
                for tag in sorted({v for r in rows for v in r["regimes"]})
            }
    return result


def run(root: Path, pin: Path, seconds: int) -> dict[str, Any]:
    from tris_local_ai.request_queue import LocalAIError

    plan, identity = source.checked(root, pin)
    require(5 <= seconds <= source.DESIGN["max_seconds"], "r17_supervision")
    block = resource_reason(root, probe())
    require(block is None, block or "r17_resources")
    began = time.monotonic()
    with lock(root, ".r17-study.lock"), lock(root.parent, ".autonomous-heavy-work.lock"):
        with (
            journal(root, identity, write=True) as log,
            source.origin(plan["request"]) as (prior, old, parent),
        ):
            custody.verify_receipt(pin, log)
            if "result" not in log.get("summary"):
                budget = min(seconds, int(source.DESIGN["total_seconds"] - spent(log)))
                require(budget >= 5 and rss_mib() < 800, "r17_budget")
                key = str(len(log.get("invocation_started")))
                log.append("invocation_started", key, dict(at=clock(), seconds=budget))
                try:
                    fixed = {int(h): restore_model(m) for h, m in plan["models"].items()}
                    earlier(log, root, pin, plan, plan["models"], fixed, began + budget)
                    if "earlier" in log.get("phase"):
                        fit_variants(log, root, plan, parent, old, prior, began + budget)
                    if "fit" in log.get("phase") and time.monotonic() < began + budget:
                        log.append("summary", "result", evaluate(log, root, plan, old, fixed))
                except LocalAIError as error:
                    log.append("pause", key, dict(reason=type(error).__name__, at=clock()))
                finally:
                    log.append(
                        "invocation_done", key, dict(seconds=time.monotonic() - began, at=clock())
                    )
                    custody.publish_receipt(pin, log)
            return report(log, plan)


def report(log: Journal, plan: dict[str, Any]) -> dict[str, Any]:
    payload = log.get("summary").get("result")
    assessment = {}
    if payload:
        for horizon in ("1", "5"):
            for scope in ("same", "earlier"):
                table = payload[horizon][scope]
                anchored = table["disjoint_models"]
                intervals = table["rf_uncertainty"]["intervals"]
                direction_ok = (
                    table["adequate"] == "READY_FOR_EXISTING_EVALUATOR"
                    and table["direction_gate"]
                    and passes(anchored["fixed"], anchored["rf"])
                )
                down = table["down_uncertainty"]["intervals"].get("accuracy")
                assessment[f"h{horizon}_{scope}"] = dict(
                    passes_overall_and_nonoverlap_gate=direction_ok,
                    beats_always_down_overall=table["models"]["fixed"]["correct"]
                    > table["models"]["always_down"]["correct"],
                    nonoverlap_accuracy_ci_above_always_down=down is not None and down[0] > 0,
                    nonoverlap_ap_and_ba_ci_above_rf=all(
                        metric in intervals and intervals[metric][0] > 0
                        for metric in ("pr_auc_ap", "balanced_accuracy")
                    ),
                )
    return dict(
        plan=log.plan,
        head=log.head,
        complete=payload is not None,
        models=plan["models"],
        earlier_tickers=plan["tickers"],
        results=payload,
        assessment=assessment,
        fits={k: v | log.get("fit").get(k, {}) for k, v in log.get("fit_started").items()},
        steps=len(log.get("step")),
        pauses=list(log.get("pause").values()),
        fit_issues=log.get("fit_issue"),
        seconds=spent(log),
        independent_validation=False,
        pit_qualified=False,
    )
