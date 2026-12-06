"""Report paired R16 research results without opening future price data."""

from collections import Counter, defaultdict
from statistics import fmean
from typing import Any

from donghak_stock_vision.features.predictive_signals import NAMES
from donghak_stock_vision.models import signal_discovery as design
from donghak_stock_vision.models.adaptive_experience import binary, compact, evidence, passes
from donghak_stock_vision.models.failure_feedback import readout
from donghak_stock_vision.models.selection_reliability import paired_gain
from donghak_stock_vision.storage.adaptive_experience_report import comparison, spent
from donghak_stock_vision.storage.experience_replay_journal import Journal


def rows_for(
    log: Journal,
    stage: str,
    h: int,
    *,
    with_features: bool = False,
) -> list[dict[str, Any]]:
    forecasts = log.get("forecast")
    return [
        row | ({"features": forecasts[key]["features"]} if with_features else {})
        for key, row in log.get("experience").items()
        if row["horizon"] == h and forecasts[key]["stage"] == stage
    ]


def breakdown(rows: list[dict[str, Any]], roles: list[str]) -> dict[str, Any]:
    groups: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in binary(rows, *roles):
        for g in (row["ticker"], row["input_day"][:7], *row["regimes"]):
            groups[g].append(row)
    return {k: {r: compact(seq, r) for r in roles} for k, seq in groups.items()}


def transfer(rows: list[dict[str, Any]], roles: list[str]) -> dict[str, Any]:
    matches = binary(rows, *roles)
    cohorts = sorted({x["ticker"] for x in matches})
    return {
        role: dict(
            n=len(matches),
            rows_weighted=compact(matches, role),
            ticker_weighted_accuracy=fmean(
                compact([x for x in matches if x["ticker"] == t], role)["accuracy"] for t in cohorts
            )
            if cohorts
            else None,
        )
        for role in roles
    }


def paired(rows: list[dict[str, Any]], roles: list[str], right: str) -> dict[str, Any]:
    pool = binary(rows, *roles)
    anchors = set(evidence(pool)["calendar_dates"])
    blocks: dict[str, list[float]] = defaultdict(list)
    cohorts: dict[str, list[float]] = defaultdict(list)
    for r in pool:
        d = (r["scores"]["rf"] - r["label"]) ** 2 - (r["scores"][right] - r["label"]) ** 2
        if r["input_day"] in anchors:
            blocks[r["input_day"]].append(d)
        cohorts[r["ticker"]].append(d)
    baseline, candidate = [compact(pool, r) for r in ("rf", right)]
    ba = (
        candidate["balanced_accuracy"] - baseline["balanced_accuracy"]
        if candidate["balanced_accuracy"] is not None and baseline["balanced_accuracy"] is not None
        else 0.0
    )
    return paired_gain(
        [fmean(v) for _, v in sorted(blocks.items())], [fmean(v) for v in cohorts.values()], ba
    )


def _bands(rows: list[dict[str, Any]], role: str) -> dict[str, Any]:
    groups = {
        "high_ge_0_65": [r for r in rows if abs(r["scores"][role] - 0.5) >= 0.15],
        "under_0_65": [r for r in rows if abs(r["scores"][role] - 0.5) < 0.15],
    }
    return {k: compact(v, role) for k, v in groups.items()}


def verdict(row: dict[str, Any], block: dict[str, Any]) -> bool:
    model = row["models"]
    anchors = row["disjoint_models"]
    return bool(
        row["adequate"] == "READY_FOR_EXISTING_EVALUATOR"
        and all(
            passes(m["selected"], m[baseline])
            for m in (model, anchors)
            for baseline in ("rf", "legacy")
        )
        and block["status"] == "LOCAL_PAIRED_GAIN"
    )


def hypothesis_result(selection: dict[str, Any] | None, comparison: dict[str, Any]) -> bool | None:
    if not selection:
        return None
    hypothesis = selection.get("rationale", {}).get("hypothesis")
    baseline, challenger = (comparison["models"][label] for label in ("rf", "selected"))
    tests = {
        "higher_ap": ("pr_auc_ap", True),
        "higher_ba": ("balanced_accuracy", True),
        "lower_brier": ("brier_score", False),
        "fewer_false_positives": ("fpr", False),
    }
    if hypothesis not in tests:
        return None
    metric, higher = tests[hypothesis]
    a, b = baseline[metric], challenger[metric]
    if a is None or b is None:
        return None
    if hypothesis == "fewer_false_positives":
        return bool(b < a and challenger["recall"] >= baseline["recall"])
    return bool(b > a if higher else b < a)


def report(log: Journal, plan: dict[str, Any]) -> dict[str, Any]:
    result = {}
    roles = [
        "rf",
        "prior",
        "always_up",
        "always_down",
        "legacy",
        "new_only",
        "combined",
        "selected",
    ]
    for h in (1, 5):
        test = rows_for(log, "evaluation", h, with_features=True)
        selected = log.get("selection").get(str(h))
        whole = comparison(test, roles)
        block = paired(test, roles, "selected")
        exp_roles = ["rf", "selected", "experienced"]
        exp = comparison(test, exp_roles)
        experienced = {t for t in plan["adapted_tickers"]}
        scope = [r for r in test if r["status"] in ("binary", "neutral")]
        extra = log.get("feature_evidence").get(str(h), {})
        known = extra.get("diagnostics", {}).get("features", {})
        feature_shift = {
            name: dict(
                later=design.summary([r["features"][i] for r in scope]),
                later_spearman_return=design.rho(
                    [r["features"][i] for r in scope], [r["actual_return"] for r in scope]
                ),
                train_median=known[name]["train"]["median"],
                target_selection_ic=known[name]["spearman_return"],
            )
            for i, name in enumerate(NAMES)
            if scope and name in known
        }
        threshold = selected["threshold"]["chosen"] if selected else 0.5
        fixed = binary(test, "rf", "combined")
        forecasts = [
            r
            for r in log.get("forecast").values()
            if r["stage"] == "evaluation" and r["horizon"] == h
        ]
        result[str(h)] = dict(
            selection=selected,
            hypothesis_supported=hypothesis_result(selected, whole),
            evidence=extra,
            forecasts=len(forecasts),
            pending=len(forecasts) - len(test),
            statuses=dict(Counter(r["status"] for r in test)),
            unavailable=dict(Counter(r["reason"] for r in test if r["status"] == "unavailable")),
            feature_shift=feature_shift,
            common=whole,
            transfer=transfer(test, roles),
            block=block,
            qualified=verdict(whole, block),
            slices=breakdown(test, roles),
            experienced=exp,
            experienced_cohorts={
                "seen_by_experience": comparison(
                    [r for r in test if r["ticker"] in experienced], exp_roles
                ),
                "unseen_after_experience": comparison(
                    [r for r in test if r["ticker"] not in experienced], exp_roles
                ),
            },
            decision_and_calibration=dict(
                threshold=threshold,
                half=readout(fixed, "combined"),
                locked_threshold=readout(fixed, "combined", threshold=threshold),
                rf=readout(fixed, "rf"),
                confidence={r: _bands(fixed, r) for r in ("rf", "combined")},
            ),
        )
    return dict(
        plan=log.plan,
        head=log.head,
        complete="evaluation" in log.get("phase"),
        inventory=plan["inventory"],
        training=log.get("training").get("ready"),
        seconds=spent(log),
        phase_coverage={
            scope: dict(
                ready=sum(
                    row["ready"] for row in log.get("step").values() if row["stage"] == scope
                ),
                rejected=dict(
                    Counter(
                        code
                        for row in log.get("step").values()
                        if row["stage"] == scope
                        for code, count in row["rejected"].items()
                        for _ in range(count)
                    )
                ),
            )
            for scope in ("selection", "evaluation")
        },
        horizons=result,
        fits={k: r | dict(result=log.get("fit").get(k)) for k, r in log.get("fit_started").items()},
        pauses=list(log.get("compute_pause").values()),
        gemma_calls=sum(r["metadata"].get("inference_calls", 0) for r in log.get("gemma").values()),
        independent_validation=False,
        pit_qualified=False,
    )
