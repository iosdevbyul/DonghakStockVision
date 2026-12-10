"""Custody and supervised chronological execution for R18's finite interventions."""

import hashlib
import os
import time
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features import predictive_signals as signal
from donghak_stock_vision.models import adaptive_research_policy as adviser
from donghak_stock_vision.models import experience_distribution as policy
from donghak_stock_vision.models.adaptive_experience import GATE, binary, compact
from donghak_stock_vision.models.experiment import Candidate, estimator_bytes, fit_candidate
from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.signals.dataset import sample_weights
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import signal_confirmation_source as r17
from donghak_stock_vision.storage.adaptive_experience_fitting import rss_mib
from donghak_stock_vision.storage.adaptive_experience_report import spent
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.experience_replay import (
    clock,
    coordinator,
    eligible,
    released,
    sample,
)
from donghak_stock_vision.storage.experience_replay_journal import (
    DB,
    GENESIS,
    Journal,
    Prices,
    journal,
)
from donghak_stock_vision.storage.experience_replay_source import PRICES
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_checkpoint import verified_estimator
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.signal_confirmation import GROUPS, masked, rescore
from donghak_stock_vision.storage.signal_discovery_fit import reserve_client
from donghak_stock_vision.storage.signal_discovery_report import rows_for
from donghak_stock_vision.storage.tris_local_ai_provider import TrisLocalAIProvider

VERSION = "r18_distribution_aware_experience_v1"
PLAN = "distribution-study.json"
DESIGN: dict[str, Any] = dict(
    epochs={"1": ["2025-11-05", "2026-01-20", "2026-05-12"], "5": ["2026-01-20", "2026-05-12"]},
    fixed_tail="2026-05-12",
    prior_gates=GATE,
    horizon_anchors={"1": 20, "5": 15},
    minimum_new_anchors=2,
    minimum_new_rows=8,
    minimum_class=10,
    minimum_ess=14,
    mass_grid=[0, *policy.MASS_GRID],
    caps=policy.CAPS,
    static={k: list(v) for k, v in policy.STATIC.items()},
    next_candidates=list(policy.NEXT),
    control_mass=0.05,
    seed=42,
    label_bps=20,
    threshold=0.5,
    fits=24,
    gemma_calls=1,
    max_seconds=240,
    total_seconds=480,
    exposure="previously_exposed_r16_r17_development_only",
)


def checked(root: Path, pin: Path) -> tuple[dict[str, Any], str]:
    require(
        root.is_absolute()
        and root.resolve() == root
        and root.is_dir()
        and root.stat().st_mode & 0o077 == 0
        and not pin.is_relative_to(root),
        "r18_private_root",
    )
    identity = read_pin(pin)
    plan = pinned_document(root / PLAN, identity, 128 * 1024)
    require(plan["version"] == VERSION and plan["design"] == DESIGN, "r18_plan_contract")
    return plan, identity


def register(request: dict[str, Any], root: Path, pin: Path) -> dict[str, Any]:
    fields(request, "version r17_root r17_pin r17_head use_local_gemma")
    r17_root = Path(request["r17_root"])
    r17_pin = Path(request["r17_pin"])
    ancestor, parent_pin = r17.checked(r17_root, r17_pin)
    require(
        request["version"] == VERSION
        and type(request["use_local_gemma"]) is bool
        and all(
            p.is_absolute() and p.resolve() == p and not p.exists()
            for p in (root, pin, custody.head_path(pin))
        )
        and not pin.is_relative_to(root)
        and pin.parent.is_dir()
        and pin.parent.stat().st_mode & 0o077 == 0
        and all(
            not p.is_relative_to(owner)
            for p in (root, pin)
            for owner in (r17_root, Path(ancestor["request"]["r16_root"]))
        ),
        "r18_scope_isolation",
    )
    with journal(r17_root, parent_pin) as retained:
        custody.verify_receipt(r17_pin, retained)
        require(
            retained.head == request["r17_head"] and "result" in retained.get("summary"),
            "r18_r17_original_head",
        )
    with r17.origin(ancestor["request"]) as (original, old, _):
        require(
            not original["protected_final_test_read"]
            and not original["protected_q3_read"]
            and ancestor["exposure"] == "previously_exposed_older_owner_cross_validation"
            and all(
                d in original["days"]["evaluation"]
                for dates in DESIGN["epochs"].values()
                for d in dates
            ),
            "r18_development_scope",
        )
        settle = FrozenJSON.freeze(
            dict(
                version=VERSION,
                design=DESIGN,
                request=request,
                r17_pin=parent_pin,
                r16_origin=ancestor["request"],
                models=ancestor["models"],
                archive_sha=original["archive_sha"],
                source_pin=original["source_pin"],
                training_pin=old.get("training_cache")["ready"]["pin"],
                bound_at=clock(),
                code=provenance(),
                independent=False,
                performance_approved=False,
                protected_final_test_read=False,
                protected_q3_read=False,
            )
        )
    root.mkdir(mode=0o700)
    write_new(root / PLAN, settle.payload_json)
    write_new(pin, settle.identifier)
    write_new(custody.head_path(pin), GENESIS)
    return dict(plan=settle.identifier, bound_at=settle.to_dict()["bound_at"], design=DESIGN)


def training_bank(plan: dict[str, Any], original_root: Path) -> dict[int, list[Sample]]:
    bank = pinned_document(
        original_root / "feature-training.json", plan["training_pin"], 40 * 1024**2
    )
    result = {int(h): [Sample.from_dict(row) for row in rows] for h, rows in bank.items()}
    for h, rows in result.items():
        m = plan["models"][str(h)]
        require(
            len(rows) == m["training_rows"]
            and digest([digest(r.to_dict()) for r in rows]) == m["training_sample_sha"],
            "r18_training_population_pin",
        )
    return result


def experience(
    output: Journal,
    original: Journal,
    tickers: set[str],
    h: int,
    day: str,
    first: str,
) -> tuple[list[dict[str, Any]], list[Sample], list[str]]:
    # The original R16 journal supplies the initial matured prefix. Subsequent inputs must
    # have been predicted, sealed and resolved by this study before being used for training.
    source = []
    for row in rows_for(original, "evaluation", h):
        if row["input_day"] < first and row["ticker"] in tickers and row["available_day"] < day:
            source.append(row | dict(scores=row["scores"] | dict(fixed=row["scores"]["new_only"])))
    available = source + [
        r
        for r in output.get("experience").values()
        if r["ticker"] in tickers and r["available_day"] < day and r["released_day"] < day
    ]
    picked = eligible(available, day, h)
    retained = {r["prediction_id"] for r in source}
    rows = [
        sample(
            r["ticker"],
            r["input_day"],
            tuple(
                (original if r["prediction_id"] in retained else output).sealed_forecast(
                    r["prediction_id"]
                )["features"]
            ),
            r,
        )
        for r in picked
    ]
    require(
        len({(x.ticker, x.trading_date) for x in rows}) == len(rows)
        and all(r["available_day"] < day and r["target"] < day for r in picked),
        "r18_mature_unique_only",
    )
    return picked, rows, [r["evaluation_id"] for r in picked]


def cached_ref(
    prior: Journal,
    path: Path,
    model: dict[str, Any],
    day: str,
    h: int,
    mass: float,
    policy_name: str,
    ids: list[str],
) -> dict[str, Any] | None:
    if (h, day, policy_name) != (1, DESIGN["epochs"]["1"][0], "blend") or mass not in (0.05, 0.20):
        return None
    role = f"exp_{int(mass * 100):02}"
    recipe = prior.get("fit_started")[role]
    fit = prior.get("fit")[role]
    require(
        recipe["experience_ids"] == ids
        and recipe["base_sample_sha"] == model["training_sample_sha"]
        and recipe["candidate"] == model["candidate"]
        and recipe["groups"] == list(GROUPS)
        and recipe["experience_mass"] == mass
        and recipe["seed"] == 42,
        "r18_exact_r17_reuse_contract",
    )
    return dict(checkpoint=str(path / f"{role}.pkl"), sha=fit["sha"], cached=True, elapsed=0.0)


def model_at(model: dict[str, Any], ref: dict[str, Any]) -> Any:
    return verified_estimator(
        Path(ref["checkpoint"]),
        ref["sha"],
        "random_forest",
        model["versions"],
        feature_names=signal.NAMES,
    )


@contextmanager
def fit_lease(log: Journal, key: str, deadline: float, *, audit: bool) -> Iterator[Any]:
    ticket = f"{key}:{len(log.get('lease_requested'))}"
    began = time.monotonic()
    if audit:
        log.append("lease_requested", ticket, dict(at=clock()))
    granted = returned = False
    try:
        with reserve_client(deadline).reserve_compute_lease("dsv-r18-experience") as lease:
            granted = True
            if audit:
                log.append("lease_granted", ticket, dict(wait_seconds=time.monotonic() - began))
            yield lease
        returned = True
    finally:
        if audit:
            log.append(
                "lease_closed",
                ticket,
                dict(
                    granted=granted,
                    returned=returned,
                    elapsed=time.monotonic() - began,
                ),
            )


def fit(
    log: Journal,
    root: Path,
    model: dict[str, Any],
    key: str,
    mass: float,
    name: str,
    bank: list[Sample],
    recent: list[Sample],
    picked: list[dict[str, Any]],
    ids: list[str],
    cached: dict[str, Any] | None,
    deadline: float,
    *,
    audit_lease: bool = False,
) -> bool:
    if key in log.get("fit"):
        return True
    checkpoint = root / f"{key}.pkl"
    existing = log.get("checkpoint").get(key)
    if existing and checkpoint.exists():
        model_at(model, existing)
        log.append("fit", key, {k: v for k, v in existing.items() if k != "seal"})
        return True
    if key in log.get("attempt"):
        if key not in log.get("fit_rejected"):
            log.append("fit_rejected", key, dict(reason="unsealed_fit_interrupted"))
        return True
    if time.monotonic() + 12 >= deadline:
        return False
    try:
        rows, factors, profile = policy.weighted(bank, recent, picked, mass, name)
    except ValueError as error:
        if str(error) not in ("r18_infeasible_cap", "r18_infeasible_joint_caps"):
            raise
        if key not in log.get("fit_rejected"):
            log.append("fit_rejected", key, dict(reason=str(error)))
        return True
    if profile["ess"]["experience"] < DESIGN["minimum_ess"]:
        if key not in log.get("fit_rejected"):
            log.append("fit_rejected", key, dict(reason="r18_experience_ess"))
        return True
    input_pin = digest(sample_weights(rows, factors=factors))
    contract = digest(
        [
            model["model_id"],
            model["training_sample_sha"],
            model["candidate"],
            model["versions"],
            signal.VERSION,
            list(GROUPS),
            42,
            ids,
            input_pin,
        ]
    )
    recipes = log.get("recipe")
    if key not in recipes:
        log.append(
            "recipe",
            key,
            dict(
                key=key,
                policy=name,
                mass=mass,
                seed=42,
                base_sample=model["training_sample_sha"],
                experience_ids=ids,
                experience_factors=factors[len(bank) :],
                prior_factors_sha=digest(factors[: len(bank)]),
                input_weights_sha=input_pin,
                fit_contract=contract,
                weight_profile=profile,
                chronologically_mature=True,
                at=clock(),
            ),
        )
    require(log.get("recipe")[key]["fit_contract"] == contract, "r18_resumed_fit_recipe")
    same = next(
        (
            (trial, reference)
            for trial, reference in log.get("fit").items()
            if recipes[trial].get("fit_contract") == contract
        ),
        None,
    )
    if same is not None:
        trial, reference = same
        cached = {k: v for k, v in reference.items() if k != "seal"} | dict(
            cached=True,
            elapsed=0.0,
            reused_trial=trial,
        )
    if cached:
        model_at(model, cached)
        log.append("fit", key, cached)
        return True
    require(len(log.get("attempt")) < DESIGN["fits"], "r18_fit_budget")
    with fit_lease(log, key, deadline, audit=audit_lease) as lease:
        if min(lease.remaining_seconds(), deadline - time.monotonic()) < 8:
            return False
        log.append("attempt", key, dict(at=clock()))
        begins = time.monotonic()
        estimator = fit_candidate(
            Candidate(**model["candidate"]),
            masked(rows, GROUPS),
            feature_names=list(signal.NAMES),
            weight_factors=factors,
        )
        elapsed = time.monotonic() - begins
        require(lease.remaining_seconds() > 0 and time.monotonic() < deadline, "r18_lease_elapsed")
        body = estimator_bytes(estimator)
        ref = dict(
            checkpoint=str(checkpoint),
            sha=hashlib.sha256(body).hexdigest(),
            cached=False,
            elapsed=elapsed,
        )
        log.append("checkpoint", key, ref)
        with os.fdopen(
            os.open(checkpoint, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600), "wb"
        ) as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        log.append("fit", key, ref)
    return True


def choose(
    log: Journal,
    original: dict[str, Any],
    data: dict[str, Any],
    h: int,
    day: str,
    before: list[dict[str, Any]],
    key: str,
    deadline: float,
) -> dict[str, Any]:
    fallback = dict(id="combined_025", mass=0.025, policy="combined")
    previous = binary(before, "control", "distribution", "fixed")
    union = {k: compact(previous, k) for k in ("control", "distribution", "fixed")}
    old, adapted = union["control"], union["distribution"]
    if (
        previous
        and adapted["fpr"] is not None
        and old["fpr"] is not None
        and adapted["pr_auc_ap"] is not None
        and old["pr_auc_ap"] is not None
    ):
        if adapted["fpr"] > old["fpr"] or adapted["pr_auc_ap"] < old["pr_auc_ap"] - 0.01:
            fallback = dict(id="date_cap_01", mass=0.01, policy="date_cap")
    diagnosis = log.get("diagnostic")[key]
    selection: dict[str, Any] = dict(
        **fallback, route="rule", earlier_matured=len(previous), comparison=union, cutoff=day
    )
    if not data["request"]["use_local_gemma"] or (h, day) != (1, DESIGN["epochs"]["1"][1]):
        return selection
    if key in log.get("gemma"):
        result = log.get("gemma")[key]
        return selection | (
            result["candidate"] | dict(route="gemma") if result["status"] == "accepted" else {}
        )
    if time.monotonic() + 85 >= deadline:
        return selection | dict(gemma="insufficient_supervised_time")
    if key in log.get("gemma_started"):
        log.append("gemma", key, dict(status="interrupted"))
        return selection
    config = ModelConfig(**original["request"]["gemma"])
    require(
        config.provider_id == "ollama"
        and config.model_id == "gemma4:e2b"
        and config.timeout <= 60
        and len(log.get("gemma_started")) < DESIGN["gemma_calls"],
        "r18_gemma_local_budget",
    )
    refs = [
        dict(
            experience_id=diagnosis["seal"],
            prior_anchor_count=diagnosis["anchors"],
            concentration=diagnosis["concentration"],
            shift={n: v["smd"] for n, v in diagnosis["distribution"]["features"].items()},
            prior_round={
                k: {m: v[m] for m in ("n", "pr_auc_ap", "fpr", "balanced_accuracy")}
                for k, v in union.items()
            },
        )
    ]
    prompt, schema = adviser.prompt([], refs, h, catalog=policy.NEXT)
    log.append("gemma_started", key, dict(prompt_sha=digest(prompt), at=clock()))
    provider = TrisLocalAIProvider(config, coordinator())
    began = time.monotonic()
    try:
        raw = provider.generate(prompt, schema)
        require(provider.inference_completed, "r18_gemma_unverified")
        candidate, why = adviser.choose(raw, [], refs, catalog=policy.NEXT)
        result = dict(status="accepted", candidate=candidate, **why)
        selection.update(candidate, route="gemma")
    except (ValueError, OSError) as error:
        result = dict(status="rejected", reason=type(error).__name__)
    finally:
        provider.close()
    log.append(
        "gemma",
        key,
        result | dict(wall_seconds=time.monotonic() - began, metadata=provider.metadata),
    )
    return selection


def update(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    original: dict[str, Any],
    old: Journal,
    retained: Journal,
    bank: list[Sample],
    h: int,
    day: str,
    deadline: float,
) -> bool:
    key = f"h{h}-{day}"
    if key in log.get("epoch"):
        return True
    earlier = [
        r for r in log.get("experience").values() if r["horizon"] == h and r["released_day"] < day
    ]
    first = DESIGN["epochs"][str(h)][0]
    picked, recent, ids = experience(log, old, set(original["adapted_tickers"]), h, day, first)
    anchors = len({r["entry"] for r in picked})
    epochs = [
        m
        for m in log.get("epoch").values()
        if m["horizon"] == h and m["status"] == "updated" and m["models"]
    ]
    latest = epochs[-1] if epochs else None
    new_rows = [
        r for r in picked if latest is None or r["evaluation_id"] not in latest["experience_ids"]
    ]
    if (
        anchors < DESIGN["horizon_anchors"][str(h)]
        or min(Counter(r["label"] for r in picked)[c] for c in (0, 1)) < DESIGN["minimum_class"]
        or len(new_rows) < DESIGN["minimum_new_rows"]
        or len({r["entry"] for r in new_rows}) < DESIGN["minimum_new_anchors"]
    ):
        log.append(
            "epoch",
            key,
            dict(
                horizon=h,
                day=day,
                models=latest["models"] if latest else {},
                status="retained_insufficient_new_maturity",
                experience_ids=ids,
            ),
        )
        return True
    if key not in log.get("diagnostic"):
        labels = Counter(str(r["label"]) for r in picked)
        log.append(
            "diagnostic",
            key,
            dict(
                anchors=anchors,
                experience_rows=len(picked),
                new_rows=len(new_rows),
                new_anchors=len({r["entry"] for r in new_rows}),
                classes=dict(labels),
                prior_classes=dict(Counter(str(r.label) for r in bank)),
                fit_errors=dict(
                    Counter(
                        ("missed_up" if r["label"] == 1 else "false_up")
                        if int(r["scores"]["fixed"] >= 0.5) != r["label"]
                        else "correct"
                        for r in picked
                    )
                ),
                prior_pair_states=dict(
                    Counter(
                        r["status"]
                        if r["label"] is None
                        else str(
                            (
                                int(r["scores"]["fixed"] >= 0.5) == r["label"],
                                int(r["scores"]["distribution"] >= 0.5) == r["label"],
                            )
                        )
                        for r in earlier
                    )
                ),
                concentration={k: dict(Counter(v)) for k, v in policy.dimensions(recent).items()},
                distribution=policy.distribution(bank, recent),
            ),
        )
    jobs = {"control": (0.05, "blend")}
    if h == 1 and day == first:
        jobs.update({f"mass_{m:g}": (m, "blend") for m in policy.MASS_GRID if m != 0.05})
        jobs.update(policy.STATIC)
        jobs["distribution"] = jobs.pop("combined")
    elif day == first:
        jobs["distribution"] = (0.025, "combined")
    else:
        if key not in log.get("selection"):
            log.append(
                "selection", key, choose(log, original, plan, h, day, earlier, key, deadline)
            )
        selected = log.get("selection")[key]
        jobs["distribution"] = (selected["mass"], selected["policy"])
    references = {}
    m = plan["models"][str(h)]
    for role, (mass, name) in jobs.items():
        trial = f"{key}-{role}"
        cached = cached_ref(retained, Path(plan["request"]["r17_root"]), m, day, h, mass, name, ids)
        if not fit(log, root, m, trial, mass, name, bank, recent, picked, ids, cached, deadline):
            return False
        if trial in log.get("fit"):
            references[role] = log.get("fit")[trial]
    log.append(
        "epoch",
        key,
        dict(
            horizon=h,
            day=day,
            models=references,
            experience_ids=ids,
            status="updated",
            anchors=anchors,
        ),
    )
    return True


def timeline(
    log: Journal,
    root: Path,
    plan: dict[str, Any],
    original: dict[str, Any],
    old: Journal,
    previous: Journal,
    prices: Prices,
    bank: dict[int, list[Sample]],
    deadline: float,
) -> None:
    source_rows: defaultdict[tuple[int, str], list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for k, v in old.get("forecast").items():
        if v["stage"] == "evaluation":
            source_rows[v["horizon"], v["input_day"]].append((k, v))
    pending: defaultdict[str, list[str]] = defaultdict(list)
    for k, v in log.get("forecast").items():
        if k not in log.get("experience"):
            pending[v["available_day"]].append(k)
    models: dict[str, Any] = {}
    for day in original["days"]["evaluation"]:
        if day < DESIGN["epochs"]["1"][0] or day in log.get("step"):
            continue
        if time.monotonic() >= deadline:
            return
        require(rss_mib() < 850, "r18_process_memory")
        for k in pending[day]:
            if k not in log.get("experience"):
                released(log, prices, k, day, detailed=True)
                original_key = log.sealed_forecast(k)["original_prediction"]
                verify = old.get("experience")[original_key]
                actual = log.get("experience")[k]
                require(
                    all(
                        actual[x] == verify[x]
                        for x in ("label", "entry_close", "target_close", "status")
                    ),
                    "r18_actual_price_replay",
                )
        for h in (1, 5):
            starts = DESIGN["epochs"][str(h)]
            if day < starts[0]:
                continue
            if day in starts and not update(
                log, root, plan, original, old, previous, bank[h], h, day, deadline
            ):
                return
            epoch = log.get("epoch")[f"h{h}-{max(d for d in starts if d <= day)}"]
            candidates = epoch["models"]
            pairs = source_rows[h, day]
            m = plan["models"][str(h)]
            old_scores = [v for _, v in pairs]
            score_map = {}
            for name, ref in candidates.items():
                if ref["sha"] not in models:
                    models[ref["sha"]] = model_at(m, ref)
                score_map[name] = rescore(old_scores, models[ref["sha"]], m["candidate"])
            for index, (original_id, v) in enumerate(pairs):
                key = digest([log.plan, original_id])
                if key in log.get("forecast"):
                    continue
                model_refs = {name: ref["sha"] for name, ref in candidates.items()}
                scores = dict(
                    rf=v["scores"]["rf"],
                    fixed=v["scores"]["new_only"],
                    prior=original["model_refs"][str(h)]["baseline"],
                    always_up=1.0,
                    always_down=0.0,
                )
                scores.update({n: p[index] for n, p in score_map.items()})
                scores.setdefault("control", scores["fixed"])
                scores.setdefault("distribution", scores["fixed"])
                forecast = {
                    k: v[k]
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
                require(
                    v["source_pin"] == plan["source_pin"]
                    and v["feature_version"] == signal.VERSION,
                    "r18_price_or_feature_owner",
                )
                log.append(
                    "forecast",
                    key,
                    forecast
                    | dict(
                        scores=scores,
                        models=model_refs,
                        epoch=epoch["day"],
                        original_prediction=original_id,
                        at=clock(),
                    ),
                )
                pending[v["available_day"]].append(key)
        log.append("step", day, dict(at=clock()))
    require(len(log.get("forecast")) == len(log.get("experience")), "r18_unresolved_replay")
    prices.verify()
    log.append("complete", "timeline", dict(at=clock()))


def run(root: Path, pin: Path, seconds: int) -> dict[str, Any]:
    from tris_local_ai.request_queue import LocalAIError

    plan, identity = checked(root, pin)
    code = provenance()
    require(
        code["implementation_hash"] == plan["code"]["implementation_hash"]
        and code["versions"] == plan["code"]["versions"],
        "r18_execution_bundle_changed",
    )
    require(5 <= seconds <= DESIGN["max_seconds"], "r18_supervised_invocation")
    reason = resource_reason(root, probe())
    require(reason is None, reason or "r18_resource_guard")
    start = time.monotonic()
    old_pin = Path(plan["request"]["r17_pin"])
    with (
        lock(root, ".distribution.lock"),
        lock(root.parent, ".autonomous-heavy-work.lock"),
        journal(root, identity, write=True) as output,
        journal(Path(plan["request"]["r17_root"]), plan["r17_pin"]) as previous,
        r17.origin(plan["r16_origin"]) as (original, old, original_root),
    ):
        custody.verify_receipt(pin, output)
        custody.verify_receipt(old_pin, previous)
        require(previous.head == plan["request"]["r17_head"], "r18_retained_head_changed")
        if not output.get("complete"):
            budget = min(seconds, int(DESIGN["total_seconds"] - spent(output)))
            require(budget >= 5, "r18_total_budget")
            slot = str(len(output.get("invocation_started")))
            output.append("invocation_started", slot, dict(at=clock(), seconds=budget))
            try:
                prices = Prices(original_root / PRICES, plan["archive_sha"])
                timeline(
                    output,
                    root,
                    plan,
                    original,
                    old,
                    previous,
                    prices,
                    training_bank(plan, original_root),
                    start + budget,
                )
            except LocalAIError as error:
                output.append("pause", slot, dict(reason=type(error).__name__))
            finally:
                output.append(
                    "invocation_done",
                    slot,
                    dict(at=clock(), seconds=time.monotonic() - start, peak_rss_mib=rss_mib()),
                )
                custody.publish_receipt(pin, output)
        return status(output)


def status(log: Journal) -> dict[str, Any]:
    return dict(
        plan=log.plan,
        head=log.head,
        complete=bool(log.get("complete")),
        fitted=sum(not r["cached"] for r in log.get("fit").values()),
        fit_attempts=len(log.get("attempt")),
        fit_seconds=sum(r["elapsed"] for r in log.get("fit").values()),
        retained=sum(r["cached"] for r in log.get("fit").values()),
        historical_forecasts=len(log.get("forecast")),
        historical_outcomes=len(log.get("experience")),
        gemma=log.get("gemma"),
        seconds=spent(log),
        runs=log.get("invocation_done"),
        epochs=log.get("epoch"),
        rejected=log.get("fit_rejected"),
        pauses=log.get("pause"),
    )


def report(root: Path, pin: Path) -> dict[str, Any]:
    from donghak_stock_vision.storage.distribution_experience_report import summarize

    plan, identity = checked(root, pin)
    if not (root / DB).exists():
        require(read_pin(custody.head_path(pin)) == GENESIS, "r18_missing_journal")
        return dict(plan=identity, complete=False)
    with journal(root, identity) as log:
        custody.verify_receipt(pin, log)
        return status(log) | summarize(log, plan)
