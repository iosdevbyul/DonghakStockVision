"""Bounded, read-only KRX operations dashboard from existing owner reports."""

import json
from collections.abc import Callable, Mapping
from typing import Any


def summarize(
    backlog: Mapping[str, Any],
    preflight: Mapping[str, Any],
    daily_research: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Project existing evidence without changing authorization or scheduler state."""
    due = backlog["due_dates"]
    expired = backlog["expired_dates"]
    reserved = backlog["reserved_without_verified_completion"]
    unverified = backlog["stored_without_verified_history"]
    blockers = preflight["blockers"]
    if not all(isinstance(value, list) for value in (due, expired, reserved, unverified, blockers)):
        raise ValueError("invalid scheduler diagnostic source")
    pending = backlog["pending_phase"]
    enabled = backlog["enabled"]
    if type(enabled) is not bool:
        raise ValueError("invalid scheduler enablement")
    if backlog.get("provider_service_ended"):
        status = "provider_service_ended"
    elif pending is not None:
        status = "pending_review"
    elif unverified or reserved:
        status = "evidence_review_required"
    elif expired:
        status = "expired_sessions"
    elif blockers:
        status = "preflight_blocked"
    elif due:
        status = "collection_due"
    else:
        status = "no_due_sessions"
    result = {
        "version": "krx_operations_diagnostics_v1",
        "status": status,
        "schedulerEnabled": enabled,
        "lastPersistedTradingDate": backlog["latest_persisted_trading_date"],
        "storedObservations": backlog["stored_observations"],
        "completedSessions": len(backlog["completed"]),
        "dueSessions": len(due),
        "expiredSessions": len(expired),
        "reservedWithoutVerifiedCompletion": len(reserved),
        "storedWithoutVerifiedHistory": len(unverified),
        "oldestDueDate": backlog["oldest_due_date"],
        "pendingPhase": pending,
        "storageCapacityReady": backlog["storage_capacity_ready"],
        "preflightBlockers": blockers,
        "readyForManualCapture": preflight["ready_for_manual_provider_capture"],
        "readyForScheduledCollection": preflight["ready_for_scheduled_collection"],
        "operatorConfirmationStillRequired": True,
        "networkRequests": 0,
        "schedulerChanged": False,
        "paperExecutionEligible": False,
    }

    if "provider_service_through" in backlog:
        result.update(
            providerContract={
                "serviceThrough": backlog["provider_service_through"],
                "keyIssuanceEnds": backlog["provider_key_issuance_ends"],
                "accountPolicyValidUntil": backlog["account_policy_valid_until"],
                "calendarThrough": backlog.get("calendar_through"),
                "serviceEnded": backlog["provider_service_ended"],
                "notice": backlog["provider_notice"],
                "replacementReference": backlog["replacement_reference"],
                "replacementMeetsForecastCutoff": backlog[
                    "replacement_meets_existing_forecast_cutoff"
                ],
            }
        )
    recent = backlog.get("recent_captures", [])
    attempts = [row for captured in recent for row in captured["attempts"]]
    failures = 0
    for capture in reversed(recent):
        if any(a["validation"] == "passed" for a in capture["attempts"]):
            break
        failures += 1
    last_success = max((c["at"] for c in backlog["completed"]), default=None)
    result.update(
        missingTradingDates=backlog.get("missing_dates", []),
        lastSuccessfulCollectionAt=last_success,
        lastCaptureAttempt=attempts[-1] if attempts else None,
        consecutiveUnvalidatedCaptures=failures if recent else None,
        recentCaptures=recent,
        localRequestBudget=backlog.get("local_request_budget"),
    )

    if daily_research is not None:
        if (
            daily_research.get("version") != "daily_research_v1"
            or daily_research.get("future_prediction_recording_available") is not False
        ):
            raise ValueError("invalid daily research diagnostic source")
        result["dailyResearch"] = {
            key: daily_research[key]
            for key in (
                "day",
                "analysis_status",
                "completed_tickers",
                "failed_tickers",
                "blocked_tickers",
                "pending_tickers",
                "collection_status",
                "storage_status",
                "input_latest_trading_date",
                "input_age_calendar_days",
                "last_successful_analysis_day",
                "model_version",
                "data_origin",
                "usage_restriction",
                "future_prediction_recording_available",
                "future_prediction_blocker",
            )
        }
    return result


def capture_attempts(
    owner: Mapping[str, Any], *, body_at: Callable[[int], bytes] | None = None
) -> list[dict[str, Any]]:
    """Project only allowlisted fields from an already verified capture manifest."""
    from donghak_stock_vision.backtest.validation import utc
    from donghak_stock_vision.providers.base import ProviderError
    from donghak_stock_vision.providers.forward_capture import RETRYABLE_STATUS
    from donghak_stock_vision.providers.krx_response import decode_response

    findings = []
    for entry in owner["responses"]:
        m = entry["metadata"]
        status = m["http_status"]
        transport = m.get("transport_failure") or {}
        # Even a sealed remote header or exception string is untrusted display text.
        kind = transport.get("exception_type")
        if kind not in (
            "connect_timeout",
            "read_timeout",
            "write_timeout",
            "pool_timeout",
            "connect_error",
            "read_error",
            "write_error",
            "remote_protocol_error",
            "transport_error",
        ):
            kind = None
        timeout = transport.get("timeout_phase")
        network = transport.get("network_category")
        if network not in ("dns", "tls", "tls_certificate"):
            network = None
        mime = m["headers"].get("content-type", "").split(";", 1)[0].strip().lower()
        media = (
            mime
            if mime
            in (
                "application/json",
                "application/xml",
                "text/xml",
                "text/html",
                "text/plain",
                "application/octet-stream",
            )
            else "other"
            if mime
            else None
        )
        parsed = entry["parsed_bars"]
        if m["error"] == "network_transport_error":
            category = network or (
                "timeout" if timeout in ("connect", "read", "write", "pool") else "transport"
            )
        elif status in (401, 403):
            category = "authentication_or_authorization" if status == 401 else "permission_denied"
        elif status == 429:
            category = "rate_limited"
        elif status is not None and status >= 500:
            category = "provider_5xx"
        elif status != 200:
            category = "http_failure" if status is not None else "capture_failure"
        elif not m["complete"] or m["error"] or entry["parse_error"]:
            category = "response_invalid"
        else:
            category = "validated" if parsed else "no_usable_observations"
        response_rows = len(parsed) if parsed else None
        rejected_rows = None if entry["parse_error"] else 0
        if body_at is not None and m["complete"] and status == 200 and entry["parse_error"]:
            try:
                body = decode_response(
                    body_at(m["request_index"]),
                    m["headers"].get("content-encoding", "") if "body_representation" in m else "",
                    m.get("body_representation", "httpx_decoded"),
                    owner["plan"]["max_response_bytes"],
                )
                decoded = json.loads(body)
                items = decoded.get("OutBlock_1") if isinstance(decoded, dict) else None
                if not isinstance(items, list):
                    raise ValueError
            except (ProviderError, ValueError):
                category = "response_format_error"
            else:
                response_rows = rejected_rows = len(items)
                category = "data_validation_failed" if items else "no_usable_observations"
        findings.append(
            dict(
                trading_date=owner["plan"]["day"],
                request_started_at=m["request_started_at"],
                response_completed_at=m["response_completed_at"],
                elapsed_seconds=(
                    utc(m["response_completed_at"]) - utc(m["request_started_at"])
                ).total_seconds(),
                http_status=status,
                category=category,
                exception_type=kind,
                timeout_phase=timeout if timeout in ("connect", "read", "write", "pool") else None,
                content_type=media,
                body_bytes=entry["body_bytes"],
                complete=m["complete"],
                validation="passed" if parsed else "failed" if entry["parse_error"] else "not_run",
                validated_rows=len(parsed) if parsed else 0,
                response_rows=response_rows,
                rejected_rows=rejected_rows,
                retry_number=m["request_index"],
                retry_class=m["error"] == "network_transport_error" or status in RETRYABLE_STATUS,
            )
        )
    return findings
