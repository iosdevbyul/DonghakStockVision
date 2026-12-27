"""Opt-in historical H1 comparison, no trading or live promotion."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Any

from donghak_stock_vision.features.technical_indicators import BASE_NAMES, NAMES, Value


@dataclass(frozen=True)
class ReplayRow:
    ticker: str
    input_day: date
    target_day: date
    values: tuple[Value, ...]
    actual_return: float | None
    role: str
    basis: str

    def validate(self) -> None:
        if (
            not self.ticker
            or not self.basis
            or self.target_day <= self.input_day
            or len(self.values) != len(NAMES)
            or any(v is not None and not math.isfinite(v) for v in self.values)
            or self.actual_return is not None
            and not math.isfinite(self.actual_return)
        ):
            raise ValueError("invalid_replay_row")


@dataclass(frozen=True)
class Pair:
    baseline_direction: Any
    baseline_return: Any
    technical_direction: Any
    technical_return: Any
    baseline_columns: tuple[int, ...]
    technical_columns: tuple[int, ...]
    train_rows: int
    through: date


def _columns(rows: list[ReplayRow], size: int) -> tuple[int, ...]:
    # All-missing or constant columns cannot be learned; preserve the frozen mask.
    return tuple(
        i for i in range(size) if len({r.values[i] for r in rows if r.values[i] is not None}) >= 2
    )


def _matrix(rows: list[ReplayRow], columns: tuple[int, ...]) -> list[list[float]]:
    return [
        [float("nan") if v is None else v for v in (r.values[i] for i in columns)] for r in rows
    ]


def fit_pair(train: list[ReplayRow], evaluation_start: date) -> Pair:
    """Same fixed HGB family and training population; models fit no evaluation labels."""
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits

    seen = set()
    targets = []
    for r in train:
        r.validate()
        key = (r.ticker, r.input_day)
        if (
            key in seen
            or r.role != "eligible_training"
            or r.actual_return is None
            or r.target_day >= evaluation_start
        ):
            raise ValueError("training_role_or_time_violation")
        seen.add(key)
        targets.append(r.actual_return)
    if len(train) < 200 or len({v > 0 for v in targets}) != 2:
        raise ValueError("insufficient_training")
    params = dict(
        max_iter=100,
        max_leaf_nodes=7,
        learning_rate=0.05,
        l2_regularization=1.0,
        random_state=42,
        early_stopping=False,
    )
    models: list[Any] = []
    baseline_columns = _columns(train, len(BASE_NAMES))
    technical_columns = _columns(train, len(NAMES))
    if not baseline_columns or not technical_columns:
        raise ValueError("insufficient_variable_features")
    with threadpool_limits(limits=1):
        for columns in (baseline_columns, technical_columns):
            x = _matrix(train, columns)
            classifier = HistGradientBoostingClassifier(**params).fit(x, [v > 0 for v in targets])
            regressor = HistGradientBoostingRegressor(**params).fit(x, targets)
            models.extend((classifier, regressor))
    return Pair(
        models[0],
        models[1],
        models[2],
        models[3],
        baseline_columns,
        technical_columns,
        len(train),
        max(r.target_day for r in train),
    )


def predict(pair: Pair, rows: list[ReplayRow]) -> list[dict[str, float]]:
    from threadpoolctl import threadpool_limits

    for row in rows:
        row.validate()
        if (
            row.role != "price_comparison"
            or row.input_day <= pair.through
            or row.actual_return is not None
        ):
            raise ValueError("forecast_scope_or_label_violation")
    if not rows:
        return []
    result = []
    with threadpool_limits(limits=1):
        for columns, direction, regression in (
            (pair.baseline_columns, pair.baseline_direction, pair.baseline_return),
            (pair.technical_columns, pair.technical_direction, pair.technical_return),
        ):
            x = _matrix(rows, columns)
            result.append((direction.predict_proba(x)[:, 1], regression.predict(x)))
    (bp, br), (tp, tr) = result
    return [
        {
            "baseline_up_score": float(a),
            "baseline_return": float(b),
            "technical_up_score": float(c),
            "technical_return": float(d),
        }
        for a, b, c, d in zip(bp, br, tp, tr, strict=True)
    ]
