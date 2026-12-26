from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.features.research import (
    FEATURES_V2,
    STANDARD_REPLACED,
    STANDARD_VERSION,
    VERSION,
    standard_indicators,
    standard_vector,
    vector,
)


def bars() -> list[DailyBar]:
    result: list[DailyBar] = []
    current = date(2022, 1, 3)
    price = 1000
    while len(result) < 80:
        if current.weekday() < 5:
            i = len(result)
            price += (9, -7, 4, -3, 11)[i % 5]
            result.append(
                DailyBar(
                    ticker="005930",
                    trading_date=current,
                    open=price - 2,
                    high=price + 7 + i % 3,
                    low=price - 5,
                    close=price,
                    volume=1000 + i * 5,
                    trading_value=(1000 + i * 5) * price,
                    provider="fixture",
                    market="KOSPI",
                    adjustment="unadjusted",
                    collected_at=datetime(2023, 6, 1, tzinfo=UTC),
                )
            )
        current += timedelta(days=1)
    return result


def weighted(values: list[float], n: int, alpha: float) -> float:
    # Independent closed-form weighted sum, not a recurrence.
    tail = values[n:]
    return sum(values[:n]) / n * (1 - alpha) ** len(tail) + sum(
        x * alpha * (1 - alpha) ** (len(tail) - 1 - i) for i, x in enumerate(tail)
    )


def test_standard_formulas_and_preserved_legacy() -> None:
    history = bars()
    snapshot: dict[str, Any] = {
        "quality": None,
        "unavailable_dates": {},
        "session_basis": "observed",
    }
    as_of = history[-1].collected_at
    old = vector(history, snapshot, as_of)
    new = standard_vector(history, snapshot, as_of)
    assert VERSION != STANDARD_VERSION
    assert old == vector(history, snapshot, as_of)
    assert len(new) == len(old) == 46
    for name, a, b in zip(FEATURES_V2, old, new, strict=True):
        if name not in STANDARD_REPLACED:
            assert a == b
    sample = history[-35:]
    c = [float(b.close) for b in sample]
    changes = [b - a for a, b in zip(c, c[1:], strict=False)]
    up = weighted([max(x, 0.0) for x in changes], 14, 1 / 14)
    down = weighted([max(-x, 0.0) for x in changes], 14, 1 / 14)
    tr = [
        float(max(b.high - b.low, abs(b.high - a.close), abs(b.low - a.close)))
        for a, b in zip(sample, sample[1:], strict=False)
    ]
    fast = weighted(c, 12, 2 / 13)
    slow = weighted(c, 26, 2 / 27)
    m = [weighted(c[:i], 12, 2 / 13) - weighted(c[:i], 26, 2 / 27) for i in range(26, 36)]
    signal = weighted(m, 9, 2 / 10)
    v = standard_indicators(history)
    assert v == pytest.approx(
        {
            "rsi14": up / (up + down),
            "atr14": weighted(tr, 14, 1 / 14) / c[-1],
            "ema12_gap": c[-1] / fast - 1,
            "ema26_gap": c[-1] / slow - 1,
            "ma_distance": fast / slow - 1,
            "macd": m[-1] / c[-1],
            "macd_signal": signal / c[-1],
            "macd_histogram": (m[-1] - signal) / c[-1],
        },
        abs=1e-12,
    )
    assert new == tuple(v.get(name, x) for name, x in zip(FEATURES_V2, old, strict=True))
    with pytest.raises(ValueError, match="not_available"):
        standard_vector(history, snapshot, as_of - timedelta(days=1))
    with pytest.raises(ValueError, match="warmup"):
        standard_indicators(history[-34:])
    assert standard_indicators(history[-35:]) == v


@pytest.mark.parametrize(("step", "expected"), [(1, 1.0), (-1, 0.0), (0, 0.5)])
def test_wilder_rsi_limits(step: int, expected: float) -> None:
    from dataclasses import replace

    history = [
        replace(
            b,
            open=1000 + i * step,
            close=1000 + i * step,
            high=1000 + i * step + 5,
            low=1000 + i * step - 5,
        )
        for i, b in enumerate(bars()[-35:])
    ]
    values = standard_indicators(history)
    assert values["rsi14"] == expected
    assert values["atr14"] == pytest.approx(10 / history[-1].close)
    assert values["macd_histogram"] == pytest.approx(values["macd"] - values["macd_signal"])
