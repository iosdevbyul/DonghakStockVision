"""Supervised selection over immutable R16–R18 evidence and existing fit/replay owners."""

import resource
import time
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.models import adaptive_research_policy as adviser
from donghak_stock_vision.models import continuous_research_policy as strategy
from donghak_stock_vision.models.adaptive_experience import GATE, binary, compact, evidence, passes
from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import continuous_research_memory as memory
from donghak_stock_vision.storage import distribution_experience as r18
from donghak_stock_vision.storage import signal_confirmation_source as r17
from donghak_stock_vision.storage.adaptive_experience_fitting import rss_mib
from donghak_stock_vision.storage.adaptive_experience_report import spent
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.distribution_experience_report import (
    BASELINES,
    boundary,
    interval,
)
from donghak_stock_vision.storage.experience_replay import clock, coordinator, released
from donghak_stock_vision.storage.experience_replay_journal import (
    DB,
    GENESIS,
    Journal,
    Prices,
    journal,
)
from donghak_stock_vision.storage.experience_replay_source import PRICES
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.signal_confirmation import rescore, restore_model, stats
from donghak_stock_vision.storage.signal_discovery_report import breakdown
from donghak_stock_vision.storage.tris_local_ai_provider import TrisLocalAIProvider

VERSION = "r19_continuous_research_v1"
PLAN = "continuous-research.json"
ROUNDS = ("2026-03-06", "2026-05-12")
REPRODUCTION = "h1-2026-01-20"
DESIGN: dict[str, Any] = dict(
    rounds=list(ROUNDS),
    maximum_fits=6,
    policy_slots=2,
    total_seconds=480,
    max_invocation_seconds=240,
    gemma_calls=1,
    max_proposals=2,
    max_rss_mib=850,
    maximum_consecutive_failures=2,
    maximum_checkpoint_bytes=12 * 1024**2,
    approved_horizon=1,
    feature_version="r16_causal_signal_groups_v1",
    seed=42,
    neutral_bps=20,
    threshold=0.5,
    gate=GATE,
    exposure="exposed_development",
    candidates=list(strategy.CATALOG),
    control=strategy.CONTROL,
    general=strategy.GENERAL,
    catalog=dict(
        reproduce=dict(fits=0, horizons=[1], action="rescore_pinned_r18_low_mass"),
        weighting=dict(
            fits_per_slot=1, horizons=[1], action="r18_weighted_fit", masses=[0.01, 0.025, 0.05]
        ),
        diagnose=dict(fits=0, horizons=[1, 5], action="paired_and_inventory"),
        replay=dict(fits=0, horizons=[1], action="r14_seal_and_reveal"),
    ),
)


@contextmanager
def parents(request: dict[str, Any]) -> Iterator[tuple[dict[str, Any], Journal, Path]]:
    root = Path(request["r18_root"])
    pin = Path(request["r18_pin"])
    spec, owner = r18.checked(root, pin)
    with journal(root, owner) as retained:
        custody.verify_receipt(pin, retained)
        require(
            retained.head == request["r18_head"] and "timeline" in retained.get("complete"),
            "r19_r18_verified_head",
        )
        yield spec, retained, root


def checked(root: Path, pin: Path) -> tuple[dict[str, Any], str]:
    require(
        root.is_absolute()
        and root.resolve() == root
        and root.is_dir()
        and root.stat().st_mode & 0o077 == 0
        and not pin.is_relative_to(root),
        "r19_private_scope",
    )
    owner = read_pin(pin)
    plan = pinned_document(root / PLAN, owner, 512 * 1024)
    require(plan["version"] == VERSION and plan["design"] == DESIGN, "r19_plan_contract")
    return plan, owner


def journal_reference(root: Path, pin: Path, expected: str, *, has_receipt: bool) -> dict[str, Any]:
    identity = read_pin(pin)
    with journal(root, identity) as store:
        if has_receipt:
            custody.verify_receipt(pin, store)
        require(store.head == expected, "r19_historical_head")
        return dict(
            identity=identity,
            head=store.head,
            forecasts=len(store.get("forecast")),
            outcomes=len(store.get("experience")),
            fits=len(store.get("fit")),
            exposure="historical",
        )


def register(request: dict[str, Any], root: Path, pin: Path) -> dict[str, Any]:
    fields(
        request,
        "version r18_root r18_pin r18_head references inventory prospective use_local_gemma",
    )
    require(
        request["version"] == VERSION
        and type(request["use_local_gemma"]) is bool
        and not pin.is_relative_to(root)
        and pin.parent.is_dir()
        and pin.parent.stat().st_mode & 0o077 == 0
        and all(
            p.is_absolute() and p.resolve() == p and not p.exists()
            for p in (root, pin, custody.head_path(pin))
        ),
        "r19_new_private_root",
    )
    with (
        parents(request) as (prior, retained, base),
        r17.origin(prior["r16_origin"]) as (
            origin,
            old,
            origin_root,
        ),
    ):
        r17_root = Path(prior["request"]["r17_root"])
        r17_pin = Path(prior["request"]["r17_pin"])
        past = origin["request"]
        r15_root = Path(past["r15_root"])
        r15_pin = Path(past["r15_plan_pin"])
        p15 = pinned_document(r15_root / "adaptive-plan.json", read_pin(r15_pin), 256 * 1024)
        replay = p15["request"]
        r14_root = Path(replay["replay_root"])
        roots = (base, origin_root, r17_root, r15_root, r14_root)
        require(
            not origin["protected_final_test_read"]
            and not origin["protected_q3_read"]
            and all(not p.is_relative_to(t) for p in (root, pin) for t in roots)
            and all(d in origin["days"]["evaluation"] for d in ROUNDS),
            "r19_approved_historical_scope",
        )
        entries = memory.index(request["references"])
        entries["R12"] = memory.prospective(request["prospective"])
        archive = r17.checked(r17_root, r17_pin)[0]
        entries.update(
            R14=journal_reference(
                r14_root, Path(replay["replay_plan_pin"]), replay["replay_head"], has_receipt=False
            ),
            R15=journal_reference(r15_root, r15_pin, past["r15_head"], has_receipt=True),
            R16=dict(
                identity=old.plan,
                head=old.head,
                source_pin=origin["source_pin"],
                datasets=origin["owner_pins"],
                models=prior["models"],
            ),
            R17=journal_reference(
                r17_root, r17_pin, prior["request"]["r17_head"], has_receipt=True
            ),
            R18=dict(
                identity=retained.plan,
                head=retained.head,
                counts=r18.status(retained)["fitted"],
                exposures="2025-11-05—2026-06-18",
            ),
        )
        inventory = memory.inventory(
            request["inventory"],
            origin | dict(tickers=origin["tickers"] | {"older_r17": archive["tickers"]}),
        )
        plan = FrozenJSON.freeze(
            dict(
                version=VERSION,
                request=request,
                design=DESIGN,
                code=provenance(),
                memory=entries,
                unavailable=[f"R{i}" for i in range(1, 19) if f"R{i}" not in entries],
                inventory=inventory,
                source_pin=origin["source_pin"],
                at=clock(),
            )
        )
    root.mkdir(mode=0o700)
    write_new(root / PLAN, plan.payload_json)
    write_new(pin, plan.identifier)
    write_new(custody.head_path(pin), GENESIS)
    return dict(plan=plan.identifier, bound_at=plan.to_dict()["at"])


def reproduce(log: Journal, retained: Journal, prior: dict[str, Any]) -> None:
    if log.get("reproduction"):
        return
    config = prior["models"]["1"]
    epoch = retained.get("epoch")[REPRODUCTION]
    require(retained.get("selection")[REPRODUCTION]["id"] == "feature_025", "r19_r18_reproduction")
    forecast = retained.get("forecast")
    rows = [
        r | dict(features=forecast[k]["features"])
        for k, r in retained.get("experience").items()
        if r["horizon"] == 1 and forecast[k]["epoch"] == epoch["day"]
    ]
    for role in ("control", "distribution"):
        restored = r18.model_at(config, epoch["models"][role])
        require(
            all(
                a == r["scores"][role]
                for a, r in zip(rescore(rows, restored, config["candidate"]), rows, strict=True)
            ),
            "r19_reproduced_scores",
        )
    require(
        all(
            a == r["scores"]["fixed"]
            for a, r in zip(
                rescore(rows, restore_model(config), config["candidate"]), rows, strict=True
            )
        ),
        "r19_fixed_score_reproduction",
    )
    log.append(
        "reproduction",
        REPRODUCTION,
        dict(
            count=len(rows),
            metrics=stats(rows, ["fixed", "control", "distribution"]),
            refs={r: v["sha"] for r, v in epoch["models"].items()},
            evidence=epoch["seal"],
            cache_reused=3,
            exposure="previously_observed",
        ),
    )


def measured(rows: list[dict[str, Any]], retained: Journal, cutoff: str) -> dict[str, Any]:
    matched = binary(rows, "distribution", "fixed", "control")
    require(bool(matched), "r19_no_measured_result")
    b = boundary(matched, "distribution")
    d = retained.get("diagnostic")[REPRODUCTION]
    require(cutoff > "2026-01-20", "r19_temporal_diagnostic")
    unique = {tag for r in matched for tag in r["regimes"]}
    return dict(
        metrics={r: compact(matched, r) for r in ("distribution", "fixed", "control")},
        errors=b["errors"],
        directions=b["directions"],
        anchors=evidence(matched)["nonoverlapping_calendar_anchors"],
        extra=dict(
            feature_shift={n: v["psi"] for n, v in d["distribution"]["features"].items()},
            ticker_errors=dict(
                Counter(r["ticker"] for r in matched if not r["correctness"]["distribution"])
            ),
            regime_regression={
                tag: compact([r for r in matched if tag in r["regimes"]], "distribution")["fpr"]
                for tag in sorted(unique)
            },
            stock_generalization=compact(
                [r for r in matched if r["ticker"] not in d["concentration"]["ticker"]],
                "distribution",
            ),
            model_overlap=b["agreement"],
            coverage=dict(Counter(r["status"] for r in rows)),
            fit_efficiency=len(retained.get("fit")),
        ),
    )


def experiment_context(
    model: dict[str, Any],
    origin: dict[str, Any],
    action: dict[str, Any],
    ids: list[str],
    day: str,
    epochs: list[str],
) -> adviser.ExperimentContext:
    following = next((date for date in epochs if date > day), None)
    evaluation = [
        date
        for date in origin["days"]["evaluation"]
        if day <= date <= origin["evaluation_end"] and (following is None or date < following)
    ]
    candidate = model["candidate"]
    return adviser.ExperimentContext(
        family=candidate["family"],
        parameters=dict(value=candidate["value"], **candidate["parameters"]),
        horizon=model["horizon"],
        feature_version=model["feature_version"],
        feature_mask=model["mask"],
        dataset_pins=tuple(digest(binding) for binding in model["dataset_pins"]),
        tickers=tuple(model["training_tickers"]),
        training_window=tuple(model["training_window"]),
        training_sample_pin=model["training_sample_sha"],
        experience_policy=action["policy"],
        experience_mass=action["mass"],
        experience_ids=tuple(ids),
        evaluation_pin=digest(
            [
                evaluation,
                sorted(origin["tickers"]["evaluation"]),
                model["neutral_bps"],
                model["threshold"],
            ]
        ),
        seed=model["seed"],
    )


def contextual_choices(
    log: Journal,
    prior: dict[str, Any],
    origin: dict[str, Any],
    retained: Journal,
    day: str,
    ids: list[str],
) -> tuple[tuple[dict[str, Any], ...], list[dict[str, Any]]]:
    model = prior["models"]["1"]
    context = {
        str(a["id"]): experiment_context(model, origin, a, ids, day, list(ROUNDS))
        for a in strategy.CATALOG
    }
    history = []
    for first, recorded in log.get("cycle_plan").items():
        completed = log.get("cycle").get(first)
        matured = [
            row
            for k, row in log.get("experience").items()
            if log.get("forecast")[k]["epoch"] == first
        ]
        if (
            completed
            and completed["pending"] == 0
            and first < day
            and matured
            and all(r["available_day"] < day and r["released_day"] < day for r in matured)
        ):
            action = recorded["actions"]["distribution"]
            history.append(
                adviser.CompletedExperiment(
                    action["id"],
                    experiment_context(
                        model, origin, action, recorded["experiences"], first, list(ROUNDS)
                    ),
                    completed["seal"],
                    "passed" if completed["result"]["gate"]["distribution"] else "failed",
                )
            )
    # The comparison role must have an evaluated result. Exploratory recipes alone do not
    # establish that a candidate was measured against the requested evaluation population.
    for key, result in retained.get("epoch").items():
        first = result["day"]
        if first >= day or not key.startswith("h1-"):
            continue
        cases = [
            row
            for k, row in retained.get("experience").items()
            if row["horizon"] == 1 and retained.get("forecast")[k]["epoch"] == first
        ]
        if not cases or any(r["available_day"] >= day or r["released_day"] >= day for r in cases):
            continue
        for role in result["models"]:
            trial = f"{key}-{role}"
            recipe = retained.get("recipe").get(trial)
            measured = binary(cases, role)
            if (
                not recipe
                or not measured
                or trial not in retained.get("fit")
                or recipe["base_sample"] != model["training_sample_sha"]
                or recipe["seed"] != model["seed"]
            ):
                continue
            match = next(
                (
                    a
                    for a in strategy.CATALOG
                    if a["policy"] == recipe["policy"] and a["mass"] == recipe["mass"]
                ),
                None,
            )
            if match is None:
                continue
            history.append(
                adviser.CompletedExperiment(
                    str(match["id"]),
                    experiment_context(
                        model,
                        origin,
                        match,
                        recipe["experience_ids"],
                        first,
                        prior["design"]["epochs"]["1"],
                    ),
                    digest([result["seal"], role, [r["evaluation_id"] for r in measured]]),
                    "evaluated",
                )
            )
    return adviser.prefilter(strategy.CATALOG, context, tuple(history))


def selection(
    log: Journal,
    plan: dict[str, Any],
    origin: dict[str, Any],
    retained: Journal,
    day: str,
    deadline: float,
    options: tuple[dict[str, Any], ...],
    memory_feedback: list[dict[str, Any]],
) -> dict[str, Any]:
    if day in log.get("proposal"):
        return log.get("proposal")[day]
    cycle = ROUNDS.index(day)
    require(bool(options), "r19_context_candidates_exhausted")
    source = retained if not cycle else log
    prior_rows = [
        r
        for r in source.get("experience").values()
        if r["horizon"] == 1 and r["available_day"] < day and r["released_day"] < day
    ]
    if day not in log.get("observation"):
        log.append("observation", day, measured(prior_rows, retained, day))
    observed = log.get("observation")[day]
    problems = strategy.discoveries(observed, observed["seal"], day, 20)
    choice, reason = strategy.propose(options, observed)
    hypothetical, _ = strategy.propose(options, None)
    route = "rule"
    hypothesis = "stable_folds"
    gemma = log.get("gemma").get(day)
    if (
        not cycle
        and plan["request"]["use_local_gemma"]
        and gemma is None
        and time.monotonic() + 85 < deadline
        and day not in log.get("gemma_started")
    ):
        config = ModelConfig(**origin["request"]["gemma"])
        require(
            config.provider_id == "ollama"
            and config.model_id == "gemma4:e2b"
            and config.timeout <= 60
            and not log.get("gemma_started"),
            "r19_gemma_budget",
        )
        refs = [
            dict(
                experience_id=observed["seal"],
                anchors=observed["anchors"],
                stats={
                    r: {m: v[m] for m in ("n", "pr_auc_ap", "balanced_accuracy", "fpr")}
                    for r, v in observed["metrics"].items()
                },
                errors=observed["errors"],
                shifts=observed["extra"]["feature_shift"],
            )
        ]
        refs += [
            dict(
                experience_id=item["evidence_id"],
                candidate=item["candidate"],
                prior_outcome=item["prior_outcome"],
            )
            for item in memory_feedback
            if item["status"] == "changed_context"
        ]
        prompt, schema = adviser.prompt(
            [], refs, 1, catalog=options, context_feedback=memory_feedback
        )
        log.append("gemma_started", day, dict(at=clock(), prompt_sha=digest(prompt)))
        provider = TrisLocalAIProvider(config, coordinator())
        start = time.monotonic()
        decision: dict[str, Any]
        try:
            raw = provider.generate(prompt, schema)
            require(provider.inference_completed, "r19_gemma_unverified")
            accepted, why = adviser.choose(raw, [], refs, catalog=options)
            decision = dict(status="accepted", action=accepted, **why)
        except (ValueError, OSError) as error:
            decision = dict(status="rejected", reason=type(error).__name__)
        finally:
            provider.close()
        log.append(
            "gemma",
            day,
            decision | dict(seconds=time.monotonic() - start, metadata=provider.metadata),
        )
        gemma = log.get("gemma")[day]
    if gemma and gemma["status"] == "accepted":
        choice, route, hypothesis = gemma["action"], "gemma", gemma["hypothesis"]
    chosen = next(p for p in problems if p["problem_type"] == choice["focus"])
    proposal = dict(
        problem_id=chosen["problem_id"],
        evidence_ids=chosen["evidence_ids"],
        action=choice,
        hypothesis=hypothesis,
        expected_metric_change=chosen["proposed_hypothesis"],
        known_risks=["exposed_evaluation", "limited_nonoverlap", "two_research_slots"],
        estimated_fit_count=1,
        estimated_cost="single_rf_fit",
        stopping_condition="fixed_block_end",
        route=route,
        rule_reason=reason,
        no_feedback_choice=hypothetical["id"],
        experiment_memory=memory_feedback,
        previous_feedback_changed_choice=bool(cycle and hypothetical != choice),
        at=clock(),
    )
    require(
        choice in options and len(log.get("proposal")) < DESIGN["max_proposals"],
        "r19_action_catalog",
    )
    log.append("problem", day, dict(selected=chosen, discovered=problems))
    log.append("proposal", day, proposal | dict(proposal_id=digest(proposal)))
    return log.get("proposal")[day]


def compare(
    rows: list[dict[str, Any]],
    adapted_tickers: list[str],
) -> dict[str, Any]:
    roles = [*BASELINES, "general", "control", "distribution"]
    metrics = stats(rows, roles)
    matched = binary(rows, *roles)
    metrics["boundary"] = {r: boundary(matched, r) for r in ("control", "distribution")}
    metrics["stock_transfer"] = stats(
        [r for r in rows if r["ticker"] not in adapted_tickers], roles
    )
    metrics["breakdown"] = breakdown(rows, roles)
    metrics["uncertainty"] = {
        r: interval(matched, "distribution", r) for r in ("fixed", "control", "rf")
    }
    all_rows, anchors = metrics["models"], metrics["disjoint_models"]
    metrics["gate"] = {
        role: bool(
            metrics["adequate"] == "READY_FOR_EXISTING_EVALUATOR"
            and passes(all_rows[role], all_rows["fixed"])
            and passes(anchors[role], anchors["fixed"])
            and passes(all_rows[role], all_rows["rf"])
            and all_rows[role]["accuracy"] > all_rows["always_down"]["accuracy"]
            and all_rows[role]["accuracy"] > all_rows["always_up"]["accuracy"]
            and all_rows[role]["down_recall"] >= 0.05
        )
        for role in ("control", "distribution")
    }
    return metrics


def fit_epoch(
    log: Journal,
    root: Path,
    prior: dict[str, Any],
    origin: dict[str, Any],
    old: Journal,
    retained: Journal,
    bank: list[Sample],
    day: str,
    proposal: dict[str, Any],
    deadline: float,
    recent: tuple[list[dict[str, Any]], list[Sample], list[str]],
) -> bool:
    if day in log.get("models"):
        return True
    universe = set(origin["adapted_tickers"])
    seen, rows, ids = recent
    require(
        len({r["entry"] for r in seen}) >= 20
        and min(Counter(r["label"] for r in seen).values()) >= 10,
        "r19_experience_maturity",
    )
    model = prior["models"]["1"]
    actions = dict(
        control=strategy.CONTROL, distribution=proposal["action"], general=strategy.GENERAL
    )
    if day not in log.get("cycle_plan"):
        log.append(
            "cycle_plan",
            day,
            dict(
                proposal_id=proposal["proposal_id"],
                experiences=ids,
                samples=digest([r.to_dict() for r in rows]),
                anchors=len({r["entry"] for r in seen}),
                dataset=model["dataset_pins"],
                training=model["training_sample_sha"],
                source=prior["source_pin"],
                feature_version=model["feature_version"],
                mask=model["mask"],
                model=model["candidate"],
                seed=42,
                threshold=0.5,
                actions=actions,
                at=clock(),
            ),
        )
    stored = log.get("cycle_plan")[day]
    require(stored["experiences"] == ids and stored["actions"] == actions, "r19_cycle_plan_restore")
    refs = {}
    for role, a in actions.items():
        require(
            rss_mib() < DESIGN["max_rss_mib"] and len(log.get("attempt")) <= DESIGN["maximum_fits"],
            "r19_fit_resource_budget",
        )
        key = f"h1-{day}-{role}"
        require(
            key in log.get("fit") or len(log.get("attempt")) < DESIGN["maximum_fits"],
            "r19_fit_limit",
        )
        require(
            sum(p.stat().st_size for p in root.glob("h1-*.pkl"))
            < DESIGN["maximum_checkpoint_bytes"],
            "r19_checkpoint_budget",
        )
        cached = None
        if role == "general" and day == ROUNDS[1]:
            # Reconstruct the R18 training order and verify common inputs before adopting its fit.
            orig, samples, ids_before = r18.experience(
                retained, old, universe, 1, day, "2025-11-05"
            )
            source = retained.get("recipe")[f"h1-{day}-control"]
            old_epoch = retained.get("epoch")[f"h1-{day}"]
            if (
                source["experience_ids"] == ids_before
                and source["seed"] == 42
                and source["mass"] == a["mass"]
                and source["policy"] == a["policy"]
                and source["base_sample"] == model["training_sample_sha"]
                and samples == rows
                and [r["label"] for r in orig] == [r["label"] for r in seen]
            ):
                cached = {k: v for k, v in old_epoch["models"]["control"].items() if k != "seal"}
                cached.update(cached=True, elapsed=0.0, reused_trial=f"r18:h1-{day}-control")
        if not r18.fit(
            log,
            root,
            model,
            key,
            a["mass"],
            a["policy"],
            bank,
            rows,
            seen,
            ids,
            cached,
            deadline,
            audit_lease=True,
        ):
            return False
        if key not in log.get("fit"):
            log.append(
                "cycle_failure", day, dict(trial=key, reason="weight_or_checkpoint_rejected")
            )
            return False
        refs[role] = log.get("fit")[key]
    log.append("models", day, dict(refs=refs, at=clock()))
    return True


def replay_block(
    log: Journal,
    origin: dict[str, Any],
    original: Journal,
    prices: Prices,
    model: dict[str, Any],
    day: str,
    end: str | None,
    deadline: float,
) -> bool:
    refs = log.get("models")[day]["refs"]
    estimators = {k: r18.model_at(model, ref) for k, ref in refs.items()}
    rows: defaultdict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for key, row in original.get("forecast").items():
        if row["stage"] == "evaluation" and row["horizon"] == 1 and row["input_day"] >= day:
            if end is None or row["input_day"] < end:
                rows[row["input_day"]].append((key, row))
    pending: defaultdict[str, list[str]] = defaultdict(list)
    for key, row in log.get("forecast").items():
        if key not in log.get("experience"):
            pending[row["available_day"]].append(key)
    for session in origin["days"]["evaluation"]:
        if session < day or (end is not None and session >= end) or session in log.get("step"):
            continue
        if time.monotonic() >= deadline or rss_mib() >= DESIGN["max_rss_mib"]:
            return False
        for key in pending[session]:
            if key in log.get("experience"):
                continue
            released(log, prices, key, session, detailed=True)
            before = original.get("experience")[log.sealed_forecast(key)["original_prediction"]]
            after = log.get("experience")[key]
            require(
                all(
                    before[field] == after[field]
                    for field in ("label", "status", "entry_close", "target_close")
                ),
                "r19_replayed_prices",
            )
        pairs = rows[session]
        features = [v for _, v in pairs]
        panel = {k: rescore(features, m, model["candidate"]) for k, m in estimators.items()}
        for i, (origin_id, row) in enumerate(pairs):
            key = digest([log.plan, origin_id])
            if key in log.get("forecast"):
                continue
            require(
                row["feature_version"] == model["feature_version"]
                and row["source_pin"] == origin["source_pin"],
                "r19_forecast_source",
            )
            forecast = {
                k: row[k]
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
                    "source_pin",
                    "regimes",
                )
            }
            scores = dict(
                rf=row["scores"]["rf"],
                fixed=row["scores"]["new_only"],
                always_up=1.0,
                always_down=0.0,
                prior=origin["model_refs"]["1"]["baseline"],
            )
            scores.update({name: p[i] for name, p in panel.items()})
            log.append(
                "forecast",
                key,
                forecast
                | dict(
                    scores=scores,
                    models={k: v["sha"] for k, v in refs.items()},
                    original_prediction=origin_id,
                    epoch=day,
                    at=clock(),
                ),
            )
            pending[row["available_day"]].append(key)
        log.append("step", session, dict(at=clock()))
    return True


def cycles(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    prior: dict[str, Any],
    origin: dict[str, Any],
    old: Journal,
    retained: Journal,
    old_root: Path,
    deadline: float,
    pause_after: int | None,
) -> str:
    reproduce(log, retained, prior)
    bank = r18.training_bank(prior, old_root)[1]
    prices = Prices(old_root / PRICES, prior["archive_sha"])
    for n, day in enumerate(ROUNDS):
        if day in log.get("cycle"):
            continue
        if time.monotonic() + 16 >= deadline:
            return "SUPERVISION_WINDOW_ENDED"
        if day in log.get("cycle_failure"):
            return "RETAINED_CYCLE_FAILURE"
        recent = r18.experience(log, old, set(origin["adapted_tickers"]), 1, day, ROUNDS[0])
        options, feedback = contextual_choices(log, prior, origin, retained, day, recent[2])
        if not options and day not in log.get("proposal"):
            return "INSUFFICIENT_NEW_EVIDENCE"
        proposal = selection(log, plan, origin, retained, day, deadline, options, feedback)
        if not fit_epoch(
            log, root, prior, origin, old, retained, bank, day, proposal, deadline, recent
        ):
            return (
                "RETAINED_CYCLE_FAILURE"
                if day in log.get("cycle_failure")
                else "SUPERVISION_WINDOW_ENDED"
            )
        later = ROUNDS[n + 1] if n + 1 < len(ROUNDS) else None
        if not replay_block(log, origin, old, prices, prior["models"]["1"], day, later, deadline):
            return "SUPERVISION_WINDOW_ENDED"
        forecast = log.get("forecast")
        evaluated = [r for k, r in log.get("experience").items() if forecast[k]["epoch"] == day]
        log.append(
            "cycle",
            day,
            dict(
                result=compare(evaluated, origin["adapted_tickers"]),
                proposal_id=proposal["proposal_id"],
                at=clock(),
                pending=sum(
                    v["epoch"] == day and k not in log.get("experience")
                    for k, v in forecast.items()
                ),
            ),
        )
        custody.publish_receipt(Path(plan["local_pin"]), log)
        if pause_after is not None and len(log.get("cycle")) >= pause_after:
            return "OPERATOR_CHECKPOINT"
    require(len(log.get("experience")) == len(log.get("forecast")), "r19_pending_historical")
    prices.verify()
    h5 = [r for r in retained.get("experience").values() if r["horizon"] == 5]
    report = compare(list(log.get("experience").values()), origin["adapted_tickers"])
    log.append(
        "assessment",
        "final",
        dict(
            matched_h1=report,
            h5_r18_diagnostic=stats(h5, ["rf", "fixed", "control", "distribution"]),
            independent=False,
            performance_approved=False,
            reason="INSUFFICIENT_NEW_EVIDENCE",
        ),
    )
    return "INSUFFICIENT_NEW_EVIDENCE"


def run(root: Path, pin: Path, seconds: int, pause_after: int | None) -> dict[str, Any]:
    from tris_local_ai.request_queue import LocalAIError

    plan, identity = checked(root, pin)
    runtime = provenance()
    require(
        all(runtime[k] == plan["code"][k] for k in ("implementation_hash", "versions")),
        "r19_frozen_execution",
    )
    require(
        5 <= seconds <= DESIGN["max_invocation_seconds"] and pause_after in (None, 1),
        "r19_supervision_budget",
    )
    reason = resource_reason(root, probe())
    require(reason is None, reason or "r19_resource_guard")
    began = time.monotonic()
    cpu = time.process_time()
    with (
        lock(root, ".r19.lock"),
        lock(root.parent, ".autonomous-heavy-work.lock"),
        journal(root, identity, write=True) as output,
        parents(plan["request"]) as (prior, retained, _),
        r17.origin(prior["r16_origin"]) as (origin, original, old_root),
    ):
        custody.verify_receipt(pin, output)
        if output.get("assessment"):
            return status(output, plan)
        budget = min(seconds, int(DESIGN["total_seconds"] - spent(output)))
        require(budget >= 5, "r19_total_budget")
        attempt = str(len(output.get("invocation_started")))
        output.append(
            "invocation_started", attempt, dict(at=clock(), seconds=budget, prior_head=output.head)
        )
        reason = "INTERRUPTED"
        try:
            reason = cycles(
                output,
                root,
                plan | dict(local_pin=str(pin)),
                prior,
                origin,
                original,
                retained,
                old_root,
                began + budget,
                pause_after,
            )
        except LocalAIError as error:
            reason = "COMPUTE_LEASE_UNAVAILABLE"
            output.append("pause", attempt, dict(reason=type(error).__name__, at=clock()))
        finally:
            usage = resource.getrusage(resource.RUSAGE_SELF)
            output.append(
                "invocation_done",
                attempt,
                dict(
                    reason=reason,
                    at=clock(),
                    seconds=time.monotonic() - began,
                    process_cpu_seconds=time.process_time() - cpu,
                    peak_rss_mib=rss_mib(),
                    process_system_seconds=usage.ru_stime,
                ),
            )
            custody.publish_receipt(pin, output)
        return status(output, plan)


def status(log: Journal, plan: dict[str, Any], *, detailed: bool = False) -> dict[str, Any]:
    done = log.get("invocation_done")
    finals = log.get("assessment")
    current = next(reversed(log.get("proposal")), None)
    active_fit = set(log.get("attempt")) - set(log.get("fit")) - set(log.get("fit_rejected"))
    state = (
        "IN_PROGRESS"
        if len(log.get("invocation_started")) > len(done)
        else done[next(reversed(done))]["reason"]
        if done
        else "REGISTERED"
    )
    response = dict(
        run_id=log.plan,
        head=log.head,
        complete=bool(finals),
        state=state,
        active_fit=sorted(active_fit),
        at=plan["at"],
        seconds=spent(log),
        remaining_seconds=max(0, DESIGN["total_seconds"] - spent(log)),
        active=log.get("proposal").get(current) if current else None,
        fit_attempts=len(log.get("attempt")),
        fits=sum(not r["cached"] for r in log.get("fit").values()),
        cached=sum(r["cached"] for r in log.get("fit").values()),
        fit_seconds=sum(r["elapsed"] for r in log.get("fit").values()),
        forecasts=len(log.get("forecast")),
        evaluated=len(log.get("experience")),
        cycles=len(log.get("cycle")),
        gemma_calls=len(log.get("gemma_started")),
        evidence_status=plan["unavailable"],
        source_pin=plan["source_pin"],
    )
    return response | (
        dict(
            memory=plan["memory"],
            inventory=plan["inventory"],
            gemma=log.get("gemma"),
            proposals=log.get("proposal"),
            findings=log.get("problem"),
            plans=log.get("cycle_plan"),
            reproduction=log.get("reproduction"),
            results=log.get("cycle"),
            assessment=finals,
            invocations=done,
            fit_references=log.get("fit"),
            repeated_avoided={k: v for k, v in log.get("fit").items() if v["cached"]},
            lease_requests=log.get("lease_requested"),
            lease_grants=log.get("lease_granted"),
            lease_closed=log.get("lease_closed"),
        )
        if detailed
        else {}
    )


def report(root: Path, pin: Path, *, detailed: bool) -> dict[str, Any]:
    plan, identity = checked(root, pin)
    if not (root / DB).exists():
        require(read_pin(custody.head_path(pin)) == GENESIS, "r19_missing_journal")
        return dict(run_id=identity, state="REGISTERED", complete=False)
    with journal(root, identity) as log:
        custody.verify_receipt(pin, log)
        return status(log, plan, detailed=detailed)
