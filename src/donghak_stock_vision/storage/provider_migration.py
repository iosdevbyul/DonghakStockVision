"""Private source verification over existing KRX and supplemental custody."""

import hashlib
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import fields, require, sha, utc
from donghak_stock_vision.data.provider_migration import (
    FIELDS,
    MARKET_FILE_COMPARISON,
    MIN_COMMON_SESSIONS,
    PEERS,
    ROLES,
    summarize_pairs,
)
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.providers import kis_daily as kis
from donghak_stock_vision.providers.base import ProviderError, RawPage
from donghak_stock_vision.providers.forward_capture import capture_client
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.krx_authorization import bounded
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.operational_market import _private
from donghak_stock_vision.storage.research_resources import lock
from donghak_stock_vision.storage.supplemental_market import (
    compare,
    coverage,
    receipted_krx,
)

PUBLICATION = "r25_provider_migration_publication_v1"
APPROVAL = "r25_kis_private_comparison_approval_v1"
STATUS_LIMIT = 256 * 1024
RECOVERY_DATES = frozenset(f"2026-12-{day:02}" for day in (7, 8, 9, 10))


def _private_root(root: Path) -> None:
    require(root.is_absolute() and root.resolve() == root, "canonical_candidate_root_required")
    _private(root, directory=True)


def _scope(root: Path, document: Path, pin_file: Path, at: datetime) -> tuple[str, dict[str, Any]]:
    _private_root(root)
    require(
        document.parent != pin_file.parent and not pin_file.is_relative_to(root),
        "candidate_independent_approval_pin_required",
    )
    pin = read_pin(pin_file)
    scope = fields(
        pinned_document(document, pin, 64 * 1024),
        "version provider capture_root operator_id covered_symbols start end "
        "reviewed_at expires_at "
        "roles private_capture app_key_sha256 market_reference provider_terms provider_permission "
        "daily_request_limit",
    )
    roles = scope["roles"]
    symbols = scope["covered_symbols"]
    require(
        scope["version"] == APPROVAL
        and scope["provider"] == kis.PROVIDER
        and type(scope["operator_id"]) is str
        and bool(scope["operator_id"].strip())
        and scope["capture_root"] == str(root)
        and scope["private_capture"] is True
        and scope["market_reference"] == "KOSPI/KRX"
        and isinstance(roles, list)
        and all(isinstance(role, str) for role in roles)
        and "cross_validation" in roles
        and len(roles) == len(set(roles))
        and set(roles) <= set(ROLES)
        and isinstance(symbols, list)
        and 1 <= len(symbols) <= len(PEERS)
        and all(isinstance(symbol, str) for symbol in symbols)
        and len(symbols) == len(set(symbols))
        and set(symbols) <= set(PEERS),
        "candidate_scope_or_role_invalid",
    )
    sha(scope["app_key_sha256"])
    require(
        type(scope["daily_request_limit"]) is int
        and 1 <= scope["daily_request_limit"] <= len(PEERS),
        "candidate_daily_request_limit",
    )
    start, end = date.fromisoformat(scope["start"]), date.fromisoformat(scope["end"])
    kis.query(symbols[0], start, end)
    reviewed, expires = utc(scope["reviewed_at"]), utc(scope["expires_at"])
    require(reviewed < expires, "candidate_approval_invalid_window")
    # An expired grant may be inspected, but replay is still checked against the capture time.
    require(reviewed <= utc(at), "candidate_approval_not_yet_reviewed")
    for key in ("provider_terms", "provider_permission"):
        reference = fields(scope[key], "path sha256")
        proof = Path(reference["path"])
        require(proof.is_absolute() and proof.resolve() == proof, "candidate_private_evidence")
        _private(proof, directory=False)
        raw = bounded(proof, 2 * 1024**2)
        require(
            hashlib.sha256(raw).hexdigest() == sha(reference["sha256"]),
            "candidate_permission_hash_mismatch",
        )
    return pin, scope


def _credentials() -> kis.Credentials:
    key, secret, token = (
        os.environ.get(name, "")
        for name in (
            "DSV_KIS_APP_KEY",
            "DSV_KIS_APP_SECRET",
            "DSV_KIS_ACCESS_TOKEN",
        )
    )
    credential = kis.Credentials(key, secret, token)
    credential.headers()
    return credential


def _write_raw(path: Path, body: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())


def _reservations(root: Path, account_pin: str, at: datetime) -> list[datetime]:
    entries = []
    for i, path in enumerate(root.glob("*-reservation.json"), 1):
        require(i <= 3660, "candidate_reservation_archive_limit")
        _private(path, directory=False)
        body = fields(
            FrozenJSON(bounded(path, 4096).decode()).to_dict(),
            "approval_pin ticker account_pin reserved_at",
        )
        if body["account_pin"] != account_pin:
            continue
        stamp = utc(body["reserved_at"])
        require(stamp <= at, "candidate_reservation_clock_regressed")
        entries.append(stamp)
    return entries


def capture(
    root: Path, grant: Path, pin_path: Path, ticker: str, *, execute: bool = False
) -> dict[str, Any]:
    now = datetime.now(UTC)
    pin, scope = _scope(root, grant, pin_path, now)
    require(ticker in scope["covered_symbols"], "candidate_symbol_not_approved")
    prefix = f"{pin}-{ticker}"
    reserved = root / f"{prefix}-reservation.json"
    receipt = root / f"{prefix}-receipt.json"
    start, end = date.fromisoformat(scope["start"]), date.fromisoformat(scope["end"])
    blockers = []
    if utc(scope["expires_at"]) <= now:
        blockers.append("candidate_approval_expired")
    if end >= now.astimezone(SEOUL).date():
        blockers.append("candidate_final_session_not_available")
    if not execute:
        return dict(
            state="BLOCKED_AUTHORIZATION" if blockers else "PREVIEW",
            blockers=blockers,
            provider=kis.PROVIDER,
            ticker=ticker,
            params=kis.query(ticker, start, end),
            approval_pin=pin,
            prior_attempt_reserved=reserved.is_file(),
            authenticated_requests=0,
            candidate_activated=False,
        )
    require(not blockers, "candidate_approval_or_date_blocked")
    credential = _credentials()
    require(
        hashlib.sha256(credential.app_key.encode()).hexdigest() == scope["app_key_sha256"],
        "candidate_account_binding",
    )
    with lock(root, ".kis-capture.lock"):
        require(
            not reserved.exists() and not receipt.exists(), "candidate_attempt_already_reserved"
        )
        stamp = datetime.now(UTC)
        require(stamp < utc(scope["expires_at"]), "candidate_approval_expired")
        # The private root is shared across grants for this account. Count committed
        # reservations so reopening a grant or an interrupted request cannot restore budget.
        previous = _reservations(root, scope["app_key_sha256"], stamp)
        day = stamp.astimezone(SEOUL).date()
        spent = sum(item.astimezone(SEOUL).date() == day for item in previous)
        require(spent < scope["daily_request_limit"], "candidate_daily_budget_exhausted")
        require(
            not previous or (stamp - max(previous)).total_seconds() >= 1,
            "candidate_pilot_interval_required",
        )
        write_new(
            reserved,
            FrozenJSON.freeze(
                dict(
                    approval_pin=pin,
                    ticker=ticker,
                    account_pin=scope["app_key_sha256"],
                    reserved_at=stamp.isoformat(),
                )
            ).payload_json,
        )
        with capture_client() as client:
            response = kis.fetch(client, credential, ticker, start, end)
        body = root / f"{prefix}.bin"
        _write_raw(body, response.body)
        error = response.error
        rows = []
        if error is None:
            try:
                rows = kis.parse(RawPage(response.body, response.completed_at), ticker, start, end)
            except (ValueError, TypeError, ProviderError) as failure:
                message = str(failure)
                error = message if message.isidentifier() else "candidate_normalization_error"
        verified = response.started_at < utc(scope["expires_at"]) and response.completed_at < utc(
            scope["expires_at"]
        )
        if not verified:
            error = "candidate_response_outside_authorization"
        value = FrozenJSON.freeze(
            dict(
                version=kis.VERSION,
                source=kis.PROVIDER,
                endpoint=kis.ORIGIN + kis.ENDPOINT,
                ticker=ticker,
                start=scope["start"],
                end=scope["end"],
                request=kis.query(ticker, start, end),
                approval_pin=pin,
                started_at=response.started_at.isoformat(),
                completed_at=response.completed_at.isoformat(),
                provider_published_at=None,
                first_observed_at=response.completed_at.isoformat(),
                price_definition="KRX_market_original_daily",
                adjustment="unadjusted",
                http_status=response.status,
                duration_seconds=(response.completed_at - response.started_at).total_seconds(),
                raw_sha256=hashlib.sha256(response.body).hexdigest(),
                raw_bytes=len(response.body),
                observations=len(rows) if error is None else 0,
                normalized_pin=FrozenJSON.freeze({"rows": [r.to_dict() for r in rows]}).identifier
                if error is None
                else None,
                status="verified" if error is None else "failed",
                error=error,
            )
        )
        write_new(receipt, value.payload_json)
    return dict(
        state="CAPTURED" if error is None else "BLOCKED_PROVIDER",
        ticker=ticker,
        receipt_pin=value.identifier,
        http_status=response.status,
        observations=len(rows) if error is None else 0,
        error=error,
        authenticated_requests=1,
        candidate_activated=False,
    )


def candidate_report(
    root: Path,
    grant: Path,
    pin_path: Path,
    krx_root: Path,
    receipt_pins: dict[str, str],
) -> dict[str, Any]:
    pin, scope = _scope(root, grant, pin_path, datetime.now(UTC))
    require(
        0 < len(receipt_pins) <= len(PEERS) and set(receipt_pins) <= set(scope["covered_symbols"]),
        "candidate_receipt_scope",
    )
    start, end = date.fromisoformat(scope["start"]), date.fromisoformat(scope["end"])
    comparisons = {}
    for ticker, receipt_pin in sorted(receipt_pins.items()):
        prefix = f"{pin}-{ticker}"
        evidence = pinned_document(root / f"{prefix}-receipt.json", sha(receipt_pin), 64 * 1024)
        require(
            evidence["approval_pin"] == pin
            and evidence["ticker"] == ticker
            and evidence["version"] == kis.VERSION
            and evidence["status"] == "verified"
            and evidence["source"] == kis.PROVIDER
            and evidence["http_status"] == 200
            and evidence["request"] == kis.query(ticker, start, end)
            and utc(scope["reviewed_at"])
            <= utc(evidence["started_at"])
            <= utc(evidence["completed_at"])
            < utc(scope["expires_at"]),
            "candidate_receipt_binding",
        )
        raw_path = root / f"{prefix}.bin"
        _private(raw_path, directory=False)
        body = bounded(raw_path, kis.MAX_RESPONSE)
        require(
            hashlib.sha256(body).hexdigest() == evidence["raw_sha256"]
            and len(body) == evidence["raw_bytes"],
            "candidate_raw_hash_mismatch",
        )
        rows = kis.parse(RawPage(body, utc(evidence["completed_at"])), ticker, start, end)
        require(
            FrozenJSON.freeze({"rows": [r.to_dict() for r in rows]}).identifier
            == evidence["normalized_pin"],
            "candidate_normalized_hash_mismatch",
        )
        official = {
            d: (json.loads(payload), owner)
            for d, market, payload, owner in receipted_krx(krx_root, ticker, start, end)
            if market == "KOSPI"
        }
        candidates = {r.trading_date.isoformat(): r for r in rows}
        comparisons[ticker] = _comparison(official, candidates) | dict(
            receipt_pin=receipt_pin,
            actual_rows=len(rows),
            observed_at=evidence["first_observed_at"],
            provider_published_at=None,
        )
    return dict(
        version="r25_kis_comparison_v1",
        approval_expires_at=scope["expires_at"],
        check_at=datetime.now(UTC).isoformat(),
        range=[scope["start"], scope["end"]],
        state="PARALLEL_COMPARISON",
        role="cross_validation",
        provider=kis.PROVIDER,
        comparisons=comparisons,
        actual_rows=sum(item["actual_rows"] for item in comparisons.values()),
        quote_coverage_gate=(
            set(comparisons) == set(PEERS)
            and all(
                p["fully_comparable_rows"] >= MIN_COMMON_SESSIONS
                and p["mismatch_rows"] == 0
                and p["supplemental_missing"] == 0
                for p in comparisons.values()
            )
        ),
        blockers=[
            "first_publication_schedule_unverified",
            "calendar_coverage_unverified",
            "frozen_feature_and_model_parity_unverified",
            "no_approved_model_source_transition",
        ],
        authorized_roles=scope["roles"],
        current_approval=("ACTIVE" if datetime.now(UTC) < utc(scope["expires_at"]) else "EXPIRED"),
        candidate_activated=False,
        authenticated_requests=0,
    )


def _comparison(official: dict[str, Any], candidates: dict[str, Any]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    missing = []
    for day in sorted(official.keys() | candidates.keys()):
        if day not in official or day not in candidates:
            state = "verified_krx_missing" if day not in official else "supplemental_missing"
            items.append(dict(state=state))
            missing.append(dict(trading_date=day, state=state))
            continue
        original, receipt_pin = official[day]
        require(original["provider"] == "krx" and receipt_pin is not None, "candidate_baseline_pin")
        external = candidates[day].to_dict()
        if original["adjustment"] != external["adjustment"]:
            items.append(dict(state="adjustment_unverified"))
            continue
        pairs = {
            key: dict(
                krx=original[key], supplemental=external[key], match=original[key] == external[key]
            )
            for key in FIELDS
        }
        items.append(
            dict(
                state="exact_values" if all(p["match"] for p in pairs.values()) else "mismatch",
                fields=pairs,
            )
        )
    return summarize_pairs(items) | {"missing_dates": missing}


def status(
    supplemental: Path,
    krx_root: Path,
    start: date,
    end: date,
    *,
    candidate: dict[str, Any] | None = None,
    file_proof: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate retained R13 raw evidence for QA only; no provider fetch or model inference."""
    local_coverage = {row["ticker"]: row for row in coverage(supplemental)}
    output = {}
    for ticker in PEERS:
        report = compare(supplemental, krx_root, ticker=ticker, start=start, end=end)
        items = report["items"]
        output[ticker] = summarize_pairs(items) | dict(
            source_latest_date=local_coverage.get(ticker, {}).get("last_date"),
            missing_on_recovery_dates=sorted(
                RECOVERY_DATES
                - {row["trading_date"] for row in items if row.get("supplemental_raw")}
            ),
        )
    if candidate is not None:
        require(
            candidate.get("version") == "r25_kis_comparison_v1"
            and candidate.get("provider") == kis.PROVIDER
            and candidate.get("candidate_activated") is False
            and candidate.get("role") == "cross_validation",
            "candidate_comparison_publication_contract",
        )
    if file_proof is not None:
        require(
            file_proof.get("version") == MARKET_FILE_COMPARISON
            and file_proof.get("role") == "cross_validation"
            and file_proof.get("candidate_activated") is False
            and file_proof.get("model_input_eligible") is False
            and file_proof.get("training_eligible") is False,
            "market_file_comparison_publication_contract",
        )
    return dict(
        version=PUBLICATION,
        checked_at=datetime.now(UTC).isoformat(),
        comparison_window=[start.isoformat(), end.isoformat()],
        primary_provider="krx",
        candidates=dict(
            kis=candidate
            or dict(
                state="BLOCKED_AUTHORIZATION",
                roles=[],
                actual_rows=None,
                publication_time=None,
                session_type="KRX",
                max_records_per_response=100,
                trading_value_field="acml_tr_pbmn",
            ),
            data_go=dict(
                state="BLOCKED_AUTHORIZATION",
                roles=[],
                actual_rows=None,
                earliest_documented_publish="next_business_day_after_13:00_KST",
                meets_existing_cutoff=False,
            ),
            krx_marketplace=dict(state="CONTRACT_UNCONFIRMED", roles=[], actual_rows=None),
            aikstockdata=dict(
                state="COMPARISON_ONLY",
                roles=["cross_validation"],
                training_eligible=False,
                trading_value_verified=False,
                session_equivalence_verified=False,
                request_count=0,
                comparison=output,
            ),
        ),
        transition_state="BLOCKED_AUTHORIZATION" if candidate is None else "PARALLEL_COMPARISON",
        operational_transition_authorized=False,
        existing_forecast_contract="KRX official receipts, seal before 08:30 KST",
        reserved_prospective_training_eligible=False,
    ) | (dict(file_comparison=file_proof) if file_proof is not None else {})


def publish_status(result: dict[str, Any], output: Path) -> str:
    data = FrozenJSON.freeze(result)
    require(len(data.payload_json.encode()) <= STATUS_LIMIT, "migration_publication_size")
    write_new(output, data.payload_json)
    return data.identifier
