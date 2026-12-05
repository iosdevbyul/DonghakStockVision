"""Use the sealed R14 timeline for R15 candidate selection and paired evaluation."""

import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models import adaptive_experience as policy
from donghak_stock_vision.models import adaptive_research_policy as proposals
from donghak_stock_vision.models.autonomous import masked
from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.storage import adaptive_experience_plan as plans
from donghak_stock_vision.storage.adaptive_experience_fitting import Scorer, bank_at, fit, rss_mib
from donghak_stock_vision.storage.adaptive_experience_report import panel, report, round_key, spent
from donghak_stock_vision.storage.adaptive_experience_source import (
    pinned_document,
    restore,
    verify_head,
)
from donghak_stock_vision.storage.experience_replay import (
    clock,
    coordinator,
    released,
    sample,
    simulated,
)
from donghak_stock_vision.storage.experience_replay_journal import Journal, Prices, journal
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.research_studies import _file_sha256
from donghak_stock_vision.storage.tris_local_ai_provider import TrisLocalAIProvider


def previous_evidence(log: Journal, h: int, index: int, day: str) -> list[dict[str, Any]]:
    history = []
    for i in range(index):
        rows = panel(log, h, i, day)
        previous = log.get("round")[round_key(h, i)]
        roles: tuple[str, ...]
        if i == 0:
            roles = ("experience-only", "combined-fp-cost", "combined-natural")
        else:
            roles = ("experience",)
        for role in roles:
            key = previous["roles"].get(role)
            common = policy.binary(rows, role, "rf")
            if key is None or not common:
                continue
            started = log.get("fit_started")[key]
            observed = policy.compact(common, role)
            rf = policy.compact(common, "rf")
            history.append(
                dict(
                    experiment_id=log.get("fit")[key]["model_id"],
                    candidate=started["choice"],
                    observed={
                        k: observed[k]
                        for k in ("n", "pr_auc_ap", "balanced_accuracy", "brier_score", "fpr")
                    },
                    rf_ap=rf["pr_auc_ap"],
                    rf_fpr=rf["fpr"],
                    clears_metric_gate=policy.passes(observed, rf),
                    scoring_last_release=max(r["available_day"] for r in common),
                )
            )
    return history


def suggestion(
    log: Journal,
    plan: dict[str, Any],
    h: int,
    index: int,
    day: str,
    deadline: float,
) -> dict[str, Any]:
    key = round_key(h, index)
    if key in log.get("selection"):
        return dict(log.get("selection")[key]["choice"])
    history = previous_evidence(log, h, index, day)
    choices = proposals.options(history, policy.SEARCH)
    rows = [r for i in range(index) for r in panel(log, h, i, day)]
    old = policy.binary(rows, "rf", "r14_lr")
    advice = []
    if old:
        advice.append(
            dict(
                experience_id=digest([r["evaluation_id"] for r in old]),
                source="R14 scores on only matured R15 paired evaluations",
                failed_ap_hypothesis=policy.compact(old, "r14_lr")["pr_auc_ap"]
                < policy.compact(old, "rf")["pr_auc_ap"],
                r14_lr=policy.compact(old, "r14_lr"),
                rf=policy.compact(old, "rf"),
                r14_lr_false_positives_by_regime=dict(
                    Counter(
                        group
                        for r in old
                        if r["label"] == 0 and r["scores"]["r14_lr"] >= 0.5
                        for group in r["regimes"]
                    )
                ),
                last_available=max(r["available_day"] for r in old),
            )
        )
    record: dict[str, Any] = dict(route="experience_rule", status="rule", day=day, horizon=h)
    pick = policy.fallback(history, choices)
    req = plan["request"]["gemma"]
    if req is not None and key not in log.get("gemma_started"):
        require(deadline - time.monotonic() >= 95, "r15_pause_budget")
        require(
            sum(r["horizon"] == h for r in log.get("gemma_started").values())
            < plan["budget"]["gemma_per_horizon"],
            "r15_gemma_budget",
        )
        config = ModelConfig(**req)
        require(
            config.provider_id == "ollama"
            and config.model_id == "gemma4:e2b"
            and config.timeout <= 60,
            "r15_gemma_model_bound",
        )
        prompt, schema = proposals.prompt(history, advice, h, catalog=policy.SEARCH)
        # Selection sees only results whose R15 release precedes today's decision.
        log.append(
            "gemma_started", key, dict(day=day, horizon=h, prompt_sha=digest(prompt), at=clock())
        )
        provider = TrisLocalAIProvider(config, coordinator())
        start = time.monotonic()
        try:
            raw = provider.generate(prompt, schema)
            require(provider.inference_completed, "r15_gemma_unverified")
            pick, rationale = proposals.choose(raw, history, advice, catalog=policy.SEARCH)
            record.update(route="gemma", status="accepted", rationale=rationale)
        except (ValueError, OSError) as error:
            record.update(status="rejected", reason=str(error))
        finally:
            provider.close()
        record.update(wall_seconds=time.monotonic() - start, metadata=provider.metadata)
        log.append("gemma", key, record | dict(choice=pick))
    elif key in log.get("gemma"):
        retained = log.get("gemma")[key]
        pick = retained["choice"]
        record = {k: v for k, v in retained.items() if k not in ("choice", "seal")}
    elif key in log.get("gemma_started"):
        record.update(status="interrupted", reason="accepted_request_not_repeated")
    log.append("selection", key, record | dict(choice=pick, history=history, advice=advice))
    return pick


def incumbent(log: Journal, h: int, index: int, day: str, arm: str) -> str:
    key = f"{round_key(h, index)}:{arm}"
    if key in log.get("champion"):
        return str(log.get("champion")[key]["selected"])
    previous = log.get("champion").get(f"{round_key(h, index - 1)}:{arm}", {})
    keep = previous.get("selected", "rf")
    considered = []
    promoted = keep
    if index > 0:
        rows = panel(log, h, index - 1, day)
        past = log.get("round")[round_key(h, index - 1)]["roles"]
        roles = [arm] if index > 1 else [c["id"] for c in (*policy.FIXED, *policy.H5_ABLATIONS)]
        prev_role = f"{arm}_champion" if index > 1 else "rf"
        passing = []
        for role in roles:
            model = past.get(role)
            if model in (None, keep):
                continue
            paired = policy.binary(rows, role, "rf", prev_role)
            stats = policy.evidence(paired)
            challenger = policy.compact(paired, role)
            same_rf = policy.compact(paired, "rf")
            same_incumbent = policy.compact(paired, prev_role)
            eligible = (
                stats["status"] == "READY_FOR_EXISTING_EVALUATOR"
                and policy.passes(challenger, same_rf)
                and policy.passes(challenger, same_incumbent)
            )
            considered.append(
                dict(
                    model=model,
                    role=role,
                    anchors=stats["nonoverlapping_calendar_anchors"],
                    metrics=challenger,
                    rf=same_rf,
                    previous=same_incumbent,
                    eligible=eligible,
                )
            )
            if eligible:
                passing.append((policy.rank_on(paired, role), model))
        if passing:
            promoted = max(passing)[1]
    log.append(
        "champion",
        key,
        dict(
            horizon=h,
            at=day,
            index=index,
            policy=arm,
            previous=keep,
            selected=promoted,
            considered=considered,
            reason="mature_pair_gate_passed" if promoted != keep else "retain_incumbent",
        ),
    )
    return str(promoted)


def start_round(
    log: Journal,
    original: Journal,
    root: Path,
    plan: dict[str, Any],
    stored: dict[str, Any],
    h: int,
    index: int,
    day: str,
    deadline: float,
) -> None:
    key = round_key(h, index)
    bank = bank_at(original, day, h, stored["panels"][str(h)])
    prior, recent, evidence = bank
    anchors = sorted({r["entry"] for r in evidence})
    ids = sorted(r["evaluation_id"] for r in evidence)
    require(
        len(anchors) >= 20 and min(sum(s.label == n for s in recent) for n in (0, 1)) >= 10,
        "r15_mature_training_minimum",
    )
    roles: dict[str, str] = {}
    champions: dict[str, str] = {}
    if index == 0:
        trials = {c["id"]: c for c in policy.FIXED + (policy.H5_ABLATIONS if h == 5 else ())}
    else:
        previous = log.get("round")[round_key(h, index - 1)]
        for arm in policy.POLICIES:
            champions[f"{arm}_champion"] = incumbent(log, h, index, day, arm)
        novel = len(set(ids) - set(previous["bank_ids"]))
        new_anchors = len(set(anchors) - set(previous["bank_anchors"]))
        enough = (
            novel >= plan["budget"]["min_new_experiences"]
            and new_anchors >= plan["budget"]["min_new_anchors"]
        )
        trials = (
            dict(
                control=policy.SEARCH[index - 1],
                experience=suggestion(log, plan, h, index, day, deadline),
            )
            if enough
            else {}
        )
    for role, choice in trials.items():
        done = fit(log, root, plan, h, day, choice, bank, deadline)
        if done is not None:
            roles[role] = done
    log.append(
        "round",
        key,
        dict(
            horizon=h,
            index=index,
            day=day,
            roles=roles | champions,
            attempted_roles={role: c["id"] for role, c in trials.items()},
            source_pin=plan["inventory"]["source_pin"],
            bank_ids=ids,
            bank_anchors=anchors,
            distributions=dict(
                prior=policy.distribution(prior), experience=policy.distribution(recent)
            ),
            reason="predeclared_comparison"
            if index == 0
            else "new_mature_evidence"
            if trials
            else "insufficient_novel_mature_evidence",
        ),
    )


def forecasts(
    log: Journal,
    original: Journal,
    session: str,
    f_keys: list[str],
    scorer: Scorer,
    schedule: dict[tuple[int, str], int],
    pending: dict[str, list[str]],
) -> None:
    for original_id in f_keys:
        f = original.sealed_forecast(original_id)
        h = f["horizon"]
        index = schedule.get((h, session))
        if index is None:
            continue
        key = digest([log.plan, original_id])
        if key in log.get("forecast"):
            continue
        epoch = log.get("round")[round_key(h, index)]
        observation = sample(f["ticker"], session, tuple(f["features"]))
        vector = masked([observation], policy.MASK)[0]
        scores = dict(
            rf=f["scores"]["rf"], prior=f["scores"]["prior"], always_up=1.0, always_down=0.0
        )
        models = dict(rf=f["models"]["rf"])
        if "candidate" in f["scores"]:
            scores["r14_lr"] = f["scores"]["candidate"]
            models["r14_lr"] = f["models"]["candidate"]
        for role, candidate_id in epoch["roles"].items():
            if candidate_id == "rf":
                scores[role] = scores["rf"]
                models[role] = models["rf"]
            else:
                scores[role] = scorer.score(candidate_id, vector)
                item = log.get("fit")[candidate_id]
                models[role] = dict(
                    fit_key=candidate_id, model_id=item["model_id"], sha=item["model_sha"]
                )
        payload = {
            k: f[k]
            for k in (
                "ticker",
                "horizon",
                "input_day",
                "entry",
                "target",
                "outcome_sessions",
                "available_day",
                "features",
                "feature_hash",
                "regimes",
                "source_pin",
            )
        }
        log.append(
            "forecast",
            key,
            payload
            | dict(
                original_prediction_id=original_id,
                original_forecast_seal=f["seal"],
                round=index,
                recorded_at=clock(),
                simulated_at=simulated(session).isoformat(),
                scores=scores,
                models=models,
                directions={k: int(v >= 0.5) for k, v in scores.items()},
            ),
        )
        pending.setdefault(f["available_day"], []).append(key)


def _advance(
    output: Journal,
    original: Journal,
    price: Prices,
    root: Path,
    plan: dict[str, Any],
    pin: Path,
    stored: dict[str, Any],
    calendar: list[str],
    deadline: float,
    until: str | None,
) -> None:
    schedule: dict[tuple[int, str], int] = {}
    starts: dict[str, list[tuple[int, int]]] = {}
    for h, windows in plan["inventory"]["windows"].items():
        for i, window in enumerate(windows):
            starts.setdefault(window["start"], []).append((int(h), i))
            schedule.update({(int(h), d): i for d in window["anchors"]})
    scorer = Scorer(root, plan, output)
    original_inputs: dict[str, list[str]] = {}
    for key, f in original.get("forecast").items():
        original_inputs.setdefault(f["input_day"], []).append(key)
    pending: dict[str, list[str]] = {}
    for key, f in output.get("forecast").items():
        if key not in output.get("experience"):
            pending.setdefault(f["available_day"], []).append(key)
    for day in calendar[calendar.index(min(starts)) :]:
        if day in output.get("step"):
            continue
        if time.monotonic() >= deadline or (until is not None and day > until):
            break
        require(rss_mib() <= plan["budget"]["peak_rss_mib"], "r15_process_rss_limit")
        for key in pending.get(day, []):
            released(output, price, key, day)
        try:
            for h, i in starts.get(day, []):
                if round_key(h, i) not in output.get("round"):
                    start_round(output, original, root, plan, stored, h, i, day, deadline)
        except ValueError as error:
            if str(error) != "r15_pause_budget":
                raise
            break
        forecasts(output, original, day, original_inputs.get(day, []), scorer, schedule, pending)
        output.append("step", day, dict(at=clock()))
        if day in starts:
            plans.publish_receipt(pin, output)
    if calendar[-1] in output.get("step"):
        for h in (1, 5):
            for arm in policy.POLICIES:
                complete_day = (date.fromisoformat(calendar[-1]) + timedelta(days=1)).isoformat()
                incumbent(output, h, 3, complete_day, arm)
        if "final" not in output.get("complete"):
            output.append("complete", "final", dict(at=clock()))


def run(root: Path, pin: Path, seconds: int, until: str | None) -> dict[str, Any]:
    if until is not None:
        require(date.fromisoformat(until).isoformat() == until, "r15_invalid_until")
    plan, identifier = plans.load(root, pin)
    budget = plan["budget"]
    require(5 <= seconds <= budget["seconds_per_invocation"], "r15_invocation_bound")
    block = resource_reason(root, probe())
    require(block is None, block or "r15_resource_unavailable")
    at = time.monotonic()
    with lock(root, ".r15-worker.lock"), lock(root.parent, ".autonomous-heavy-work.lock"):
        replay, replay_pin, price, from_root = restore(plan["request"])
        require(replay_pin == plan["inventory"]["replay_pin"], "r15_inherited_plan_pin")
        for m in replay["baseline_models"].values():
            require(_file_sha256(Path(m["checkpoint"])) == m["sha256"], "r15_legacy_checkpoint_pin")
        stored = pinned_document(root / plans.BANK, plan["bank_pin"], plans.MAX_DOCUMENT)
        with (
            journal(root, identifier, write=True) as output,
            journal(from_root, replay_pin) as original,
        ):
            plans.verify_receipt(pin, output)
            verify_head(original, plan["request"]["replay_head"])
            if "final" not in output.get("complete"):
                seconds = min(seconds, int(budget["total_seconds"] - spent(output)))
                require(seconds >= 5, "r15_total_time_budget")
                run_id = str(len(output.get("invocation_started")))
                output.append("invocation_started", run_id, dict(at=clock(), seconds=seconds))
                try:
                    _advance(
                        output,
                        original,
                        price,
                        root,
                        plan,
                        pin,
                        stored,
                        replay["days"],
                        at + seconds,
                        until,
                    )
                finally:
                    output.append(
                        "invocation_done", run_id, dict(at=clock(), seconds=time.monotonic() - at)
                    )
                    plans.publish_receipt(pin, output)
            price.verify()
            return report(output, plan) | {"complete": "final" in output.get("complete")}
