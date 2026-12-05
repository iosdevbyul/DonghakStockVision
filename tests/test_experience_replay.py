import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.storage.experience_replay import dates, eligible, released
from donghak_stock_vision.storage.experience_replay_journal import Prices, journal
from donghak_stock_vision.storage.experience_replay_source import PRICES, stage
from donghak_stock_vision.storage.research_studies import _file_sha256

DAYS = [
    "2026-04-30",
    "2026-05-04",
    "2026-05-06",
    "2026-05-07",
    "2026-05-08",
    "2026-05-11",
    "2026-05-12",
    "2026-05-13",
]


def test_r14_calendar_keeps_weekends_and_market_closures_out_of_horizons() -> None:
    assert dates(DAYS, 0, 1) == (DAYS[1], [DAYS[2]], DAYS[3])
    assert dates(DAYS, 0, 5) == (DAYS[1], DAYS[2:7], DAYS[7])
    with pytest.raises(ValueError, match="r14_calendar_horizon"):
        dates(DAYS, 1, 5)


def bar(day: str, close: int) -> DailyBar:
    return DailyBar(
        "066570",
        date.fromisoformat(day),
        close,
        close,
        close,
        close,
        100,
        close * 100,
        "krx",
        "KOSPI",
        "unadjusted",
        datetime(2026, 6, 30, tzinfo=UTC),
    )


def test_r14_reads_future_prices_only_after_durable_forecast_and_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmp_path.chmod(0o700)
    root = tmp_path / "run"
    pin = stage(
        root,
        tmp_path / "pin",
        {},
        {"066570": [bar(d, 1000 + i * 200).to_dict() for i, d in enumerate(DAYS)]},
    )
    prices = Prices(root / PRICES, _file_sha256(root / PRICES))
    reads: list[tuple[str, str]] = []
    original = prices._rows

    def spy(ticker: str, start: str, end: str) -> list[DailyBar]:
        reads.append((start, end))
        return original(ticker, start, end)

    monkeypatch.setattr(prices, "_rows", spy)
    with journal(root, pin, write=True) as log:
        assert [b.trading_date.isoformat() for b in prices.inputs("066570", DAYS[:1])] == DAYS[:1]
        with pytest.raises(ValueError, match="r14_forecast_must_be_durably_sealed"):
            prices.outcome(log, "forecast", DAYS[7])
        log.append(
            "forecast",
            "forecast",
            dict(
                ticker="066570",
                horizon=5,
                input_day=DAYS[0],
                entry=DAYS[1],
                target=DAYS[6],
                outcome_sessions=DAYS[2:7],
                available_day=DAYS[7],
                features=(0.5,),
                scores={"rf": 0.49, "candidate": 0.5},
                models={},
                regimes=("up_trend",),
                feature_hash=digest([0.5]),
                source_pin=digest("test"),
                simulated_at="treated-as-history",
            ),
        )
        with pytest.raises(ValueError, match="r14_outcome_not_available"):
            prices.outcome(log, "forecast", DAYS[6])
        first = log.head
        assert reads == [(DAYS[0], DAYS[0])]
        with pytest.raises(sqlite3.IntegrityError, match="immutable replay events"):
            log.db.execute("UPDATE events SET body='{}'")
    with journal(root, pin, write=True) as log:
        assert log.head == first
        assert log.sealed_forecast("forecast")["features"] == [0.5]
        released(log, prices, "forecast", DAYS[7])
        outcome = log.get("experience")["forecast"]
        assert (outcome["entry_close"], outcome["target_close"], outcome["label"]) == (
            1200,
            2200,
            1,
        )
        assert outcome["correctness"] == {"rf": False, "candidate": True}
        assert outcome["forecast_seal"] == first
        assert reads[-1] == (DAYS[1], DAYS[6])
        with pytest.raises(ValueError, match="r14_duplicate_event"):
            log.append("experience", "forecast", {})
        head = log.head
    with journal(root, pin) as log:
        assert log.head == head
        assert set(log.get("forecast")) == set(log.get("experience")) == {"forecast"}


def test_r14_training_inputs_require_prior_maturity_and_disjoint_entry_intervals() -> None:
    first = dict(entry="2026-05-04", target="2026-05-12", available_day="2026-05-13", label=1)
    overlap = dict(entry="2026-05-12", target="2026-05-20", available_day="2026-05-21", label=0)
    recent = dict(entry="2026-05-13", target="2026-05-21", available_day="2026-05-22", label=0)
    neutral = dict(entry="2026-05-29", target="2026-06-05", available_day="2026-06-08", label=None)
    rows = [dict(horizon=5, **row) for row in (recent, neutral, overlap, first)]
    assert eligible(rows, "2026-05-13", 5) == []
    assert eligible(rows, "2026-05-22", 5) == [rows[-1]]
    assert eligible(rows, "2026-06-09", 5) == [rows[-1], rows[0]]
    assert eligible(rows, "2026-06-09", 1) == []
