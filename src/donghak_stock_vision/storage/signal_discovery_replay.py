"""Apply preregistered R16 fits to the existing immutable replay timeline."""

import time
from collections import Counter
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.predictive_signals import GROUPS
from donghak_stock_vision.features.predictive_signals import VERSION as FEATURES
from donghak_stock_vision.models import adaptive_research_policy as proposals
from donghak_stock_vision.models import signal_discovery as design
from donghak_stock_vision.models.adaptive_experience import binary, compact, evidence
from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.models.stock_generalization import regime
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import signal_discovery_source as source
from donghak_stock_vision.storage.adaptive_experience_fitting import rss_mib
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.experience_replay import (
    clock,
    coordinator,
    dates,
    eligible,
    released,
    sample,
    simulated,
)
from donghak_stock_vision.storage.experience_replay_journal import Journal, Prices, journal
from donghak_stock_vision.storage.experience_replay_source import PRICES
from donghak_stock_vision.storage.krx_backfill import write_new
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.signal_discovery_fit import (
    Scores,
    frames,
    key_for,
    r16_fit,
    reserve_client,
    training,
)
from donghak_stock_vision.storage.signal_discovery_report import report, rows_for
from donghak_stock_vision.storage.tris_local_ai_provider import TrisLocalAIProvider


def select(
    log: Journal,
    plan: dict[str, Any],
    h: int,
    teach: list[Sample],
    deadline: float,
) -> str | None:
    key = str(h)
    if key in log.get("selection"):
        return str(log.get("selection")[key]["choice"])
    rows = rows_for(log, "selection", h, with_features=True)
    if key not in log.get("feature_evidence"):
        diagnostics = design.diagnostics(teach, rows)
        require(bool(diagnostics), "r16_no_selection_evidence")
        comparisons = {c: compact(binary(rows, c), c) for c in ("rf", *design.CONTROLS)}
        log.append(
            "feature_evidence",
            key,
            dict(
                diagnostics=diagnostics,
                ablations=comparisons,
                support=evidence(binary(rows, "rf"))["nonoverlapping_calendar_anchors"],
                last_release=max(r["available_day"] for r in rows),
                scopes="earlier_selection_results_only",
            ),
        )
    measured = log.get("feature_evidence")[key]
    group_stats = {
        g: max(
            (abs(measured["diagnostics"]["features"][n]["spearman_return"] or 0) for n in names),
            default=0.0,
        )
        for g, names in GROUPS.items()
    }

    def strength(option: dict[str, Any]) -> float:
        return sum(group_stats[g] for g in option["groups"])

    best = max(design.SELECT, key=strength)
    selected = best["id"]
    info = dict(
        experience_id=measured["seal"],
        last_release=measured["last_release"],
        group_strength=group_stats,
        ablations={
            k: {f: m[f] for f in ("n", "pr_auc_ap", "balanced_accuracy", "fpr", "brier_score")}
            for k, m in measured["ablations"].items()
        },
        hypothesis_context="Choose two causal groups for later stock and time transfer.",
    )
    decision: dict[str, Any] = dict(route="rank_rule", status="rule", reason="train_selection_ic")
    req = plan["request"]["gemma"]
    if key in log.get("gemma"):
        decision = {k: v for k, v in log.get("gemma")[key].items() if k not in ("choice", "seal")}
        selected = log.get("gemma")[key]["choice"]
    elif (
        req is not None and key not in log.get("gemma_started") and time.monotonic() + 90 < deadline
    ):
        require(
            sum(row["horizon"] == h for row in log.get("gemma_started").values())
            < plan["limits"]["gemma_per_horizon"],
            "r16_gemma_budget",
        )
        config = ModelConfig(**req)
        require(
            config.provider_id == "ollama"
            and config.model_id == "gemma4:e2b"
            and config.timeout <= 60,
            "r16_gemma_model_bound",
        )
        prompt, schema = proposals.prompt([], [info], h, catalog=design.SELECT)
        log.append("gemma_started", key, dict(horizon=h, at=clock(), prompt_sha=digest(prompt)))
        provider = TrisLocalAIProvider(config, coordinator())
        begins = time.monotonic()
        try:
            response = provider.generate(prompt, schema)
            require(provider.inference_completed, "r16_gemma_unverified")
            choice, rationale = proposals.choose(response, [], [info], catalog=design.SELECT)
            selected = choice["id"]
            decision = dict(route="gemma", status="accepted", rationale=rationale)
        except (ValueError, OSError) as error:
            decision.update(status="rejected", reason=str(error))
        finally:
            provider.close()
        decision.update(wall_seconds=time.monotonic() - begins, metadata=provider.metadata)
        log.append("gemma", key, decision | dict(choice=selected))
    elif key in log.get("gemma_started"):
        decision.update(status="interrupted", reason="accepted_request_not_repeated")
    elif req is not None:
        decision.update(status="budget_fallback", reason="gemma_did_not_start")
    log.append(
        "selection",
        key,
        decision
        | dict(
            horizon=h,
            choice=selected,
            evidence=info,
            threshold=design.threshold(rows, "combined"),
            frozen_day=plan["selection_end"],
            recorded_at=clock(),
        ),
    )
    return str(selected)


def adapt(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    h: int,
    bank: list[Sample],
    day: str,
    deadline: float,
) -> bool:
    key = key_for(h, "experienced")
    if key in log.get("fit"):
        return True
    pool = [
        r
        for r in rows_for(log, "evaluation", h)
        if r["ticker"] in plan["adapted_tickers"] and r["available_day"] < day
    ]
    picked = eligible(pool, day, h)
    if (
        len({r["entry"] for r in picked}) < design.DESIGN["min_exp_anchors"]
        or min(sum(r["label"] == n for r in picked) for n in (0, 1))
        < design.DESIGN["min_exp_class"]
    ):
        return True
    latest = log.get("selection")[str(h)]["choice"]
    return r16_fit(log, root, plan, h, "experienced", latest, bank, day, deadline, picked)


def replay(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    price: Prices,
    scope: str,
    bank: dict[int, list[Sample]],
    deadline: float,
    until: str | None,
) -> bool:
    days = plan["days"][scope]
    first = plan[f"{scope}_start"]
    last = plan[f"{scope}_end"]
    scoring = Scores(log, root, plan)
    pending: dict[str, list[str]] = {}
    for key, f in log.get("forecast").items():
        if f["stage"] == scope and key not in log.get("experience"):
            pending.setdefault(f["available_day"], []).append(key)
    for index, day, features, rejected in frames(price, plan, scope):
        if day < first or f"{scope}:{day}" in log.get("step"):
            continue
        if time.monotonic() >= deadline or (until is not None and day > until):
            return False
        require(rss_mib() <= plan["limits"]["max_rss_mib"], "r16_process_rss")
        for key in pending.get(day, []):
            if key not in log.get("experience"):
                released(log, price, key, day, detailed=True)
        for h in (1, 5):
            if day > last or index + h + 2 >= len(days):
                continue
            entry, targets, available = dates(days, index, h)
            if scope == "selection" and available >= last:
                continue
            roles = list(design.CONTROLS)
            if scope == "evaluation":
                if not adapt(log, root, plan, h, bank[h], day, deadline):
                    return False
                roles = ["legacy", "new_only", "combined", "selected"]
                fit = log.get("fit_started").get(key_for(h, "experienced"))
                if fit and fit["day"] <= day:
                    roles.append("experienced")
            if not features:
                continue
            scores, models = scoring.panel(h, roles, day, features)
            for j, (ticker, row) in enumerate(features.items()):
                key = digest([log.plan, scope, ticker, day, h])
                if key in log.get("forecast"):
                    continue
                probabilities = {name: series[j] for name, series in scores.items()}
                observation = sample(ticker, day, tuple(row["values"]))
                log.append(
                    "forecast",
                    key,
                    dict(
                        stage=scope,
                        ticker=ticker,
                        horizon=h,
                        input_day=day,
                        entry=entry,
                        target=targets[-1],
                        outcome_sessions=targets,
                        available_day=available,
                        recorded_at=clock(),
                        simulated_at=simulated(day).isoformat(),
                        feature_version=FEATURES,
                        feature_hash=row["pin"],
                        features=row["values"],
                        source_collected_at=row["available"],
                        peers=row["peers"],
                        regimes=regime(observation),
                        source_pin=plan["source_pin"],
                        scores=probabilities,
                        models=models,
                        directions={r: int(p >= 0.5) for r, p in probabilities.items()},
                    ),
                )
                pending.setdefault(available, []).append(key)
        log.append(
            "step",
            f"{scope}:{day}",
            dict(
                stage=scope,
                day=day,
                ready=len(features),
                rejected=dict(Counter(rejected.values())),
            ),
        )
    require(
        not any(
            f["stage"] == scope and k not in log.get("experience")
            for k, f in log.get("forecast").items()
        ),
        "r16_expected_outcome_still_pending",
    )
    return True


def execute(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    price: Prices,
    teach: dict[int, list[Sample]],
    deadline: float,
    until: str | None,
) -> None:
    remaining = [
        (h, role)
        for h in (1, 5)
        for role in design.CONTROLS
        if key_for(h, role) not in log.get("fit")
    ]
    for start in range(0, len(remaining), 3):
        if time.monotonic() + 24 >= deadline:
            return
        with reserve_client(deadline).reserve_compute_lease("dsv-r16-fit-control-batch") as lease:
            for h, role in remaining[start : start + 3]:
                if not r16_fit(
                    log,
                    root,
                    plan,
                    h,
                    role,
                    role,
                    teach[h],
                    plan["selection_start"],
                    deadline,
                    lease=lease,
                ):
                    return
    if "selection" not in log.get("phase"):
        if not replay(log, root, plan, price, "selection", teach, deadline, until):
            return
        log.append("phase", "selection", dict(at=clock()))
    for h in (1, 5):
        choice = select(log, plan, h, teach[h], deadline)
        if choice is None:
            return
        if not r16_fit(
            log, root, plan, h, "selected", choice, teach[h], plan["selection_end"], deadline
        ):
            return
    if replay(log, root, plan, price, "evaluation", teach, deadline, until):
        log.append("phase", "evaluation", dict(at=clock()))


def training_cache(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    price: Prices,
) -> dict[int, list[Sample]]:
    path = root / "feature-training.json"
    retained = log.get("training_cache").get("ready")
    if retained:
        known = pinned_document(path, retained["pin"], 40 * 1024**2)
        return {int(h): [Sample.from_dict(row) for row in rows] for h, rows in known.items()}
    originals = pinned_document(root / source.ORIGINAL, plan["bank_pin"], 32 * 1024**2)
    teach, statistics = training(price, plan, originals)
    registered = log.get("training").get("ready")
    if registered:
        require(
            {k: v for k, v in registered.items() if k != "seal"} == statistics,
            "r16_training_restore_mismatch",
        )
    else:
        log.append("training", "ready", statistics)
    doc = FrozenJSON.freeze(
        {str(h): [row.to_dict() for row in items] for h, items in teach.items()}
    )
    if path.exists():
        pinned_document(path, doc.identifier, 40 * 1024**2)
    else:
        write_new(path, doc.payload_json)
    log.append("training_cache", "ready", dict(pin=doc.identifier, at=clock()))
    return teach


def run(root: Path, pin: Path, seconds: int, until: str | None) -> dict[str, Any]:
    from datetime import date

    from tris_local_ai.request_queue import LocalAIError

    from donghak_stock_vision.storage.adaptive_experience_report import spent

    plan, owner = source.load(root, pin)
    require(5 <= seconds <= plan["limits"]["seconds_per_invocation"], "r16_invocation_budget")
    if until is not None:
        require(date.fromisoformat(until).isoformat() == until, "r16_until")
    why = resource_reason(root, probe())
    require(why is None, why or "r16_resource_guard")
    start = time.monotonic()
    with lock(root, ".r16-worker.lock"), lock(root.parent, ".autonomous-heavy-work.lock"):
        price = Prices(root / PRICES, plan["archive_sha"])
        with journal(root, owner, write=True) as log:
            custody.verify_receipt(pin, log)
            if "evaluation" not in log.get("phase"):
                seconds = min(seconds, int(plan["limits"]["total_seconds"] - spent(log)))
                require(seconds >= 5, "r16_total_time_budget")
                key = str(len(log.get("invocation_started")))
                log.append("invocation_started", key, dict(at=clock(), seconds=seconds))
                try:
                    teach = training_cache(log, root, plan, price)
                    execute(log, root, plan, price, teach, start + seconds, until)
                except LocalAIError as error:
                    value = str(len(log.get("compute_pause")))
                    log.append(
                        "compute_pause", value, dict(at=clock(), reason=type(error).__name__)
                    )
                finally:
                    log.append(
                        "invocation_done", key, dict(at=clock(), seconds=time.monotonic() - start)
                    )
                    custody.publish_receipt(pin, log)
            price.verify()
            return report(log, plan)
