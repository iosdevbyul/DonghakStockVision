"""Forecast research checks with explicit fixture data and chronology."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.price_patterns import WINDOWS
from donghak_stock_vision.models.forecast_reliability import (
    NAMES,
    embedding,
    magnitude,
    search_vector,
    split_dates,
    summarize,
)
from donghak_stock_vision.models.price_pattern_research import Analog, search
from donghak_stock_vision.storage.forecast_reliability_fit import predictive_interval
from donghak_stock_vision.storage.forecast_reliability_source import admissible, assert_fold

START = date(2023, 1, 2)
AT = datetime(2026, 1, 1, tzinfo=UTC)


def analog(i: int, label: int | None, change: float | None, distance: float) -> Analog:
    day = START + timedelta(days=i)
    end = day + timedelta(days=2)
    s = Sample(
        "005930" if i == 30 else "000660",
        day,
        AT,
        (0.0,) * 46,
        "up",
        label,
        end,
        end,
        AT,
        "neutral" if label is None else "labeled",
        digest(i),
        (end,),
    )
    return Analog(s, str(i), day.isoformat(), (distance,), change)


def test_neutral_is_used_for_returns_without_inflating_binary_down() -> None:
    library = [
        analog(0, 1, 0.03, 0.1),
        analog(4, 0, -0.02, 0.4),
        analog(8, None, 0.0005, 0.2),
        analog(29, 1, 0.40, 0.0),
        analog(16, 1, 0.50, 0.01),
    ]
    late = library[-1]
    library[-1] = replace(
        late, sample=replace(late.sample, label_available_at=AT + timedelta(days=1))
    )
    query = analog(30, None, None, 0.0)
    matches = search(library, [query], AT, include_neutral=True, detailed=True, max_neighbors=20)
    assert matches[0] is not None
    assert matches[0]["ids"] == ["0", "8", "4"]
    assert matches[0]["probability"] == 0.5
    assert search(library, [query], AT) == [None]
    index = {x.sample_id: x for x in library}
    equal = summarize(matches[0], index, query.sample.trading_date, "equal", 0.5)
    weighted = summarize(matches[0], index, query.sample.trading_date, "inverse", 0.5)
    assert equal is not None and weighted is not None
    assert sum(weighted[k] for k in ("p_up", "p_down", "p_neutral")) == pytest.approx(1)
    assert weighted["mean"] > equal["mean"]
    assert weighted["conditional"] > 0.5
    assert weighted["effective"] < equal["effective"] == 3
    assert equal["low"] <= equal["median"] <= equal["high"]


def test_multiscale_vector_requires_complete_prefix_and_uses_relative_context() -> None:
    by_length = {
        w: ((0.02,) * (11 if w == 5 else 6), tuple(i * 0.0005 for i in range(w)), "2022-12-01")
        for w in WINDOWS
    }
    peers = (0.4,) * 13
    full = embedding(by_length, peers, multi=True)
    assert full is not None and len(full) == len(NAMES["multi"])
    embedding_20 = embedding(by_length, peers, multi=False)
    assert embedding_20 is not None and len(embedding_20) == len(NAMES["single"])
    assert len(search_vector(full, multi=True)) == 47
    assert search_vector(full, multi=True)[-3:] == (0.4, 0.4, 0.4)
    del by_length[60]
    assert embedding(by_length, peers, multi=True) is None
    assert embedding(by_length, peers, multi=False) == embedding_20


def test_inner_embargo_and_retained_price_and_population_checks() -> None:
    sessions = [(START + timedelta(days=i)).isoformat() for i in range(60)]
    assert split_dates(sessions[:40], sessions, 5) == (sessions[21], sessions[26])
    row = analog(13, 1, 0.03, 0.1).sample
    assert admissible(row, {"training_end_exclusive": sessions[16], "prior_embargoes": []})
    assert not admissible(row, {"training_end_exclusive": sessions[15], "prior_embargoes": []})
    assert not admissible(
        row,
        {"training_end_exclusive": sessions[16], "prior_embargoes": [[sessions[14], sessions[15]]]},
    )
    r = {"sample_id": "x", "actual_price": 103, "scores": {"rf": 0.62}}
    assert_fold([r], [dict(r)], keys=("sample_id", "actual_price"))
    with pytest.raises(ValueError, match="forecast_baseline_population"):
        assert_fold([r], [r | {"actual_price": 102}], keys=("sample_id", "actual_price"))


def test_retained_neutral_contributes_to_interval_metrics() -> None:
    interval = predictive_interval(0.0, [-0.01, 0, 0.01])
    rows: list[dict[str, Any]] = [
        dict(actual_return=0.0005, returns={"test": interval}),
        dict(actual_return=0.03, returns={"test": interval}),
    ]
    m = magnitude(rows, "test")
    assert m["n"] == 2 and m["coverage"] == 0.5
    assert m["mae"] == pytest.approx(0.01525)
    assert m["large_up"] == {"n": 1, "mae": 0.03}
    assert m["pearson"] is None
