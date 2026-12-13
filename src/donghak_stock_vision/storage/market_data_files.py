"""Capture, register and compare private copies of keyless and operator-supplied files."""

import csv
import hashlib
import json
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.historical_readiness import CalendarMonthSource
from donghak_stock_vision.backtest.validation import fields, require, sha, utc
from donghak_stock_vision.data.provider_migration import (
    FIELDS,
    MARKET_FILE_COMPARISON,
    PEERS,
    summarize_pairs,
)
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.providers.forward_capture import capture_client, transport_failure
from donghak_stock_vision.providers.market_data_files import (
    CATALOG,
    FILE_LIMIT,
    OFFICIAL_CSV,
    PUBLIC_CSV,
    catalog_dates,
    evidence_labels,
    parse_day,
    public_url,
)
from donghak_stock_vision.providers.supplemental import ATTRIBUTION, LICENSE
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.krx_authorization import bounded
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.operational_market import _private
from donghak_stock_vision.storage.provider_migration import _write_raw
from donghak_stock_vision.storage.research_resources import lock
from donghak_stock_vision.storage.supplemental_market import receipted_krx

MANUAL_GRANT = "krx_private_csv_comparison_approval_v1"
RECEIPT = "market_file_receipt_v1"
MAX_FILES = 30
MAX_WINDOW = 90
REQUEST_INTERVAL_SECONDS = 1.0  # Serial pilot; a provider rejection stops the batch.


def _root(root: Path) -> None:
    require(root.is_absolute() and root.resolve() == root, "canonical_market_file_root")
    _private(root, directory=True)


def _private_bytes(path: Path, pin: str, maximum: int) -> bytes:
    require(path.is_absolute() and path.resolve() == path, "canonical_market_file_input")
    _private(path, directory=False)
    body = bounded(path, maximum)
    require(hashlib.sha256(body).hexdigest() == sha(pin), "market_file_sha_mismatch")
    return body


def sessions(references: list[tuple[Path, Path, Path]], start: date, end: date) -> dict[date, str]:
    require(0 <= (end - start).days <= MAX_WINDOW, "market_file_comparison_window")
    require(1 <= len(references) <= 4, "market_file_calendar_count")
    days: dict[date, tuple[str, str]] = {}
    for raw, source, pin_path in references:
        require(source.parent != pin_path.parent, "market_file_independent_calendar_pin")
        pin = read_pin(pin_path)
        normalized = CalendarMonthSource(
            bounded(raw, 1024**2), FrozenJSON(bounded(source, 65536).decode()), pin
        ).verify()
        for value, state in normalized.to_dict()["days"].items():
            day = date.fromisoformat(value)
            require(day not in days, "market_file_calendar_overlap")
            days[day] = (state, pin)
    window = {day: days[day] for day in sorted(days) if start <= day <= end}
    require(len(window) == (end - start).days + 1, "market_file_calendar_incomplete")
    return {day: pin for day, (state, pin) in window.items() if state == "session"}


def _prefix(adapter: str, day: date) -> str:
    return f"{adapter}-{day.isoformat()}"


def _store(
    root: Path, adapter: str, day: date, body: bytes, detail: dict[str, Any]
) -> dict[str, Any]:
    prefix = _prefix(adapter, day)
    observed = detail["completed_at"]
    error = detail.get("error")
    rows: dict[str, dict[str, int | None]] = {}
    if error is None:
        try:
            rows = parse_day(body, day, adapter)
        except (ValueError, csv.Error):
            error = "market_file_normalization_rejected"
    _write_raw(root / f"{prefix}.bin", body)
    receipt = FrozenJSON.freeze(
        detail
        | evidence_labels(adapter)
        | dict(
            version=RECEIPT,
            adapter=adapter,
            day=day.isoformat(),
            state="VERIFIED" if error is None else "FAILED",
            error=error,
            raw_sha256=hashlib.sha256(body).hexdigest(),
            size=len(body),
            observed_at=observed if error is None else None,
            provider_published_at=None,
            observations=len(rows),
            normalized_pin=FrozenJSON.freeze(rows).identifier if error is None else None,
            role="cross_validation",
        )
    )
    write_new(root / f"{prefix}-receipt.json", receipt.payload_json)
    return dict(
        day=day.isoformat(),
        receipt_pin=receipt.identifier,
        error=error,
        http_status=detail.get("http_status"),
        observations=len(rows),
        completed_at=observed,
    )


def _download(client: httpx.Client, day: date) -> tuple[bytes, dict[str, Any]]:
    url = public_url(day)
    started = datetime.now(UTC)
    status = None
    body = bytearray()
    error = None
    try:
        with client.stream("GET", url, headers={"Accept": "text/csv"}, follow_redirects=False) as r:
            status = r.status_code
            media_type = r.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if status != 200:
                error = "public_file_provider_http_error"
            elif media_type not in ("text/csv", "application/csv", "application/octet-stream"):
                error = "public_file_content_type"
            else:
                for chunk in r.iter_bytes():
                    if len(body) + len(chunk) > FILE_LIMIT:
                        error = "public_file_response_limit"
                        body.clear()
                        break
                    body.extend(chunk)
    except httpx.TransportError as exc:
        error = transport_failure(exc)["exception_type"]
    except httpx.DecodingError:
        error = "public_file_decoding_error"
    completed = datetime.now(UTC)
    return bytes(body), dict(
        source_url=url,
        http_status=status,
        started_at=started.isoformat(),
        completed_at=completed.isoformat(),
        elapsed_seconds=(completed - started).total_seconds(),
        error=error,
        license=LICENSE,
        attribution=ATTRIBUTION,
    )


def capture_public(
    root: Path,
    catalog: Path,
    catalog_pin: str,
    calendar_sessions: dict[date, str],
    *,
    execute: bool = False,
) -> dict[str, Any]:
    """Fetch only documented catalogue files for confirmed sessions, at most once per archive."""
    _root(root)
    available = catalog_dates(json.loads(_private_bytes(catalog, catalog_pin, 2 * 1024**2)))
    selected = sorted(calendar_sessions.keys() & available)
    require(len(selected) <= MAX_FILES, "public_file_batch_limit")
    records = []
    scheduled = []
    plan = dict(
        adapter=PUBLIC_CSV,
        catalog_url=CATALOG,
        catalog_sha256=catalog_pin,
        available=[day.isoformat() for day in selected],
        unpublished=[day.isoformat() for day in sorted(calendar_sessions.keys() - available)],
        newest_published=max(available).isoformat() if available else None,
        license=LICENSE,
        role="cross_validation",
        candidate_activated=False,
    )
    if not execute or not selected:
        new = [
            day.isoformat()
            for day in selected
            if not any(root.glob(f"{_prefix(PUBLIC_CSV, day)}*"))
        ]
        return plan | dict(
            state="PREVIEW",
            arrival_state="NEW_PUBLIC_FILES" if new else "NO_NEW_FILES",
            unreserved_published_dates=new,
            already_reserved=len(selected) - len(new),
            network_requests=0,
            receipts=[],
        )
    with lock(root, ".market-files.lock"):
        for day in selected:
            require(day < datetime.now(UTC).astimezone(SEOUL).date(), "market_file_not_completed")
            prefix = _prefix(PUBLIC_CSV, day)
            if not any(root.glob(f"{prefix}*")):
                scheduled.append(day)
        with capture_client() as client:
            for day in scheduled:
                prefix = _prefix(PUBLIC_CSV, day)
                write_new(root / f"{prefix}-reservation.json", FrozenJSON.freeze(plan).payload_json)
                body, detail = _download(client, day)
                records.append(
                    _store(
                        root,
                        PUBLIC_CSV,
                        day,
                        body,
                        detail
                        | dict(catalog_sha256=catalog_pin, calendar_pin=calendar_sessions[day]),
                    )
                )
                if records[-1]["error"] is not None:
                    break
                if day != scheduled[-1]:
                    time.sleep(REQUEST_INTERVAL_SECONDS)
    return plan | dict(
        state="PARTIAL" if any(r["error"] for r in records) else "CAPTURED",
        receipts=records,
        network_requests=len(records),
        already_reserved=len(selected) - len(scheduled),
    )


def import_official(
    root: Path, grant_path: Path, grant_pin_path: Path, calendar_sessions: dict[date, str]
) -> dict[str, Any]:
    _root(root)
    require(
        grant_path.parent != grant_pin_path.parent and not grant_pin_path.is_relative_to(root),
        "market_file_independent_owner_pin",
    )
    grant_pin = read_pin(grant_pin_path)
    grant = fields(
        pinned_document(grant_path, grant_pin, 32 * 1024),
        "version operator_id role reviewed_at downloaded_at day source_url file sha256 "
        "price_definition permission permission_sha256",
    )
    host = urlsplit(grant["source_url"])
    day = date.fromisoformat(grant["day"])
    now = datetime.now(UTC)
    require(
        grant["version"] == MANUAL_GRANT
        and isinstance(grant["operator_id"], str)
        and bool(grant["operator_id"].strip())
        and grant["role"] == "cross_validation"
        and grant["price_definition"] == "krx_kospi_unadjusted_daily"
        and host.scheme == "https"
        and host.hostname == "data.krx.co.kr"
        and not host.username
        and not host.password
        and not host.query
        and not host.fragment
        and day in calendar_sessions
        and day <= utc(grant["downloaded_at"]).astimezone(SEOUL).date()
        and utc(grant["downloaded_at"]) <= utc(grant["reviewed_at"]) <= now,
        "market_file_owner_scope",
    )
    _private_bytes(Path(grant["permission"]), grant["permission_sha256"], 2 * 1024**2)
    source = Path(grant["file"])
    require(source.suffix.lower() == ".csv", "market_file_requires_original_csv")
    body = _private_bytes(source, grant["sha256"], FILE_LIMIT)
    with lock(root, ".market-files.lock"):
        return _store(
            root,
            OFFICIAL_CSV,
            day,
            body,
            dict(
                source_url=grant["source_url"],
                grant_pin=grant_pin,
                downloaded_at=grant["downloaded_at"],
                started_at=now.isoformat(),
                completed_at=datetime.now(UTC).isoformat(),
                calendar_pin=calendar_sessions[day],
            ),
        )


def _pair(left: dict[str, Any] | None, right: dict[str, int | None] | None) -> dict[str, Any]:
    if left is None:
        return dict(state="verified_krx_missing")
    if right is None:
        return dict(state="supplemental_missing")
    require(left["adjustment"] == "unadjusted", "market_file_official_price_basis")
    values = {
        key: dict(
            krx=left[key],
            supplemental=right[key],
            match=None if right[key] is None else left[key] == right[key],
        )
        for key in FIELDS
    }
    comparisons = {v["match"] for v in values.values()}
    return dict(
        state=(
            "mismatch"
            if False in comparisons
            else "partial_match"
            if None in comparisons
            else "exact_values"
        ),
        fields=values,
    )


def compare_files(
    root: Path,
    krx_root: Path,
    adapter: str,
    start: date,
    end: date,
    calendar_sessions: dict[date, str],
    receipt_pins: dict[date, str],
) -> dict[str, Any]:
    _root(root)
    require(
        adapter in (PUBLIC_CSV, OFFICIAL_CSV)
        and 0 < len(receipt_pins) <= MAX_WINDOW + 1
        and receipt_pins.keys() <= calendar_sessions.keys()
        and all(start <= day <= end for day in calendar_sessions),
        "market_file_receipt_scope",
    )
    reports = {}
    receipts = {}
    observed_times = []
    for day, pin in sorted(receipt_pins.items()):
        prefix = _prefix(adapter, day)
        receipt = pinned_document(root / f"{prefix}-receipt.json", sha(pin), 32 * 1024)
        require(
            receipt["version"] == RECEIPT
            and receipt["adapter"] == adapter
            and receipt["day"] == day.isoformat()
            and receipt["calendar_pin"] == calendar_sessions[day]
            and receipt["state"] == "VERIFIED"
            and receipt["role"] == "cross_validation"
            and utc(receipt["started_at"]) <= utc(receipt["observed_at"]) <= datetime.now(UTC),
            "market_file_receipt_contract",
        )
        if adapter == PUBLIC_CSV:
            require(
                receipt["source_url"] == public_url(day) and receipt["http_status"] == 200,
                "market_file_public_receipt_origin",
            )
            sha(receipt["catalog_sha256"])
        else:
            sha(receipt["grant_pin"])
        body = _private_bytes(root / f"{prefix}.bin", receipt["raw_sha256"], FILE_LIMIT)
        require(len(body) == receipt["size"], "market_file_receipt_size")
        rows = parse_day(body, day, adapter)
        require(
            FrozenJSON.freeze(rows).identifier == receipt["normalized_pin"], "market_file_row_pin"
        )
        reports[day.isoformat()] = rows
        receipts[day.isoformat()] = dict(receipt_pin=pin, raw_sha256=receipt["raw_sha256"])
        observed_times.append(utc(receipt["observed_at"]))
    comparisons = {}
    pooled: list[dict[str, Any]] = []
    for ticker in PEERS:
        official = {
            day: (json.loads(payload), sha(receipt))
            for day, market, payload, receipt in receipted_krx(krx_root, ticker, start, end)
            if market == "KOSPI" and date.fromisoformat(day) in calendar_sessions
        }
        pairs = []
        missing_candidates = []
        for session in calendar_sessions:
            stamp = session.isoformat()
            selected = reports.get(stamp, {}).get(ticker)
            if selected is None:
                missing_candidates.append(stamp)
            if stamp not in official and selected is None:
                continue
            original = official[stamp][0] if stamp in official else None
            pairs.append(_pair(original, selected))
        pooled.extend(pairs)
        comparisons[ticker] = summarize_pairs(pairs) | dict(
            missing_candidate_sessions=missing_candidates,
            official_receipt_pins=sorted({pair[1] for pair in official.values()}),
        )
    recovery = [
        d.isoformat() for d in calendar_sessions if date(2026, 12, 7) <= d <= date(2026, 12, 10)
    ]
    return dict(
        version=MARKET_FILE_COMPARISON,
        role="cross_validation",
        adapter=adapter,
        **evidence_labels(adapter),
        range=[start.isoformat(), end.isoformat()],
        actual_rows=sum(len(rows) for rows in reports.values()),
        actual_days=len(reports),
        newest_trading_date=max(reports),
        actual_symbols=len({ticker for rows in reports.values() for ticker in rows}),
        sessions=len(calendar_sessions),
        missing_filed_sessions=[
            d.isoformat() for d in calendar_sessions if d.isoformat() not in reports
        ],
        first_observed_at=min(observed_times).isoformat(),
        last_observed_at=max(observed_times).isoformat(),
        provider_published_at=None,
        totals=summarize_pairs(pooled),
        comparisons=comparisons,
        receipts=receipts,
        recovery_rows=sum(len(reports.get(day, {})) for day in recovery),
        recovery_expected_rows=len(recovery) * len(PEERS),
        candidate_activated=False,
        model_input_eligible=False,
        training_eligible=False,
        independent_provider_verified=False,
    )
