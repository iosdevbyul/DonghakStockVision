"""Finite R11.1 candidates and causal historical pattern matching."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import numpy as np

from donghak_stock_vision.data.learning import Sample
from donghak_stock_vision.models.experiment import Candidate

K = 12
MIN_NEIGHBORS = 3
PATTERN_FIELDS = ("up_probability", "mean_return", "downside", "distance", "support")
SEARCHES = ("path5", "path10", "path20", "path60", "returns20", "mixed20", "other_ticker20")
LEARNED = {
    "lr_existing": ("existing",),
    "lr_price": ("price",),
    "lr_pattern": ("pattern",),
    "lr_existing_price": ("existing", "price"),
    "lr_relative_price": ("relative", "price"),
    "lr_price_pattern": ("price", "pattern"),
    "hist_price_pattern": ("price", "pattern"),
    "rf_price_pattern": ("price", "pattern"),
}
ADAPTIVE = ("balanced_price_pattern", "ridge_price_pattern")
REFERENCE = ("rf", "r11_relative", "r11_best", "r10_existing", "prior", "momentum", "reversion")


def candidate(name: str) -> Candidate:
    if name == "hist_price_pattern":
        return Candidate(
            name,
            "hist_gradient_boosting",
            7,
            dict(learning_rate=0.03, max_iter=80, l2_regularization=2.0),
        )
    if name == "rf_price_pattern":
        return Candidate(
            name,
            "random_forest",
            3,
            dict(n_estimators=32, min_samples_leaf=30, max_features="sqrt"),
        )
    return Candidate(
        name,
        "linear",
        0.1 if name == "ridge_price_pattern" else 1.0,
        dict(solver="lbfgs", class_weight="balanced" if name == "balanced_price_pattern" else None),
    )


@dataclass(frozen=True)
class Analog:
    sample: Sample
    sample_id: str
    feature_start: str
    vector: tuple[float, ...]
    outcome: float | None


def normalized(path: tuple[float, ...], *, returns: bool) -> tuple[float, ...]:
    values = path if not returns else tuple(b - a for a, b in zip((0.0, *path), path, strict=False))
    scale = max(0.005, math.sqrt(sum(v * v for v in values) / len(values)))
    return tuple(v / scale for v in values)


def search(
    training: Sequence[Analog],
    queries: Sequence[Analog | None],
    at: datetime,
    *,
    cross_ticker: bool = False,
) -> list[dict[str, Any] | None]:
    """Use only a fold's training library. Temporal eligibility precedes ranking."""
    eligible = [
        x
        for x in training
        if x.sample.label_available_at is not None
        and x.sample.label_available_at <= at
        and x.sample.label_start is not None
        and x.sample.label_end is not None
        and x.sample.label in (0, 1)
        and x.outcome is not None
    ]
    if not eligible:
        return [None] * len(queries)
    # Stable order resolves exact distance ties without outcomes.
    eligible.sort(key=lambda x: (x.sample.trading_date, x.sample.ticker, x.sample_id))
    matrix = np.asarray([x.vector for x in eligible], dtype=np.float64)
    starts = np.asarray(
        [x.sample.label_start.toordinal() for x in eligible if x.sample.label_start]
    )
    ends = np.asarray([x.sample.label_end.toordinal() for x in eligible if x.sample.label_end])
    tickers = np.asarray([x.sample.ticker for x in eligible])
    output: list[dict[str, Any] | None] = []
    for query in queries:
        if query is None:
            output.append(None)
            continue
        q = query.sample
        past = ends < q.trading_date.toordinal()
        if cross_ticker:
            past &= tickers != q.ticker
        else:
            # Reject the same ticker's outcome overlapping the query's input path.
            past &= (tickers != q.ticker) | (
                ends < date.fromisoformat(query.feature_start).toordinal()
            )
        indices = np.flatnonzero(past)
        if len(indices) < MIN_NEIGHBORS:
            output.append(None)
            continue
        distances = np.sqrt(np.mean((matrix[indices] - query.vector) ** 2, axis=1))
        selections: list[tuple[int, float]] = []
        for position in np.argsort(distances, kind="stable"):
            j = int(indices[position])
            if any(starts[j] <= ends[k] and starts[k] <= ends[j] for k, _ in selections):
                continue
            selections.append((j, float(distances[position])))
            if len(selections) == K:
                break
        if len(selections) < MIN_NEIGHBORS:
            output.append(None)
            continue
        returns = [x for j, _ in selections if (x := eligible[j].outcome) is not None]
        labels = [eligible[j].sample.label == 1 for j, _ in selections]
        p10, median, p90 = (float(v) for v in np.quantile(returns, [0.1, 0.5, 0.9]))
        output.append(
            dict(
                n=len(selections),
                pool=len(indices),
                up=sum(labels),
                down=len(labels) - sum(labels),
                probability=(sum(labels) + 1) / (len(labels) + 2),
                mean=float(np.mean(returns)),
                median=median,
                p10=p10,
                p90=p90,
                distance=sum(v for _, v in selections) / len(selections),
                ids=[eligible[j].sample_id for j, _ in selections],
            )
        )
    return output


def pattern_values(value: dict[str, Any] | None) -> tuple[float, ...] | None:
    if value is None:
        return None
    return tuple(float(value[k]) for k in ("probability", "mean", "p10", "distance", "n"))
