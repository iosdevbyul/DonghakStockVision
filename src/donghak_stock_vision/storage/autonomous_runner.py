"""One bounded background worker at a time; render-only macOS scheduling."""

import os
import plistlib
import resource
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import closing
from datetime import UTC
from pathlib import Path
from typing import Any

from tris_local_ai import Configuration
from tris_local_ai.coordinator import CoordinatorClient

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models.research_agent import RuleBasedAgent, select_proposal
from donghak_stock_vision.storage.analysis import AnalysisStore, ReadOnlyAnalysisStore
from donghak_stock_vision.storage.autonomous_research import (
    DB,
    LIMITS,
    clock,
    confirm,
    context,
    next_experiment,
    status,
    terminals,
    worker,
)
from donghak_stock_vision.storage.compute_coordination import (
    execution_budget,
    group_exists,
    shutdown_margin,
    stop_group,
)
from donghak_stock_vision.storage.research_agent_factory import AuditedAgent, legacy_gemma
from donghak_stock_vision.storage.research_resources import (
    _command as _command,
)
from donghak_stock_vision.storage.research_resources import (
    lock as lock,
)
from donghak_stock_vision.storage.research_resources import (
    probe as probe,
)
from donghak_stock_vision.storage.research_resources import (
    resource_reason as resource_reason,
)


def worker_entry(
    root: Path,
    pin: str,
    attempt: str,
    gate: bool = False,
    *,
    consumer: Callable[[Path, str, str], None] | None = None,
) -> None:
    def deny(event: str, args: tuple[Any, ...]) -> None:
        if event in ("socket.connect", "socket.getaddrinfo"):
            raise RuntimeError("autonomous_network_forbidden")

    sys.addaudithook(deny)
    resource.setrlimit(
        resource.RLIMIT_CPU, (LIMITS["timeout_seconds"], LIMITS["timeout_seconds"] + 5)
    )
    resource.setrlimit(resource.RLIMIT_FSIZE, (LIMITS["maximum_study_mb"] * 1024**2,) * 2)
    os.nice(10)
    with lock(root, ".worker.lock"):
        if consumer is not None:
            require(not gate, "research_consumer_cannot_unseal_confirmation")
            consumer(root, pin, attempt)
        elif gate:
            confirm(root, pin)
        else:
            worker(root, pin, attempt)


def launch(
    root: Path,
    pin: str,
    attempt: str,
    *,
    gate: bool = False,
    resource_probe: Callable[[], dict[str, Any]] = probe,
    reservation_fd: int | None = None,
    selection_review: bool = False,
    failure_feedback: bool = False,
    predictive_research: bool = False,
    autonomous_strategy: bool = False,
    supervised_research: bool = False,
    oof_research: bool = False,
    calibration_research: bool = False,
    regime_research: bool = False,
    adaptive_research: bool = False,
    price_pattern_research: bool = False,
    forecast_reliability: bool = False,
    historical_scale: bool = False,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    timeout = LIMITS["timeout_seconds"] if timeout_seconds is None else timeout_seconds
    require(
        sum(
            (
                selection_review,
                failure_feedback,
                predictive_research,
                autonomous_strategy,
                supervised_research,
                oof_research,
                calibration_research,
                regime_research,
                adaptive_research,
                price_pattern_research,
                forecast_reliability,
                historical_scale,
            )
        )
        <= 1
        and not (
            (
                failure_feedback
                or predictive_research
                or autonomous_strategy
                or supervised_research
                or oof_research
                or calibration_research
                or regime_research
                or adaptive_research
                or price_pattern_research
                or forecast_reliability
                or historical_scale
            )
            and gate
        )
        and 0 < timeout <= LIMITS["timeout_seconds"],
        "autonomous_worker_action_conflict",
    )
    logs = root / "logs"
    logs.mkdir(mode=0o700, exist_ok=True)
    env = dict(os.environ)
    for name in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "BLIS_NUM_THREADS",
    ):
        env[name] = "1"
    env["LOKY_MAX_CPU_COUNT"] = "1"
    env.pop("KRX_API_KEY", None)
    if (
        selection_review
        or failure_feedback
        or predictive_research
        or autonomous_strategy
        or supervised_research
        or oof_research
        or calibration_research
        or regime_research
        or adaptive_research
        or price_pattern_research
        or forecast_reliability
        or historical_scale
    ):
        for name in (
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AWS_SESSION_TOKEN",
        ):
            env.pop(name, None)
    args = [
        sys.executable,
        "-m",
        "donghak_stock_vision",
        "autonomous-research",
        "selection-worker"
        if selection_review
        else "failure-feedback-worker"
        if failure_feedback
        else "predictive-research-worker"
        if predictive_research
        else "autonomous-strategy-worker"
        if autonomous_strategy
        else "supervised-worker"
        if supervised_research
        else "oof-worker"
        if oof_research
        else "calibration-worker"
        if calibration_research
        else "regime-worker"
        if regime_research
        else "adaptive-research-worker"
        if adaptive_research
        else "price-pattern-worker"
        if price_pattern_research
        else "forecast-reliability-worker"
        if forecast_reliability
        else "historical-scale-worker"
        if historical_scale
        else "worker",
        "--root",
        str(root),
        "--plan",
        pin,
        "--attempt",
        attempt,
    ]
    if gate:
        args.append("--gate")
    client = CoordinatorClient(Configuration.load(), client="donghak-stock-vision")
    margin = shutdown_margin()
    workload = args[4]
    reason = None
    maximum_rss = 0
    code = None
    began = time.monotonic()
    finished = began
    with client.reserve_compute_lease(workload) as lease:
        lease_wait_seconds = time.monotonic() - began
        start_remaining = lease.remaining_seconds()
        try:
            timeout = execution_budget(lease, timeout, margin)
        except ValueError:
            # No worker was started; normal release is safe.
            reason = "compute_lease_budget_insufficient"
        if reason is None:
            reason = resource_reason(root, resource_probe())
        if reason is None:
            try:
                timeout = execution_budget(lease, timeout, margin)
            except ValueError:
                reason = "compute_lease_budget_insufficient"
        if reason is None:
            with (logs / (attempt + ".log")).open("xb") as log:
                os.chmod(log.name, 0o600)
                began = time.monotonic()
                last_probe = began
                child = subprocess.Popen(
                    args,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    pass_fds=() if reservation_fd is None else (reservation_fd,),
                )
                try:
                    while child.poll() is None:
                        if lease.remaining_seconds() <= margin:
                            reason = "compute_lease_shutdown_margin"
                            break
                        if time.monotonic() - began > timeout:
                            reason = "worker_timeout"
                            break
                        output = _command(["/bin/ps", "-o", "rss=", "-p", str(child.pid)])
                        if output.isdigit():
                            maximum_rss = max(maximum_rss, int(output))
                            if int(output) > LIMITS["memory_mb"] * 1024:
                                reason = "worker_memory_limit"
                                break
                        elif child.poll() is None:
                            reason = "worker_memory_probe_unknown"
                            break
                        if time.monotonic() - last_probe >= 5:
                            reason = resource_reason(root, resource_probe())
                            last_probe = time.monotonic()
                            if reason:
                                break
                        time.sleep(0.25)
                finally:
                    if child.poll() is None or group_exists(child.pid):
                        stop_group(child)
                code = child.wait(timeout=1)
                if group_exists(child.pid):
                    raise RuntimeError("compute_worker_group_exit_unverified")
                finished = time.monotonic()
                if reason is not None and code == 0:
                    raise RuntimeError("compute_interrupted_worker_result_unverified")
        end_remaining = lease.remaining_seconds()
        if lease.expired or end_remaining <= 10:
            raise RuntimeError("compute_lease_release_unverified")
        audit = dict(
            reservation_request_id=lease.request_id,
            queue_wait_seconds=lease_wait_seconds,
            workload=lease.workload,
            max_seconds=lease.max_seconds,
            start_remaining_seconds=start_remaining,
            end_remaining_seconds=end_remaining,
            shutdown_margin_seconds=margin,
        )
    return dict(
        returncode=code,
        reason=reason,
        maximum_rss_kb=maximum_rss,
        wall_seconds=max(0.0, finished - began),
        compute_reservation=audit | dict(release_confirmed=True),
    )


def run(
    root: Path,
    pin: str,
    steps: int,
    *,
    resource_probe: Callable[[], dict[str, Any]] = probe,
    agent: str = "rule",
    reuse: tuple[Path, str] | None = None,
    reuse_peers: tuple[tuple[Path, str], ...] = (),
    agent_factory: Callable[[Path, dict[str, Any]], AuditedAgent] | None = None,
    view_transform: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    strict_agent: bool = False,
    allowed_experiments: frozenset[str] | None = None,
) -> FrozenJSON:
    require(type(steps) is int and 1 <= steps <= 36, "autonomous_step_bound")
    plan, data = context(root, pin)
    require(
        agent in ("rule", "gemma4", "managed")
        and (
            agent == "rule"
            or (agent == "gemma4" and plan["version"] == "autonomous_plan_v2")
            or (
                agent == "managed"
                and plan["version"]
                in (
                    "autonomous_plan_v3",
                    "autonomous_plan_v4",
                    "autonomous_plan_v5",
                    "autonomous_plan_v6",
                )
                and agent_factory is not None
            )
        ),
        "gemma_explicit_versioned_activation",
    )
    completed = 0
    trained = 0
    cache_hits = 0
    selections: list[dict[str, Any]] = []
    paused = None
    resources = []
    with (
        lock(root, ".runner.lock"),
        lock(root.parent, ".autonomous-heavy-work.lock") as reservation_fd,
    ):
        # An orphan child may still be finishing after its original parent died.
        # Never classify or retry its attempt until the worker lock is free.
        with lock(root, ".worker.lock"):
            pass
        for _ in range(steps):
            with closing(ReadOnlyAnalysisStore(root / DB)) as store:
                done = terminals(store)
                selection_plan = plan
                if allowed_experiments is not None:
                    require(
                        allowed_experiments <= {c["experiment_id"] for c in plan["configurations"]},
                        "research_agent_scope_expansion",
                    )
                    selection_plan = plan | dict(
                        configurations=[
                            c
                            for c in plan["configurations"]
                            if c["experiment_id"] in allowed_experiments
                        ]
                    )
                choice = next_experiment(selection_plan, data, done)
                attempts = [v for _, v in store.all("autonomous_attempt")]
                failures = [v for _, v in store.all("autonomous_backoff")]
            if choice is None:
                break
            if failures:
                from datetime import datetime

                newest = max(datetime.fromisoformat(f["at"]) for f in failures)
                if (datetime.now(UTC) - newest).total_seconds() < LIMITS["backoff_seconds"]:
                    paused = "error_backoff"
                    break
            state = resource_probe()
            paused = resource_reason(root, state)
            if paused:
                break
            from donghak_stock_vision.storage.gemma_memory import adopt, memory_view

            view: dict[str, Any] = (
                memory_view(root, plan, data, done, choice)
                if plan["version"]
                in (
                    "autonomous_plan_v2",
                    "autonomous_plan_v3",
                    "autonomous_plan_v4",
                    "autonomous_plan_v5",
                    "autonomous_plan_v6",
                )
                else dict(
                    version="research_agent_view_v1",
                    candidates=[choice],
                    history=[dict(experiment_id=k, state=v["state"]) for k, v in done.items()],
                )
            )
            if view_transform is not None:
                original = {c["experiment_id"]: c for c in view["candidates"]}
                view = view_transform(view)
                require(
                    bool(view["candidates"])
                    and all(original.get(c["experiment_id"]) == c for c in view["candidates"]),
                    "research_agent_view_expansion",
                )
            rule_began = time.monotonic()
            selected = select_proposal(RuleBasedAgent(), view)
            rule_seconds = time.monotonic() - rule_began
            decision: dict[str, Any] = dict(
                agent=agent, at=clock(), state="rule", history_count=len(view["history"])
            )
            if "adaptation" in choice:
                decision["rule_selection_seconds"] = rule_seconds
                decision["adaptation"] = choice["adaptation"]
                decision["rule_counterfactual"] = selected
                decision["candidate_view_pin"] = digest(view)
                decision["comparison_view"] = view
            parent_experiment = choice["parent_experiment"]
            if agent != "rule":
                if agent == "gemma4":
                    from donghak_stock_vision.storage.gemma_research import pending_requests

                    if pending_requests(root):
                        paused = "gemma_previous_request_unresolved"
                        break
                selected_factory = legacy_gemma if agent_factory is None else agent_factory
                gemma = selected_factory(root, plan)
                try:
                    selected = select_proposal(gemma, view)
                    parent_experiment = gemma.audit["proposal"]["parentExperimentId"]
                    decision.update(state="accepted", request_id=gemma.audit["request_id"])
                except ValueError as error:
                    decision.update(
                        state="fallback",
                        reason=str(error),
                        request_id=gemma.audit.get("request_id"),
                    )
                coordinated = getattr(gemma, "coordinated", False) is True
                if (strict_agent or coordinated) and decision["state"] == "fallback":
                    with closing(AnalysisStore(root / DB)) as store:
                        store.put("autonomous_selection", decision | dict(state="rejected"))
                    paused = "research_agent_proposal_rejected"
                    break
                if not gemma.unloaded and not (
                    coordinated and getattr(gemma, "inference_completed", False) is True
                ):
                    paused = (
                        "llm_release_unverified"
                        if agent == "managed"
                        else "gemma_release_unverified"
                    )
                    with closing(AnalysisStore(root / DB)) as store:
                        store.put("autonomous_selection", decision | dict(state="blocked_unload"))
                    break
                # Inference completion and reservation admission are distinct.
                # The worker acquires its own lease before starting.
                paused = resource_reason(root, resource_probe())
                if paused:
                    break
            chosen = next(c for c in view["candidates"] if c["experiment_id"] == selected)
            choice = chosen | dict(
                selection_reason="llm_validated_proposal"
                if agent == "managed" and decision["state"] == "accepted"
                else "gemma_validated_proposal"
                if decision["state"] == "accepted"
                else choice["selection_reason"],
                parent_experiment=parent_experiment,
            )
            decision.update(experiment_id=selected, compute_reservation_required=True)
            with closing(AnalysisStore(root / DB)) as store:
                store.put("autonomous_selection", decision)
            selections.append(decision)
            peers = (() if reuse is None else (reuse,)) + reuse_peers
            if any(adopt(root, plan, *peer, choice) for peer in peers):
                completed += 1
                cache_hits += 1
                continue
            prior = [a for a in attempts if a["experiment_id"] == choice["experiment_id"]]
            if len(prior) >= LIMITS["maximum_attempts"]:
                with closing(AnalysisStore(root / DB)) as store:
                    store.put(
                        "autonomous_terminal",
                        dict(
                            experiment_id=choice["experiment_id"],
                            config=choice["config"],
                            state="failed",
                            reason="interrupted_attempt_limit",
                        ),
                    )
                continue
            attempt = dict(
                plan_id=pin,
                experiment_id=choice["experiment_id"],
                started_at=clock(),
                selection_reason=choice["selection_reason"],
                parent_experiment=choice["parent_experiment"],
                attempt_number=len(prior) + 1,
                resources=state,
            )
            with closing(AnalysisStore(root / DB)) as store:
                if prior:
                    store.put(
                        "autonomous_interruption",
                        dict(
                            experiment_id=choice["experiment_id"],
                            previous=prior[-1],
                            recovered_at=clock(),
                        ),
                    )
                attempt_id = store.put("autonomous_attempt", attempt)
            result = launch(
                root, pin, attempt_id, resource_probe=resource_probe, reservation_fd=reservation_fd
            )
            resources.append(result)
            with closing(AnalysisStore(root / DB)) as store:
                done = terminals(store)
                if choice["experiment_id"] not in done:
                    store.put(
                        "autonomous_terminal",
                        dict(
                            experiment_id=choice["experiment_id"],
                            config=choice["config"],
                            state="failed",
                            reason=result["reason"] or "worker_failed",
                            attempt_id=attempt_id,
                        ),
                    )
                store.put("autonomous_resource_audit", dict(attempt_id=attempt_id, **result))
                latest = terminals(store)[choice["experiment_id"]]
                if latest["state"] != "completed":
                    store.put(
                        "autonomous_backoff",
                        dict(at=clock(), experiment_id=choice["experiment_id"]),
                    )
                    paused = "error_backoff"
                    break
            completed += 1
            trained += 1
        current = status(root, pin).to_dict()
        if current["remaining"] == 0:
            paused = resource_reason(root, resource_probe())
            if not paused:
                # Confirmation has a distinct bounded process and the same limits.
                with closing(ReadOnlyAnalysisStore(root / DB)) as store:
                    consumed = len(store.all("autonomous_gate_consumed"))
                if consumed < len(data["goals"]):
                    result = launch(
                        root,
                        pin,
                        "confirmation-" + str(time.time_ns()),
                        gate=True,
                        resource_probe=resource_probe,
                        reservation_fd=reservation_fd,
                    )
                    resources.append(result)
                    with closing(AnalysisStore(root / DB)) as store:
                        store.put("autonomous_confirmation_process", dict(at=clock(), **result))
        output = status(root, pin).to_dict()
        output.update(
            executed_this_run=completed,
            trained_this_run=trained,
            cache_hits_this_run=cache_hits,
            agent=agent,
            selections_this_run=selections,
            pause_reason=paused,
            resource_audits=resources,
        )
        with closing(AnalysisStore(root / DB)) as store:
            store.put("autonomous_run", output | dict(recorded_at=clock()))
        return FrozenJSON.freeze(output)


def render_agent(root: Path, pin_file: Path, output: Path) -> None:
    require(output.is_absolute() and not output.exists(), "autonomous_new_agent_file")
    from donghak_stock_vision.storage.krx_backfill import read_pin

    context(root, read_pin(pin_file))
    data = dict(
        Label="com.donghakstockvision.autonomous-research",
        ProgramArguments=[
            sys.executable,
            "-m",
            "donghak_stock_vision",
            "autonomous-research",
            "run",
            "--root",
            str(root),
            "--plan-pin-file",
            str(pin_file),
            "--steps",
            "1",
        ],
        EnvironmentVariables={
            "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
        },
        StartInterval=LIMITS["interval_seconds"],
        RunAtLoad=True,
        ProcessType="Background",
        LowPriorityIO=True,
        Nice=10,
        StandardOutPath=str(root / "runner.stdout.log"),
        StandardErrorPath=str(root / "runner.stderr.log"),
    )
    # Render only. There is deliberately no bootstrap/load/enable command.
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(output, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(plistlib.dumps(data, sort_keys=True))
