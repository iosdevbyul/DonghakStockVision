"""Fixed historical calibration diagnostics and selection on an isolated panel."""

import math
import statistics
from bisect import bisect_right
from collections import Counter
from dataclasses import replace
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample
from donghak_stock_vision.models.failure_feedback import evidence, readout
from donghak_stock_vision.models.linear import sigmoid
from donghak_stock_vision.models.predictive_research import POLICY, meets_population

THRESHOLDS = tuple(i / 1000 for i in range(400, 601, 25))
MINIMUM_SIDE_RECALL = 0.40
MAX_FPR_INCREASE = POLICY["maximum_h5_fpr_increase"]


def logit(p: float) -> float:
    p = max(1e-12, min(1 - 1e-12, p))
    return math.log(p / (1 - p))


def transform(samples: list[Sample], scores: list[float]) -> list[Sample]:
    return [replace(s, values=(logit(p),)) for s, p in zip(samples, scores, strict=True)]


def eligible(rows: list[dict[str, Any]]) -> bool:
    return meets_population(
        dict(evidence=evidence(rows), trading_dates=len({r["input_date"] for r in rows}))
    )


def roles(
    panels: list[list[dict[str, Any]]], sessions: list[str], horizon: int
) -> list[dict[str, Any]]:
    require(len(panels) == 3 and all(eligible(rows) for rows in panels), "r9_role_minimum")
    positions = {s: i for i, s in enumerate(sessions)}
    previous = None
    seen: set[str] = set()
    output = []
    for name, rows in zip(("meta", "calibration", "validation"), panels, strict=True):
        start = min(row["input_date"] for row in rows)
        end = max(row["target_date"] for row in rows)
        keys = {r["sample_id"] for r in rows}
        require(
            len(keys) == len(rows)
            and not seen & keys
            and all(row["input_date"] < row["target_date"] for row in rows)
            and (previous is None or positions[start] - positions[previous] > horizon),
            "r9_role_chronology",
        )
        previous = end
        seen.update(keys)
        limits = evidence(rows)
        output.append(
            dict(
                role=name,
                start=start,
                end=end,
                rows=len(keys),
                anchors=limits["nonoverlapping_calendar_anchors"],
                positive=sum(r["label"] for r in rows),
            )
        )
    return output


def distribution(scores: list[float]) -> dict[str, Any]:
    if not scores:
        return {"n": 0}
    quantiles = (
        statistics.quantiles(scores, n=100, method="inclusive") if len(scores) > 1 else scores * 99
    )
    bins = Counter(min(19, math.floor(p * 20)) for p in scores)
    return dict(
        n=len(scores),
        minimum=min(scores),
        maximum=max(scores),
        mean=statistics.fmean(scores),
        median=statistics.median(scores),
        std=statistics.pstdev(scores),
        quantiles={str(q / 100): quantiles[q - 1] for q in (5, 25, 75, 95)},
        bins_005=[bins[i] for i in range(20)],
        up=sum(p >= 0.5 for p in scores),
        down=sum(p < 0.5 for p in scores),
        near_threshold=sum(abs(p - 0.5) <= 0.025 for p in scores),
    )


def drift(before: list[float], after: list[float]) -> dict[str, float | None]:
    if not before or not after:
        return dict(ks=None, wasserstein=None, psi=None)
    a, b = sorted(before), sorted(after)
    points = sorted(set(a + b))
    gaps = [abs(bisect_right(a, p) / len(a) - bisect_right(b, p) / len(b)) for p in points]
    w = math.fsum(g * (y - x) for g, x, y in zip(gaps[:-1], points[:-1], points[1:], strict=True))
    bins = [distribution(scores)["bins_005"] for scores in (a, b)]
    # Fixed equal-width bins with a shared half-count smoothing.
    x = [(n + 0.5) / (len(a) + 10) for n in bins[0]]
    y = [(n + 0.5) / (len(b) + 10) for n in bins[1]]
    return dict(
        ks=max(gaps),
        wasserstein=w,
        psi=math.fsum((q - p) * math.log(q / p) for p, q in zip(x, y, strict=True)),
    )


def calibration(rows: list[dict[str, Any]], method: str) -> dict[str, Any]:
    scores = [r["scores"][method] for r in rows]
    if not scores:
        return {}
    data = []
    for i in range(20):
        part = [r for r in rows if min(19, int(r["scores"][method] * 20)) == i]
        if part:
            n = len(part)
            mean = statistics.fmean(r["scores"][method] for r in part)
            up = sum(r["label"] for r in part)
            data.append(
                dict(
                    lower=i / 20,
                    upper=(i + 1) / 20,
                    n=n,
                    mean=mean,
                    observed=up / n,
                    up=up,
                    sparse=n < 20,
                )
            )
    deltas = [abs(v["mean"] - v["observed"]) for v in data]
    # A descriptive line through adequately populated log-odds bins. It is not an
    # individual-row calibration fit, and it is never applied to predictions.
    adequate = [b for b in data if not b["sparse"]]
    slope, intercept = None, None
    if len(adequate) > 1:
        xs = [logit(b["mean"]) for b in adequate]
        ys = [logit((b["up"] + 0.5) / (b["n"] + 1)) for b in adequate]
        ws = [b["n"] for b in adequate]
        total = sum(ws)
        xm = math.fsum(x * w for x, w in zip(xs, ws, strict=True)) / total
        ym = math.fsum(y * w for y, w in zip(ys, ws, strict=True)) / total
        var = math.fsum(w * (x - xm) ** 2 for x, w in zip(xs, ws, strict=True))
        if var:
            slope = (
                math.fsum(w * (x - xm) * (y - ym) for x, y, w in zip(xs, ys, ws, strict=True)) / var
            )
            intercept = ym - slope * xm
    # Clip at the same epsilon as logit to retain finite log loss.
    loss = statistics.fmean(
        -math.log(max(1e-12, p if r["label"] else 1 - p)) for r, p in zip(rows, scores, strict=True)
    )
    return dict(
        log_loss=loss,
        ece=math.fsum(d * b["n"] for d, b in zip(deltas, data, strict=True)) / len(scores),
        mce=max(deltas),
        bins=data,
        slope=slope,
        intercept=intercept,
        line_method="weighted_binned_log_odds_diagnostic",
        prevalence_log_odds_gap=logit(statistics.fmean(r["label"] for r in rows))
        - logit(statistics.fmean(scores)),
    )


def threshold_selection(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Constrain both classes and FPR before BA ranking on calibration rows only."""
    rf = readout(rows, "rf")
    fpr_ceiling = min(0.60, rf["fpr"] + MAX_FPR_INCREASE)
    trial = []
    for threshold in THRESHOLDS:
        m = readout(rows, "model", threshold=threshold)
        ok = (
            m["recall"] >= MINIMUM_SIDE_RECALL
            and m["down_recall"] >= MINIMUM_SIDE_RECALL
            and m["fpr"] <= fpr_ceiling
            and m["balanced_accuracy"]
            >= rf["balanced_accuracy"] + POLICY["balanced_accuracy_margin"]
        )
        trial.append(
            dict(
                threshold=threshold,
                eligible=ok,
                ba=m["balanced_accuracy"],
                fpr=m["fpr"],
                recall=m["recall"],
                down_recall=m["down_recall"],
            )
        )
    choices = [m for m in trial if m["eligible"]]
    best = max(
        choices, key=lambda m: (m["ba"], -m["fpr"], -abs(m["threshold"] - 0.5)), default=None
    )
    return dict(
        selected=best["threshold"] if best else None,
        candidates=trial,
        minimum_side_recall=MINIMUM_SIDE_RECALL,
        fpr_ceiling=fpr_ceiling,
        required_ba=rf["balanced_accuracy"] + POLICY["balanced_accuracy_margin"],
    )


def prior_adjust(scores: list[float], source: float, calibration_prior: float) -> list[float]:
    offset = logit(calibration_prior) - logit(source)
    return [sigmoid(logit(p) + offset) for p in scores]
