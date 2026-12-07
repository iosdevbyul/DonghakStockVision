"""Matched historical metrics and score transitions for R18's retained journal."""

from bisect import bisect_right
from collections import Counter
from statistics import fmean, median
from typing import Any

from donghak_stock_vision.models.adaptive_experience import binary, compact, passes
from donghak_stock_vision.storage.experience_replay_journal import Journal
from donghak_stock_vision.storage.signal_confirmation import stats, uncertainty
from donghak_stock_vision.storage.signal_discovery_report import breakdown

BASELINES = ("rf", "fixed", "prior", "always_up", "always_down")
POLICIES = ("control", "distribution")
BUCKETS = (0.45, 0.48, 0.49, 0.50, 0.51, 0.52, 0.55)


def boundary(rows: list[dict[str, Any]], role: str) -> dict[str, Any]:
    old = [r["scores"]["fixed"] for r in rows]
    new = [r["scores"][role] for r in rows]
    if not new:
        return {}
    changed: Counter[str] = Counter()
    paired: Counter[str] = Counter()
    for a, b, row in zip(old, new, rows, strict=True):
        pa, pb = int(a >= 0.5), int(b >= 0.5)
        if pa != pb:
            changed["down_to_up" if pb else "up_to_down"] += 1
        correct_a, correct_b = pa == row["label"], pb == row["label"]
        paired[
            "both_correct"
            if correct_a and correct_b
            else "fixed_only"
            if correct_a
            else "candidate_only"
            if correct_b
            else "both_wrong"
        ] += 1

    def describe(values: list[float]) -> dict[str, Any]:
        grouped = Counter(bisect_right(BUCKETS, p) for p in values)
        return dict(
            mean=fmean(values),
            median=median(values),
            buckets=[grouped[i] for i in range(len(BUCKETS) + 1)],
        )

    flips = sum(changed.values())
    old_brier = compact(rows, "fixed")["brier_score"]
    new_brier = compact(rows, role)["brier_score"]
    return dict(
        fixed=describe(old),
        candidate=describe(new),
        edges=BUCKETS,
        absolute_move=fmean(abs(a - b) for a, b in zip(old, new, strict=True)),
        agreement=1 - flips / len(new),
        directions=dict(changed),
        errors=dict(paired),
        changed_accuracy=paired["candidate_only"] / flips if flips else None,
        brier_difference=new_brier - old_brier,
    )


def interval(rows: list[dict[str, Any]], role: str, against: str) -> dict[str, Any]:
    projected = [
        r | {"scores": {"fixed": r["scores"][role], against: r["scores"][against]}}
        for r in binary(rows, role, against)
    ]
    # R17's bootstrap calls its candidate "fixed". Give the baseline a local role if needed.
    if against == "fixed":
        projected = [
            r | {"scores": {"fixed": r["scores"][role], "baseline": r["scores"]["fixed"]}}
            for r in binary(rows, role, against)
        ]
    return uncertainty(projected, "baseline" if against == "fixed" else against)


def composite(rows: list[dict[str, Any]], roles: list[str], tickers: set[str]) -> dict[str, Any]:
    result = stats(rows, roles)
    matched = binary(rows, *roles)
    result["by_group"] = breakdown(rows, roles)
    result["exposure_groups"] = {
        cohort: stats([r for r in rows if (r["ticker"] in tickers) == experience], roles)
        for cohort, experience in (("experienced_tickers", True), ("other_tickers", False))
    }
    result["boundary"] = {name: boundary(matched, name) for name in roles if name not in BASELINES}
    if "distribution" in roles:
        result["uncertainty"] = {
            ref: interval(matched, "distribution", ref) for ref in ("fixed", "rf", "control")
        }
        metrics = result["models"]
        anchored = result["disjoint_models"]
        result["gate"] = bool(
            result["adequate"] == "READY_FOR_EXISTING_EVALUATOR"
            and passes(metrics["distribution"], metrics["fixed"])
            and passes(anchored["distribution"], anchored["fixed"])
            and metrics["distribution"]["fpr"] < metrics["control"]["fpr"]
            and metrics["distribution"]["recall"] >= 0.05
            and metrics["distribution"]["down_recall"] >= 0.05
        )
    return result


def summarize(log: Journal, plan: dict[str, Any]) -> dict[str, Any]:
    forecasts = log.get("forecast")
    tickers = {
        ticker for r in log.get("diagnostic").values() for ticker in r["concentration"]["ticker"]
    }
    outcomes = []
    for key, row in log.get("experience").items():
        forecast = forecasts[key]
        regimes = row["regimes"]
        if forecast["features"][6] <= -0.6931471805599453:
            regimes = [*regimes[:2], "volume_contraction"]
        outcomes.append(row | dict(epoch=forecast["epoch"], regimes=regimes))
    phases = {}
    for h, epochs in plan["design"]["epochs"].items():
        rows = [r for r in outcomes if r["horizon"] == int(h)]
        for period in epochs:
            same = [r for r in rows if r["epoch"] == period]
            if same:
                names = sorted(set.intersection(*(set(r["scores"]) for r in same)) - set(BASELINES))
                phases[f"h{h}-{period}"] = composite(same, list(BASELINES) + names, tickers)
        if rows:
            phases[f"h{h}-pooled"] = composite(rows, [*BASELINES, *POLICIES], tickers)
    return dict(
        comparisons=phases,
        recipes=log.get("recipe"),
        diagnostics=log.get("diagnostic"),
        selections=log.get("selection"),
        plan_source=plan["source_pin"],
        before_cutoff_only=True,
        independently_qualified=False,
        performance_approved=False,
    )
