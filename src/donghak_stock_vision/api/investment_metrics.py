"""Project verified same-host research snapshots into bounded Prometheus gauges."""

from datetime import datetime
from typing import Any

PREFIX = "dsv_"
STATES = frozenset(
    {
        "READY",
        "RUNNING",
        "PAUSED",
        "BLOCKED_DATA",
        "BLOCKED_AUTHORIZATION",
        "WAITING_COMPUTE",
        "EVIDENCE_SATURATED",
        "COMPLETED",
        "FAILED",
        "IDLE",
    }
)
ERROR_TYPES = frozenset(
    {
        "connect_timeout",
        "read_timeout",
        "write_timeout",
        "pool_timeout",
        "tls_error",
        "dns_error",
        "connect_error",
        "read_error",
        "write_error",
        "remote_protocol_error",
        "network_transport_error",
    }
)


def exposition(
    market: dict[str, Any],
    direction: dict[str, Any],
    research: dict[str, Any] | None,
    file_comparison: dict[str, Any] | None = None,
) -> str:
    samples: list[str] = []
    declared: set[str] = set()

    def gauge(name: str, value: Any, label: str = "") -> None:
        if isinstance(value, (int, float)):
            metric = PREFIX + name
            if metric not in declared:
                samples.append(f"# TYPE {metric} gauge")
                declared.add(metric)
            samples.append(f"{metric}{label} {int(value) if isinstance(value, bool) else value}")

    success = market.get("lastSuccessfulCollectionAt")
    if isinstance(success, str):
        gauge(
            "market_data_last_success_timestamp_seconds",
            datetime.fromisoformat(success).timestamp(),
        )
    missing = market.get("missingTradingDates")
    if isinstance(missing, list):
        gauge("market_data_missing_sessions", len(missing))
    gauge("collection_verified_sessions", market.get("completedSessions"))
    contract = market.get("providerContract")
    if isinstance(contract, dict):
        gauge("collection_provider_service_ended", contract.get("serviceEnded"))
        gauge(
            "collection_provider_meets_forecast_cutoff",
            contract.get("replacementMeetsForecastCutoff"),
        )
    recent = market.get("recentCaptures")
    if isinstance(recent, list):
        failures = [
            cap
            for cap in recent
            if not any(a.get("validation") == "passed" for a in cap["attempts"])
        ]
        gauge("collection_recent_failed_captures", len(failures))
        observed = [
            a.get("exception_type")
            for cap in failures
            for a in cap["attempts"]
            if a.get("exception_type") is not None
        ]
        for code in sorted(ERROR_TYPES):
            gauge(
                "collection_recent_transport_error_count",
                observed.count(code),
                f'{{error_type="{code}"}}',
            )
        gauge(
            "collection_recent_transport_error_count",
            sum(v not in ERROR_TYPES for v in observed),
            '{error_type="other"}',
        )
    for item in ("r12", "r17"):
        data = direction[item]
        if data["state"] != "AVAILABLE":
            continue
        counts = data.get("counts", {})
        gauge("forecast_created_count", data.get("total"), f'{{track="{item}"}}')
        for label, count in (
            ("pending", counts.get("PENDING", counts.get("pending", 0))),
            ("evaluated", counts.get("EVALUATED", counts.get("evaluated_binary", 0))),
            ("unavailable", counts.get("DATA_UNAVAILABLE", counts.get("unavailable", 0))),
        ):
            gauge("forecast_status_count", count, f'{{track="{item}",status="{label}"}}')
    if research is not None:
        state = research.get("state")
        if state in STATES:
            for status in sorted(STATES):
                gauge("research_run_state", status == state, f'{{state="{status}"}}')
        for name in ("fit_count", "backtest_count", "gemma_calls", "seconds", "remaining_seconds"):
            gauge(f"research_{name}", research.get(name))
        gauge("research_completed_cycles", len(research.get("results", {})))
        lease = research.get("lease", {})
        for name, n in lease.items():
            if name in ("lease_requested", "lease_granted", "lease_closed"):
                gauge("research_compute_lease_count", n, f'{{event="{name}"}}')
    if file_comparison is not None:
        totals = file_comparison.get("totals", {})
        if isinstance(totals, dict):
            gauge("market_file_fully_comparable_rows", totals.get("fully_comparable_rows"))
            gauge("market_file_mismatch_rows", totals.get("mismatch_rows"))
        gauge("market_file_recovery_rows", file_comparison.get("recovery_rows"))
        gauge("market_file_recovery_expected_rows", file_comparison.get("recovery_expected_rows"))
    return "\n".join(samples) + "\n"
