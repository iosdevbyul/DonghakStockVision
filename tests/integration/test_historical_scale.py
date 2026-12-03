"""Scale study checks on explicit, non-market fixtures."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.models.historical_scale import (
    eligible_training,
    last_sessions,
    pooled_priors,
    scope,
    split_tickers,
)
from donghak_stock_vision.models.price_pattern_research import Analog, search
from donghak_stock_vision.storage.forecast_reliability_source import admissible, prepare

START = date(2023, 1, 2)
AT = datetime(2026, 1, 1, tzinfo=UTC)


def sample(i: int, ticker: str = "005930") -> Sample:
    day = START + timedelta(days=i)
    end = day + timedelta(days=2)
    return Sample(
        ticker,
        day,
        AT,
        (0.0,) * 46,
        "up",
        i % 2,
        end,
        end,
        AT,
        "labeled",
        digest((i, ticker)),
        (end,),
    )


def test_lookback_retains_original_cutoff_and_removes_heldout_labels() -> None:
    calendar = [(START + timedelta(days=i)).isoformat() for i in range(220)]
    spec = {
        "training_end_exclusive": calendar[200],
        "prior_embargoes": [[calendar[150], calendar[155]]],
    }
    eligible = [
        s for i in range(215) for s in (sample(i), sample(i, "000660")) if admissible(s, spec)
    ]
    short = last_sessions(eligible, calendar, calendar[200], 84)
    long = last_sessions(eligible, calendar, calendar[200], 154)
    assert set(short) < set(long) < set(eligible)
    assert all(s.label_end is not None and s.label_end.isoformat() < calendar[200] for s in long)
    assert not any(calendar[148] <= s.trading_date.isoformat() <= calendar[155] for s in long)
    withheld = split_tickers(long, {"000660"})
    assert 2 * len(withheld) == len(long)
    assert set(pooled_priors(withheld)) == {"005930"}
    measured = scope(withheld)
    assert measured["labels"] == len(withheld) and 0 < measured["nonoverlap"] < len(withheld)


def test_expansion_reads_only_approved_train_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    left = [f"{i:06}" for i in range(16)]
    right = [f"{i:06}" for i in range(16, 32)]
    blocked = ["999998", "999999"]
    origin: dict[str, Any] = {
        "training_tickers": {"16": left, "24": left + right[:8]},
        "sources": [
            dict(tickers=left + blocked, heldout_tickers=blocked),
            dict(tickers=right + blocked, heldout_tickers=blocked),
        ],
    }
    calls = []

    def snapshot(
        owner: dict[str, Any], split: str, tickers: list[str]
    ) -> tuple[dict[str, Any], list[str]]:
        assert split == "train"
        assert not set(tickers) & set(owner["heldout_tickers"])
        calls.append(tickers)
        return dict(rows={t: [] for t in tickers}), [START.isoformat()]

    monkeypatch.setattr(
        "donghak_stock_vision.storage.forecast_reliability_source._snapshot", snapshot
    )
    _, _, _, _, info = prepare(origin, AT.isoformat(), full_training_owners=True)
    assert calls == [left, right]
    assert info["tickers"] == [16, 16]
    origin["sources"][1]["heldout_tickers"] = []
    with pytest.raises(ValueError, match="forecast_expanded_training_owner"):
        prepare(origin, AT.isoformat(), full_training_owners=True)
    assert len(calls) == 2


def test_same_ticker_analog_preserves_purge_and_nonoverlap() -> None:
    train = [
        Analog(
            replace(sample(i, t), label_start=sample(i, t).trading_date),
            f"{i}:{t}",
            sample(i, t).trading_date.isoformat(),
            (float(i),),
            0.01,
        )
        for i in (0, 1, 5, 10, 16, 38)
        for t in ("005930", "000660")
    ]
    q = Analog(sample(40), "query", (START + timedelta(days=15)).isoformat(), (0.0,), None)
    result = search(train, [q], AT, same_ticker=True, detailed=True)[0]
    assert result is not None
    assert result["ids"] == ["0:005930", "5:005930", "10:005930"]
    with pytest.raises(ValueError, match="ticker_filter_conflict"):
        search(train, [q], AT, same_ticker=True, cross_ticker=True)


def test_identical_projected_windows_can_share_prediction() -> None:
    first, admitted = sample(5), sample(100)
    keys = {(admitted.ticker, admitted.trading_date.isoformat())}
    assert eligible_training([first, admitted], keys) == eligible_training([admitted], keys)
    keys.add((first.ticker, first.trading_date.isoformat()))
    assert eligible_training([first, admitted], keys) != eligible_training([admitted], keys)
