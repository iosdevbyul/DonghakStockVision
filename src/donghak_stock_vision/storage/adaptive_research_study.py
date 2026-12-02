"""Explicit paired R11 research, with separate inference and compute reservations."""

import os
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models import adaptive_research_policy as policy
from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import adaptive_research_evaluation as evaluation
from donghak_stock_vision.storage import adaptive_research_fitting as fitting
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import regime_experience
from donghak_stock_vision.storage import regime_research_sources as sources
from donghak_stock_vision.storage.analysis import ReadOnlyAnalysisStore
from donghak_stock_vision.storage.autonomous_research import DB, clock, private_root
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_resources import lock
from donghak_stock_vision.storage.research_studies import _file_sha256
from donghak_stock_vision.storage.tris_local_ai_provider import TrisLocalAIProvider

VERSION = "r11_adaptive_research_v1"
EXECUTION_VERSION = "r11_audited_slots_v1"
ARMS = ("control", "experience")


def register(request: dict[str, Any], root: Path, pins: Path) -> str:
    fields(request, "version specialist_root specialist_pin horizon budget model")
    require(
        request["version"] == VERSION
        and type(request["horizon"]) is int
        and request["horizon"] in (1, 5)
        and type(request["budget"]) is int
        and 1 <= request["budget"] <= 4,
        "r11_request_scope",
    )
    config = ModelConfig(**request["model"])
    config.require_execution()
    require(
        config.provider_id == "ollama"
        and config.model_id == "gemma4:e2b"
        and config.timeout <= 240
        and config.max_memory_mb <= 7168,
        "r11_local_model",
    )
    specialist = Path(request["specialist_root"])
    pin_file = Path(request["specialist_pin"])
    prior = sources.plan_for(specialist, read_pin(pin_file))
    advisory = regime_experience.restore(specialist, pin_file, request["horizon"])
    require(
        root.parent == specialist.parent
        and all(p.is_absolute() and p.resolve() == p and not p.exists() for p in (root, pins))
        and not root.is_relative_to(pins)
        and not pins.is_relative_to(root),
        "r11_output_scope",
    )
    plan = dict(
        version=VERSION,
        execution_version=EXECUTION_VERSION,
        selection_rule=evaluation.SELECTION_RULE,
        request=request,
        horizon=request["horizon"],
        source_request=prior["request"],
        source_sha256=prior["source_sha256"] | {str(specialist / DB): advisory["database_sha256"]},
        advisory=advisory,
        catalog=list(policy.CATALOG),
        code=provenance(),
        total_fit_ceiling=2 * request["budget"] * 9,
        **r3.FLAGS,
    )
    root.mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    pins.mkdir(mode=0o700)
    fd = os.open(root / DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    pin = oof._put(root, "r11_plan", plan)
    write_new(pins / "plan.pin", pin)
    return pin


def checked(root: Path, pin: str) -> dict[str, Any]:
    private_root(root)
    plan = oof._get(root, "r11_plan", pin)
    require(
        plan["version"] == VERSION
        and plan.get("execution_version") == EXECUTION_VERSION
        and plan.get("selection_rule") == evaluation.SELECTION_RULE
        and plan["total_fit_ceiling"] == 2 * plan["request"]["budget"] * 9
        and plan["catalog"] == list(policy.CATALOG)
        and plan["code"] == provenance()
        and all(plan[k] is False for k in r3.FLAGS)
        and all(_file_sha256(Path(p)) == sha for p, sha in plan["source_sha256"].items()),
        "r11_plan_or_source_changed",
    )
    return plan


def _record(
    root: Path,
    kind: str,
    key: str,
    field: str,
) -> dict[str, Any] | None:
    found = [
        (identity, item)
        for identity, item in oof._records(root, kind).items()
        if item[field] == key
    ]
    require(len(found) <= 1, "r11_duplicate_record")
    if not found:
        return None
    identity, item = found[0]
    return item | {"record_id": identity}


def _advice(plan: dict[str, Any], arm: str) -> list[dict[str, Any]]:
    if arm == "control":
        return []
    evidence = plan["advisory"]
    return [
        dict(experience_id=evidence["experience_id"], **lesson)
        for lesson in regime_experience.compact(evidence)
    ]


def worker(root: Path, pin: str, attempt: str) -> None:
    plan = checked(root, pin)
    proposal = oof._get(root, "r11_attempt", attempt)
    started = _record(root, "r11_worker_started", attempt, "attempt")
    require(
        proposal["plan"] == pin
        and started is not None
        and started["plan"] == pin
        and proposal["arm"] in ARMS
        and proposal["candidate"] in policy.CATALOG
        and _record(root, "r11_result", attempt, "attempt") is None,
        "r11_attempt_binding",
    )
    result = fitting.study(root, plan, attempt, proposal["candidate"])
    checked(root, pin)
    oof._put(
        root,
        "r11_result",
        result | dict(attempt=attempt, arm=proposal["arm"], step=proposal["step"]),
    )


def _failure(error: Exception) -> str:
    reason = str(error)
    return reason if reason.isascii() and reason.isidentifier() else type(error).__name__


def _feedback(result: dict[str, Any]) -> list[dict[str, Any]]:
    panels = []
    for fold in result["folds"]:
        v, rf = fold["metrics"]["metrics"], fold["baseline"]["metrics"]
        a, b = v["balanced_accuracy"], rf["balanced_accuracy"]
        p, q = v["pr_auc_ap"], rf["pr_auc_ap"]
        panels.append(
            dict(
                fold=fold["role"],
                correct=v["correct"],
                n=v["n"],
                covered=fold["covered"],
                rf_fallback=v["n"] - fold["covered"],
                ba_delta=round(a - b, 5),
                ap_delta=round(p - q, 5),
                stable=a >= b and p >= q,
                below_rf=[name for name, value in (("BA", a - b), ("AP", p - q)) if value < 0],
                brier_delta=round(v["brier_score"] - rf["brier_score"], 5),
                fpr=round(v["fpr"], 4),
                up_recall=round(v["recall"], 4),
                down_recall=round(v["down_recall"], 4),
                up_fraction=round(v["up_prediction_rate"], 4),
            )
        )
    return panels


def _fit_cost(root: Path, result: dict[str, Any]) -> float:
    ids = {m["identity"] for fold in result["folds"] for m in fold["models"]}
    return float(
        sum(
            v["fit_seconds"]
            for v in oof._records(root, "oof_checkpoint").values()
            if v["identity"] in ids
        )
    )


def _history(root: Path, pin: str, arm: str, before: int) -> list[dict[str, Any]]:
    rows = []
    for step in range(before):
        slot = digest(dict(plan=pin, arm=arm, step=step))
        inference = _record(root, "r11_inference", slot, "slot")
        if inference is None:
            continue
        attempt = _record(root, "r11_attempt", slot, "slot")
        if attempt is None:
            rows.append(
                dict(
                    candidate=None,
                    experiment_id=None,
                    state=inference["state"],
                    failure=inference.get("failure"),
                )
            )
            continue
        audit = _record(root, "r11_audit", attempt["record_id"], "attempt")
        result = _record(root, "r11_result", attempt["record_id"], "attempt")
        good = (
            audit is not None
            and _released(audit)
            and not audit["returncode"]
            and not audit["reason"]
        )
        rows.append(
            dict(
                candidate=attempt["candidate"],
                experiment_id=attempt["record_id"],
                state="completed" if good and result else "failed",
                panels=_feedback(result) if good and result and audit else [],
                fit_seconds=round(_fit_cost(root, result), 3) if good and result else None,
                worker_seconds=round(audit["wall_seconds"], 3) if audit else None,
                inference_seconds=inference["metadata"].get("inference_seconds"),
                hypothesis=inference["selection"]["hypothesis"],
                failure=None
                if good and result
                else (audit or {}).get("reason") or "r11_missing_verified_result",
            )
        )
    return rows


def _infer(
    root: Path,
    pin: str,
    plan: dict[str, Any],
    slot: str,
    arm: str,
    step: int,
) -> dict[str, Any] | None:
    original = _record(root, "r11_inference", slot, "slot")
    if original is not None:
        return original
    if _record(root, "r11_inference_started", slot, "slot") is not None:
        return None
    history = _history(root, pin, arm, step)
    advice = _advice(plan, arm)
    prompt, schema = policy.prompt(history, advice, plan["horizon"])
    config = ModelConfig(**plan["request"]["model"])
    started = oof._put(
        root,
        "r11_inference_started",
        dict(
            slot=slot,
            plan=pin,
            arm=arm,
            step=step,
            started_at=clock(),
            prompt_digest=digest({"prompt": prompt, "schema": schema}),
            evidence=policy.citations(history, advice),
        ),
    )
    provider: TrisLocalAIProvider | None = None
    record: dict[str, Any] = dict(slot=slot, plan=pin, arm=arm, step=step, started=started)
    before = time.monotonic()
    try:
        provider = TrisLocalAIProvider(config)
        raw = provider.generate(prompt, schema)
        require(provider.inference_completed, "r11_inference_unverified")
        candidate, selection = policy.choose(raw, history, advice)
        record.update(state="accepted", candidate=candidate, selection=selection)
    except Exception as error:
        reason = _failure(error)
        record.update(
            state="rejected",
            failure=reason,
            uncertain=reason
            in {
                "llm_coordinator_outcome_unknown",
                "llm_coordinator_unavailable",
            },
        )
    finally:
        if provider is not None:
            provider.close()
        record.update(
            metadata=provider.metadata if provider else {},
            elapsed_seconds=time.monotonic() - before,
            finished_at=clock(),
        )
        identity = oof._put(root, "r11_inference", record)
    return record | {"record_id": identity}


def _released(audit: dict[str, Any]) -> bool:
    return audit.get("compute_reservation", {}).get("release_confirmed") is True


def _execute_slot(
    root: Path,
    pin: str,
    plan: dict[str, Any],
    arm: str,
    step: int,
    fd: int,
) -> str | None:
    from donghak_stock_vision.storage.autonomous_runner import launch

    slot = digest(dict(plan=pin, arm=arm, step=step))
    inference = _infer(root, pin, plan, slot, arm, step)
    if inference is None:
        return "r11_interrupted_inference"
    if inference.get("uncertain"):
        return "r11_inference_outcome_unverified"
    if inference["state"] != "accepted":
        return None
    request = dict(
        plan=pin,
        slot=slot,
        arm=arm,
        step=step,
        candidate=inference["candidate"],
        inference=inference["record_id"],
    )
    existing = _record(root, "r11_attempt", slot, "slot")
    attempt = oof._put(root, "r11_attempt", request) if existing is None else existing["record_id"]
    require(existing is None or existing == request | {"record_id": attempt}, "r11_attempt_changed")
    audit = _record(root, "r11_audit", attempt, "attempt")
    if audit is not None:
        return None if _released(audit) else "r11_worker_release_unverified"
    if _record(root, "r11_worker_started", attempt, "attempt") is not None:
        return "r11_interrupted_worker"
    oof._put(root, "r11_worker_started", dict(plan=pin, attempt=attempt, at=clock()))
    began = time.monotonic()
    try:
        execution = launch(
            root, pin, attempt, adaptive_research=True, reservation_fd=fd, timeout_seconds=240
        )
    except Exception as error:
        execution = dict(
            returncode=None,
            reason=_failure(error),
            wall_seconds=0.0,
            compute_reservation={"release_confirmed": False},
        )
    oof._put(
        root,
        "r11_audit",
        execution | dict(attempt=attempt, elapsed_seconds=time.monotonic() - began, at=clock()),
    )
    return None if _released(execution) else "r11_worker_release_unverified"


def run(root: Path, pin: str) -> dict[str, Any]:
    plan = checked(root, pin)
    blocked = None
    with lock(root, ".runner.lock"), lock(root.parent, ".autonomous-heavy-work.lock") as fd:
        with lock(root, ".worker.lock"):
            pass
        for step in range(plan["request"]["budget"]):
            for arm in ARMS if step % 2 == 0 else tuple(reversed(ARMS)):
                reason = _execute_slot(root, pin, plan, arm, step, fd)
                if reason is not None:
                    blocked = dict(arm=arm, step=step, reason=reason)
                    break
            if blocked is not None:
                break
    result = report(root, pin)
    return result if blocked is None else result | dict(state="BLOCKED", blocked=blocked)


def report(root: Path, pin: str) -> dict[str, Any]:
    plan = checked(root, pin)
    with closing(ReadOnlyAnalysisStore(root / DB)) as store:
        store.connection.execute("BEGIN")
        rows = {
            kind: dict(store.all(kind))
            for kind in (
                "r11_attempt",
                "r11_worker_started",
                "r11_result",
                "r11_audit",
                "r11_inference_started",
                "r11_inference",
                "r11_fit_binding",
                "oof_fit_started",
                "oof_checkpoint",
            )
        }
    for model in rows["oof_checkpoint"].values():
        path = root / model["checkpoint"]
        require(
            path.parent == root / "models"
            and path.resolve() == path
            and _file_sha256(path) == model["model_id"],
            "r11_checkpoint_integrity",
        )
    detailed = evaluation.describe(rows, plan["request"]["budget"], pin, plan["horizon"])
    return dict(
        state=detailed["state"],
        evaluation=detailed,
        plan=pin,
        horizon=plan["horizon"],
        evidence_kind="reused_chronological_development_not_independent",
        **r3.FLAGS,
    )
