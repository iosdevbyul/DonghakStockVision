"""Private, append-only price evidence and a bounded secondary collection run."""

import hashlib
import json
import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.providers.base import ProviderError, RawPage
from donghak_stock_vision.providers.supplemental import (
    ATTRIBUTION,
    INTERVALS,
    LICENSE,
    MARKETS,
    MIN_REFRESH,
    PROVIDERS,
    SOURCE,
    AikstockdataProvider,
    ParsedHistory,
    SupplementalProvider,
    history_document,
    ticker_code,
)
from donghak_stock_vision.storage.operational_market import OperationalMarketStore, _private, _root
from donghak_stock_vision.storage.research_resources import lock
from donghak_stock_vision.storage.sqlite import RAW_SCHEMA, archive_raw_page

DB = "supplemental-market.sqlite3"
COMPARISON_SCHEMA = """
CREATE TABLE IF NOT EXISTS comparisons (
    sha256 TEXT PRIMARY KEY, observed_at TEXT NOT NULL, report TEXT NOT NULL
);
"""
APP_ID = 0x4453564D
DEFAULT_LISTINGS = ("001620:KOSPI", "002020:KOSPI", "010100:KOSPI", "066570:KOSPI")
FIELDS = ("open", "high", "low", "close", "volume")
SCHEMA = (
    RAW_SCHEMA
    + """
CREATE UNIQUE INDEX IF NOT EXISTS unique_market_response ON raw_pages(provider,ticker,sha256);
CREATE TABLE IF NOT EXISTS listings (
    source TEXT NOT NULL, ticker TEXT NOT NULL, exchange TEXT NOT NULL,
    PRIMARY KEY(source,ticker)
);
CREATE TABLE IF NOT EXISTS daily_index (
    source TEXT NOT NULL, ticker TEXT NOT NULL, trading_date TEXT NOT NULL,
    raw_id INTEGER NOT NULL REFERENCES raw_pages(id), row_number INTEGER NOT NULL,
    value_sha TEXT NOT NULL, incomplete INTEGER NOT NULL,
    PRIMARY KEY(source,ticker,trading_date),
    FOREIGN KEY(source,ticker) REFERENCES listings(source,ticker)
);
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, ticker TEXT NOT NULL,
    started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, http INTEGER,
    retry_at TEXT, etag TEXT, last_modified TEXT,
    new_count INTEGER NOT NULL DEFAULT 0, duplicate_count INTEGER NOT NULL DEFAULT 0,
    conflicts INTEGER NOT NULL DEFAULT 0, invalid INTEGER NOT NULL DEFAULT 0,
    missing_ohlcv INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS requests_ticker ON requests(source,ticker,started_at DESC);
CREATE TABLE IF NOT EXISTS comparisons (
    sha256 TEXT PRIMARY KEY, observed_at TEXT NOT NULL, report TEXT NOT NULL
);
"""
)


@contextmanager
def connect(root: Path, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    root = _root(root)
    if write:
        root.mkdir(mode=0o700, exist_ok=True)
    _private(root, directory=True)
    db = root / DB
    if write and not db.exists():
        try:
            os.close(os.open(db, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    _private(db, directory=False)
    with closing(
        sqlite3.connect(db.as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True, timeout=5)
    ) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        if write:
            app_id = con.execute("PRAGMA application_id").fetchone()[0]
            if app_id == 0:
                require(
                    con.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None,
                    "unexpected_market_database",
                )
                con.executescript(
                    f"BEGIN IMMEDIATE;\n{SCHEMA}{COMPARISON_SCHEMA}"
                    f"\nPRAGMA application_id={APP_ID};\nCOMMIT;"
                )
            else:
                require(app_id == APP_ID, "unexpected_market_database")
            con.execute(COMPARISON_SCHEMA)
            con.execute("PRAGMA max_page_count=65536")  # 256 MiB at the default 4 KiB page size.
        else:
            require(
                con.execute("PRAGMA application_id").fetchone()[0] == APP_ID,
                "unexpected_market_database",
            )
            con.execute("PRAGMA query_only=ON")
        yield con


def _listing(value: str) -> tuple[str, str]:
    ticker, _, exchange = value.partition(":")
    require(exchange in MARKETS, "explicit_korean_market_required")
    return ticker_code(ticker), exchange


def _index(
    con: sqlite3.Connection,
    request: str,
    source: str,
    ticker: str,
    page: RawPage,
    history: ParsedHistory,
) -> tuple[int, int, int]:
    raw_hash = hashlib.sha256(page.body).hexdigest()
    existing = con.execute(
        "SELECT id FROM raw_pages WHERE provider=? AND ticker=? AND sha256=?",
        (source, ticker, raw_hash),
    ).fetchone()
    raw_id = existing[0] if existing else archive_raw_page(con, request, source, ticker, page)
    new = duplicate = conflicts = 0
    for ordinal, bar in history.rows:
        day = bar.trading_date.isoformat()
        fields = [getattr(bar, name) for name in FIELDS]
        signature = hashlib.sha256(json.dumps(fields).encode()).hexdigest()
        inserted = con.execute(
            "INSERT OR IGNORE INTO daily_index VALUES(?,?,?,?,?,?,?)",
            (source, ticker, day, raw_id, ordinal, signature, int(None in fields)),
        ).rowcount
        if inserted:
            new += 1
        else:
            prior = con.execute(
                "SELECT value_sha FROM daily_index WHERE source=? AND ticker=? AND trading_date=?",
                (source, ticker, day),
            ).fetchone()
            duplicates_value = prior[0] == signature
            duplicate += int(duplicates_value)
            conflicts += int(not duplicates_value)
    return new, duplicate, conflicts


def collect(
    root: Path,
    listings: list[str],
    *,
    source: str = SOURCE,
    interval: str = "1d",
    provider: SupplementalProvider | None = None,
) -> list[dict[str, Any]]:
    require(source in PROVIDERS, "unknown_provider")
    require(source == SOURCE, "provider_collection_unavailable")
    require(interval in INTERVALS and interval == "1d", "provider_interval_unsupported")
    selected = dict(_listing(value) for value in listings)
    require(
        1 <= len(selected) <= 6 and len(selected) == len(listings),
        "bounded_unique_listings_required",
    )
    provider = provider or AikstockdataProvider()
    require(provider.name == source, "collection_provider_mismatch")
    root = _root(root)
    root.mkdir(mode=0o700, exist_ok=True)
    _private(root, directory=True)
    with lock(root, ".market-collector.lock"), connect(root, write=True) as con:
        with con:
            for ticker, exchange in selected.items():
                con.execute(
                    "INSERT OR IGNORE INTO listings VALUES(?,?,?)", (source, ticker, exchange)
                )
                registered = con.execute(
                    "SELECT exchange FROM listings WHERE source=? AND ticker=?", (source, ticker)
                ).fetchone()[0]
                require(registered == exchange, "listing_market_conflict")
        return [_collect_one(con, provider, ticker) for ticker in selected]


def _collect_one(
    con: sqlite3.Connection,
    provider: SupplementalProvider,
    ticker: str,
) -> dict[str, Any]:
    source = provider.name
    now = datetime.now(UTC)
    prior = con.execute(
        "SELECT * FROM requests WHERE source=? AND ticker=? ORDER BY started_at DESC LIMIT 1",
        (source, ticker),
    ).fetchone()
    circuit = con.execute(
        "SELECT MAX(retry_at) FROM requests WHERE source=? "
        "AND (http IN (401,403,429) OR http>=500)",
        (source,),
    ).fetchone()[0]
    blocked_until = max(circuit or "", (prior["retry_at"] or "") if prior else "")
    if blocked_until > now.isoformat():
        return dict(ticker=ticker, status="backoff", requests=0, next_request_at=blocked_until)
    if prior and datetime.fromisoformat(prior["started_at"]) + MIN_REFRESH > now:
        return dict(ticker=ticker, status="already_checked", requests=0)
    conditional = con.execute(
        "SELECT etag,last_modified FROM requests WHERE source=? AND ticker=? AND status='ok' "
        "ORDER BY started_at DESC LIMIT 1",
        (source, ticker),
    ).fetchone()
    identity = uuid.uuid4().hex
    with con:
        con.execute(
            "INSERT INTO requests(id,source,ticker,started_at,status) VALUES(?,?,?,?,?)",
            (identity, source, ticker, now.isoformat(), "interrupted_or_running"),
        )
    response = None
    parsed = None
    retry_at = None
    try:
        response = provider.fetch(
            ticker,
            etag=conditional[0] if conditional else None,
            last_modified=conditional[1] if conditional else None,
        )
        retry_at = response.retry_at
        code = response.status
        if code == 200 and response.page is not None:
            parsed = provider.parse(response.page, ticker)
            state = "ok" if parsed.rows else "invalid_data" if parsed.invalid else "no_data"
        else:
            state = {
                304: "not_modified",
                401: "access_denied",
                403: "access_denied",
                404: "listing_not_found",
                429: "rate_limited",
            }.get(code, "service_unavailable" if code >= 500 else "unexpected_response")
            if code in (401, 403, 429) or code >= 500:
                retry_at = max(retry_at or now, now + MIN_REFRESH)
    except ProviderError as error:
        state = str(error)
    except (ValueError, TypeError) as error:
        state = (
            "permissions_unverified"
            if str(error) == "source_permission_changed"
            else "invalid_response"
        )
    finished = datetime.now(UTC)
    counts = (0, 0, 0)
    if state not in ("ok", "not_modified") and retry_at is None:
        retry_at = finished + MIN_REFRESH
    with con:
        if parsed is not None and response is not None and response.page is not None:
            counts = _index(con, identity, source, ticker, response.page, parsed)
        con.execute(
            "UPDATE requests SET finished_at=?,status=?,http=?,retry_at=?,etag=?,last_modified=?,"
            "new_count=?,duplicate_count=?,conflicts=?,invalid=?,missing_ohlcv=? WHERE id=?",
            (
                finished.isoformat(),
                state,
                response.status if response else None,
                retry_at.isoformat() if retry_at else None,
                response.etag if response else None,
                response.last_modified if response else None,
                *counts,
                parsed.invalid if parsed else 0,
                parsed.missing_ohlcv if parsed else 0,
                identity,
            ),
        )
    return dict(
        ticker=ticker,
        status=state,
        requests=1,
        http=response.status if response else None,
        new=counts[0],
        duplicates=counts[1],
        conflicts=counts[2],
        invalid=parsed.invalid if parsed else 0,
    )


def _selection(
    ticker: str | None,
    source: str,
    interval: str,
    start: date | None,
    end: date | None,
    as_of: datetime | None,
) -> tuple[str, list[str]]:
    require(source == SOURCE, "supplemental_source_has_no_local_prices")
    require(interval in INTERVALS, "invalid_interval")
    require(start is None or end is None or start <= end, "inverted_market_data_range")
    where, args = ["i.source=?"], [source]
    if interval != "1d":
        where.append("0")
    for key, value in (
        ("i.ticker=?", ticker_code(ticker) if ticker is not None else None),
        ("i.trading_date>=?", start.isoformat() if start else None),
        ("i.trading_date<=?", end.isoformat() if end else None),
    ):
        if value is not None:
            where.append(key)
            args.append(value)
    if as_of is not None:
        require(as_of.utcoffset() is not None, "aware_as_of_required")
        where.append("r.collected_at<=?")
        args.append(as_of.astimezone(UTC).isoformat())
    return " AND ".join(where), args


def bars(
    root: Path,
    *,
    ticker: str | None = None,
    source: str = SOURCE,
    interval: str = "1d",
    start: date | None = None,
    end: date | None = None,
    as_of: datetime | None = None,
    limit: int = 100,
    offset: int = 0,
    latest: bool = False,
) -> dict[str, Any]:
    require(1 <= limit <= 500 and 0 <= offset <= 100000, "market_data_page_bounds")
    where, args = _selection(ticker, source, interval, start, end, as_of)
    if latest:
        where += """ AND i.trading_date=(SELECT MAX(p.trading_date) FROM daily_index p
          WHERE p.source=i.source AND p.ticker=i.ticker)"""
    with connect(root) as con:
        tables = "daily_index i JOIN raw_pages r ON r.id=i.raw_id"
        count = con.execute(f"SELECT COUNT(*) FROM {tables} WHERE {where}", args).fetchone()[0]
        cursor = con.execute(
            f"SELECT i.*,r.collected_at,l.exchange FROM {tables} "
            "JOIN listings l ON l.source=i.source AND l.ticker=i.ticker "
            f"WHERE {where} ORDER BY i.trading_date,i.ticker LIMIT ? OFFSET ?",
            (*args, limit, offset),
        )
        pages: dict[int, tuple[str, dict[str, Any]]] = {}
        items = []
        for row in cursor:
            raw_id = row["raw_id"]
            if raw_id not in pages:
                raw, pin = con.execute(
                    "SELECT body,sha256 FROM raw_pages WHERE id=?", (raw_id,)
                ).fetchone()
                require(hashlib.sha256(raw).hexdigest() == pin, "supplemental_source_sha_mismatch")
                # At most one response per selected source revision, with a strict body limit.
                if len(pages) >= 8:
                    pages.clear()
                pages[raw_id] = pin, history_document(raw, row["ticker"])
            pin, doc = pages[raw_id]
            values = dict(zip(doc["columns"], doc["rows"][row["row_number"]], strict=True))
            require(
                date.fromisoformat(values["date"]).isoformat() == row["trading_date"]
                and hashlib.sha256(json.dumps([values.get(k) for k in FIELDS]).encode()).hexdigest()
                == row["value_sha"],
                "supplemental_index_mismatch",
            )
            items.append(
                dict(
                    ticker=row["ticker"],
                    exchange=row["exchange"],
                    source=source,
                    interval="1d",
                    kind="settled_daily" if not latest else "latest_settled_snapshot",
                    timestamp=None,
                    trading_date=row["trading_date"],
                    observed_at=row["collected_at"],
                    **{name: values.get(name) for name in FIELDS},
                    trading_value=None,
                    currency="KRW",
                    session_type="unknown",
                    adjusted=False,
                    delayed=True,
                    delay_seconds=None,
                    is_final=True,
                    source_symbol=row["ticker"],
                    provider_version=doc["schema_version"],
                    raw_reference=pin,
                    source_url=AikstockdataProvider.url(row["ticker"]),
                )
            )
    return dict(
        items=items,
        total=count,
        limit=limit,
        offset=offset,
        next_offset=offset + limit if offset + limit < count else None,
        source_license=LICENSE,
        attribution=ATTRIBUTION,
        training_eligible=False,
    )


def coverage(root: Path) -> list[dict[str, Any]]:
    with connect(root) as con:
        return [
            dict(row)
            for row in con.execute(
                "SELECT l.source,l.ticker,l.exchange,COUNT(i.trading_date) observation_count,"
                "MIN(i.trading_date) first_date,MAX(i.trading_date) last_date,"
                "MAX(r.collected_at) last_observed_at,"
                "COALESCE(SUM(i.incomplete),0) incomplete_ohlcv "
                "FROM listings l LEFT JOIN daily_index i USING(source,ticker) "
                "LEFT JOIN raw_pages r ON r.id=i.raw_id "
                "GROUP BY l.source,l.ticker ORDER BY l.ticker"
            )
        ]


def collection_status(root: Path) -> dict[str, Any]:
    with connect(root) as con:
        last = [
            dict(row)
            for row in con.execute(
                "SELECT q.id,q.source,q.ticker,q.started_at,q.finished_at,q.status,"
                "q.http,q.retry_at,"
                "q.new_count,q.duplicate_count,q.conflicts,q.invalid,q.missing_ohlcv,"
                "(SELECT MAX(s.finished_at) FROM requests s WHERE s.source=q.source "
                "AND s.ticker=q.ticker "
                "AND s.status IN ('ok','not_modified')) last_success_at "
                "FROM requests q WHERE q.id=(SELECT p.id FROM requests p WHERE p.source=q.source "
                "AND p.ticker=q.ticker ORDER BY started_at DESC LIMIT 1) ORDER BY q.ticker"
            )
        ]
        totals = dict(
            con.execute(
                "SELECT COUNT(*) requests,COALESCE(SUM(new_count),0) new_observations,"
                "COALESCE(SUM(duplicate_count),0) duplicates,COALESCE(SUM(conflicts),0) conflicts,"
                "COALESCE(SUM(invalid),0) invalid FROM requests"
            ).fetchone()
        )
        comparison_count = con.execute("SELECT COUNT(*) FROM comparisons").fetchone()[0]
    return dict(
        latest=last,
        totals=totals,
        database_bytes=(_root(root) / DB).stat().st_size,
        comparisons=comparison_count,
    )


def receipted_krx(krx_root: Path, ticker: str, start: date, end: date) -> list[sqlite3.Row]:
    """Retain the existing official capture origin and receipt binding."""
    with closing(OperationalMarketStore(krx_root)) as official:
        return official.connection.execute(
            "SELECT o.trading_date,o.market,o.payload,"
            "json_extract(b.document,'$.request.source_capture.receipt_pin') receipt_pin "
            "FROM market_observations o JOIN ingestion_batches b ON b.raw_id=o.primary_raw_id "
            "WHERE o.ticker=? AND o.trading_date BETWEEN ? AND ? "
            "AND json_extract(b.document,'$.request.source_capture.origin')="
            "'real_provider_https_local_capture' ORDER BY o.trading_date",
            (ticker_code(ticker), start.isoformat(), end.isoformat()),
        ).fetchall()


def compare(
    root: Path,
    krx_root: Path,
    *,
    ticker: str,
    start: date,
    end: date,
) -> dict[str, Any]:
    require(0 <= (end - start).days <= 90, "bounded_comparison_dates_required")
    supplemental = bars(root, ticker=ticker, start=start, end=end, limit=100)["items"]
    exchange = supplemental[0]["exchange"] if supplemental else None
    published = receipted_krx(krx_root, ticker, start, end)
    external = {row["trading_date"]: row for row in supplemental}
    evidence: list[dict[str, Any]] = []
    covered: set[str] = set()
    for day, market, payload, receipt in published:
        if exchange is not None and market != exchange:
            continue
        covered.add(day)
        secondary = external.get(day)
        if secondary is None:
            evidence.append(
                dict(trading_date=day, state="supplemental_missing", krx_receipt=receipt)
            )
            continue
        krx_data = json.loads(payload)
        comparable = krx_data.get("adjustment") == "unadjusted"
        fields = (
            {
                key: dict(
                    krx=krx_data[key],
                    supplemental=secondary[key],
                    match=(krx_data[key] == secondary[key]) if secondary[key] is not None else None,
                )
                for key in FIELDS
            }
            if comparable
            else {}
        )
        available = [v["match"] for v in fields.values() if v["match"] is not None]
        state = (
            (
                "mismatch"
                if False in available
                else "exact_values"
                if len(available) == len(FIELDS)
                else "partial_match"
            )
            if comparable
            else "adjustment_unverified"
        )
        evidence.append(
            dict(
                trading_date=day,
                exchange=market,
                state=state,
                fields=fields,
                session_equivalence_verified=False,
                krx_receipt=receipt,
                supplemental_raw=secondary["raw_reference"],
            )
        )
    evidence.extend(
        dict(trading_date=day, state="verified_krx_missing", supplemental_raw=row["raw_reference"])
        for day, row in external.items()
        if day not in covered
    )
    return dict(
        ticker=ticker,
        items=sorted(evidence, key=lambda item: item["trading_date"]),
        attribution=ATTRIBUTION,
        source_license=LICENSE,
        baseline="official_krx_local_receipted",
        official_substitution=False,
    )


def record_comparison(root: Path, report: dict[str, Any]) -> str:
    document = json.dumps(report, ensure_ascii=False, sort_keys=True, allow_nan=False)
    pin = hashlib.sha256(document.encode()).hexdigest()
    with connect(root, write=True) as con, con:
        con.execute(
            "INSERT OR IGNORE INTO comparisons VALUES(?,?,?)",
            (pin, datetime.now(UTC).isoformat(), document),
        )
    return pin
