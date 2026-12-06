"""Append-only replay events and price disclosure at a sealed simulation boundary."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.storage.real_market_training import _quiescent

DB = "replay.sqlite3"
GENESIS = digest("r14_replay_genesis")
SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, key TEXT NOT NULL,
    body TEXT NOT NULL, pin TEXT NOT NULL, UNIQUE(kind,key)
);
CREATE TRIGGER IF NOT EXISTS no_event_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'immutable replay events'); END;
CREATE TRIGGER IF NOT EXISTS no_event_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'immutable replay events'); END;
"""


class Journal:
    def __init__(self, db: sqlite3.Connection, plan: str) -> None:
        self.db, self.plan = db, plan
        self.head = GENESIS
        self.records: dict[str, dict[str, dict[str, Any]]] = {}
        for seq, kind, key, body, pin in db.execute(
            "SELECT seq,kind,key,body,pin FROM events ORDER BY seq LIMIT 15001"
        ):
            require(seq <= 15000, "r14_journal_limit")
            row = FrozenJSON(body).to_dict()
            require(self.expected(kind, key, row) == pin, "r14_journal_seal_mismatch")
            self.add(kind, key, row, pin)

    def expected(self, kind: str, key: str, value: dict[str, Any]) -> str:
        return digest([self.plan, self.head, kind, key, value])

    def add(self, kind: str, key: str, value: dict[str, Any], pin: str) -> None:
        self.records.setdefault(kind, {})[key] = value | {"seal": pin}
        self.head = pin

    def append(self, kind: str, key: str, value: dict[str, Any]) -> None:
        require(key not in self.get(kind) and "seal" not in value, "r14_duplicate_event")
        document = FrozenJSON.freeze(value)
        payload = document.to_dict()
        pin = self.expected(kind, key, payload)
        with self.db:
            self.db.execute(
                "INSERT INTO events(kind,key,body,pin) VALUES(?,?,?,?)",
                (kind, key, document.payload_json, pin),
            )
        self.add(kind, key, payload, pin)

    def get(self, kind: str) -> dict[str, dict[str, Any]]:
        return self.records.get(kind, {})

    def sealed_forecast(self, key: str) -> dict[str, Any]:
        value = self.get("forecast").get(key)
        retained = self.db.execute(
            "SELECT body,pin FROM events WHERE kind='forecast' AND key=?", (key,)
        ).fetchone()
        require(
            value is not None
            and retained is not None
            and (FrozenJSON(retained[0]).to_dict() | {"seal": retained[1]}) == value,
            "r14_forecast_must_be_durably_sealed",
        )
        assert value is not None
        return value


@contextmanager
def journal(root: Path, pin: str, *, write: bool = False) -> Iterator[Journal]:
    path = root / DB
    if write and not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    require(
        path.is_file()
        and path.resolve() == path
        and path.stat().st_mode & 0o077 == 0
        and path.stat().st_nlink == 1
        and path.stat().st_size <= 64 * 1024**2,
        "r14_private_journal",
    )
    with closing(
        sqlite3.connect(path.as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True, timeout=5)
    ) as db:
        if write:
            db.executescript(SCHEMA)
        yield Journal(db, pin)


class Prices:
    def __init__(self, path: Path, pin: str) -> None:
        self.path, self.pin = path, pin
        self.verify()

    def verify(self) -> None:
        _quiescent(self.path, self.pin)

    def _rows(self, ticker: str, start: str, end: str) -> list[DailyBar]:
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            return [
                DailyBar.from_dict(FrozenJSON(raw).to_dict())
                for (raw,) in db.execute(
                    "SELECT value FROM bars WHERE ticker=? AND day BETWEEN ? AND ? ORDER BY day",
                    (ticker, start, end),
                )
            ]

    def session(self, day: str, tickers: list[str]) -> dict[str, DailyBar]:
        require(bool(tickers) and len(tickers) <= 40, "replay_session_ticker_bound")
        slots = ",".join("?" for _ in tickers)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            return {
                str(ticker): DailyBar.from_dict(FrozenJSON(raw).to_dict())
                for ticker, raw in db.execute(
                    f"SELECT ticker,value FROM bars WHERE day=? AND ticker IN ({slots})",
                    (day, *tickers),
                )
            }

    def inputs(self, ticker: str, days: list[str]) -> list[DailyBar]:
        rows = self._rows(ticker, days[0], days[-1])
        require(
            [b.trading_date.isoformat() for b in rows] == days and all(b.volume > 0 for b in rows),
            "r14_input_missing_or_nontrading",
        )
        return rows

    def outcome(self, store: Journal, key: str, today: str) -> list[DailyBar]:
        value = store.sealed_forecast(key)
        require(today >= value["available_day"], "r14_outcome_not_available")
        return self._rows(value["ticker"], value["entry"], value["target"])
