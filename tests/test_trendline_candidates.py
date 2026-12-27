import hashlib
import json
import sqlite3
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from donghak_stock_vision.cli import parser
from donghak_stock_vision.market_data_cli import run
from donghak_stock_vision.storage import trendline_candidates as module
from donghak_stock_vision.storage.trendline_candidates import Bar, evaluate, scan


def bars() -> list[Bar]:
    start = date(2026, 10, 1)
    values = [Bar(start + timedelta(days=i), 89, 94, 88, 90, 100) for i in range(31)]
    values[5] = replace(values[5], high=120)
    values[15] = replace(values[15], high=110)
    values[29] = replace(values[29], close=89)
    values[30] = replace(values[30], open=91, high=103, close=100, volume=150)
    return values


def test_confirmed_pivots_and_exact_sma_boundary() -> None:
    values = bars()
    result = evaluate(list(values))
    assert result["status"] == "candidate"
    assert result["pivot_highs"] == [
        {"day": values[5].day.isoformat(), "high": 120, "confirmed": values[10].day.isoformat()},
        {"day": values[15].day.isoformat(), "high": 110, "confirmed": values[20].day.isoformat()},
    ]
    assert result["trendline"] == 95
    assert result["relative_volume20"] == 1.5
    assert result["previous_trendline"] == 96
    assert result["sma20_cross"]
    assert evaluate(list(values[:20]))["status"] == "insufficient_contiguous_history"
    assert evaluate([*values[:-1], replace(values[-1], volume=149)])["status"] == "no_breakout"


def test_sma_cross_is_not_equivalent_to_above_sma() -> None:
    values = bars()
    values[29] = replace(values[29], close=92)
    result = evaluate(list(values))
    assert result["status"] == "trendline_only"
    assert result["trendline_breakout"] and not result["sma20_cross"]


def test_missing_nontraded_and_discontinuity_reset() -> None:
    values = bars()
    assert (
        evaluate([*values[:20], None, *values[21:]])["status"] == "insufficient_contiguous_history"
    )
    assert (
        evaluate([*values[:20], replace(values[20], volume=0), *values[21:]])["status"]
        == "insufficient_contiguous_history"
    )
    assert (
        evaluate([*values[:-1], replace(values[-1], open=200, high=210, low=199, close=205)])[
            "status"
        ]
        == "insufficient_contiguous_history"
    )


def database(path: Path, values: list[Bar]) -> None:
    with sqlite3.connect(path) as db:
        db.executescript(
            """
            CREATE TABLE raw_pages(id INTEGER PRIMARY KEY,provider TEXT,source_date TEXT,
                sha256 TEXT,body BLOB);
            CREATE TABLE market_observations(market TEXT,ticker TEXT,trading_date TEXT,
                payload TEXT,reported_name TEXT,validation_status TEXT,primary_raw_id INTEGER);
            """
        )
        for i, bar in enumerate(values):
            stamp = bar.day.isoformat()
            raw = stamp.encode()
            db.execute(
                "INSERT INTO raw_pages VALUES(?,?,?,?,?)",
                (i, "krx", stamp, hashlib.sha256(raw).hexdigest(), raw),
            )
            payload = {
                "ticker": "000001",
                "trading_date": stamp,
                "provider": "krx",
                "market": "KOSPI",
                "adjustment": "unadjusted",
                "open": bar.open,
                "high": bar.high,
                "low": bar.low,
                "close": bar.close,
                "volume": bar.volume,
            }
            db.execute(
                "INSERT INTO market_observations VALUES(?,?,?,?,?,?,?)",
                (
                    "KOSPI",
                    "000001",
                    stamp,
                    json.dumps(payload),
                    "fixture",
                    "structurally_valid_unqualified",
                    i,
                ),
            )
    path.chmod(0o600)


def test_scan_latest_missing_hash_and_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    values = bars()
    path = tmp_path / "fixture.sqlite3"
    database(path, values)
    monkeypatch.setattr(module, "MIN_MARKET_ROWS", 1)
    monkeypatch.setattr(module, "sessions", lambda *_: {bar.day: "a" * 64 for bar in values})
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    result = scan(path, values[0].day, values[-1].day, [], today=date(2026, 12, 27))
    assert result["sma20_confirmed_candidates"] == 1
    assert result["research_only"] and not result["forward_signal_eligible"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    args = parser().parse_args(
        [
            "market-data",
            "trendline-candidates",
            "--official-db",
            str(path),
            "--start",
            values[0].day.isoformat(),
            "--end",
            values[-1].day.isoformat(),
            "--calendar",
            "raw",
            "source",
            "pin",
        ]
    )
    assert run(args) == 0
    assert json.loads(capsys.readouterr().out)["sma20_confirmed_candidates"] == 1
    with pytest.raises(ValueError, match="completed_operating_calendar_required"):
        scan(path, values[0].day, values[-1].day, [], today=values[-1].day)
    with sqlite3.connect(path) as db:
        db.execute(
            "DELETE FROM market_observations WHERE trading_date=?", (values[-1].day.isoformat(),)
        )
    result = scan(path, values[0].day, values[-1].day, [], today=date(2026, 12, 27))
    assert result["status"] == "latest_market_session_incomplete"
    assert not result["candidates"]
    with sqlite3.connect(path) as db:
        db.execute("UPDATE raw_pages SET sha256='wrong' WHERE id=0")
    with pytest.raises(ValueError, match="unverified_official_raw_source"):
        scan(path, values[0].day, values[-1].day, [], today=date(2026, 12, 27))


def test_session_coverage_distinguishes_missing_partial_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = bars()[:4]
    path = tmp_path / "coverage.sqlite3"
    database(path, values)
    monkeypatch.setattr(module, "MIN_MARKET_ROWS", 2)
    monkeypatch.setattr(module, "sessions", lambda *_: {bar.day: "a" * 64 for bar in values})
    with sqlite3.connect(path) as db:
        absent = values[2].day.isoformat()
        db.execute("DELETE FROM market_observations WHERE trading_date=?", (absent,))
        for bar, invalid in ((values[0], False), (values[3], True)):
            stamp = bar.day.isoformat()
            raw = db.execute(
                "SELECT payload, primary_raw_id FROM market_observations WHERE trading_date=?",
                (stamp,),
            ).fetchone()
            assert raw is not None
            payload, raw_id = raw
            item = json.loads(payload)
            item["ticker"] = "000002"
            if invalid:
                item["volume"] = 0
            db.execute(
                "INSERT INTO market_observations VALUES(?,?,?,?,?,?,?)",
                (
                    "KOSPI",
                    "000002",
                    stamp,
                    json.dumps(item),
                    "fixture2",
                    "structurally_valid_unqualified",
                    raw_id,
                ),
            )
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    result = scan(path, values[0].day, values[-1].day, [], today=date(2026, 12, 27))
    rows = result["market_session_coverage"]
    assert [x["row_status"] for x in rows] == ["minimum_met", "partial", "missing", "minimum_met"]
    assert [x["observed_rows"] for x in rows] == [2, 1, 0, 2]
    assert [x["valid_ohlcv_rows"] for x in rows] == [2, 1, 0, 1]
    assert [x["invalid_ohlcv_rows"] for x in rows] == [0, 0, 0, 1]
    assert result["missing_market_sessions"] == [
        values[1].day.isoformat(),
        values[2].day.isoformat(),
    ]
    assert result["latest_market_rows"] == 2
    assert result["status"] == "insufficient_market_history"
    assert not result["forward_signal_eligible"] and not result["model_promotion_eligible"]
    assert not result["candidates"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
