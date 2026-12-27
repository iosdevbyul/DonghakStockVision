import math
from datetime import date, timedelta

import pytest

from donghak_stock_vision.features.technical_indicators import NAMES
from donghak_stock_vision.models.technical_replay import ReplayRow, fit_pair, predict


def test_distinct_direction_and_signed_return_and_temporal_gate() -> None:
    start = date(2022, 1, 1)
    rows = []
    for i in range(240):
        day = start + timedelta(days=i)
        r = 0.02 if i % 2 else -0.03
        features = tuple([float(i % 2)] + [None] * (len(NAMES) - 1))
        rows.append(
            ReplayRow("T", day, day + timedelta(days=1), features, r, "eligible_training", "krx")
        )
    cutoff = start + timedelta(days=241)
    pair = fit_pair(rows, cutoff)
    pending = ReplayRow(
        "T", cutoff, cutoff + timedelta(days=1), rows[-1].values, None, "price_comparison", "krx"
    )
    result = predict(pair, [pending])[0]
    assert 0 <= result["technical_up_score"] <= 1
    assert math.isfinite(result["technical_return"])
    assert abs(result["technical_return"]) < 0.1
    with pytest.raises(ValueError):
        predict(pair, rows[:1])
    with pytest.raises(ValueError):
        fit_pair(rows, rows[-1].target_day)
