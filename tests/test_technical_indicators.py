from datetime import date, timedelta

import pytest

from donghak_stock_vision.features.technical_indicators import (
    ContextValue,
    PricedTrade,
    TechnicalBar,
    snapshot,
)


def fixture_bars(n: int = 220, basis: str = "krx") -> tuple[list[TechnicalBar], list[date]]:
    start = date(2024, 1, 1)
    days = [start + timedelta(days=i) for i in range(n)]
    bars = [
        TechnicalBar(d, 100.0 + i, 100.0 + i, 101.0 + i, 99.0 + i, 10.0, (100.0 + i) * 10, basis)
        for i, d in enumerate(days)
    ]
    return bars, days


def test_trend_wilder_and_trade_weight() -> None:
    rows, days = fixture_bars()
    values = snapshot(rows, days, days[-1])
    assert values["ema21_gap"] == pytest.approx(319 / 309 - 1)
    assert values["ema200_gap"] == pytest.approx(319 / 219.5 - 1)
    assert values["rsi14"] == 1
    assert values["adx14"] == 1
    assert values["atr14"] == pytest.approx(2 / 319)
    assert values["vwap_gap"] == 0
    assert values["volume_poc_gap"] is None
    trades = [PricedTrade(days[-1], "krx", 318.0, 6), PricedTrade(days[-1], "krx", 320.0, 4)]
    assert snapshot(rows, days, days[-1], trades=trades)["volume_poc_gap"] == pytest.approx(
        319 / 318 - 1
    )


def test_gap_and_different_basis_reset() -> None:
    rows, days = fixture_bars()
    result = snapshot(rows[:-3] + rows[-2:], days, days[-1])
    assert result["ema200_gap"] is None and result["rsi14"] is None
    new = TechnicalBar(days[-1], 319.0, 319.0, 320.0, 318.0, 10.0, None, "toss")
    result = snapshot(rows[:-1] + [new], days, days[-1])
    assert result["return1"] is None and result["vwap_gap"] is None


def test_no_future_or_bad_tape() -> None:
    rows, days = fixture_bars()
    with pytest.raises(ValueError):
        snapshot(rows, days[:-1], days[-2])
    with pytest.raises(ValueError):
        snapshot(
            rows,
            days,
            days[-1],
            context={"foreign_net5": ContextValue(days[-1] + timedelta(days=1), 1.0)},
        )
    assert (
        snapshot(rows, days, days[-1], trades=[PricedTrade(days[-1], "krx", 319.0, 9)])[
            "volume_poc_gap"
        ]
        is None
    )
