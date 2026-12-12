"""Prospective recurring owner-reviewed KOSPI scope over existing capture storage."""

import re
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.historical_readiness import CalendarMonthSource
from donghak_stock_vision.backtest.validation import fields, require, sha, text, utc
from donghak_stock_vision.data.forward_capture import ForwardCapturePlan, FullMarketScope
from donghak_stock_vision.data.krx_service_contract import LEGACY_LAST_SERVICE_DAY
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.storage.krx_authorization import (
    OPERATOR_ACK,
    bounded,
    endpoint,
    review_time,
    verify_operator_documents,
)

POLICY = "operator_full_market_recurring_v1"


CALENDAR_POLICY = "operator_full_market_calendar_v2"
OWNER_RECOVERY_ATTEMPT = "scheduler-owner-recovery"


def owner_recovery_pins(
    recovery: FrozenJSON, policy: FrozenJSON, day: date, at: datetime
) -> tuple[str, str]:
    """Validate the extra grant independently of the ordinary recurring permission."""
    grant = fields(
        recovery.to_dict(),
        "version operator_id recurring_policy_pin reviewed_at valid_from valid_until "
        "failed_capture_pins",
    )
    parent = policy.to_dict()
    require(
        grant["version"] == "operator_krx_transport_recovery_v1"
        and grant["operator_id"] == parent["operator_id"]
        and sha(grant["recurring_policy_pin"]) == policy.identifier
        and parent["version"] == CALENDAR_POLICY,
        "owner_recovery_policy_binding",
    )
    reviewed, start, end = (utc(grant[key]) for key in ("reviewed_at", "valid_from", "valid_until"))
    require(
        utc(parent["reviewed_at"]) <= reviewed <= start <= utc(at) < end
        and utc(parent["valid_from"]) <= start < end <= utc(parent["valid_until"]),
        "owner_recovery_outside_authorized_window",
    )
    dates = grant["failed_capture_pins"]
    scope = collection_scope(parent)
    require(
        type(dates) is dict
        and 1 <= len(dates) <= 4
        and day.isoformat() in dates
        and all(
            date.fromisoformat(key).isoformat() == key
            and date.fromisoformat(key) in scope.permitted_days
            and type(pins) is list
            and len(pins) == 2
            and sha(pins[0]) != sha(pins[1])
            for key, pins in dates.items()
        )
        and collection_eligible(parent, day, at),
        "owner_recovery_dates_or_attempt_limit",
    )
    first, retry = dates[day.isoformat()]
    return sha(first), sha(retry)


def observation_lag(policy: dict[str, Any]) -> int:
    lag = policy["max_observation_lag_days"]
    maximum = 366 if policy["version"] == CALENDAR_POLICY else 7
    require(type(lag) is int and 1 <= lag <= maximum, "recurring_observation_lag_invalid")
    return int(lag)


def collection_scope(policy: dict[str, Any]) -> FullMarketScope:
    if policy["version"] != CALENDAR_POLICY:
        return FullMarketScope.from_dict(policy["full_market_scope"])
    calendars = policy["calendars"]
    require(type(calendars) is list and 1 <= len(calendars) <= 12, "recurring_calendar_bound")
    days: dict[str, str] = {}
    for value in calendars:
        fields(value, "raw source normalized_pin")
        month = (
            CalendarMonthSource(
                bounded(Path(value["raw"]), 1024**2),
                FrozenJSON(bounded(Path(value["source"]), 65536).decode()),
                value["normalized_pin"],
            )
            .verify()
            .to_dict()["days"]
        )
        require(not days.keys() & month.keys(), "recurring_calendar_overlap")
        days.update(month)
    start, end = utc(policy["valid_from"]), utc(policy["valid_until"])
    floor = date.fromisoformat(policy["recovery_from"])
    require(
        floor >= date.fromisoformat(policy["approved_from"]), "recurring_recovery_outside_approval"
    )
    ordered = sorted(date.fromisoformat(day) for day in days)
    require(
        len(ordered) == (ordered[-1] - ordered[0]).days + 1 and ordered[0] <= floor <= ordered[-1],
        "recurring_calendar_coverage_missing",
    )
    sessions = tuple(
        day
        for day in ordered
        if floor <= day < end.astimezone(SEOUL).date() and days[day.isoformat()] == "session"
    )
    return FullMarketScope(start, end, sessions, calendar_backed=True)


def collection_eligible(policy: dict[str, Any], day: date, at: datetime) -> bool:
    local = utc(at).astimezone(SEOUL)
    age = (local.date() - day).days
    return (
        (policy.get("transport") != "provider_https" or local.date() <= LEGACY_LAST_SERVICE_DAY)
        and 1 <= age <= observation_lag(policy)
        and (policy["version"] != CALENDAR_POLICY or age > 1 or local.time() >= time(8))
    )


def verify_recurring_authorization(
    plan: ForwardCapturePlan,
    attempt: str,
    reference: FrozenJSON,
    trust: FrozenJSON | None,
    at: datetime,
) -> FrozenJSON:
    plan.__post_init__()
    require(plan.full_market_scope is not None, "explicit_full_market_plan_required")
    require(trust is None, "recurring_operator_policy_is_not_independent_review")
    require(
        re.fullmatch(r"[A-Za-z0-9_-]{1,64}", text(attempt)) is not None, "invalid_attempt_identity"
    )
    ref = fields(reference.to_dict(), "root grant_pin")
    root = Path(ref["root"])
    require(
        root.is_dir() and not root.is_symlink() and root.stat().st_mode & 0o077 == 0,
        "private_authorization_root_required",
    )
    policy = FrozenJSON(bounded(root / "recurring-policy.json", 65536).decode())
    require(policy.identifier == sha(ref["grant_pin"]), "recurring_policy_pin_mismatch")
    value = policy.to_dict()
    calendar_backed = value["version"] == CALENDAR_POLICY
    d = fields(
        value,
        "version operator_id acknowledgement scope_acknowledgement reviewed_at "
        "valid_from valid_until "
        "approved_from approved_through service_id method permission terms specification endpoint "
        "capture_root transport document_origin max_observation_lag_days credential_sha256 uses "
        "daily_limit verified_service_daily_limit max_response_bytes max_seconds interval_seconds"
        + (" recovery_from calendars" if calendar_backed else " full_market_scope"),
    )
    require(
        d["version"] in (POLICY, CALENDAR_POLICY)
        and d["acknowledgement"] == OPERATOR_ACK
        and d["scope_acknowledgement"] == "explicit_full_market_recurring_read_only",
        "new_full_market_operator_review_required",
    )
    text(d["operator_id"])
    require(
        d["service_id"] == "stk_bydd_trd"
        and d["method"] == "GET"
        and d["endpoint"] == endpoint(plan),
        "recurring_service_endpoint_mismatch",
    )
    scope = collection_scope(d)
    require(scope == plan.full_market_scope, "recurring_scope_mismatch")
    require(
        d["uses"] == {"private_capture": True, "forward_signal": False, "paper": False}
        and all(type(x) is bool for x in d["uses"].values()),
        "recurring_read_only_required",
    )
    require(
        (d["transport"], d["document_origin"])
        in (
            ("provider_https", "operator_reviewed_source_copies"),
            ("provider_https", "operator_supplied_provider_originals"),
            ("mock_fixture", "synthetic_test_fixture"),
        ),
        "recurring_document_origin_required",
    )
    start, end, reviewed = (utc(d[n]) for n in ("valid_from", "valid_until", "reviewed_at"))
    require(
        start == scope.valid_from
        and end == scope.valid_until
        and start <= reviewed < end
        and all(
            utc(d[n]).isoformat() == d[n] for n in ("valid_from", "valid_until", "reviewed_at")
        ),
        "recurring_review_must_precede_capture",
    )
    first, last = (date.fromisoformat(d[n]) for n in ("approved_from", "approved_through"))
    require(
        first <= start.astimezone(SEOUL).date() <= last
        and first <= (end - timedelta(microseconds=1)).astimezone(SEOUL).date() <= last
        and first <= plan.day <= last
        and all(first <= day <= last for day in scope.permitted_days),
        "recurring_service_approval_outside_validity",
    )
    require(
        type(d["verified_service_daily_limit"]) is int
        and 1 <= d["verified_service_daily_limit"] <= 10000
        and type(d["daily_limit"]) is int
        and 1 <= d["daily_limit"] <= min(9500, d["verified_service_daily_limit"]),
        "recurring_daily_budget_invalid",
    )
    require(
        all(
            type(d[n]) is int and d[n] == getattr(plan, n)
            for n in ("daily_limit", "max_response_bytes", "max_seconds", "interval_seconds")
        ),
        "recurring_plan_budget_mismatch",
    )
    verify_operator_documents(d, root)
    require(
        plan.authorization_reference == policy.identifier
        and plan.terms_reference == d["terms"]["sha256"],
        "recurring_plan_policy_binding_mismatch",
    )
    require(
        Path(d["capture_root"]).is_absolute()
        and str(Path(d["capture_root"]).resolve()) == d["capture_root"],
        "canonical_reviewed_capture_root_required",
    )
    archive = Path(d["capture_root"])
    require(
        not archive.exists()
        or (archive.is_dir() and not archive.is_symlink() and archive.stat().st_mode & 0o077 == 0),
        "private_recurring_capture_root_required",
    )
    sha(d["credential_sha256"])
    review_time(policy, at)
    require(
        d["transport"] != "provider_https"
        or utc(at).astimezone(SEOUL).date() <= LEGACY_LAST_SERVICE_DAY,
        "krx_legacy_provider_service_ended",
    )
    require(
        collection_eligible(d, plan.day, at),
        "outside_recurring_forward_observation_lag",
    )
    return policy
