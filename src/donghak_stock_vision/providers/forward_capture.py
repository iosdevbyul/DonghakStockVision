"""Opt-in bounded HTTP recorder for the original KRX provider, never auto-started."""

import math
import socket
import ssl
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.forward_capture import ForwardCapturePlan
from donghak_stock_vision.data.krx_backfill import BackfillRequestLimits
from donghak_stock_vision.providers.base import ProviderError
from donghak_stock_vision.providers.http import RequestGate, RetryingHTTP

RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})


def transport_failure(error: httpx.TransportError) -> dict[str, str | None]:
    """Project fixed exception labels without request, message, URL or header content."""
    root: BaseException | None = error
    network = None
    for _ in range(8):
        if root is None:
            break
        if isinstance(root, socket.gaierror):
            network = "dns"
            break
        if isinstance(root, ssl.SSLCertVerificationError):
            network = "tls_certificate"
            break
        if isinstance(root, ssl.SSLError):
            network = "tls"
            break
        root = root.__cause__ or root.__context__
    types = (
        (httpx.ConnectTimeout, "connect_timeout", "connect"),
        (httpx.ReadTimeout, "read_timeout", "read"),
        (httpx.WriteTimeout, "write_timeout", "write"),
        (httpx.PoolTimeout, "pool_timeout", "pool"),
        (httpx.ConnectError, "connect_error", None),
        (httpx.ReadError, "read_error", None),
        (httpx.WriteError, "write_error", None),
        (httpx.RemoteProtocolError, "remote_protocol_error", None),
    )
    kind, timeout = next(
        ((k, t) for cls, k, t in types if isinstance(error, cls)), ("transport_error", None)
    )
    return dict(exception_type=kind, timeout_phase=timeout, network_category=network)


def retry_after_seconds(value: str, at: datetime) -> float:
    if len(value) > 128:
        raise ProviderError("unsupported_retry_after")
    value = value.strip()
    if value.isascii() and value.isdigit():
        delay = float(value)
    else:
        try:
            date = parsedate_to_datetime(value)
            if date.utcoffset() is None:
                raise ValueError
            delay = max(0.0, (date - at).total_seconds())
        except (TypeError, ValueError, OverflowError):
            raise ProviderError("unsupported_retry_after") from None
    if not math.isfinite(delay):
        raise ProviderError("unsupported_retry_after")
    return delay


def capture_client(*, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """Shared capture client defaults; origin/TLS/retry checks remain in run_capture."""
    return httpx.Client(transport=transport, trust_env=False, follow_redirects=False, timeout=20)


def verify_capture_client(client: httpx.Client, url: str, transport_kind: str) -> None:
    """Shared original capture transport checks; no client or network is created here."""
    require(
        not client.params
        and not client.cookies
        and not {"host", "cookie", "authorization", "proxy-authorization"}.intersection(
            client.headers
        ),
        "provider_client_default_parameters_or_cookies_forbidden",
    )
    transport = client._transport_for_url(httpx.URL(url))
    if transport_kind == "mock_fixture":
        require(type(transport) is httpx.MockTransport, "review_requires_explicit_mock_transport")
    else:
        pool = getattr(transport, "_pool", None)
        context = getattr(pool, "_ssl_context", None)
        require(
            type(transport) is httpx.HTTPTransport
            and type(pool).__name__ == "ConnectionPool"
            and getattr(pool, "_retries", None) == 0
            and isinstance(context, ssl.SSLContext)
            and context.verify_mode == ssl.CERT_REQUIRED
            and context.check_hostname
            and not client.trust_env
            and not client.follow_redirects
            and not any(client.event_hooks.values()),
            "verified_direct_https_transport_required",
        )


class CaptureHTTP(RetryingHTTP):
    """Sequential streaming transport; bounded retries, no redirects or proxy discovery.

    Callback commits each outcome before a retry. Deadline/cancellation are cooperative;
    the per-request timeout bounds stalled transport, not arbitrary injected Python code.
    """

    def __init__(
        self,
        client: httpx.Client,
        gate: RequestGate,
        plan: ForwardCapturePlan | BackfillRequestLimits,
        record: Callable[[dict[str, Any], bytes], None],
        *,
        cancelled: Callable[[], bool] = lambda: False,
        authorization_check: Callable[[], None] = lambda: None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(client, gate, attempts=plan.max_requests, sleep=sleep)
        self.plan, self.record, self.cancelled = plan, record, cancelled
        self.authorization_check = authorization_check
        self.clock, self.monotonic = clock, monotonic
        self.deadline = monotonic() + plan.max_seconds
        self.completed_at: datetime | None = None

    def guard(self) -> None:
        self.authorization_check()
        if self.cancelled():
            raise ProviderError("capture_cancelled")
        if self.monotonic() >= self.deadline:
            raise ProviderError("capture_deadline_exhausted")

    def now(self) -> datetime:
        value = self.clock()
        if value.utcoffset() is None:
            raise ProviderError("naive_capture_clock")
        return value.astimezone(UTC)

    def get(self, url: str, *, headers: dict[str, str], params: dict[str, str]) -> bytes:
        for index in range(self.attempts):
            self.guard()
            # Original durable daily/spacing gate is shared across pilot invocations.
            self.gate.acquire()
            self.guard()
            started = self.now()
            body = bytearray()
            metadata: dict[str, Any] = {
                "request_index": index,
                "endpoint": url,
                "parameters": params,
                "request_started_at": started.isoformat(),
                "http_status": None,
                "headers": {},
                "complete": False,
                "error": None,
                "body_representation": "wire",
            }
            try:
                timeout = max(0.01, min(20.0, self.deadline - self.monotonic()))
                with self.client.stream(
                    "GET",
                    url,
                    headers=headers,
                    params=params,
                    timeout=timeout,
                    follow_redirects=False,
                    auth=None,
                ) as response:
                    metadata["http_status"] = response.status_code
                    metadata["headers"] = {
                        name: response.headers[name]
                        for name in (
                            "date",
                            "content-type",
                            "content-encoding",
                            "etag",
                            "last-modified",
                            "retry-after",
                        )
                        if name in response.headers
                    }
                    if sum(len(v.encode()) for v in metadata["headers"].values()) > 8192:
                        metadata["headers"] = {}
                        raise ProviderError("response_header_budget")
                    if response.is_stream_consumed:
                        metadata["body_representation"] = "httpx_decoded"
                    chunks = (
                        (response.content,) if response.is_stream_consumed else response.iter_raw()
                    )
                    for chunk in chunks:
                        self.guard()
                        remaining = self.plan.max_response_bytes - len(body)
                        body.extend(chunk[:remaining])
                        if len(chunk) > remaining:
                            raise ProviderError("response_byte_budget")
                    self.guard()
                    metadata["complete"] = True
            except httpx.TransportError as error:
                metadata["error"] = "network_transport_error"
                metadata["transport_failure"] = transport_failure(error)
            except ProviderError as error:
                metadata["error"] = str(error)
            completed = self.now()
            if completed < started:
                metadata["error"] = "capture_clock_regression"
                metadata["complete"] = False
            metadata["response_completed_at"] = completed.isoformat()
            self.record(metadata, bytes(body))
            self.completed_at = completed
            if metadata["complete"] and metadata["http_status"] == 200:
                return bytes(body)
            status = metadata["http_status"]
            reason = metadata["error"] or f"HTTP_{status}"
            retryable = reason == "network_transport_error" or (
                metadata["complete"] and status in RETRYABLE_STATUS
            )
            if not retryable or index + 1 == self.attempts:
                raise ProviderError(reason)
            delay = max(float(self.plan.interval_seconds), float(2**index))
            retry_after = metadata["headers"].get("retry-after")
            if retry_after is not None:
                delay = max(delay, retry_after_seconds(retry_after, completed))
            if not 0 <= delay <= 60 or self.monotonic() + delay >= self.deadline:
                raise ProviderError("retry_budget_exhausted")
            self.sleep(delay)
        raise AssertionError("unreachable")
