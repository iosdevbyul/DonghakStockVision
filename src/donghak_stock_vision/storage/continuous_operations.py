"""Supervise follow-up experiments through the retained R19 and R23 runners."""

from datetime import datetime
from pathlib import Path
from time import monotonic, process_time
from typing import Any

from tris_local_ai import LocalAIError

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.score_portfolio import backtest
from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models.adaptive_experience import compact, passes
from donghak_stock_vision.models.linear import sigmoid
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import continuous_research as r19
from donghak_stock_vision.storage import investment_research as r23
from donghak_stock_vision.storage.adaptive_experience_fitting import rss_mib
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.experience_replay import clock
from donghak_stock_vision.storage.experience_replay_journal import GENESIS, Journal, journal
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.signal_discovery_fit import reserve_client

VERSION = "r24_supervised_followup_v1"
PLAN = "followup-plan.json"
DESIGN: dict[str, Any] = dict(
    seconds=3600,
    max_fit=1,
    max_backtest=1,
    max_gemma=0,
    exit_grace_sessions=2,
    min_recall=0.25,
    min_balanced_accuracy_delta=0.01,
    max_brier_increase=0.005,
    exposure="previously_exposed_historical",
    prospective_training_eligible=False,
)


def _parents(request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    root, pin = Path(request["root"]), Path(request["pin"])
    plan, _ = r23._plan(root, pin)
    result = r23.report(root, pin)
    require(
        result["head"] == request["head"] and result["state"] == "COMPLETE",
        "r24_r23_evidence_binding",
    )
    r19_root, r19_pin = r23._ref(plan["owners"]["r19"])
    memory = r19.report(r19_root, r19_pin, detailed=False)
    require(
        memory["complete"] and memory["head"] == result["prior_memory_head"],
        "r24_r19_memory_binding",
    )
    return plan, result, memory


def register(request: dict[str, Any], root: Path, pin: Path) -> dict[str, Any]:
    source = fields(request, "root pin head")
    require(
        all(
            p.is_absolute() and p.resolve() == p and not p.exists()
            for p in (root, pin, custody.head_path(pin))
        )
        and not pin.is_relative_to(root)
        and pin.parent.is_dir()
        and pin.parent.stat().st_mode & 0o077 == 0,
        "r24_private_followup_paths",
    )
    original, result, memory = _parents(source)
    parents = [Path(source["root"]), *(r23._ref(ref)[0] for ref in original["owners"].values())]
    require(
        all(not path.is_relative_to(parent) for path in (root, pin) for parent in parents),
        "r24_disjoint_research_owners",
    )
    exits = [
        b
        for b in result["backtests"]
        if b["scope"] == "r17-h1"
        and b["result"]["arm"] == "equal"
        and b["result"]["scenario"] == "base"
    ]
    calibration = result["cycles"]["control-1"]
    require(
        len(exits) == 1
        and exits[0]["result"]["blocked"] == "unfilled_scheduled_exit"
        and calibration["result"]["calibrated"]["recall"] < DESIGN["min_recall"],
        "r24_no_unresolved_followup_trigger",
    )
    plan = FrozenJSON.freeze(
        dict(
            version=VERSION,
            registered_at=clock(),
            source=source,
            design=DESIGN,
            r19_head=memory["head"],
            exit_evidence=exits[0]["detail_pin"],
            calibration_evidence=calibration["seal"],
        )
    )
    root.mkdir(mode=0o700)
    write_new(root / PLAN, plan.payload_json)
    write_new(pin, plan.identifier)
    write_new(custody.head_path(pin), GENESIS)
    with journal(root, plan.identifier, write=True):
        pass
    return dict(run_id=plan.identifier, state="READY")


def _read(root: Path, pin: Path) -> tuple[dict[str, Any], str]:
    identity = read_pin(pin)
    plan = pinned_document(root / PLAN, identity, 64 * 1024)
    require(
        plan["version"] == VERSION and plan["design"] == DESIGN and not pin.is_relative_to(root),
        "r24_followup_plan",
    )
    return plan, identity


def _exit_trial(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    panel: dict[str, Any],
    prior: dict[str, Any],
    deadline: float,
) -> None:
    if log.get("action_result").get("close_grace"):
        return
    require(monotonic() < deadline, "r24_supervision_budget")
    if not log.get("decision").get("close_grace"):
        log.append(
            "decision",
            "close_grace",
            dict(
                action="close_grace",
                source_id=plan["exit_evidence"],
                grace=2,
                hypothesis="Carry an unfilled disposal for at most two verified price sessions",
            ),
        )
    began = monotonic()
    outcome = backtest(
        panel["rows"],
        panel["bars"],
        panel["sessions"],
        panel["owner"],
        "equal",
        "fixed",
        "base",
        exit_grace_sessions=DESIGN["exit_grace_sessions"],
    )
    artifact = FrozenJSON.freeze(outcome)
    path = root / "close-grace.json"
    if path.exists():
        require(
            pinned_document(path, artifact.identifier, 4 * 1024**2) == outcome,
            "r24_interrupted_backtest_conflict",
        )
    else:
        write_new(path, artifact.payload_json)
    original = next(
        b["result"] for b in prior["backtests"] if b["detail_pin"] == plan["exit_evidence"]
    )
    log.append(
        "action_result",
        "close_grace",
        dict(
            prior=original,
            artifact=artifact.identifier,
            seconds=monotonic() - began,
            result={k: v for k, v in outcome.items() if k not in {"trades", "curve", "blocks"}},
        ),
    )


def _calibrate(
    log: Journal,
    root: Path,
    original: dict[str, Any],
    test: list[dict[str, Any]],
    deadline: float,
) -> None:
    if log.get("action_result").get("balanced_calibration"):
        return
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits

    name = "balanced_calibration"
    path = root / "balanced-calibration.json"
    existing = log.get("fit").get(name)
    if existing is None:
        require(not log.get("fit_started"), "r24_interrupted_fit_requires_review")
        with r23._source(original, "r16") as (_, retained, _, _):
            forecasts = retained.get("forecast")
            train = [
                row
                for key, row in retained.get("experience").items()
                if row["horizon"] == 1
                and forecasts[key]["stage"] == "selection"
                and row["label"] in (0, 1)
            ]
            require(
                len(train) >= 100
                and {r["label"] for r in train} == {0, 1}
                and max(r["released_day"] for r in train) < min(r["input_day"] for r in test),
                "r24_calibration_release_boundary",
            )
        requested = monotonic()
        request_id = str(len(log.get("lease_requested")) + 1)
        log.append("lease_requested", request_id, dict(at=clock(), action=name))
        with reserve_client(deadline).reserve_compute_lease("dsv-r24-calibration") as lease:
            require(
                min(lease.remaining_seconds(), deadline - monotonic()) > 8, "r24_compute_budget"
            )
            log.append("lease_granted", request_id, dict(wait_seconds=monotonic() - requested))
            started, cpu = monotonic(), process_time()
            log.append(
                "fit_started",
                name,
                dict(
                    rows=len(train),
                    input_id=digest(train),
                    last_release=max(r["released_day"] for r in train),
                ),
            )
            estimator = LogisticRegression(
                class_weight="balanced", C=1, solver="lbfgs", random_state=42
            )
            with threadpool_limits(1):
                estimator.fit(
                    [[r["scores"]["new_only"]] for r in train], [r["label"] for r in train]
                )
            checkpoint = FrozenJSON.freeze(
                dict(slope=float(estimator.coef_[0, 0]), intercept=float(estimator.intercept_[0]))
            )
            write_new(path, checkpoint.payload_json)
            log.append(
                "fit",
                name,
                dict(
                    checkpoint=checkpoint.identifier,
                    rows=len(train),
                    seconds=monotonic() - started,
                    cpu_seconds=process_time() - cpu,
                ),
            )
        log.append("lease_closed", request_id, dict(at=clock()))
        existing = log.get("fit")[name]
    fit = pinned_document(path, existing["checkpoint"], 8192)
    binary = [r for r in test if r["label"] in (0, 1)]
    variant = [
        r
        | dict(
            scores={"balanced": sigmoid(fit["intercept"] + fit["slope"] * r["scores"]["new_only"])}
        )
        for r in binary
    ]
    fixed, fitted = compact(binary, "new_only"), compact(variant, "balanced")
    accepted = (
        passes(fitted, fixed)
        and fitted["recall"] >= DESIGN["min_recall"]
        and fitted["balanced_accuracy"] - fixed["balanced_accuracy"]
        >= DESIGN["min_balanced_accuracy_delta"]
        and fitted["brier_score"] - fixed["brier_score"] <= DESIGN["max_brier_increase"]
    )
    log.append(
        "action_result",
        name,
        dict(
            candidate=fitted,
            baseline=fixed,
            development_gate_passed=accepted,
            fit=existing["checkpoint"],
            candidate_independent_evidence=False,
        ),
    )


def _run_actions(
    log: Journal, root: Path, plan: dict[str, Any], deadline: float, pause: bool
) -> str:
    original, prior, memory = _parents(plan["source"])
    if not log.get("memory"):
        log.append(
            "memory",
            "r19",
            {
                k: memory[k]
                for k in (
                    "run_id",
                    "head",
                    "cycles",
                    "fits",
                    "forecasts",
                    "evaluated",
                    "source_pin",
                )
            },
        )
    panels, _ = r23._panels(original)
    _exit_trial(log, root, plan, panels["r17-h1"], prior, deadline)
    if pause and not log.get("decision").get("balanced_calibration"):
        return "PAUSED"
    close = log.get("action_result")["close_grace"]
    if not log.get("decision").get("balanced_calibration"):
        result = close["result"]
        # An unresolved virtual position is a separate economic blocker. Additional exit tuning
        # would reuse the same fixed window, so the next fit addresses the known recall failure.
        log.append(
            "decision",
            "balanced_calibration",
            dict(
                action="balanced_calibration",
                source_id=close["seal"],
                recall_failure_evidence=plan["calibration_evidence"],
                outcome_observed=result["blocked"],
                delayed_exits=result["delayed_exits"],
                next_strategy_action="wait_for_new_eligible_evaluation"
                if result["cumulative"] is None or result["cumulative"] <= 0
                else "await_independent_confirmation_of_completed_strategy",
                frozen_hypothesis="Balance classes on the original matured selection scores",
            ),
        )
    require(deadline - monotonic() > 8, "r24_supervision_budget")
    _calibrate(log, root, original, panels["r16-h1"]["rows"], deadline)
    log.append("complete", "fixed", dict(reason="EVIDENCE_SATURATED", independent_confirmations=0))
    return "EVIDENCE_SATURATED"


def run(root: Path, pin: Path, seconds: int, *, pause: bool = False) -> dict[str, Any]:
    require(1 <= seconds <= DESIGN["seconds"], "r24_supervision_budget")
    plan, identity = _read(root, pin)
    with lock(root, ".r24-run.lock"), journal(root, identity, write=True) as log:
        custody.verify_receipt(pin, log)
        for key in log.get("start").keys() - log.get("stop").keys():
            start = datetime.fromisoformat(log.get("start")[key]["at"])
            elapsed = (datetime.fromisoformat(clock()) - start).total_seconds()
            require(elapsed >= 0, "r24_clock_regressed")
            log.append("stop", key, dict(state="PAUSED", seconds=elapsed, reason="interrupted"))
            custody.publish_receipt(pin, log)
        if log.get("complete"):
            return _view(log)
        resources = probe()
        reason = resource_reason(root, resources)
        if reason:
            return _view(log) | dict(state="WAITING_COMPUTE", reason=reason)
        elapsed = sum(row["seconds"] for row in log.get("stop").values())
        remaining = min(seconds, DESIGN["seconds"] - elapsed)
        require(remaining > 0, "r24_supervision_budget")
        index = str(len(log.get("start")) + 1)
        began, cpu = monotonic(), process_time()
        log.append("start", index, dict(at=clock(), resources=resources))
        state, reason = "FAILED", None
        try:
            state = _run_actions(log, root, plan, began + remaining, pause)
        except KeyboardInterrupt:
            state, reason = "PAUSED", "operator_pause"
        except LocalAIError as error:
            state = "FAILED" if log.get("fit_started") else "WAITING_COMPUTE"
            reason = type(error).__name__
        except (ValueError, OSError) as error:
            message = str(error)
            reason = message if message.isidentifier() else type(error).__name__
            if reason == "r24_supervision_budget":
                state = "PAUSED"
            elif reason == "r24_compute_budget":
                state = "WAITING_COMPUTE"
            elif reason in {
                "r24_r23_evidence_binding",
                "r24_r19_memory_binding",
                "r24_calibration_release_boundary",
            }:
                state = "BLOCKED_DATA"
            elif isinstance(error, PermissionError):
                state = "BLOCKED_AUTHORIZATION"
        log.append(
            "stop",
            index,
            dict(
                state=state,
                reason=reason,
                seconds=monotonic() - began,
                cpu_seconds=process_time() - cpu,
                max_rss_mib=rss_mib(),
            ),
        )
        custody.publish_receipt(pin, log)
        return _view(log)


def _view(log: Journal) -> dict[str, Any]:
    stops = list(log.get("stop").values())
    results = log.get("action_result")
    spent = sum(row["seconds"] for row in stops)
    state = (
        "RUNNING"
        if len(log.get("start")) > len(stops)
        else stops[-1]["state"]
        if stops
        else "READY"
    )
    return dict(
        run_id=log.plan,
        head=log.head,
        state=state,
        seconds=spent,
        remaining_seconds=max(0.0, DESIGN["seconds"] - spent),
        fit_count=len(log.get("fit")),
        backtest_count=int("close_grace" in results),
        gemma_calls=0,
        results=results,
        decisions=log.get("decision"),
        invocations=stops,
        fit=log.get("fit"),
        memory=log.get("memory"),
        budget=DESIGN,
        lease={k: len(log.get(k)) for k in ("lease_requested", "lease_granted", "lease_closed")},
        prospective_training_eligible=False,
        execution_authorized=False,
    )


def report(root: Path, pin: Path) -> dict[str, Any]:
    _, identity = _read(root, pin)
    with journal(root, identity) as log:
        custody.verify_receipt(pin, log)
        results = log.get("action_result")
        if "close_grace" in results:
            pinned_document(
                root / "close-grace.json", results["close_grace"]["artifact"], 4 * 1024**2
            )
        if "balanced_calibration" in log.get("fit"):
            pinned_document(
                root / "balanced-calibration.json",
                log.get("fit")["balanced_calibration"]["checkpoint"],
                8192,
            )
        return _view(log)


def publish(root: Path, pin: Path, output: Path) -> dict[str, Any]:
    snapshot = report(root, pin)
    require(
        not output.is_relative_to(root) and snapshot["state"] != "RUNNING",
        "r24_publication_private_snapshot",
    )
    value = FrozenJSON.freeze(
        dict(
            version=VERSION,
            evidence_as_of=clock(),
            research=snapshot,
            execution_authorized=False,
        )
    )
    write_new(output, value.payload_json)
    return dict(publication_sha256=value.identifier, run_id=snapshot["run_id"])
