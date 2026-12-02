"""Explicit paired R11 research, with separate inference and compute reservations."""

import os
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.models import adaptive_research_policy as policy
from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import adaptive_research_evaluation as evaluation
from donghak_stock_vision.storage import adaptive_research_fitting as fitting
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import regime_experience
from donghak_stock_vision.storage import regime_research_sources as sources
from donghak_stock_vision.storage.autonomous_research import DB, private_root
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_resources import lock
from donghak_stock_vision.storage.research_studies import _file_sha256
from donghak_stock_vision.storage.tris_local_ai_provider import TrisLocalAIProvider

VERSION = "r11_adaptive_research_v1"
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
        and plan["catalog"] == list(policy.CATALOG)
        and plan["code"] == provenance()
        and all(plan[k] is False for k in r3.FLAGS)
        and all(_file_sha256(Path(p)) == sha for p, sha in plan["source_sha256"].items()),
        "r11_plan_or_source_changed",
    )
    return plan


def feedback(result: dict[str, Any]) -> dict[str, Any]:
    folds = []
    for fold in result["folds"]:
        model = fold["metrics"]["metrics"]
        rf = fold["baseline"]["metrics"]
        folds.append(
            dict(
                role=fold["role"],
                n=model["n"],
                covered=fold["covered"],
                accuracy=model["accuracy"],
                ba=model["balanced_accuracy"],
                ap=model["pr_auc_ap"],
                brier=model["brier_score"],
                rf_ap=rf["pr_auc_ap"],
                rf_ba=rf["balanced_accuracy"],
            )
        )
    return dict(candidate=result["candidate"], metrics=folds)


def worker(root: Path, pin: str, attempt: str) -> None:
    plan = checked(root, pin)
    proposal = oof._get(root, "r11_attempt", attempt)
    require(
        proposal["plan"] == pin
        and proposal["arm"] in ARMS
        and proposal["candidate"] in policy.CATALOG
        and not any(r["attempt"] == attempt for r in oof._records(root, "r11_result").values()),
        "r11_attempt_binding",
    )
    result = fitting.study(root, plan, attempt, proposal["candidate"])
    checked(root, pin)
    oof._put(
        root,
        "r11_result",
        result | dict(attempt=attempt, arm=proposal["arm"], step=proposal["step"]),
    )


def history(root: Path, arm: str) -> list[dict[str, Any]]:
    rows = sorted(
        (r for r in oof._records(root, "r11_result").values() if r["arm"] == arm),
        key=lambda r: r["step"],
    )
    return [feedback(r) for r in rows]


def run(root: Path, pin: str) -> dict[str, Any]:
    from donghak_stock_vision.storage.autonomous_runner import launch

    plan = checked(root, pin)
    config = ModelConfig(**plan["request"]["model"])
    with lock(root, ".runner.lock"), lock(root.parent, ".autonomous-heavy-work.lock") as fd:
        with lock(root, ".worker.lock"):
            pass
        require(
            not oof._records(root, "r11_attempt") and not oof._records(root, "r11_inference"),
            "r11_fresh_run_required",
        )
        for step in range(plan["request"]["budget"]):
            # Alternate ordering to reduce systematic thermal/order bias.
            for arm in ARMS if step % 2 == 0 else tuple(reversed(ARMS)):
                prior = history(root, arm)
                advice = regime_experience.compact(plan["advisory"]) if arm == "experience" else []
                prompt, schema = policy.prompt(prior, advice, plan["horizon"])
                provider = TrisLocalAIProvider(config)
                audit: dict[str, Any] = dict(arm=arm, step=step, plan=pin, state="started")
                oof._put(root, "r11_inference_started", audit)
                try:
                    raw = provider.generate(prompt, schema)
                    require(provider.inference_completed, "r11_inference_unverified")
                    candidate, reason = policy.choose(raw, prior)
                    audit.update(state="accepted", candidate=candidate, reason=reason)
                except Exception as error:
                    audit.update(state="rejected", reason=str(error)[:200])
                    return dict(state="BLOCKED", arm=arm, step=step, reason=audit["reason"])
                finally:
                    provider.close()
                    oof._put(root, "r11_inference", audit | dict(metadata=provider.metadata))
                attempt = oof._put(
                    root,
                    "r11_attempt",
                    dict(plan=pin, arm=arm, step=step, candidate=candidate),
                )
                execution = launch(
                    root,
                    pin,
                    attempt,
                    adaptive_research=True,
                    reservation_fd=fd,
                    timeout_seconds=240,
                )
                oof._put(root, "r11_audit", execution | dict(attempt=attempt))
                if execution["reason"] or execution["returncode"] != 0:
                    return dict(state="BLOCKED", arm=arm, step=step, reason="r11_worker_failed")
    return report(root, pin)


def report(root: Path, pin: str) -> dict[str, Any]:
    plan = checked(root, pin)
    results = oof._records(root, "r11_result")
    audits = oof._records(root, "r11_audit")
    inference = oof._records(root, "r11_inference")
    checkpoints = oof._records(root, "oof_checkpoint")
    for model in checkpoints.values():
        path = root / model["checkpoint"]
        require(
            path.parent == root / "models" and _file_sha256(path) == model["model_id"],
            "r11_checkpoint_integrity",
        )
    completed = (
        all(len(history(root, arm)) == plan["request"]["budget"] for arm in ARMS)
        and len(audits) == len(results)
        and all(
            a["returncode"] == 0
            and not a["reason"]
            and a["compute_reservation"]["release_confirmed"]
            for a in audits.values()
        )
    )
    detailed = evaluation.describe(
        results, checkpoints, inference, audits, plan["request"]["budget"]
    )
    require(detailed["model_fit_count"] == len(checkpoints), "r11_fit_accounting")
    completed = completed and all(
        detailed["arms"][arm]["completed_experiments"] == plan["request"]["budget"] for arm in ARMS
    )
    return dict(
        state="COMPLETE" if completed else "INCOMPLETE",
        evaluation=detailed,
        plan=pin,
        horizon=plan["horizon"],
        arms={arm: history(root, arm) for arm in ARMS},
        inference=list(inference.values()),
        compute=list(audits.values()),
        actual_fits=len(checkpoints),
        evidence_kind="reused_chronological_development_not_independent",
        **r3.FLAGS,
    )
