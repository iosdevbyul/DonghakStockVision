"""Finite research choices, weighted analogs and forecast readouts."""

import math
import statistics as st
from collections.abc import Callable
from datetime import date
from typing import Any

import numpy as np

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.features.price_patterns import IMMEDIATE_FIELDS, WINDOW_FIELDS, WINDOWS
from donghak_stock_vision.features.relative_strength import RELATIVE_NAMES
from donghak_stock_vision.models.price_pattern_research import Analog, normalized

WEIGHTS = ("equal", "inverse", "exponential", "adaptive_recent")
MIN_SUPPORT = 3
FIXED_K = 12
SEARCH_K = 20
NAMES = {
    "single": tuple(f"{n}_20" for n in WINDOW_FIELDS)
    + tuple(f"path20_{i}" for i in range(1, 6))
    + RELATIVE_NAMES,
    "multi": IMMEDIATE_FIELDS
    + tuple(
        f"{n}_{w}" for w in WINDOWS for n in (*WINDOW_FIELDS, *(f"path_{i}" for i in range(1, 6)))
    )
    + ("slope5_minus60", "volatility5_vs60")
    + RELATIVE_NAMES,
}


def embedding(
    windows: dict[int, tuple[tuple[float, ...], tuple[float, ...], str]],
    peers: tuple[float, ...],
    *,
    multi: bool,
) -> tuple[float, ...] | None:
    lengths = WINDOWS if multi else (20,)
    if not all(w in windows for w in lengths):
        return None
    values = list(windows[5][0][:5]) if multi else []
    for w in lengths:
        fields, path, _ = windows[w]
        path = normalized(path, returns=False)
        values.extend((*fields[-6:], *(path[(j * w) // 5 - 1] for j in range(1, 6))))
    if multi:
        short, long = (windows[w][0][-6:] for w in (5, 60))
        values.extend((short[0] / 5 - long[0] / 60, short[1] / max(0.005, long[1])))
    values.extend(peers)
    return tuple(values)


def search_vector(x: tuple[float, ...], *, multi: bool) -> tuple[float, ...]:
    """Fixed natural units. Every window has the same geometry and dimensionality."""
    peer = x[-len(RELATIVE_NAMES) :]
    if multi:
        x = x[5:49]
    else:
        x = x[:11]
    scales = (0.10, 0.025, 0.10, 1.0, 1.0, 0.10, 1.0, 1.0, 1.0, 1.0, 1.0)
    return (
        *tuple(v / scales[i % len(scales)] for i, v in enumerate(x)),
        peer[3],
        peer[5],
        peer[10],
    )


def weighted_quantile(values: list[float], weights: list[float], q: float) -> float:
    require(
        len(values) == len(weights) and bool(values) and 0 <= q <= 1, "forecast_quantile_inputs"
    )
    cutoff = q * math.fsum(weights)
    accumulated = 0.0
    sorted_pairs = sorted(zip(values, weights, strict=True))
    for value, weight in sorted_pairs:
        accumulated += weight
        if accumulated >= cutoff:
            return value
    return sorted_pairs[-1][0]


def summarize(
    match: dict[str, Any] | None,
    library: dict[str, Analog],
    day: date,
    mode: str,
    scale: float,
) -> dict[str, Any] | None:
    if not match:
        return None
    require(mode in WEIGHTS and math.isfinite(scale) and scale > 0, "forecast_weight_scope")
    indices: list[str] = match["ids"]
    distances: list[float] = match["distances"]
    selection = [
        (library[k], d)
        for k, d in zip(indices, distances, strict=True)
        if mode != "adaptive_recent" or d <= 1.25 * scale
    ][: SEARCH_K if mode == "adaptive_recent" else FIXED_K]
    if len(selection) < MIN_SUPPORT:
        return None
    weights: dict[str, Callable[[Analog, float], float]] = {
        "equal": lambda a, d: 1.0,
        "inverse": lambda a, d: 1 / (0.1 + d / scale),
        "exponential": lambda a, d: math.exp(-d / scale),
        "adaptive_recent": lambda a, d: (
            math.exp(-d / scale) * 0.5 ** ((day - a.sample.trading_date).days / 180)
        ),
    }
    values = [a.outcome for a, _ in selection]
    assert all(v is not None for v in values)
    outcomes = [float(v) for v in values if v is not None]
    raw = [weights[mode](a, d) for a, d in selection]
    total = math.fsum(raw)
    if total <= 0:
        return None
    weight = [v / total for v in raw]
    eff = 1 / math.fsum(v * v for v in weight)
    up = math.fsum(w for (a, _), w in zip(selection, weight, strict=True) if a.sample.label == 1)
    down = math.fsum(w for (a, _), w in zip(selection, weight, strict=True) if a.sample.label == 0)
    neutral = math.fsum(
        w for (a, _), w in zip(selection, weight, strict=True) if a.sample.label is None
    )
    p_up = (up * eff + 1) / (eff + 3)
    p_down = (down * eff + 1) / (eff + 3)
    p_neutral = (neutral * eff + 1) / (eff + 3)
    return dict(
        conditional=(up * eff + 1) / ((up + down) * eff + 2),
        p_up=p_up,
        p_down=p_down,
        p_neutral=p_neutral,
        n=len(selection),
        effective=eff,
        distance=math.fsum(w * d for (_, d), w in zip(selection, weight, strict=True)),
        mean=math.fsum(v * w for v, w in zip(outcomes, weight, strict=True)),
        low=weighted_quantile(outcomes, weight, 0.1),
        median=weighted_quantile(outcomes, weight, 0.5),
        high=weighted_quantile(outcomes, weight, 0.9),
    )


def split_dates(dates: list[str], sessions: list[str], horizon: int) -> tuple[str, str] | None:
    """First 65% for fitting, remaining dates for calibration, with horizon embargo."""
    distinct = sorted(set(dates))
    if len(distinct) < 30:
        return None
    cal = distinct[len(distinct) * 65 // 100]
    i = sessions.index(cal)
    return (sessions[i - horizon], cal) if i >= horizon else None


def magnitude(rows: list[dict[str, Any]], method: str) -> dict[str, Any]:
    y = [float(r["actual_return"]) for r in rows]
    points = [r["returns"][method] for r in rows]
    p = [float(x["mean"]) for x in points]
    errors = [abs(a - b) for a, b in zip(y, p, strict=True)]

    def corr(a: list[float], b: list[float]) -> float | None:
        return st.correlation(a, b) if len(set(a)) > 1 and len(set(b)) > 1 else None

    def ranks(x: list[float]) -> list[float]:
        groups: dict[float, list[int]] = {}
        for i, v in enumerate(sorted(x)):
            groups.setdefault(v, []).append(i)
        index = {k: st.fmean(v) for k, v in groups.items()}
        return [index[v] for v in x]

    def mae(side: str) -> dict[str, Any]:
        values = (
            [e for v, e in zip(y, errors, strict=True) if v >= 0.02]
            if side == "up"
            else [e for v, e in zip(y, errors, strict=True) if v <= -0.02]
        )
        return dict(n=len(values), mae=st.fmean(values) if values else None)

    covered = sum(iv["low"] <= v <= iv["high"] for v, iv in zip(y, points, strict=True))
    intervals = [float(x["high"] - x["low"]) for x in points]
    order = np.argsort(p, kind="stable")
    bins = [
        dict(
            n=len(i),
            predicted=st.fmean(p[int(j)] for j in i),
            observed=st.fmean(y[int(j)] for j in i),
        )
        for i in np.array_split(order, 5)
        if len(i)
    ]
    return dict(
        n=len(y),
        mae=st.fmean(errors),
        rmse=math.sqrt(st.fmean(e * e for e in errors)),
        median_absolute_error=st.median(errors),
        sign_agreement=st.fmean(
            (a > 0) == (b > 0) and (a < 0) == (b < 0) for a, b in zip(y, p, strict=True)
        ),
        pearson=corr(y, p),
        spearman=corr(ranks(y), ranks(p)),
        coverage=covered / len(y),
        width=st.fmean(intervals),
        large_up=mae("up"),
        large_down=mae("down"),
        return_quantiles=bins,
    )
