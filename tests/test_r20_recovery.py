import json
import socket
import ssl
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from donghak_stock_vision.providers.base import ProviderError
from donghak_stock_vision.providers.forward_capture import retry_after_seconds, transport_failure
from donghak_stock_vision.storage.krx_operations_diagnostics import capture_attempts
from donghak_stock_vision.storage.prospective_validation import summarize


def test_transient_transport_labels_do_not_publish_exception_messages() -> None:
    fault = httpx.ConnectError("secret-in-request-url-or-message")
    fault.__cause__ = socket.gaierror("secret-socket-operand")
    dns = transport_failure(fault)
    fault.__cause__ = ssl.SSLCertVerificationError("secret-issuer-text")
    tls = transport_failure(fault)
    timeout = transport_failure(httpx.ReadTimeout("secret-header"))
    assert dns["network_category"] == "dns"
    assert tls["network_category"] == "tls_certificate"
    assert timeout["timeout_phase"] == "read"
    assert "secret" not in json.dumps([dns, tls, timeout])


@pytest.mark.parametrize(
    ("status", "category", "retry"),
    [
        (401, "authentication_or_authorization", False),
        (403, "permission_denied", False),
        (429, "rate_limited", True),
        (503, "provider_5xx", True),
        (200, "response_invalid", False),
    ],
)
def test_safe_attempt_status_fields(status: int, category: str, retry: bool) -> None:
    document = dict(
        plan=dict(day="2026-12-07"),
        responses=[
            dict(
                metadata=dict(
                    request_index=0,
                    request_started_at="2026-12-08T00:00:00+00:00",
                    response_completed_at="2026-12-08T00:00:01+00:00",
                    http_status=status,
                    headers={"content-type": "application/x-secret", "AUTH_KEY": "secret"},
                    complete=True,
                    error=None,
                ),
                parsed_bars=None,
                parse_error="invalid" if status == 200 else None,
                body_bytes=12,
            )
        ],
    )
    row = capture_attempts(document)[0]
    assert row["category"] == category and row["retry_class"] is retry
    assert row["content_type"] == "other" and row["elapsed_seconds"] == 1
    assert "secret" not in json.dumps(row)


def test_retry_after_accepts_delta_or_http_date() -> None:
    now = datetime(2026, 12, 11, 1, 0, 0, tzinfo=UTC)
    assert retry_after_seconds("12", now) == 12
    assert retry_after_seconds("Fri, 11 Dec 2026 01:00:23 GMT", now) == 23
    assert retry_after_seconds("Fri, 11 Dec 2026 00:00:00 GMT", now) == 0
    with pytest.raises(ProviderError, match="unsupported_retry_after"):
        retry_after_seconds("NaN", now)


def test_reserved_validation_window_excludes_prematurity_and_late_forecasts() -> None:
    tick = "001620"
    peers = [tick, "002020", "003555", "004560", "005250", "010100"]
    plan = dict(
        tickers=[tick],
        peers=peers,
        minimum_peers=5,
        session_map={"2026-12-14": ["2026-12-15", "2026-12-16"]},
        ending_outcome_day="2026-12-16",
        challenger_id="candidate",
        challenger_sha="sha",
        feature_version="version",
        threshold=0.5,
        minimum_anchors=20,
        minimum_class=10,
        minimum_coverage=0.8,
        role="reserved_independent_prospective",
        registered_at="2026-12-11T00:00:00+00:00",
    )
    row: dict[str, Any] = dict(
        ticker=tick,
        horizon=1,
        input_day="2026-12-14",
        entry_day="2026-12-15",
        outcome_day="2026-12-16",
        model_id="candidate",
        model_sha="sha",
        feature_version="version",
        threshold=0.5,
        peer_universe=peers,
        participating_peers=peers[1:],
        recorded_at="2026-12-14T23:10:00+00:00",
        available_at="2026-12-14T23:08:00+00:00",
        outcome=None,
        status="PENDING",
        prediction_id="one",
    )
    now = datetime(2026, 12, 15, tzinfo=UTC)
    recorded = dict(daily_coverage=[], predictions=[row])
    valid = summarize(plan, recorded, now)
    assert valid["state"] == "OBSERVING" and valid["pending"] == 1
    assert valid["common"]["challenger"]["accuracy"] is None
    assert not valid["training_eligible"]
    late = row | dict(recorded_at="2026-12-14T23:30:00+00:00")
    with pytest.raises(ValueError, match="r20_paired_forecast_binding"):
        summarize(plan, recorded | dict(predictions=[late]), now)
    immature = row | dict(
        forecast_hash="one",
        outcome=dict(
            forecast_hash="one",
            checked_at="2026-12-14T23:50:00+00:00",
        ),
    )
    with pytest.raises(ValueError, match="r20_paired_outcome_clock_or_seal"):
        summarize(plan, recorded | dict(predictions=[immature]), now)


@pytest.mark.parametrize(
    ("body", "category", "rejected"),
    [
        (b'{"unexpected":"value"}', "response_format_error", None),
        (b'{"OutBlock_1":[{"invalid":"bar"}]}', "data_validation_failed", 1),
        (b'{"OutBlock_1":[]}', "no_usable_observations", 0),
    ],
)
def test_krx_response_shape_is_separate_from_invalid_rows(
    body: bytes, category: str, rejected: int | None
) -> None:
    document = dict(
        plan=dict(day="2026-12-07", max_response_bytes=4096),
        responses=[
            dict(
                metadata=dict(
                    request_index=0,
                    request_started_at="2026-12-08T00:00:00+00:00",
                    response_completed_at="2026-12-08T00:00:01+00:00",
                    http_status=200,
                    headers={"content-type": "application/json"},
                    complete=True,
                    error=None,
                ),
                parsed_bars=None,
                parse_error="invalid_or_missing_scoped_bar",
                body_bytes=len(body),
            )
        ],
    )
    row = capture_attempts(document, body_at=lambda _: body)[0]
    assert row["category"] == category
    assert row["rejected_rows"] == rejected and row["validated_rows"] == 0
