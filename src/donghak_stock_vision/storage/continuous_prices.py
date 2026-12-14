"""Private, source-specific daily price capture and recovery for KOSPI and KOSDAQ."""

import csv
import hashlib
import json
import os
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.provider_migration import FIELDS
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.providers.forward_capture import capture_client, transport_failure
from donghak_stock_vision.providers.market_data_files import (
    CATALOG,
    catalog_dates,
    parse_public_markets,
)
from donghak_stock_vision.providers.supplemental import ATTRIBUTION, LICENSE
from donghak_stock_vision.storage.market_data_files import _download, sessions
from donghak_stock_vision.storage.operational_market import _private
from donghak_stock_vision.storage.research_resources import lock

DAYS_TO_CHECK = 45
FILES_PER_RUN = 5
CATALOG_LIMIT = 2 * 1024**2
RETRY_DELAY = timedelta(hours=4)
MINIMUM_COMPLETE = {"KOSPI": 800, "KOSDAQ": 1500}
SCHEMA = """
CREATE TABLE IF NOT EXISTS catalogs (
    sha TEXT PRIMARY KEY, received_at TEXT NOT NULL, raw BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS price_files (
    day TEXT NOT NULL, attempt INTEGER NOT NULL,
    started_at TEXT NOT NULL, completed_at TEXT, status TEXT NOT NULL,
    http_status INTEGER, error TEXT, source_url TEXT, body_sha TEXT, raw BLOB,
    catalog_sha TEXT NOT NULL REFERENCES catalogs(sha), calendar_pin TEXT NOT NULL,
    PRIMARY KEY(day, attempt)
);
CREATE TABLE IF NOT EXISTS public_bars (
    day TEXT NOT NULL, market TEXT NOT NULL, ticker TEXT NOT NULL, attempt INTEGER NOT NULL,
    open INTEGER, high INTEGER, low INTEGER, close INTEGER NOT NULL, volume INTEGER,
    trade_value INTEGER, PRIMARY KEY(day, market, ticker),
    FOREIGN KEY (day, attempt) REFERENCES price_files (day, attempt)
);
"""


def calendar_references(
    start: date, end: date, calendar_root: Path, pin_root: Path
) -> list[tuple[Path, Path, Path]]:
    months = {(start + timedelta(days=i)).strftime("%Y-%m") for i in range((end - start).days + 1)}
    return [
        (calendar_root / f"{m}.html", calendar_root / f"{m}.json", pin_root / f"kind-{m}.pin")
        for m in sorted(months)
    ]


def _catalog(client: httpx.Client) -> tuple[bytes, set[date]]:
    raw = bytearray()
    with client.stream("GET", CATALOG, headers={"Accept": "application/json"}) as response:
        response.raise_for_status()
        require(response.status_code == 200, "public_catalog_http_status")
        for block in response.iter_bytes():
            require(len(raw) + len(block) <= CATALOG_LIMIT, "public_catalog_response_limit")
            raw.extend(block)
    document = json.loads(raw)
    require(isinstance(document, dict), "public_catalog_schema")
    return bytes(raw), catalog_dates(document)


def _next_attempt(db: sqlite3.Connection, day: date, now: datetime) -> int | None:
    previous = db.execute(
        """SELECT attempt, status, COALESCE(completed_at, started_at)
           FROM price_files WHERE day=? ORDER BY attempt DESC LIMIT 1""",
        (day.isoformat(),),
    ).fetchone()
    if previous is None:
        return 1
    attempt, status, stamp = previous
    if status in ("STARTED", "RETRYABLE") and attempt < 2:
        if datetime.fromisoformat(stamp) + RETRY_DELAY <= now:
            return 2
    return None


def _capture(
    db: sqlite3.Connection,
    client: httpx.Client,
    day: date,
    attempt: int,
    catalog_sha: str,
    calendar_pin: str,
) -> dict[str, Any]:
    key = day.isoformat(), attempt
    with db:
        db.execute(
            """INSERT INTO price_files(day,attempt,started_at,status,catalog_sha,calendar_pin)
               VALUES(?,?,?,'STARTED',?,?)""",
            (*key, datetime.now(UTC).isoformat(), catalog_sha, calendar_pin),
        )
    body, detail = _download(client, day)
    candidate = {}
    error = detail["error"]
    code = detail["http_status"]
    if error is None:
        try:
            candidate = parse_public_markets(body, day)
            full = Counter(
                market
                for (market, _), row in candidate.items()
                if all(value is not None for value in row.values())
            )
            require(
                all(full[m] >= count for m, count in MINIMUM_COMPLETE.items()),
                "public_price_coverage_below_floor",
            )
        except (ValueError, csv.Error):
            error = "public_price_validation_rejected"
    transient = (
        code is None
        and error
        in {
            "connect_error",
            "connect_timeout",
            "read_timeout",
            "read_error",
            "remote_protocol_error",
        }
    ) or code in {408, 425, 500, 502, 503, 504}
    state = ("RETRYABLE" if transient and attempt == 1 else "FAILED") if error else "VERIFIED"
    digest = hashlib.sha256(body).hexdigest()
    with db:
        db.execute(
            """UPDATE price_files SET completed_at=?,status=?,http_status=?,error=?,source_url=?,
                   body_sha=?,raw=? WHERE day=? AND attempt=?""",
            (detail["completed_at"], state, code, error, detail["source_url"], digest, body, *key),
        )
        if state == "VERIFIED":
            db.executemany(
                "INSERT INTO public_bars VALUES(?,?,?,?,?,?,?,?,?,?)",
                [
                    (key[0], market, ticker, attempt, *(values[field] for field in FIELDS))
                    for (market, ticker), values in candidate.items()
                ],
            )
    return {
        "day": key[0],
        "state": state,
        "attempt": attempt,
        "http_status": code,
        "raw_sha256": digest,
        "error": error,
        "completed_at": detail["completed_at"],
        "by_market": dict(Counter(market for market, _ in candidate)) if not error else {},
    }


def _daily(
    db: sqlite3.Connection,
    client: httpx.Client,
    days: dict[date, str],
    now: datetime,
) -> dict[str, Any]:
    raw, available = _catalog(client)
    digest = hashlib.sha256(raw).hexdigest()
    with db:
        db.execute("INSERT OR IGNORE INTO catalogs VALUES(?,?,?)", (digest, now.isoformat(), raw))
    captures: list[dict[str, Any]] = []
    for day in sorted(days.keys() & available):
        attempt = _next_attempt(db, day, now)
        if attempt is None:
            continue
        if captures:
            time.sleep(1.0)
        result = _capture(db, client, day, attempt, digest, days[day])
        captures.append(result)
        if result["error"] or len(captures) == FILES_PER_RUN:
            break
    complete = {
        date.fromisoformat(row[0])
        for row in db.execute("SELECT day FROM price_files WHERE status='VERIFIED'")
    }
    return {
        "state": ("PARTIAL" if any(row["error"] for row in captures) else "CAPTURED")
        if captures
        else "NO_NEW_FILES",
        "catalog_requests": 1,
        "price_requests": len(captures),
        "catalog_sha256": digest,
        "newest_published": max(available).isoformat() if available else None,
        "unpublished": [d.isoformat() for d in sorted(days.keys() - available - complete)],
        "missing": [d.isoformat() for d in sorted(days.keys() - complete)],
        "last_success": max(complete).isoformat() if complete else None,
        "captures": captures,
        "license": LICENSE,
        "attribution": ATTRIBUTION,
    }


def run(
    root: Path,
    start: date,
    calendar_root: Path,
    pin_root: Path,
    *,
    now: datetime | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    require(root.is_absolute() and root.resolve() == root, "canonical_public_price_root")
    _private(root, directory=True)
    now = now or datetime.now(UTC)
    today = now.astimezone(SEOUL).date()
    end = today - timedelta(days=1)
    start = max(start, end - timedelta(days=DAYS_TO_CHECK - 1))
    require(start <= end, "continuous_price_no_completed_window")
    days = sessions(calendar_references(start, end, calendar_root, pin_root), start, end)
    path = root / "public-prices.sqlite3"
    with lock(root, ".public-prices.lock"):
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
        _private(path, directory=False)
        with closing(sqlite3.connect(path)) as db, capture_client(transport=transport) as client:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA)
            try:
                return _daily(db, client, days, now) | {"checked_at": now.isoformat()}
            except httpx.HTTPStatusError as exc:
                return {
                    "state": "CATALOG_FAILED",
                    "http_status": exc.response.status_code,
                    "checked_at": now.isoformat(),
                    "price_requests": 0,
                }
            except httpx.TransportError as exc:
                return {
                    "state": "CATALOG_FAILED",
                    **transport_failure(exc),
                    "checked_at": now.isoformat(),
                    "price_requests": 0,
                }
            except (ValueError, httpx.DecodingError) as exc:
                return {
                    "state": "CATALOG_FAILED",
                    "error": type(exc).__name__,
                    "checked_at": now.isoformat(),
                    "price_requests": 0,
                }


def official_fallback(path: Path) -> dict[str, Any]:
    """Inspect the independently scheduled official feed without new provider requests."""
    _private(path, directory=False)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            """SELECT market,trading_date,count(*) FROM market_observations
               WHERE trading_date=(SELECT max(trading_date) FROM market_observations)
               GROUP BY market,trading_date ORDER BY market"""
        ).fetchall()
    return {
        "source": "existing_krx_operational",
        "provider_requests": 0,
        "latest": [{"market": market, "day": day, "rows": count} for market, day, count in rows],
    }
