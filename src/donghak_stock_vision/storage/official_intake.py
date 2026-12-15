"""Offline, compare-only intake of operator-attested single-market KRX exports."""

import csv
import hashlib
import os
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, integer, require, sha, text, utc
from donghak_stock_vision.data.provider_migration import FIELDS
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.providers.market_data_files import FILE_LIMIT, parse_official_market
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.continuous_prices import MINIMUM_COMPLETE
from donghak_stock_vision.storage.krx_authorization import bounded
from donghak_stock_vision.storage.krx_backfill import read_pin
from donghak_stock_vision.storage.market_data_files import MAX_FILES, _private_bytes, _root
from donghak_stock_vision.storage.operational_market import _private
from donghak_stock_vision.storage.price_inventory import KRX_WHOLE
from donghak_stock_vision.storage.research_resources import lock

GRANT = "krx_private_market_exports_v2"
SOURCE = "krx_manual_whole_market_csv"
URL = "https://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd?menuId=MDC0201020101"
TERMS = "https://data.krx.co.kr/contents/MDC/INFO/informationController/MDCINFO003.cmd"
SCOPE = "Private cross_validation only; no training, inference or redistribution"
DB = "official-prices.sqlite3"
SCHEMA = """
CREATE TABLE source_scope(source TEXT PRIMARY KEY, terms TEXT NOT NULL, role TEXT NOT NULL,
  price_definition TEXT NOT NULL);
CREATE TABLE artifacts(
  path TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES source_scope, url TEXT NOT NULL,
  observed_at TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE, raw BLOB NOT NULL,
  market TEXT NOT NULL, trading_date TEXT NOT NULL, original_name TEXT NOT NULL,
  entered_at TEXT NOT NULL, calendar_pin TEXT NOT NULL, grant_pin TEXT NOT NULL,
  permission_sha256 TEXT NOT NULL, UNIQUE(market,trading_date));
CREATE TABLE prices(
  source TEXT NOT NULL REFERENCES source_scope, market TEXT NOT NULL, ticker TEXT NOT NULL,
  trading_date TEXT NOT NULL, open INTEGER NOT NULL, high INTEGER NOT NULL,
  low INTEGER NOT NULL, close INTEGER NOT NULL, volume INTEGER NOT NULL,
  trade_value INTEGER NOT NULL, artifact TEXT NOT NULL REFERENCES artifacts,
  PRIMARY KEY(market,trading_date,ticker)) WITHOUT ROWID;
"""


def _existing(path: Path) -> dict[tuple[str, str], tuple[str, int]]:
    """Read the original #290-compatible recovery delta or an earlier intake."""
    require(path.is_absolute() and path.resolve() == path, "official_archive_path")
    _private(path, directory=False)
    result = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        for market, day, digest, size in db.execute(
            """SELECT p.market,p.trading_date,a.sha256,COUNT(*)
               FROM prices p JOIN artifacts a ON a.path=p.artifact
               WHERE p.source=? AND a.source=?
               GROUP BY p.market,p.trading_date,a.sha256""",
            (SOURCE, SOURCE),
        ):
            require((market, day) not in result, "conflicting_official_archive")
            result[market, day] = (sha(digest), size)
    return result


def _known(root: Path, prior: Path | None) -> dict[tuple[str, str], tuple[str, int]]:
    path = root / DB
    require(prior != path, "official_separate_archive")
    known = _existing(prior) if prior else {}
    if path.exists():
        receipt = _existing(path)
        require(not known.keys() & receipt.keys(), "overlapping_official_archives")
        known.update(receipt)
    return known


def preview(root: Path, inbox: Path, prior: Path | None) -> dict[str, Any]:
    """Find unregistered exports without assuming the filename is a trading date."""
    _root(root)
    _root(inbox)
    known = {value[0] for value in _known(root, prior).values()}
    pending = []
    existing = []
    for path in sorted(inbox.iterdir()):
        if path.suffix.lower() != ".csv":
            continue
        _private(path, directory=False)
        digest = hashlib.sha256(bounded(path, FILE_LIMIT)).hexdigest()
        if digest in known:
            existing.append(path.name)
        else:
            pending.append(dict(file=path.name, sha256=digest))
    return dict(state="PREVIEW", pending=pending, already_stored=existing, network_requests=0)


def _store(
    root: Path,
    inbox: Path,
    grant: dict[str, Any],
    pin: str,
    calendar: dict[date, str],
    prior: Path | None,
    reviewed: datetime,
) -> dict[str, Any]:
    path = root / DB
    known = _known(root, prior)
    seen = {digest for digest, _ in known.values()}
    files = {p.name for p in inbox.iterdir() if p.suffix.lower() == ".csv"}
    reused = 0
    artifacts: list[tuple[Any, ...]] = []
    observations: list[tuple[Any, ...]] = []
    for item in grant["receipts"]:
        entry = fields(
            item,
            "file sha256 trading_date market filter source retrieved_at "
            "observations ui_first_ticker ui_first_values",
        )
        filename = text(entry["file"])
        require(filename in files, "missing_or_duplicate_official_csv")
        files.remove(filename)
        stamp = utc(entry["retrieved_at"])
        day = date.fromisoformat(text(entry["trading_date"]))
        market = text(entry["market"])
        count = integer(entry["observations"], positive=True)
        require(
            market in MINIMUM_COMPLETE
            and count >= MINIMUM_COMPLETE[market]
            and entry["filter"] == ("전체" if market == "KOSDAQ" else "KOSPI")
            and entry["source"] == URL
            and day in calendar
            and day < stamp.astimezone(SEOUL).date()
            and stamp <= reviewed,
            "official_export_scope",
        )
        digest = sha(entry["sha256"])
        raw = _private_bytes(inbox / filename, digest, FILE_LIMIT)
        try:
            rows = parse_official_market(raw, day, market)
        except csv.Error as exc:
            raise ValueError("invalid_official_csv") from exc
        first = next(iter(rows), None)
        sample = entry["ui_first_values"]
        require(
            len(rows) == count
            and first is not None
            and first == entry["ui_first_ticker"]
            and isinstance(sample, list)
            and all(type(v) is int for v in sample)
            and [rows[first][key] for key in FIELDS] == sample,
            "official_screen_or_count_mismatch",
        )
        key = market, day.isoformat()
        if key in known:
            require(known[key] == (digest, count), "official_session_conflict")
            reused += 1
            continue
        require(digest not in seen, "official_file_rebound")
        seen.add(digest)
        known[key] = (digest, count)
        name = f"{DB}:artifacts:{digest}"
        artifacts.append(
            (
                name,
                SOURCE,
                URL,
                stamp.isoformat(),
                digest,
                raw,
                *key,
                filename,
                datetime.now(UTC).isoformat(),
                calendar[day],
                pin,
                grant["permission_sha256"],
            )
        )
        observations.extend(
            (SOURCE, market, ticker, key[1], *(bar[field] for field in FIELDS), name)
            for ticker, bar in rows.items()
        )
    if observations:
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
        _private(path, directory=False)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        db.execute(statement)
                db.execute(
                    "INSERT INTO source_scope VALUES(?,?,?,?)", (SOURCE, TERMS, SCOPE, KRX_WHOLE)
                )
            require(
                db.execute("SELECT * FROM source_scope").fetchall()
                == [(SOURCE, TERMS, SCOPE, KRX_WHOLE)],
                "invalid_intake_store",
            )
            db.executemany("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", artifacts)
            db.executemany("INSERT INTO prices VALUES(?,?,?,?,?,?,?,?,?,?,?)", observations)
    return dict(
        state="IMPORTED" if observations else "NO_NEW_FILES",
        observations=len(observations),
        files_added=len(artifacts),
        already_stored=reused,
        unbound_files=sorted(files),
        network_requests=0,
        role="cross_validation",
        training_eligible=False,
    )


def import_folder(
    root: Path,
    inbox: Path,
    grant_path: Path,
    pin_path: Path,
    calendar: dict[date, str],
    *,
    prior: Path | None = None,
) -> dict[str, Any]:
    _root(root)
    _root(inbox)
    require(
        pin_path.parent != grant_path.parent
        and not pin_path.is_relative_to(root)
        and not pin_path.is_relative_to(inbox),
        "market_file_independent_owner_pin",
    )
    pin = read_pin(pin_path)
    grant = fields(
        pinned_document(grant_path, pin, 64 * 1024),
        "version operator_id role reviewed_at permission permission_sha256 receipts",
    )
    reviewed = utc(grant["reviewed_at"])
    require(
        grant["version"] == GRANT
        and bool(text(grant["operator_id"]))
        and grant["role"] == "cross_validation"
        and reviewed <= datetime.now(UTC)
        and isinstance(grant["receipts"], list)
        and 0 < len(grant["receipts"]) <= MAX_FILES,
        "invalid_official_folder_grant",
    )
    _private_bytes(Path(text(grant["permission"])), grant["permission_sha256"], 2 * 1024**2)
    with lock(root, ".market-files.lock"):
        return _store(root, inbox, grant, pin, calendar, prior, reviewed)
