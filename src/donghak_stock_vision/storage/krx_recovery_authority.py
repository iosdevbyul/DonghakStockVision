"""Bind an operator's bounded local recovery approval to retained KRX permission evidence."""

from datetime import date, datetime
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require, utc
from donghak_stock_vision.storage.forward_capture import RECURRING_ATTEMPT, TRANSPORT_RECOVERY
from donghak_stock_vision.storage.krx_backfill import write_new
from donghak_stock_vision.storage.krx_scheduler import (
    SchedulerConfig,
    _policy,
    _state,
    recover_date,
)


def recovery_authority(
    config: SchedulerConfig,
    days: list[date],
    owner: str,
    at: datetime,
    until: datetime,
    *,
    destination: tuple[Path, Path] | None = None,
) -> dict[str, Any]:
    """Preview the exact existing gate before optionally retaining the owner's approval."""
    policy = _policy(config)
    require(owner == policy["operator_id"], "owner_recovery_operator_mismatch")
    require(1 <= len(set(days)) == len(days) <= 4, "owner_recovery_dates_or_attempt_limit")
    require(utc(at) < utc(until) <= utc(policy["valid_until"]), "owner_recovery_invalid_expiry")
    state = _state(config)
    require(state["pending"] is None, "resolve_pending_collection_before_recovery")
    completed = {item["day"] for item in state["successes"]}
    selected = {}
    for day in sorted(days):
        key = day.isoformat()
        require(key not in completed, "owner_recovery_date_already_completed")
        prior = {
            item.get("attempt", RECURRING_ATTEMPT): item["capture_pin"]
            for item in state["captures"]
            if item["day"] == key
        }
        require(
            set(prior) == {RECURRING_ATTEMPT, TRANSPORT_RECOVERY},
            "owner_recovery_attempts_not_eligible",
        )
        selected[key] = [prior[RECURRING_ATTEMPT], prior[TRANSPORT_RECOVERY]]
    grant = FrozenJSON.freeze(
        dict(
            version="operator_krx_transport_recovery_v1",
            operator_id=owner,
            recurring_policy_pin=config.reference.to_dict()["grant_pin"],
            reviewed_at=utc(at).isoformat(),
            valid_from=utc(at).isoformat(),
            valid_until=utc(until).isoformat(),
            failed_capture_pins=selected,
        )
    )
    readiness = {
        day.isoformat(): recover_date(config, day, grant, clock=lambda: at).to_dict()
        for day in sorted(days)
    }
    blockers = {day: check["blockers"] for day, check in readiness.items() if check["blockers"]}
    if destination is not None:
        grant_path, pin_path = destination
        require(not blockers, "owner_recovery_preview_blocked")
        require(
            grant_path.parent != pin_path.parent
            and all(
                p.is_absolute()
                and p.parent.resolve() == p.parent
                and p.parent.is_dir()
                and p.parent.stat().st_mode & 0o077 == 0
                and not p.exists()
                and not p.is_symlink()
                for p in destination
            ),
            "owner_recovery_new_independent_private_destinations_required",
        )
        write_new(grant_path, grant.payload_json)
        write_new(pin_path, grant.identifier)
    return dict(
        operator_id=owner,
        provider=policy["permission"]["issuer"],
        provider_scope=policy["uses"],
        provider_account_valid_until=policy["valid_until"],
        operator_grant_valid_until=grant.to_dict()["valid_until"],
        local_daily_budget=policy["daily_limit"],
        max_observation_lag_days=policy["max_observation_lag_days"],
        dates=list(selected),
        blockers=blockers,
        network_requests=0,
        registered=destination is not None,
        grant_pin=grant.identifier if destination is not None else None,
    )
