"""Frozen controls and train-only feature diagnostics for R16."""

import math
import statistics as st
from bisect import bisect_left, bisect_right
from collections import defaultdict
from typing import Any

from donghak_stock_vision.data.learning import Sample
from donghak_stock_vision.features.predictive_signals import GROUPS, NAMES
from donghak_stock_vision.features.research import GROUPS as EXISTING
from donghak_stock_vision.models.adaptive_experience import GATE, compact
from donghak_stock_vision.models.failure_feedback import readout

ABLATIONS = tuple(GROUPS)
CONTROLS = ("legacy", "new_only", "combined", *ABLATIONS)
SELECT: tuple[dict[str, Any], ...] = tuple(
    dict(id=f"{a}+{b}", groups=[a, b]) for i, a in enumerate(ABLATIONS) for b in ABLATIONS[i + 1 :]
)
DESIGN: dict[str, Any] = dict(
    controls=list(CONTROLS),
    choices=list(SELECT),
    gate=GATE,
    threshold=0.5,
    alternate_thresholds=[0.5, 0.525, 0.55, 0.575, 0.60],
    false_positive_cost=2,
    min_up_recall=0.20,
    experience_mass=0.20,
    min_exp_anchors=20,
    min_exp_class=10,
)


def indexes(choice: str) -> set[int]:
    base = set(EXISTING["legacy"])
    by_name = {g: {NAMES.index(n) for n in fs} for g, fs in GROUPS.items()}
    if choice == "legacy":
        return base
    if choice == "new_only":
        return set.union(*by_name.values())
    groups = str.join("+", ABLATIONS) if choice == "combined" else choice
    return base.union(*(by_name[g] for g in groups.split("+")))


def mask(values: tuple[float, ...], choice: str) -> tuple[float, ...]:
    keep = indexes(choice)
    return tuple(v if i in keep else 0.0 for i, v in enumerate(values))


def threshold(rows: list[dict[str, Any]], role: str) -> dict[str, Any]:
    paired = [r for r in rows if r["status"] == "binary" and role in r["scores"]]
    rf = compact(paired, "rf")
    results = []
    for v in DESIGN["alternate_thresholds"]:
        m = readout(paired, role, threshold=v)
        cm = m["confusion_matrix"]
        acceptable = (
            m["fpr"] is not None
            and rf["fpr"] is not None
            and m["fpr"] <= rf["fpr"] + GATE["max_fpr_cost"]
            and m["recall"] is not None
            and m["recall"] >= DESIGN["min_up_recall"]
        )
        results.append(
            dict(
                threshold=v,
                eligible=acceptable,
                cost=DESIGN["false_positive_cost"] * cm["fp"] + cm["fn"],
                n=len(paired),
            )
        )
    eligible = [r for r in results if r["eligible"]]
    chosen = min(eligible, key=lambda r: (r["cost"], r["threshold"])) if eligible else results[0]
    return dict(
        chosen=chosen["threshold"],
        selection=results,
        status="selected" if eligible else "retain_half",
    )


def ranks(values: list[float]) -> list[float]:
    ordered = sorted(values)
    return [(bisect_left(ordered, v) + bisect_right(ordered, v)) / 2.0 for v in values]


def rho(x: list[float], y: list[float]) -> float | None:
    if len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        return None
    return st.correlation(ranks(x), ranks(y))


def summary(values: list[float]) -> dict[str, float]:
    q = st.quantiles(values, n=4, method="inclusive") if len(values) > 1 else [values[0]] * 3
    return dict(q1=q[0], median=q[1], q3=q[2], minimum=min(values), maximum=max(values))


def diagnostics(
    training: list[Sample],
    observations: list[dict[str, Any]],
) -> dict[str, Any]:
    import numpy as np

    values = [s.values for s in training]
    labels = [float(s.label == 1) for s in training]
    realized = [r for r in observations if r["status"] in ("binary", "neutral")]
    valid = [r for r in realized if r["status"] == "binary"]
    returns = [r["actual_return"] for r in realized]
    result: dict[str, Any] = {}
    if not valid:
        return result
    for i, name in enumerate(NAMES):
        ref = sorted(v[i] for v in values)
        actual = [r["features"][i] for r in realized]
        anchor = rho([v[i] for v in values], labels)
        compare = summary(ref)
        low, high = compare["q1"], compare["q3"]
        width = high - low
        separate: dict[str, list[tuple[float, float]]] = defaultdict(list)
        for r in realized:
            for g in (r["ticker"], r["input_day"][:7], *r["regimes"]):
                separate[g].append((r["features"][i], r["actual_return"]))
        ic = {
            k: rho([x for x, _ in points], [y for _, y in points])
            for k, points in separate.items()
            if len(points) >= 10
        }
        predictions = [
            r
            | dict(
                scores={
                    "standalone": (
                        (bisect_left(ref, r["features"][i]) + bisect_right(ref, r["features"][i]))
                        / (2 * len(ref))
                        if (anchor or 0) >= 0
                        else 1
                        - (bisect_left(ref, r["features"][i]) + bisect_right(ref, r["features"][i]))
                        / (2 * len(ref))
                    )
                }
            )
            for r in valid
        ]
        result[name] = dict(
            train=compare,
            panel=summary(actual),
            train_spearman_label=anchor,
            spearman_return=rho(actual, returns),
            per_ticker_month_regime_ic=ic,
            tails_outside_train_fences=sum(
                v < low - 1.5 * width or v > high + 1.5 * width for v in actual
            )
            / len(actual),
            quantile_returns={
                "bottom_training_quartile": quantile(realized, i, low, False),
                "top_training_quartile": quantile(realized, i, high, True),
            },
            chronological_univariate=compact(predictions, "standalone"),
        )
    x = np.asarray(values, dtype=float).T
    with np.errstate(divide="ignore", invalid="ignore"):
        coefficients = np.corrcoef(x)
    pairs = sorted(
        (abs(float(coefficients[i, j])), NAMES[i], NAMES[j], float(coefficients[i, j]))
        for i in range(len(NAMES))
        for j in range(i)
        if math.isfinite(float(coefficients[i, j]))
    )
    return dict(features=result, top_training_pearson_pairs=pairs[-12:][::-1])


def quantile(rows: list[dict[str, Any]], i: int, cutoff: float, upper: bool) -> dict[str, Any]:
    pool = [
        r["actual_return"]
        for r in rows
        if (r["features"][i] >= cutoff if upper else r["features"][i] <= cutoff)
    ]
    return dict(n=len(pool), mean_return=st.fmean(pool) if pool else None)
