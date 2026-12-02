"""Causal per-window OHLCV representations for retained historical observations."""

import math
import statistics
from datetime import datetime
from typing import Any

from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.features.engine import check_segment

WINDOWS = (5, 10, 20, 60)
WINDOW_FIELDS = ("log_return", "volatility", "drawdown", "position", "volume_ratio", "rebound")
IMMEDIATE_FIELDS = ("overnight_gap", "intraday_return", "range", "acceleration", "signed_run")
PRICE_NAMES = IMMEDIATE_FIELDS + tuple(
    f"{name}_{window}" for window in WINDOWS for name in WINDOW_FIELDS
)


def price_window(
    bars: list[DailyBar], as_of: datetime
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Require the caller's quality-checked prefix and one previous edge."""
    if len(bars) < 3 or any(b.collected_at > as_of for b in bars):
        raise ValueError("price_pattern_window_unavailable")
    close = [b.close for b in bars]
    path = tuple(math.log(v / close[0]) for v in close[1:])
    daily = tuple(math.log(b / a) for a, b in zip(close, close[1:], strict=False))
    peak = close[0]
    drawdown = 0.0
    for v in close:
        peak = max(peak, v)
        drawdown = min(drawdown, v / peak - 1)
    low, high = min(close), max(close)
    vector = (
        path[-1],
        statistics.pstdev(daily),
        drawdown,
        (close[-1] - low) / (high - low) if high > low else 0.5,
        math.log(bars[-1].volume / statistics.fmean(b.volume for b in bars[:-1])),
        close[-1] / low - 1,
    )
    return vector, path


def windows(
    bars: list[DailyBar], snapshot: dict[str, Any], at: datetime
) -> dict[str, dict[int, tuple[tuple[float, ...], tuple[float, ...], str]]]:
    results: dict[str, dict[int, tuple[tuple[float, ...], tuple[float, ...], str]]] = {}
    for i, bar in enumerate(bars):
        if i < WINDOWS[0]:
            continue
        valid: dict[int, tuple[tuple[float, ...], tuple[float, ...], str]] = {}
        for n in WINDOWS:
            if i < n:
                break
            prefix = bars[i - n : i + 1]
            try:
                check_segment(prefix, snapshot)
                x, path = price_window(prefix, at)
            except ValueError:
                break  # Every longer window contains this failing segment.
            if n == WINDOWS[0]:
                prior = prefix[-2]
                daily = tuple(b - a for a, b in zip((0.0, *path), path, strict=False))
                previous_sign = (daily[-1] > 0) - (daily[-1] < 0)
                run = 0
                for move in reversed(daily):
                    if (move > 0) - (move < 0) != previous_sign:
                        break
                    run += previous_sign
                x = (
                    math.log(bar.open / prior.close),
                    math.log(bar.close / bar.open),
                    math.log(bar.high / bar.low),
                    daily[-1] - daily[-2],
                    float(run),
                    *x,
                )
            valid[n] = x, path, prefix[0].trading_date.isoformat()
        if valid:
            results[bar.trading_date.isoformat()] = valid
    return results
