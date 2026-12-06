"""Chronological R14 replay and supervised refits of matured experiences."""

import time
from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.features.research import FEATURES_V2, vector
from donghak_stock_vision.models import adaptive_research_policy
from donghak_stock_vision.models.autonomous import masked
from donghak_stock_vision.models.evaluation_evidence import MINIMUM_ANCHORS
from donghak_stock_vision.models.experiment import Candidate, fit_candidate, predict_candidate
from donghak_stock_vision.models.failure_feedback import readout
from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.models.research_v2 import direction_label
from donghak_stock_vision.models.stock_generalization import regime
from donghak_stock_vision.storage.experience_replay_journal import Journal, Prices, journal
from donghak_stock_vision.storage.experience_replay_source import PLAN, PRICES, VERSION
from donghak_stock_vision.storage.krx_backfill import read_pin
from donghak_stock_vision.storage.research_checkpoint import verified_estimator
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason

CATALOG = tuple(c for c in adaptive_research_policy.CATALOG if c["mask"] == "absolute")
MAX_FITS_PER_HORIZON = 2
MIN_CLASS = 10


def clock() -> str:
    return datetime.now(UTC).isoformat()


def simulated(day: str, hour: int = 16) -> datetime:
    return datetime.combine(date.fromisoformat(day), datetime.min.time(), SEOUL).replace(hour=hour)


def checked(root: Path, pin_path: Path) -> tuple[dict[str, Any], str]:
    require(
        root.is_absolute()
        and root.resolve() == root
        and root.is_dir()
        and root.stat().st_mode & 0o077 == 0
        and not pin_path.is_relative_to(root),
        "r14_private_output",
    )
    path = root / PLAN
    require(path.resolve() == path and path.stat().st_size <= 512 * 1024, "r14_plan_bound")
    document = FrozenJSON(path.read_text())
    pin = read_pin(pin_path)
    data = document.to_dict()
    require(
        document.identifier == pin
        and data["version"] == VERSION
        and data["session_basis"] == "verified_sessions",
        "r14_plan_pin",
    )
    return data, pin


def dates(days: list[str], index: int, horizon: int) -> tuple[str, list[str], str]:
    require(horizon in (1, 5) and 0 <= index < len(days) - horizon - 2, "r14_calendar_horizon")
    return days[index + 1], days[index + 2 : index + horizon + 2], days[index + horizon + 2]


def eligible(rows: list[dict[str, Any]], today: str, horizon: int) -> list[dict[str, Any]]:
    """Pick disjoint entry-to-target intervals and only outcomes known before this step."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["horizon"] == horizon and row["label"] in (0, 1) and row["available_day"] < today:
            groups.setdefault(row["entry"], []).append(row)
    result = []
    last = ""
    for first, entries in sorted(groups.items()):
        if first > last:
            result.extend(entries)
            last = entries[0]["target"]
    return result


def sample(
    ticker: str, day: str, values: tuple[float, ...], result: dict[str, Any] | None = None
) -> Sample:
    outcome = result or {}
    label = outcome.get("label")
    return Sample(
        ticker=ticker,
        trading_date=date.fromisoformat(day),
        anchor_at=simulated(day),
        values=values,
        direction="up" if label == 1 else "down" if label == 0 else None,
        label=label,
        label_start=date.fromisoformat(outcome["entry"]) if outcome else None,
        label_end=date.fromisoformat(outcome["target"]) if outcome else None,
        label_available_at=simulated(outcome["available_day"], 8) if outcome else None,
        label_status="labeled" if outcome else "pending",
        input_hash=digest(values),
        label_sessions=tuple(date.fromisoformat(d) for d in outcome["outcome_sessions"])
        if outcome
        else (),
    )


def diagnosis(rows: list[dict[str, Any]], method: str = "rf") -> dict[str, Any]:
    error_counts: Counter[str] = Counter()
    for r in rows:
        score = r["scores"][method]
        label = r["label"]
        assessment = "false_positive" if score >= 0.5 else "false_negative"
        result = "correct" if int(score >= 0.5) == label else assessment
        for dimension in (
            *r["regimes"],
            r["ticker"],
            "confidence_75" if max(score, 1 - score) >= 0.75 else "confidence_under_75",
        ):
            error_counts[f"{dimension}/{result}"] += 1
    metrics = readout(rows, method)
    return dict(
        metrics={
            k: metrics[k]
            for k in ("accuracy", "balanced_accuracy", "pr_auc_ap", "brier_score", "fpr")
        },
        groups=dict(error_counts),
    )


def coordinator() -> Any:
    from tris_local_ai.configuration import Configuration
    from tris_local_ai.coordinator import CoordinatorClient

    config = Configuration.load()
    return CoordinatorClient(
        replace(
            config,
            queue_timeout=min(config.queue_timeout, 5.0),
            request_timeout=min(config.request_timeout, 60.0),
        ),
        client="donghak-stock-vision",
    )


def advise(log: Journal, data: dict[str, Any], rows: list[dict[str, Any]], day: str) -> None:
    """One Gemma request for the first mature H5 bank, with a closed R11 catalog."""
    model = data["request"]["gemma"]
    if model is None or log.get("gemma_started"):
        return
    from donghak_stock_vision.storage.tris_local_ai_provider import TrisLocalAIProvider

    evidence = dict(experience_id=digest([r["evaluation_id"] for r in rows]), **diagnosis(rows))
    prompt, schema = adaptive_research_policy.prompt([], [evidence], 5, catalog=CATALOG)
    config = ModelConfig(**model)
    require(
        config.model_id == "gemma4:e2b" and config.provider_id == "ollama" and config.timeout <= 60,
        "r14_gemma_model_bound",
    )
    log.append(
        "gemma_started",
        day,
        dict(day=day, at=clock(), evidence=evidence, prompt_sha=digest(prompt)),
    )
    began = time.monotonic()
    provider = TrisLocalAIProvider(config, coordinator())
    result: dict[str, Any]
    try:
        raw = provider.generate(prompt, schema)
        require(provider.inference_completed, "r14_gemma_inference_unverified")
        choice, rationale = adaptive_research_policy.choose(raw, [], [evidence], catalog=CATALOG)
        result = dict(status="accepted", choice=choice, rationale=rationale)
    except (ValueError, OSError) as error:
        result = dict(status="rejected", reason=str(error))
    finally:
        provider.close()
    log.append(
        "gemma",
        day,
        result
        | dict(
            wall_seconds=time.monotonic() - began, metadata=provider.metadata, finished_at=clock()
        ),
    )


def released(log: Journal, prices: Prices, key: str, day: str, *, detailed: bool = False) -> None:
    f = log.sealed_forecast(key)
    bars = prices.outcome(log, key, day)
    expected = [f["entry"], *f["outcome_sessions"]]
    valid = [b.trading_date.isoformat() for b in bars] == expected and all(
        b.volume > 0 for b in bars
    )
    label = direction_label(bars[0].close, bars[-1].close) if valid else None
    result = {
        k: f[k]
        for k in (
            "ticker",
            "horizon",
            "input_day",
            "entry",
            "target",
            "outcome_sessions",
            "available_day",
            "scores",
            "models",
            "regimes",
            "feature_hash",
            "source_pin",
        )
    }
    result.update(
        prediction_id=key,
        forecast_seal=f["seal"],
        checked_at=clock(),
        released_day=day,
        available_at=simulated(f["available_day"], 8).isoformat(),
        label=label,
        entry_close=bars[0].close if valid else None,
        target_close=bars[-1].close if valid else None,
        actual_return=(bars[-1].close - bars[0].close) / bars[0].close if valid else None,
        status="unavailable" if not valid else "neutral" if label is None else "binary",
        reason=None if valid else "r14_outcome_missing_or_nontrading",
        correctness={
            name: int(score >= 0.5) == label if label is not None else None
            for name, score in f["scores"].items()
        },
    )
    if detailed and not valid:
        result["reason"] = (
            "missing_price_session"
            if [b.trading_date.isoformat() for b in bars] != expected
            else "zero_volume_no_trade"
        )
    result["evaluation_id"] = digest([log.plan, key, f["seal"], result["available_day"]])
    log.append("experience", key, result)


def model_epochs(log: Journal, h: int, day: str) -> list[dict[str, Any]]:
    return [r for r in log.get("fit").values() if r["horizon"] == h and r["fit_day"] <= day]


def learn(log: Journal, plan: dict[str, Any], h: int, day: str, deadline: float) -> None:
    request = plan["request"]
    prior = [r for r in log.get("fit_started").values() if r["horizon"] == h]
    if len(prior) >= MAX_FITS_PER_HORIZON:
        return
    if (
        prior
        and plan["days"].index(day) - plan["days"].index(prior[-1]["fit_day"])
        < request["retrain_sessions"]
    ):
        return
    rows = eligible(list(log.get("experience").values()), day, h)
    anchors = len({r["entry"] for r in rows})
    labels = Counter(r["label"] for r in rows)
    if anchors < MINIMUM_ANCHORS or min(labels[0], labels[1]) < MIN_CLASS:
        return
    require(deadline - time.monotonic() >= 25, "r14_budget")
    value = 1.0
    if h == 5 and not prior and request["gemma"] is not None and deadline - time.monotonic() >= 90:
        advise(log, plan, rows, day)
    if h == 5 and log.get("gemma"):
        decision = next(iter(log.get("gemma").values()))
        if decision["status"] == "accepted":
            value = float(decision["choice"]["value"])
    candidate = Candidate(
        "r14_experience_lr", "linear", value, dict(solver="lbfgs", class_weight="balanced")
    )
    samples = [
        sample(
            r["ticker"],
            r["input_day"],
            tuple(log.sealed_forecast(r["prediction_id"])["features"]),
            r,
        )
        for r in rows
    ]
    client = coordinator()
    key = digest([log.plan, h, day])
    previous = model_epochs(log, h, day)
    begin = dict(
        fit_day=day,
        horizon=h,
        candidate=candidate.to_dict(),
        anchors=anchors,
        class_counts={str(k): v for k, v in labels.items()},
        mask="v2_legacy",
        experiences=[r["evaluation_id"] for r in rows],
        from_input=rows[0]["input_day"],
        last_target=rows[-1]["target"],
        prior_model=previous[-1]["model_id"]
        if previous
        else plan["baseline_models"][str(h)]["experiment_id"],
        trigger="mature_nonoverlap_minimum" if not prior else "scheduled_mature_experience_update",
    )
    with client.reserve_compute_lease("dsv-r14-historical-experience-fit") as lease:
        require(
            lease.remaining_seconds() >= 8 and deadline - time.monotonic() >= 8,
            "r14_fit_lease_bound",
        )
        log.append("fit_started", key, begin | dict(started_at=clock()))
        at = time.monotonic()
        fitted = fit_candidate(
            candidate, masked(samples, "v2_legacy"), feature_names=list(FEATURES_V2)
        )
        finished = clock()
        elapsed = time.monotonic() - at
        require(lease.remaining_seconds() > 0, "r14_fit_lease_expired")
    log.append(
        "fit",
        key,
        begin
        | dict(
            model_id=key,
            model_sha=digest(fitted),
            checkpoint=fitted,
            fit_seconds=elapsed,
            started_at=log.get("fit_started")[key]["started_at"],
            finished_at=finished,
            compute_reservation_released=True,
        ),
    )


def run(root: Path, pin_path: Path, seconds: int, until: str | None) -> dict[str, Any]:
    require(5 <= seconds <= 240, "r14_supervision_bound")
    if until is not None:
        require(date.fromisoformat(until).isoformat() == until, "r14_invalid_until")
    resource_block = resource_reason(root, probe())
    require(resource_block is None, resource_block or "r14_resources_unavailable")
    began = time.monotonic()
    with lock(root, ".r14-worker.lock"), lock(root.parent, ".autonomous-heavy-work.lock"):
        plan, pin = checked(root, pin_path)
        prices = Prices(root / PRICES, plan["archive_sha"])
        baseline = {}
        for h, model in plan["baseline_models"].items():
            config = Candidate(**model["config"]["candidate"])
            baseline[int(h)] = (
                config,
                verified_estimator(
                    Path(model["checkpoint"]), model["sha256"], config.family, model["versions"]
                ),
            )
        with journal(root, pin, write=True) as log:
            require(
                all(
                    digest(row["checkpoint"]) == row["model_sha"] for row in log.get("fit").values()
                ),
                "r14_checkpoint_seal",
            )
            reference = set(plan["anchors"])
            days = plan["days"]
            pending: dict[str, list[str]] = {}
            for key, f in log.get("forecast").items():
                if key not in log.get("experience"):
                    pending.setdefault(f["available_day"], []).append(key)
            stop = plan["anchors"][-1] + max(baseline) + 2
            for i in range(plan["anchors"][0], stop + 1):
                day = days[i]
                if day in log.get("step"):
                    continue
                if time.monotonic() - began >= seconds or (until is not None and day > until):
                    break
                for key in pending.get(day, []):
                    released(log, prices, key, day)
                if i in reference:
                    try:
                        for h in baseline:
                            learn(log, plan, h, day, began + seconds)
                    except ValueError as error:
                        if str(error) != "r14_budget":
                            raise
                        break
                    _forecast_step(log, plan, prices, i, baseline, pending)
                log.append("step", day, dict(day=day, completed_at=clock()))
            prices.verify()
            return summary(log, plan) | {
                "invocation_seconds": time.monotonic() - began,
                "complete": days[stop] in log.get("step"),
            }


def _forecast_step(
    log: Journal,
    plan: dict[str, Any],
    prices: Prices,
    i: int,
    baseline: dict[int, tuple[Candidate, Any]],
    pending: dict[str, list[str]],
) -> None:
    days = plan["days"]
    day = days[i]
    context = days[max(0, i - 62) : i + 1]
    snapshot = {k: plan[k] for k in ("unavailable_dates", "quality", "session_basis")}
    if plan["research_calendar"] is not None:
        snapshot["research_calendar"] = plan["research_calendar"]
    for ticker in plan["request"]["tickers"]:
        try:
            bars = prices.inputs(ticker, context)
            original_time = max(b.collected_at for b in bars)
            values = vector(bars, snapshot, original_time)
        except ValueError as error:
            if digest([ticker, day]) not in log.get("excluded"):
                log.append(
                    "excluded",
                    digest([ticker, day]),
                    dict(ticker=ticker, day=day, reason=str(error)),
                )
            continue
        observation = sample(ticker, day, values)
        masked_input = masked([observation], "v2_legacy")
        for h, (cfg, saved) in baseline.items():
            key = digest([log.plan, ticker, h, day])
            if key in log.get("forecast"):
                continue
            entry, outcomes, available = dates(days, i, h)
            model = plan["baseline_models"][str(h)]
            scores = dict(
                rf=predict_candidate(cfg, saved, masked_input)[0], prior=model["baseline"]
            )
            models = dict(
                rf=dict(
                    model_id=model["experiment_id"],
                    sha=model["sha256"],
                    fit_end=model["fit_end"],
                    training_population=model["lineage"]["training_population"],
                )
            )
            epochs = model_epochs(log, h, day)
            for role, checkpoint in zip(("candidate", "previous"), reversed(epochs), strict=False):
                scores[role] = predict_candidate(
                    Candidate(**checkpoint["candidate"]), checkpoint["checkpoint"], masked_input
                )[0]
                models[role] = dict(
                    model_id=checkpoint["model_id"],
                    sha=checkpoint["model_sha"],
                    fit_day=checkpoint["fit_day"],
                )
            log.append(
                "forecast",
                key,
                dict(
                    run_id=log.plan,
                    ticker=ticker,
                    horizon=h,
                    input_day=day,
                    entry=entry,
                    target=outcomes[-1],
                    outcome_sessions=outcomes,
                    available_day=available,
                    simulated_at=simulated(day).isoformat(),
                    recorded_at=clock(),
                    feature_hash=digest(values),
                    features=values,
                    source_pin=plan["source_pin"],
                    scores=scores,
                    directions={k: int(v >= 0.5) for k, v in scores.items()},
                    models=models,
                    regimes=regime(observation),
                    source_collected_at=original_time.isoformat(),
                ),
            )
            pending.setdefault(available, []).append(key)


def summary(log: Journal, data: dict[str, Any]) -> dict[str, Any]:
    panels = {}
    for h in data["request"]["horizons"]:
        forecasts = [r for r in log.get("forecast").values() if r["horizon"] == h]
        experiences = [r for r in log.get("experience").values() if r["horizon"] == h]
        binary = [r for r in experiences if r["status"] == "binary"]
        matched = [r for r in binary if "candidate" in r["scores"]]
        updated = [r for r in matched if "previous" in r["scores"]]
        panels[str(h)] = dict(
            predictions=len(forecasts),
            candidate_predictions=sum("candidate" in x["scores"] for x in forecasts),
            outcomes=dict(Counter(r["status"] for r in experiences)),
            pending=len(forecasts) - len(experiences),
            rf_all=readout(binary, "rf"),
            matched={n: readout(matched, n) for n in ("rf", "candidate", "prior")},
            updated={n: readout(updated, n) for n in ("rf", "candidate", "previous")},
            errors=diagnosis(binary),
            matched_candidate_errors=diagnosis(matched, "candidate"),
            examples=[
                {
                    k: r[k]
                    for k in (
                        "ticker",
                        "input_day",
                        "entry",
                        "target",
                        "correctness",
                        "prediction_id",
                        "entry_close",
                        "target_close",
                        "scores",
                    )
                }
                for r in (
                    (next((x for x in matched if x["correctness"]["candidate"]), None)),
                    (next((x for x in matched if not x["correctness"]["candidate"]), None)),
                )
                if r is not None
            ],
        )
    return dict(
        scope="exposed_historical_replay",
        plan=log.plan,
        head=log.head,
        source_pin=data["source_pin"],
        calendar_pin=data["calendar_pin"],
        tickers=data["request"]["tickers"],
        start=data["request"]["start"],
        end=data["request"]["end"],
        complete_steps=len(log.get("step")),
        horizons=panels,
        experiences=len(log.get("experience")),
        excluded=dict(Counter(r["reason"] for r in log.get("excluded").values())),
        fits=[
            {k: v for k, v in row.items() if k not in ("checkpoint", "experiences")}
            | {"experience_count": len(row["experiences"])}
            for row in log.get("fit").values()
        ],
        fits_started=len(log.get("fit_started")),
        gemma=list(log.get("gemma").values()),
        gemma_attempts=len(log.get("gemma_started")),
        pit_qualified=False,
        independent_validation=False,
    )
