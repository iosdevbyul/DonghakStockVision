"""Optional research continuation; original collection and journal owners remain authoritative."""

import hashlib
import os
import re
import sqlite3
import tempfile
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import fields, require, sha
from donghak_stock_vision.data.direction_shadow import R12, R12_PUBLICATION_POINTER
from donghak_stock_vision.data.forward_capture import FullMarketScope
from donghak_stock_vision.data.learning import digest, timestamp
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.storage.krx_authorization import bounded
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.krx_backlog import _records, _verify
from donghak_stock_vision.storage.krx_scheduler import SchedulerConfig, _lock, _policy, _read, _save
from donghak_stock_vision.storage.operational_market import DB
from donghak_stock_vision.storage.real_market_dataset import document
from donghak_stock_vision.storage.research_resources import lock
from donghak_stock_vision.storage.shadow_prediction import (
    Clock,
    _calendar,
    _horizon,
    _model,
    _paths,
    _request,
    _rows,
    now,
    record,
)


def _retain(path: Path, value: str, maximum: int = 128 * 1024) -> None:
    if path.exists():
        require(bounded(path, maximum).decode() == value + "\n", "handoff_retained_input_conflict")
    else:
        write_new(path, value)


def _derived_request(
    config: SchedulerConfig,
    d: dict[str, Any],
    completion: dict[str, Any],
    intents: Path,
    pins: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Freeze a new request after commit; never repin the original template.

    Call only after the existing completion owner verifies the original capture
    and stored batch. Newly retained references are local checkpoints, not new
    independent custody/publication authority. The recorder verifies them again.
    """
    db = Path(d["operational"]["root"]) / DB
    with db.open("rb") as stream:
        database_pin = hashlib.file_digest(stream, "sha256").hexdigest()
    key = digest(dict(template=digest(d), completion=completion, database_pin=database_pin))
    root, held = intents / "handoff-inputs" / key, pins / "handoff-inputs" / key
    for directory in (
        intents,
        pins,
        intents / "handoff-inputs",
        pins / "handoff-inputs",
        root,
        held,
    ):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(
            directory.resolve() == directory and directory.stat().st_mode & 0o077 == 0,
            "handoff_private_input_directory",
        )
    plan_path = root / "plan.json"
    _retain(root / "template.json", FrozenJSON.freeze(d).payload_json)
    _retain(held / "template.pin", digest(d))
    _retain(root / "completion.json", FrozenJSON.freeze(completion).payload_json)
    _retain(held / "completion.pin", digest(completion))
    _retain(plan_path, FrozenJSON.freeze(completion["plan"]).payload_json)
    for name in ("plan", "capture", "batch"):
        _retain(held / (name + ".pin"), completion[name + "_pin"])
    evidence = list(d["operational"]["evidence"])
    # A template can already retain this capture. Never replace contradictory
    # ownership to force compatibility, nor add a duplicate source representation.
    matches = [
        e
        for e in evidence
        if e["kind"] == "forward" and document(e["plan"])["day"] == completion["day"]
    ]
    require(len(matches) <= 1, "handoff_duplicate_template_capture")
    if matches:
        old = matches[0]
        require(
            digest(document(old["plan"])) == completion["plan_pin"]
            and read_pin(Path(old["capture_pin_file"])) == completion["capture_pin"]
            and read_pin(Path(old["batch_pin_file"])) == completion["batch_pin"],
            "handoff_template_capture_conflict",
        )
    else:
        evidence.append(
            dict(
                kind="forward",
                capture_root=str(config.path("capture_root")),
                plan=str(plan_path),
                plan_pin_file=str(held / "plan.pin"),
                attempt=completion["attempt"],
                capture_pin_file=str(held / "capture.pin"),
                batch_pin_file=str(held / "batch.pin"),
                authorization=completion["authorization"],
                authorization_policy="operator_full_market_recurring_v1",
            )
        )
    derived = d | {"operational": d["operational"] | {"pin": database_pin, "evidence": evidence}}
    _retain(root / "request.json", FrozenJSON.freeze(derived).payload_json)
    _retain(held / "request.pin", digest(derived))
    lineage = dict(
        version="research_shadow_handoff_input_v1",
        template_pin=digest(d),
        template=str(root / "template.json"),
        completion=str(root / "completion.json"),
        scheduler_config_pin=config.document.identifier,
        completion_pin=digest(completion),
        request_pin=digest(derived),
        request=str(root / "request.json"),
        request_pin_file=str(held / "request.pin"),
        independently_authenticated=False,
    )
    _retain(root / "lineage.json", FrozenJSON.freeze(lineage).payload_json)
    _retain(held / "lineage.pin", digest(lineage))
    return derived, lineage


def schedule_alignment(
    config: SchedulerConfig, d: dict[str, Any], at: datetime, *, explain: bool = False
) -> FrozenJSON:
    """Compare existing weekday wall-clock scheduling with the unmodified event.

    A policy lower bound is not an assertion that KRX has published the data.
    No schedule, policy or PIN is installed, created or changed by this consumer.
    """
    _request(d)
    require(d["mode"] == "research_forward_candidate", "handoff_forward_mode_required")
    days, calendar_pin = _calendar(d)
    target = d["target_trading_date"]
    require(days.get(target) == "session", "shadow_target_session_unverified")
    prior = sorted(day for day, state in days.items() if state == "session" and day < target)
    require(bool(prior), "handoff_input_session_missing")
    offset = 2 if d["version"] == "research_shadow_request_v2" else 1
    require(len(prior) >= offset, "handoff_input_session_missing")
    input_day = datetime.fromisoformat(prior[-offset]).date()
    policy = _policy(config)
    scope = FullMarketScope.from_dict(policy["full_market_scope"])
    checked = timestamp(at).astimezone(SEOUL)
    earliest = datetime.combine(input_day + timedelta(days=1), time(), SEOUL)
    settings = config.document.to_dict()
    candidate = max(checked, earliest, timestamp(policy["valid_from"]).astimezone(SEOUL))
    slot = datetime.combine(candidate.date(), time(settings["hour"], settings["minute"]), SEOUL)
    if slot < candidate:
        slot += timedelta(days=1)
    while slot.weekday() >= 5:
        slot += timedelta(days=1)
    deadline = datetime.combine(datetime.fromisoformat(target).date(), time(), SEOUL)
    in_scope = (
        input_day in scope.permitted_days
        and slot < timestamp(policy["valid_until"])
        and 1 <= (slot.date() - input_day).days <= policy["max_observation_lag_days"]
    )
    result = dict(
        version="research_shadow_schedule_alignment_v1",
        input_trading_date=input_day.isoformat(),
        target_trading_date=target,
        policy_delay_lower_bound=earliest.isoformat(),
        next_configured_weekday_slot=slot.isoformat(),
        slot_is_in_existing_policy_scope=in_scope,
        generation_deadline_exclusive=deadline.isoformat(),
        configured_slot_before_prediction_deadline=slot < deadline,
        configured_schedule_aligned=in_scope and slot < deadline,
        official_api_publication_time="UNKNOWN",
        provider_response_still_requires_validation=True,
        scheduler_enabled_not_assessed=True,
        policy_changed=False,
        schedule_changed=False,
        pit_qualified=False,
        performance_approved=False,
        network_requests=0,
    )
    if d["version"] == "research_shadow_request_v2":
        result.update(
            version="research_shadow_schedule_alignment_v3",
            prediction_contract="next_day_forward_contract_v2",
            skipped_sessions=1,
        )
    if explain:
        lag = policy["max_observation_lag_days"]
        require(type(lag) is int and 1 <= lag <= 7, "recurring_observation_lag_invalid")
        lower = max(earliest, timestamp(policy["valid_from"]).astimezone(SEOUL))
        upper = min(
            deadline,
            timestamp(policy["valid_until"]).astimezone(SEOUL),
            datetime.combine(input_day + timedelta(days=lag + 1), time(), SEOUL),
        )
        blockers = []
        if input_day not in scope.permitted_days:
            blockers.append("input_not_in_policy_scope")
        if lower >= upper:
            blockers.append("no_policy_prediction_time_window")
        current = list(blockers)
        if checked < lower:
            current.append("capture_not_yet_allowed")
        elif checked >= upper:
            current.append("policy_prediction_window_elapsed")
        result.update(
            version="research_shadow_schedule_alignment_v2",
            calendar_pin=calendar_pin,
            minimum_lag_basis="seoul_calendar_date_difference",
            minimum_calendar_day_lag=1,
            requires_24_elapsed_hours=False,
            counts_trading_sessions_for_lag=False,
            input_to_target_calendar_days=(deadline.date() - input_day).days,
            policy_window_start=lower.isoformat(),
            policy_window_end_exclusive=upper.isoformat(),
            structural_blockers=blockers,
            current_time_blockers=current,
            policy_prediction_window_exists=not blockers,
            current_time_in_policy_window=not blockers and lower <= checked < upper,
            configured_slot_in_policy_prediction_window=(not blockers and lower <= slot < upper),
            publication_time_is_policy_bound=False,
            model_event_changed=False,
            automatic_execution_authorized=False,
        )
    if d["version"] == "research_shadow_request_v2":
        result["version"] = "research_shadow_schedule_alignment_v3"
    return FrozenJSON.freeze(result)


def alignment(d: dict[str, Any], *, clock: Clock = now) -> FrozenJSON:
    """Read-only source replay; no forecast, journal, request or scheduling side effects.

    Calendar-day midnight is the existing conservative prediction deadline, not
    an assertion about an exchange's actual opening or publication time.
    """
    _request(d)
    require(d["mode"] == "research_forward_candidate", "handoff_forward_mode_required")
    started = timestamp(clock())
    _, model = _model(d)
    days, _ = _calendar(d)
    history, future = _horizon(d, model, days)
    rows, _ = _rows(d, history[0], history[-1])
    checked = timestamp(clock())
    require(started <= checked, "handoff_clock_order")
    deadline = datetime.fromisoformat(future[0]).replace(tzinfo=SEOUL)
    results = []
    for ticker in d["tickers"]:
        bars = rows[ticker]
        missing = sorted(set(history) - {b.trading_date.isoformat() for b in bars})
        reasons = []
        if missing:
            reasons.append("shadow_missing_required_input_session")
        if checked >= deadline:
            reasons.append("shadow_target_not_future")
        if any(b.collected_at > checked for b in bars):
            reasons.append("shadow_input_collected_after_execution")
        if timestamp(model["created_at"]) > checked:
            reasons.append("shadow_model_created_after_execution")
        results.append(dict(ticker=ticker, missing_input_dates=missing, reasons=reasons))
    return FrozenJSON.freeze(
        dict(
            version="research_shadow_alignment_v2"
            if d["version"] == "research_shadow_request_v2"
            else "research_shadow_alignment_v1",
            checked_at=checked.isoformat(),
            input_latest_trading_date=history[-1],
            target_trading_date=future[0],
            outcome_sessions=future,
            event_rule="delayed_reversal_barrier_v2"
            if d["version"] == "research_shadow_request_v2"
            else "reversal_barrier_v1",
            generation_deadline_exclusive=deadline.isoformat(),
            deadline_basis="existing_shadow_calendar_day_guard_not_exchange_open_time",
            input_collection_latest_at=max(
                (b.collected_at.isoformat() for bars in rows.values() for b in bars), default=None
            ),
            input_ingestion_time=None,
            input_ingestion_time_reason="original_storage_does_not_retain_commit_timestamp",
            source_publication_time="UNKNOWN",
            independent_publication_time_verified=False,
            model_created_at=model["created_at"],
            feature_generated_at=None,
            prediction_generated_at=None,
            result_available_at=None,
            results=results,
            # Passing this assessment alone does not check directional context,
            # inference or commit a prediction. record remains the final gate.
            input_timing_ready=all(not r["reasons"] for r in results),
            prediction_created=False,
            pit_qualified=False,
            performance_approved=False,
            execution_authorized=False,
            network_requests=0,
        )
    )


def _direction_registration(
    d: dict[str, Any], journal: Path, intents: Path, pins: Path
) -> dict[str, Any]:
    from donghak_stock_vision.storage import direction_shadow

    registration = direction_shadow.registration(
        Path(d["registration"]), Path(d["registration_pin_file"])
    ).to_dict()
    require(
        registration["version"] == R12 and registration["source_kind"] == "local_provider_capture",
        "handoff_r12_real_registration_required",
    )
    direction_shadow._request(d, registration)
    direction_shadow._write_paths(d, registration, journal, intents, pins)
    return registration


def after_collection(
    config: SchedulerConfig,
    collection: FrozenJSON,
    request: Path,
    request_pin_file: Path,
    journal: Path,
    head_pin_file: Path,
    intents: Path,
    pins: Path,
    *,
    clock: Clock = now,
) -> FrozenJSON:
    """Fail isolated, opt-in post-step. Summary selects a date; owners prove it.

    Existing verified completion, original capture and stored batch are required.
    This does not make a collection receipt into an authenticated time authority.
    record replays the bounded input window once and owns per-ticker recovery.
    """
    original = collection.to_dict()
    result: dict[str, Any] = dict(status="skipped", reason="no_successful_collection")
    lineage = None
    try:
        require(
            original.get("version") in ("krx_scheduler_run_v1", "krx_collection_batch_v1"),
            "handoff_collection_report_version",
        )
        rows = (
            original["results"] if original["version"] == "krx_collection_batch_v1" else [original]
        )
        require(type(rows) is list and len(rows) <= 366, "handoff_collection_bound")
        successes = [r for r in rows if r["outcome"] == "succeeded"]
        if successes:
            started = timestamp(clock())
            d = document(str(request))
            require(digest(d) == read_pin(request_pin_file), "shadow_request_pin_mismatch")
            direction = d.get("version") == "direction_shadow_request_v3"
            if direction:
                registration = _direction_registration(d, journal, intents, pins)
                from donghak_stock_vision.storage import direction_shadow

                direction_shadow._r12_clock(d, started)
                source_kind = registration["source_kind"]
            else:
                _request(d)
                _paths(d, journal, intents, pins)
                source_kind = d["source_kind"]
            require(
                all(
                    not output.is_relative_to(config.path(name))
                    for output in (journal, intents, pins)
                    for name in ("capture_root", "policy_root", "runner_root")
                ),
                "handoff_output_inside_operational_evidence",
            )
            require(d["mode"] == "research_forward_candidate", "handoff_forward_mode_required")
            require(
                Path(d["operational"]["root"]).resolve()
                == config.path("operational_root").resolve(),
                "handoff_operational_owner_mismatch",
            )
            if direction:
                day = d["input_trading_date"]
            else:
                days, _ = _calendar(d)
                # Keep the protected-window guard before any original source replay.
                _, info = _model(d)
                history, _ = _horizon(d, info, days)
                day = history[-1]
            require(any(r["day"] == day for r in successes), "handoff_collection_day_mismatch")
            completion_at = None
            completion = None
            if source_kind == "local_provider_capture":
                completed = [r for r in _records(config) if r["day"] == day]
                require(len(completed) == 1, "handoff_verified_completion_missing")
                proof = _verify(config, completed[0])
                completion = completed[0]
                completion_at = proof["at"]
            # Explicit fixture requests stay synthetic. record verifies their
            # committed original batches without asserting real collection.
            checked = timestamp(clock())
            require(started <= checked, "handoff_clock_order")
            require(
                completion_at is None or timestamp(completion_at) <= checked,
                "handoff_completion_after_execution",
            )
            if not direction:
                require(
                    checked.astimezone(SEOUL).date().isoformat() < d["target_trading_date"],
                    "shadow_target_not_future",
                )
            if completion is not None:
                d, lineage = _derived_request(config, d, completion, intents, pins)

            def ordered_clock() -> datetime:
                nonlocal checked
                value = timestamp(clock())
                require(checked <= value, "handoff_clock_order")
                checked = value
                return value

            if direction:
                from donghak_stock_vision.storage import direction_shadow

                recorded = direction_shadow.record(
                    d, journal, read_pin(head_pin_file), intents, pins
                )
            else:
                recorded = record(
                    d, journal, read_pin(head_pin_file), intents, pins, clock=ordered_clock
                ).to_dict()
            result = dict(
                status="blocked" if recorded.get("blocked") else "completed",
                input_day=day,
                source_classification=source_kind,
                real_collection_completion_verified=completion_at is not None,
                completion_recorded_at=completion_at,
                completion_time_independently_authenticated=False,
                derived_input=lineage,
                recording=recorded,
            )
    except Exception as error:
        # Collection is already committed. Never change/retry it on a research
        # error, and never claim that a partial journal write did not happen.
        reason = str(error)
        result = dict(
            status="blocked",
            reason=reason if re.fullmatch(r"[a-z][a-z0-9_]{0,159}", reason) else "handoff_failed",
            error_type=type(error).__name__,
            journal_write_outcome="inspect_retained_checkpoints_and_intents",
            derived_input=lineage,
        )
    return FrozenJSON.freeze(
        dict(
            version="krx_shadow_handoff_v1",
            collection=original,
            research=result,
            pit_qualified=False,
            performance_approved=False,
            execution_authorized=False,
            network_requests=0,
        )
    )


def _rolling_head(journal: Path, pins: Path) -> str:
    from contextlib import closing

    from donghak_stock_vision.storage.forward_signal_journal import GENESIS, _open

    if not journal.exists():
        return GENESIS
    with closing(_open(journal)) as connection:
        tail = connection.execute(
            "SELECT entry_pin FROM signal_entries ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
    if tail is None:
        return GENESIS
    head = sha(tail[0])
    require(head == read_pin(pins / f"head-{head}.pin"), "handoff_r12_untrusted_head")
    return head


def publish_r12_head(root: Path, path: Path, fingerprint: str, checked_at: str) -> None:
    """Expose only a finalized immutable publication from the private journal owner."""
    value = FrozenJSON.freeze(
        dict(
            file=path.relative_to(root).as_posix(),
            sha256=sha(fingerprint),
            checked_at=timestamp(checked_at).isoformat(),
        )
    )
    pointer = root / R12_PUBLICATION_POINTER
    with lock(root, ".r12-publication.lock"):
        if pointer.exists():
            require(
                not pointer.is_symlink() and pointer.stat().st_mode & 0o077 == 0,
                "handoff_r12_publication_pointer_private",
            )
            previous = FrozenJSON(bounded(pointer, 4096).decode()).to_dict()
            if timestamp(previous["checked_at"]) >= timestamp(checked_at):
                return
        fd, temporary = tempfile.mkstemp(prefix=".r12-publication-", dir=root)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(value.payload_json.encode())
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, pointer)
            parent = os.open(root, os.O_RDONLY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        finally:
            Path(temporary).unlink(missing_ok=True)


def rolling_forecast(config: SchedulerConfig, options: dict[str, Any]) -> dict[str, Any]:
    """Rebuild a date-scoped request from the original verified completion ledger."""

    def directory(root: Path) -> Path:
        root.mkdir(mode=0o700, exist_ok=True)
        require(
            root.resolve() == root and root.stat().st_mode & 0o077 == 0,
            "handoff_private_input_directory",
        )
        return root

    try:
        fields(options, "template template_pin_file output_root")
        root = Path(options["output_root"])
        protected = (
            config.path(name)
            for name in ("runner_root", "capture_root", "operational_root", "policy_root")
        )
        require(
            all(not root.is_relative_to(path) for path in protected),
            "handoff_output_inside_operational_evidence",
        )
        root = directory(root)
        with lock(root, ".r12-rolling.lock"):
            return _rolling_forecast(config, options, root, directory)
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as error:
        return dict(
            status="blocked",
            reason=_r12_reason(error),
            journal_write_outcome="inspect_retained_checkpoints_and_intents",
            network_requests=0,
            pit_qualified=False,
        )


def bind_challenger(
    config: SchedulerConfig,
    root: Path,
    pin: Path,
    *,
    apply: bool,
    validation_plan: tuple[Path, Path] | None = None,
) -> FrozenJSON:
    from donghak_stock_vision.storage import challenger_shadow, prospective_validation

    owner, identity = challenger_shadow.configuration(root, pin)
    require(
        owner["operational_root"] == str(config.path("operational_root"))
        and owner["r12_root"]
        == config.document.to_dict().get("r12_forecast", {}).get("output_root"),
        "handoff_challenger_owner_mismatch",
    )
    value = dict(
        version="r17_scheduler_binding_v1", root=str(root), pin=str(pin), registration=identity
    )
    if validation_plan is not None:
        prospect, prospect_pin = validation_plan
        prospective_validation.report(prospect, prospect_pin, root, pin)
        value |= {"validation_plan": str(prospect), "validation_pin": str(prospect_pin)}
    if apply:
        with _lock(config, ".run.lock"):
            existing = _read(config, "r17-challenger.json", {})
            require(
                not existing
                or fields(existing, "config_pin " + " ".join(value))
                == value | {"config_pin": config.document.identifier},
                "handoff_challenger_already_bound",
            )
            if not existing:
                _save(config, "r17-challenger.json", value)
    return FrozenJSON.freeze(dict(scheduled=apply, registration_id=identity, network_requests=0))


def _rolling_challenger(
    config: SchedulerConfig,
    request: dict[str, Any],
    journal: Path,
    pins: Path,
    recording: dict[str, Any],
    *,
    streams: list[dict[str, Any]] | None = None,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    from donghak_stock_vision.storage import challenger_shadow, prospective_validation
    from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
    from donghak_stock_vision.storage.forward_signal_journal import GENESIS

    try:
        value = _read(config, "r17-challenger.json", {})
        if not value:
            return None
        fields(
            value,
            "config_pin version root pin registration"
            + (" validation_plan validation_pin" if "validation_plan" in value else ""),
        )
        root, pin = Path(value["root"]), Path(value["pin"])
        owner, registration = challenger_shadow.configuration(root, pin)
        require(
            value["version"] == "r17_scheduler_binding_v1"
            and value["registration"] == registration,
            "handoff_challenger_binding_mismatch",
        )
        if previous is not None:
            readiness = previous["readiness"]
        elif reason := recording.get("reason"):
            readiness = dict(
                readiness="BLOCKED",
                blockers=[reason],
                isolated_preview=False,
                recorded=False,
                checked_at=now().isoformat(),
            )
        else:
            readiness = challenger_shadow.readiness(owner, request)
        validation = None
        if "validation_plan" in value:
            validation = Path(value["validation_plan"]), Path(value["validation_pin"])
            plan = pinned_document(validation[0], read_pin(validation[1]), 128 * 1024)
            input_day = request["input_trading_date"]
            schedule = plan["session_map"]
            if (
                min(schedule) <= input_day <= max(schedule)
                and readiness["readiness"] == "AWAITING_PAIRED_R12"
                and schedule.get(input_day) != [readiness["entry_day"], readiness["outcome_day"]]
            ):
                readiness = readiness | dict(
                    readiness="BLOCKED", blockers=["r17_independent_calendar_mismatch"]
                )
        created = previous["created"] if previous is not None else 0
        if previous is None and readiness["readiness"] == "AWAITING_PAIRED_R12":
            head = _rolling_head(journal, pins)
        else:
            head = GENESIS
        if head != GENESIS:
            result = challenger_shadow.record(
                root, pin, request, journal, pins / f"head-{head}.pin"
            )
            created = result["created"]
        for stream in streams or ():
            challenger_shadow.resolve(
                root, pin, request, Path(stream["journal"]), Path(stream["head_pin_file"])
            )
        publication = challenger_shadow.report(root, pin) | dict(
            readiness=readiness, scheduled=True
        )
        if validation is not None:
            proof = prospective_validation.report(*validation, root, pin)
            publication["independent_validation"] = {
                k: v for k, v in proof.items() if k != "reserved_evidence"
            } | dict(plan_pin=read_pin(validation[1]))
        report = FrozenJSON.freeze(publication)
        path = root / f"{report.identifier}-publication.json"
        _retain(path, report.payload_json, 4 * 1024**2)
        fingerprint = hashlib.sha256(path.read_bytes()).hexdigest()
        publish_r12_head(root, path, fingerprint, now().isoformat())
        return dict(
            state=readiness["readiness"],
            readiness=readiness,
            created=created,
            pending=publication["counts"]["pending"],
            publication_sha256=fingerprint,
        )
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as error:
        return dict(state="BLOCKED", reason=_r12_reason(error))


def _forecast_calendar_request(
    template: dict[str, Any], policy: dict[str, Any], at: datetime
) -> dict[str, Any]:
    """Include forecast-only verified months independent of collection permission."""
    month = at.astimezone(SEOUL).year * 12 + at.astimezone(SEOUL).month
    calendar_candidates: dict[int, dict[str, Any]] = {}
    for item in template["calendars"] + policy["calendars"]:
        params = document(item["source"])["params"]
        key = int(params["selYear"]) * 12 + int(params["selMonth"])
        if month - 4 <= key <= month + 1:
            if (
                key in calendar_candidates
                and calendar_candidates[key]["normalized_pin"] != item["normalized_pin"]
            ):
                require(item in policy["calendars"], "handoff_calendar_conflict")
            calendar_candidates[key] = item
    return template | dict(calendars=[calendar_candidates[k] for k in sorted(calendar_candidates)])


def _rolling_forecast(
    config: SchedulerConfig,
    options: dict[str, Any],
    root: Path,
    directory: Callable[[Path], Path],
) -> dict[str, Any]:
    from donghak_stock_vision.storage import direction_shadow

    at = timestamp(now())
    template = document(options["template"])
    require(
        digest(template) == read_pin(Path(options["template_pin_file"])),
        "shadow_request_pin_mismatch",
    )
    require(
        template["operational"]["root"] == str(config.path("operational_root")),
        "handoff_operational_owner_mismatch",
    )
    policy = _policy(config)
    d = _forecast_calendar_request(template, policy, at)
    days, _ = _calendar(d, maximum_months=6)
    require(at.astimezone(SEOUL).date().isoformat() in days, "handoff_r12_calendar_not_current")
    history = sorted(
        day
        for day, kind in days.items()
        if kind == "session"
        and template["context_window"]["start"] <= day
        and direction_shadow._session_ready(day) <= at
    )[-63:]
    require(bool(history), "handoff_r12_no_closed_session")
    anchor = history[-1]
    d = d | dict(
        input_trading_date=anchor,
        context_window=template["context_window"] | dict(start=history[0]),
    )
    records = {record["day"]: record for record in _records(config)}
    shard = date.fromisoformat(anchor).strftime("%G-%V")
    target = directory(root / shard)
    sources = directory(target / "sources")
    pins = directory(target / "pins")
    intents = directory(target / "intents")
    journal = target / "forecasts.sqlite3"
    _direction_registration(d, journal, intents, pins)
    evidence = [
        e
        for e in template["operational"]["evidence"]
        if e["kind"] != "forward" or history[0] <= document(e["plan"])["day"] <= anchor
    ]
    retained_days = {document(e["plan"])["day"] for e in evidence if e["kind"] == "forward"}
    for day in history:
        if day in retained_days or day not in records:
            continue
        record_owner = records[day]
        prefix = digest(record_owner)
        original = sources / (prefix + ".json")
        _retain(original, FrozenJSON.freeze(record_owner["plan"]).payload_json)
        files = {}
        for name in ("plan_pin", "capture_pin", "batch_pin"):
            file = pins / f"{prefix}-{name}.pin"
            _retain(file, record_owner[name])
            files[name + "_file"] = str(file)
        evidence.append(
            dict(
                kind="forward",
                capture_root=str(config.path("capture_root")),
                plan=str(original),
                attempt=record_owner["attempt"],
                authorization=record_owner["authorization"],
                authorization_policy="operator_full_market_recurring_v1",
                **files,
            )
        )
    with (config.path("operational_root") / DB).open("rb") as source:
        db_pin = hashlib.file_digest(source, "sha256").hexdigest()
    d["operational"] = d["operational"] | dict(pin=db_pin, evidence=evidence)
    request = FrozenJSON.freeze(d)
    request_path = sources / (request.identifier + "-forecast.json")
    request_pin = pins / (request.identifier + "-forecast.pin")
    _retain(request_path, request.payload_json)
    _retain(request_pin, request.identifier)
    result: dict[str, Any] = dict(new_predictions=0)
    try:
        direction_shadow._r12_clock(d, at)
        require(anchor in records, "handoff_r12_latest_completion_missing")
        completion = _verify(config, records[anchor])
        require(timestamp(completion["at"]) <= at, "handoff_completion_after_execution")
        head = _rolling_head(journal, pins)
        result = dict(new_predictions=None, journal_write_outcome="inspect_retained_events")
        result = direction_shadow.record(d, journal, head, intents, pins)
    except (ValueError, OSError, sqlite3.Error) as error:
        result["reason"] = _r12_reason(error)
    # Seal the current forecast before replaying older outcomes, which can take minutes.
    challenger = _rolling_challenger(config, d, journal, pins, result)
    outcomes, streams = _r12_rolling_outcomes(d, root, request_path, request_pin)
    if challenger is not None and challenger.get("pending") and streams:
        challenger = _rolling_challenger(
            config,
            d,
            journal,
            pins,
            result,
            streams=streams,
            previous=challenger,
        )
    extension = dict(challenger=challenger) if challenger is not None else {}
    if not streams and "reason" in result:
        return dict(
            status="blocked",
            input_day=anchor,
            reason=result["reason"],
            recording=result,
            evaluation=outcomes,
            network_requests=0,
            pit_qualified=False,
            **extension,
        )
    if streams:
        released = FrozenJSON.freeze(
            direction_shadow.publish_streams(
                dict(version="direction_shadow_collection_v1", streams=streams)
            )
        )
    else:
        released = FrozenJSON.freeze(direction_shadow.report(d, journal, result["head_pin"]))
    publication = target / (released.identifier + "-publication.json")
    _retain(publication, released.payload_json, 10 * 1024**2)
    with publication.open("rb") as source:
        publication_sha = hashlib.file_digest(source, "sha256").hexdigest()
    _retain(pins / (released.identifier + "-publication.sha256"), publication_sha)
    publish_r12_head(
        root, publication, publication_sha, released.to_dict()["r12Source"]["checkedAt"]
    )
    return dict(
        status="completed",
        input_day=anchor,
        request=str(request_path),
        request_pin_file=str(request_pin),
        journal=str(journal),
        pins_root=str(pins),
        publication=str(publication),
        publication_sha256=publication_sha,
        recording=result,
        evaluation=outcomes,
        network_requests=0,
        pit_qualified=False,
        **extension,
    )


def _r12_reason(error: Exception) -> str:
    reason = str(error)
    return reason if re.fullmatch(r"[a-z][a-z0-9_]{0,159}", reason) else "handoff_r12_failed"


def _r12_rolling_outcomes(
    request: dict[str, Any],
    root: Path,
    request_path: Path,
    request_pin: Path,
    *,
    at: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Resolve original official outcomes across the existing publication stream bound."""
    from donghak_stock_vision.storage import direction_shadow
    from donghak_stock_vision.storage.forward_signal_journal import GENESIS

    shards = sorted(
        shard
        for shard in root.iterdir()
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}", shard.name)
        and (shard / "forecasts.sqlite3").is_file()
    )[-10:]
    outcomes = []
    streams = []
    for shard in shards:
        journal = shard / "forecasts.sqlite3"
        pins = shard / "pins"
        head = _rolling_head(journal, pins)
        if head == GENESIS:
            continue
        result = direction_shadow.resolve(request, journal, head, shard / "intents", pins, at=at)
        outcomes.append(dict(shard=shard.name, **result))
        streams.append(
            dict(
                kind="direction_v3",
                request=str(request_path),
                request_pin_file=str(request_pin),
                journal=str(journal),
                head_pin_file=str(pins / f"head-{result['head_pin']}.pin"),
            )
        )
    return outcomes, streams
