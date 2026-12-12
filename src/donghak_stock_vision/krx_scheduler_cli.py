"""Explicit local scheduler operations; installation and enablement default to preview."""

import argparse
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.storage import krx_launchd
from donghak_stock_vision.storage.krx_scheduler import inspect, load_config, run_once


def add_commands(sub: Any) -> None:
    cmd = sub.add_parser("krx-scheduler", help="offline status and opt-in daily KRX collection")
    cmd.add_argument(
        "action",
        choices=(
            "install",
            "status",
            "pause",
            "resume",
            "uninstall",
            "run-once",
            "preflight",
            "pilot-preflight",
            "diagnose",
            "backlog",
            "run-due",
            "recover-date",
            "recovery-authority",
            "bind-challenger",
            "forecast-latest",
            "register-completion",
            "availability",
        ),
    )
    cmd.add_argument("--config", type=Path, required=True)
    cmd.add_argument("--config-pin", required=True)
    cmd.add_argument("--max-runs", type=int, default=7)
    cmd.add_argument(
        "--through",
        type=date.fromisoformat,
        help="limit an explicit recovery batch to this source date",
    )
    cmd.add_argument("--max-batch-seconds", type=int, default=240)
    cmd.add_argument("--source-plan", type=Path)
    cmd.add_argument("--source-plan-pin")
    cmd.add_argument("--source-attempt")
    cmd.add_argument("--capture-pin")
    cmd.add_argument("--batch-pin")
    cmd.add_argument("--recovery-date", type=date.fromisoformat)
    cmd.add_argument("--recovery-scope-date", type=date.fromisoformat, action="append")
    cmd.add_argument("--recovery-operator")
    cmd.add_argument("--recovery-expires", type=datetime.fromisoformat)
    cmd.add_argument("--recovery-authorization", type=Path)
    cmd.add_argument("--recovery-authorization-pin", type=Path)
    cmd.add_argument("--challenger-root", type=Path)
    cmd.add_argument("--challenger-plan-pin", type=Path)
    cmd.add_argument("--validation-plan", type=Path)
    cmd.add_argument("--validation-pin", type=Path)
    cmd.add_argument("--source-authorization-root", type=Path)
    cmd.add_argument("--source-authorization-pin")
    cmd.add_argument("--availability-request", type=Path)
    cmd.add_argument("--availability-request-pin-file", type=Path)
    for name in ("research-output-db", "research-model-db"):
        cmd.add_argument(f"--{name}", type=Path)
    cmd.add_argument("--research-model-version")
    cmd.add_argument("--research-tickers", nargs="+")
    cmd.add_argument("--research-lookback-days", type=int, default=60)
    cmd.add_argument("--research-allow-synthetic-fixture", action="store_true")
    for name in ("request", "request-pin-file", "journal", "head-pin-file", "intents", "pins-root"):
        cmd.add_argument(f"--shadow-{name}", type=Path)
    cmd.add_argument("--apply", action="store_true", help="explicitly apply LaunchAgent management")
    cmd.add_argument("--execute", action="store_true", help="run only if persistently enabled")
    cmd.add_argument("--scheduled", action="store_true")
    cmd.add_argument("--allow-network", action="store_true")
    cmd.add_argument("--confirm-operator-authorization", action="store_true")


def run(args: argparse.Namespace) -> int:
    if args.db is not None:
        raise ValueError("scheduler_uses_explicit_config_not_research_db")
    config = load_config(args.config, args.config_pin)
    if args.action != "availability" and (
        getattr(args, "availability_request", None) is not None
        or getattr(args, "availability_request_pin_file", None) is not None
    ):
        raise ValueError("availability_options_require_read_only_availability_action")
    research_values = (
        getattr(args, "research_output_db", None),
        getattr(args, "research_model_db", None),
        getattr(args, "research_model_version", None),
        getattr(args, "research_tickers", None),
    )
    research_requested = any(value is not None for value in research_values)
    if research_requested and (
        not all(research_values) or args.action not in ("run-once", "run-due") or not args.execute
    ):
        raise ValueError("daily_research_requires_complete_explicit_post_collection_options")
    if getattr(args, "research_allow_synthetic_fixture", False) and not research_requested:
        raise ValueError("daily_research_options_required")
    shadow_values = tuple(
        getattr(args, "shadow_" + name, None)
        for name in (
            "request",
            "request_pin_file",
            "journal",
            "head_pin_file",
            "intents",
            "pins_root",
        )
    )
    shadow_requested = any(value is not None for value in shadow_values)
    if shadow_requested and (
        not all(shadow_values)
        or args.action not in ("run-once", "run-due")
        or not args.execute
        or research_requested
    ):
        raise ValueError("shadow_requires_complete_exclusive_post_collection_options")
    through = getattr(args, "through", None)
    if through is not None and (args.action != "run-due" or not args.execute or args.scheduled):
        raise ValueError("through_requires_explicit_unscheduled_recovery")
    recovery_args = (
        getattr(args, "recovery_date", None),
        getattr(args, "recovery_authorization", None),
        getattr(args, "recovery_authorization_pin", None),
    )
    scope_dates = getattr(args, "recovery_scope_date", None)
    operator = getattr(args, "recovery_operator", None)
    expires = getattr(args, "recovery_expires", None)
    if args.action == "recovery-authority":
        from donghak_stock_vision.storage.krx_recovery_authority import recovery_authority

        day, grant_path, pin_path = recovery_args
        if (
            not scope_dates
            or not operator
            or expires is None
            or args.execute
            or args.scheduled
            or args.allow_network
            or day is not None
            or bool(args.apply) != bool(args.confirm_operator_authorization)
            or any(path is not None for path in (grant_path, pin_path)) != args.apply
            or (args.apply and (grant_path is None or pin_path is None))
        ):
            raise ValueError(
                "recovery_authority_requires_owner_scope_and_explicit_local_registration"
            )
        destination: tuple[Path, Path] | None = None
        if args.apply:
            assert grant_path is not None and pin_path is not None
            destination = (grant_path, pin_path)
        authority = recovery_authority(
            config,
            scope_dates,
            operator,
            datetime.now(UTC),
            expires,
            destination=destination,
        )
        print(FrozenJSON.freeze(authority).payload_json)
        return int(bool(authority["blockers"]))
    if any(value is not None for value in (scope_dates, operator, expires)):
        raise ValueError("local_recovery_approval_options_require_recovery_authority")
    if args.action == "recover-date":
        from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
        from donghak_stock_vision.storage.krx_backfill import read_pin
        from donghak_stock_vision.storage.krx_scheduler import recover_date

        day, grant_path, pin_path = recovery_args
        if day is None or grant_path is None or pin_path is None or args.apply or args.scheduled:
            raise ValueError("owner_recovery_requires_explicit_date_grant_and_independent_pin")
        if (
            args.allow_network != args.execute
            or args.confirm_operator_authorization != args.execute
        ):
            raise ValueError("owner_recovery_requires_explicit_network_and_operator_confirmation")
        if pin_path.parent == grant_path.parent:
            raise ValueError("owner_recovery_pin_requires_independent_directory")
        grant = FrozenJSON.freeze(pinned_document(grant_path, read_pin(pin_path), 16384))
        output = recover_date(config, day, grant, execute=args.execute)
        outcome = output.to_dict()
        print(output.payload_json)
        return int(bool(outcome["blockers"]) or outcome.get("outcome") == "failed")
    if any(v is not None for v in recovery_args):
        raise ValueError("recovery_options_require_recover_date_action")
    challenger = (
        getattr(args, "challenger_root", None),
        getattr(args, "challenger_plan_pin", None),
    )
    plan_ref = getattr(args, "validation_plan", None), getattr(args, "validation_pin", None)
    if args.action == "bind-challenger":
        from donghak_stock_vision.storage.shadow_handoff import bind_challenger

        root, pin = challenger
        plan, plan_pin = plan_ref
        if (
            root is None
            or pin is None
            or any(
                (
                    args.execute,
                    args.scheduled,
                    args.allow_network,
                    args.confirm_operator_authorization,
                )
            )
        ):
            raise ValueError("challenger_binding_requires_explicit_local_root_and_pin")
        if (plan is None) != (plan_pin is None):
            raise ValueError("challenger_validation_plan_requires_independent_pin")
        validation = (plan, plan_pin) if plan is not None and plan_pin is not None else None
        print(
            bind_challenger(
                config, root, pin, apply=args.apply, validation_plan=validation
            ).payload_json
        )
        return 0
    if any(v is not None for v in (*challenger, *plan_ref)):
        raise ValueError("challenger_binding_options_require_bind_action")
    if args.action == "forecast-latest":
        from donghak_stock_vision.storage.shadow_handoff import rolling_forecast

        if any(
            (
                args.apply,
                args.execute,
                args.scheduled,
                args.allow_network,
                args.confirm_operator_authorization,
            )
        ):
            raise ValueError("forecast_latest_is_local_research_only")
        result = FrozenJSON.freeze(
            rolling_forecast(config, config.document.to_dict()["r12_forecast"])
        )
        print(result.payload_json)
        return 0 if result.to_dict()["status"] == "completed" else 1
    if args.action in ("backlog", "run-due"):
        from donghak_stock_vision.storage.krx_backlog import run_due

        if args.apply or args.allow_network or args.confirm_operator_authorization:
            raise ValueError("enable_explicitly_with_resume_before_execution")
        if args.action == "backlog" and (args.execute or args.scheduled):
            raise ValueError("backlog_inspection_is_read_only")
        result = run_due(
            config,
            execute=args.execute if args.action == "run-due" else False,
            scheduled=args.scheduled,
            max_runs=args.max_runs,
            max_seconds=args.max_batch_seconds,
            clock=lambda: datetime.now(UTC),
            through=through,
        )
    elif args.action == "availability":
        from donghak_stock_vision.backtest.validation import require
        from donghak_stock_vision.data.forward_capture import ForwardCapturePlan
        from donghak_stock_vision.data.learning import digest
        from donghak_stock_vision.storage.krx_availability import assess_availability
        from donghak_stock_vision.storage.krx_backfill import read_pin
        from donghak_stock_vision.storage.prospective_operational_readiness import CaptureSource
        from donghak_stock_vision.storage.real_market_dataset import document

        require(
            not any(
                (
                    args.execute,
                    args.scheduled,
                    args.apply,
                    args.allow_network,
                    args.confirm_operator_authorization,
                )
            ),
            "availability_is_read_only",
        )
        require(
            all((args.source_plan, args.source_plan_pin, args.source_attempt, args.capture_pin)),
            "availability_original_pinned_source_required",
        )
        require(
            args.source_authorization_root is None and args.source_authorization_pin is None,
            "availability_uses_configured_original_authorization",
        )
        require(
            bool(args.availability_request) == bool(args.availability_request_pin_file),
            "availability_complete_research_reference_required",
        )
        request = None
        if args.availability_request is not None:
            request = document(str(args.availability_request))
            require(
                digest(request) == read_pin(args.availability_request_pin_file),
                "availability_research_request_pin",
            )
        source = CaptureSource(
            config.path("capture_root"),
            ForwardCapturePlan.from_dict(document(str(args.source_plan))),
            args.source_plan_pin,
            args.source_attempt,
            args.capture_pin,
        )
        result = assess_availability(
            config, source, datetime.now(UTC), batch_pin=args.batch_pin, research_request=request
        )
    elif args.action == "register-completion":
        from donghak_stock_vision.data.forward_capture import ForwardCapturePlan
        from donghak_stock_vision.storage.krx_authorization import bounded
        from donghak_stock_vision.storage.krx_backlog import register_completion

        if any(
            (
                args.apply,
                args.execute,
                args.scheduled,
                args.allow_network,
                args.confirm_operator_authorization,
            )
        ):
            raise ValueError("completion_registration_is_offline")
        if not all(
            (
                args.source_plan,
                args.source_plan_pin,
                args.source_attempt,
                args.capture_pin,
                args.batch_pin,
            )
        ):
            raise ValueError("explicit_original_source_and_batch_pins_required")
        if bool(args.source_authorization_root) != bool(args.source_authorization_pin):
            raise ValueError("complete_original_authorization_reference_required")
        reference = (
            FrozenJSON.freeze(
                dict(
                    root=str(args.source_authorization_root),
                    grant_pin=args.source_authorization_pin,
                )
            )
            if args.source_authorization_root
            else config.reference
        )
        plan = ForwardCapturePlan.from_dict(
            FrozenJSON(bounded(args.source_plan, 32768).decode()).to_dict()
        )
        result = register_completion(
            config,
            plan,
            args.source_plan_pin,
            args.source_attempt,
            args.capture_pin,
            args.batch_pin,
            authorization=reference,
        )
    elif args.action == "diagnose":
        from donghak_stock_vision.storage.krx_backlog import backlog
        from donghak_stock_vision.storage.krx_operations_diagnostics import summarize
        from donghak_stock_vision.storage.krx_readiness import preflight

        if any(
            (
                args.apply,
                args.execute,
                args.scheduled,
                args.allow_network,
                args.confirm_operator_authorization,
            )
        ):
            raise ValueError("diagnostics_are_read_only")
        at = datetime.now(UTC)
        result = FrozenJSON.freeze(
            summarize(
                backlog(config, at, capture_history=True).to_dict(),
                preflight(config, at, args.config).to_dict(),
            )
        )
    elif args.action == "pilot-preflight":
        from donghak_stock_vision.data.forward_capture import ForwardCapturePlan
        from donghak_stock_vision.storage.krx_authorization import bounded
        from donghak_stock_vision.storage.krx_pilot import PilotEvidence, pilot_preflight

        if any(
            (
                args.apply,
                args.execute,
                args.scheduled,
                args.allow_network,
                args.confirm_operator_authorization,
            )
        ):
            raise ValueError("pilot_preflight_is_read_only")
        supplied = [
            args.source_plan,
            args.source_plan_pin,
            args.source_attempt,
            args.capture_pin,
            args.batch_pin,
        ]
        if any(value is not None for value in supplied) and not all(
            value is not None for value in supplied
        ):
            raise ValueError("complete_pinned_pilot_source_required")
        if bool(args.source_authorization_root) != bool(args.source_authorization_pin):
            raise ValueError("complete_original_authorization_reference_required")
        if args.source_plan is None and args.source_authorization_root is not None:
            raise ValueError("unbound_source_authorization_reference")
        evidence = None
        if args.source_plan is not None:
            assert args.source_plan_pin is not None
            assert args.source_attempt is not None
            assert args.capture_pin is not None
            assert args.batch_pin is not None
            reference = (
                FrozenJSON.freeze(
                    {
                        "root": str(args.source_authorization_root),
                        "grant_pin": args.source_authorization_pin,
                    }
                )
                if args.source_authorization_root is not None
                else config.reference
            )
            evidence = PilotEvidence(
                capture_root=config.path("capture_root"),
                plan=ForwardCapturePlan.from_dict(
                    FrozenJSON(bounded(args.source_plan, 32768).decode()).to_dict()
                ),
                plan_pin=args.source_plan_pin,
                attempt=args.source_attempt,
                capture_pin=args.capture_pin,
                batch_pin=args.batch_pin,
                authorization=reference,
                authorization_policy="operator_full_market_recurring_v1",
            )
        result = pilot_preflight(config, datetime.now(UTC), args.config, evidence=evidence)
    elif args.action == "preflight":
        from donghak_stock_vision.storage.krx_readiness import preflight

        if any(
            (
                args.apply,
                args.execute,
                args.scheduled,
                args.allow_network,
                args.confirm_operator_authorization,
            )
        ):
            raise ValueError("preflight_is_read_only")
        result = preflight(config, datetime.now(UTC), args.config)
    elif args.action == "status":
        result = FrozenJSON.freeze(
            inspect(config, datetime.now(UTC)).to_dict()
            | {"launchagent": krx_launchd.status(config, args.config)}
        )
    elif args.action == "run-once":
        if args.apply or args.allow_network or args.confirm_operator_authorization:
            raise ValueError("enable_explicitly_with_resume_before_execution")
        result = run_once(config, execute=args.execute, scheduled=args.scheduled)
    else:
        if args.execute or args.scheduled:
            raise ValueError("management_does_not_collect")
        result = krx_launchd.manage(
            config,
            args.config,
            args.action,
            apply=args.apply,
            allow_network=args.allow_network,
            operator_confirmed=args.confirm_operator_authorization,
        )
    collection_failed = result.to_dict().get("outcome") == "failed"
    r12 = config.document.to_dict().get("r12_forecast")
    if args.action == "run-due" and args.execute and args.scheduled and r12 is not None:
        from donghak_stock_vision.storage.shadow_handoff import rolling_forecast

        if shadow_requested or research_requested:
            raise ValueError("rolling_r12_requires_exclusive_post_collection")
        result = FrozenJSON.freeze(
            dict(collection=result.to_dict(), research=rolling_forecast(config, r12))
        )
    if shadow_requested:
        from donghak_stock_vision.storage.shadow_handoff import (
            after_collection as shadow_after_collection,
        )

        result = shadow_after_collection(
            config,
            result,
            args.shadow_request,
            args.shadow_request_pin_file,
            args.shadow_journal,
            args.shadow_head_pin_file,
            args.shadow_intents,
            args.shadow_pins_root,
        )
    if research_requested:
        from donghak_stock_vision.storage.daily_research import after_collection

        result = after_collection(
            config,
            result,
            args.research_output_db,
            args.research_model_db,
            args.research_model_version,
            tuple(sorted(set(args.research_tickers))),
            datetime.now(UTC),
            lookback_days=getattr(args, "research_lookback_days", 60),
            allow_synthetic_fixture=getattr(args, "research_allow_synthetic_fixture", False),
        )
    print(result.payload_json)
    return int(args.action in ("run-once", "run-due") and collection_failed)
