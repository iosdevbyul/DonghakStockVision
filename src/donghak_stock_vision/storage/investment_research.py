"""Bounded R22/R23 research over previously authorized forecast and price owners."""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from time import monotonic
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.score_portfolio import SCENARIOS, backtest
from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.investment_research import PUBLICATION_MAX_BYTES, PUBLICATION_VERSION
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.models import adaptive_research_policy as advice
from donghak_stock_vision.models.investment_evidence import BANDS, describe
from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import (
    continuous_research,
    distribution_experience,
    predictive_research,
    signal_confirmation_source,
    signal_discovery_source,
)
from donghak_stock_vision.storage.adaptive_experience_fitting import rss_mib
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.experience_replay import clock, coordinator
from donghak_stock_vision.storage.experience_replay_journal import GENESIS, Journal, Prices, journal
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_resources import lock, probe, resource_reason
from donghak_stock_vision.storage.signal_discovery_fit import reserve_client
from donghak_stock_vision.storage.tris_local_ai_provider import TrisLocalAIProvider

VERSION = "r22_r23_investment_research_v1"
PLAN = "investment-plan.json"
OWNERS = ("r3", "r16", "r17", "r18", "r19")
ROLES = {
    "r16": ("rf", "new_only", "prior", "always_up", "always_down"),
    "r17": ("rf", "fixed", "prior", "always_up", "always_down"),
    "r18": ("rf", "fixed", "control", "distribution"),
    "r19": ("rf", "fixed", "control", "general"),
}
CATALOG = (
    dict(id="risk_regime", action="backtest", hypothesis="stable_folds"),
    dict(id="stress_cost", action="backtest", hypothesis="stable_folds"),
    dict(id="concentrated_scores", action="ranking_backtest", hypothesis="stable_folds"),
    dict(id="calibrate", action="calibration", hypothesis="stable_folds"),
)
BUDGET = dict(seconds=1800, backtests=32, fits=1, gemma=1, policy_slots=2)
ROUTES = {
    "r16": signal_discovery_source.load,
    "r17": signal_confirmation_source.checked,
    "r18": distribution_experience.checked,
    "r19": continuous_research.checked,
}
BASE_ARMS = (
    ("cash", "fixed", "base"),
    ("equal", "fixed", "base"),
    ("direction", "rf", "base"),
    ("direction", "fixed", "base"),
    ("top", "fixed", "gross"),
    ("top", "fixed", "base"),
    ("direction", "fixed", "gross"),
)


def _ref(item: dict[str, Any]) -> tuple[Path, Path]:
    d = fields(item, "root pin")
    return Path(d["root"]), Path(d["pin"])


def register(request: dict[str, Any], root: Path, pin: Path) -> dict[str, Any]:
    request = fields(request, "owners gemma")
    references = fields(request["owners"], " ".join(OWNERS))
    require(type(request["gemma"]) is bool, "r23_gemma_switch")
    parents = {}
    for name, owner in references.items():
        source, source_pin = _ref(owner)
        require(
            not root.is_relative_to(source) and not pin.is_relative_to(source),
            "r23_output_overlaps_reference",
        )
        if name == "r3":
            identity = read_pin(source_pin)
            predictive_research._plan(source, identity)
            parents[name] = dict(plan_pin=identity)
            continue
        _, identity = ROUTES[name](source, source_pin)
        with journal(source, identity) as original:
            custody.verify_receipt(source_pin, original)
            parents[name] = dict(plan_pin=identity, head=original.head)
    require(
        all(p.is_absolute() and p == p.resolve() and not p.exists() for p in (root, pin))
        and pin.parent.is_dir()
        and not pin.is_relative_to(root),
        "r23_disjoint_private_output",
    )
    plan = FrozenJSON.freeze(
        dict(
            version=VERSION,
            created_at=clock(),
            owners=references,
            parents=parents,
            gemma=request["gemma"],
            scope="previously_exposed_historical_research",
            prospective_training_eligible=False,
            budgets=BUDGET,
            actions=list(CATALOG),
            bands=list(BANDS),
            fees=SCENARIOS,
            baseline=BASE_ARMS,
            execution_authorized=False,
            promotion_authorized=False,
        )
    )
    root.mkdir(mode=0o700)
    write_new(root / PLAN, plan.payload_json)
    write_new(pin, plan.identifier)
    write_new(custody.head_path(pin), GENESIS)
    with journal(root, plan.identifier, write=True):
        pass
    return dict(plan_pin=plan.identifier, state="REGISTERED")


def _plan(root: Path, pin: Path) -> tuple[dict[str, Any], str]:
    identity = read_pin(pin)
    value = pinned_document(root / PLAN, identity, 128 * 1024)
    require(
        value["version"] == VERSION
        and value["budgets"] == BUDGET
        and value["actions"] == list(CATALOG)
        and value["bands"] == list(BANDS)
        and value["fees"] == {k: list(v) for k, v in SCENARIOS.items()}
        and value["baseline"] == [list(v) for v in BASE_ARMS]
        and not value["execution_authorized"]
        and not value["prospective_training_eligible"]
        and not pin.is_relative_to(root),
        "r23_plan_binding",
    )
    return value, identity


@contextmanager
def _source(
    plan: dict[str, Any], name: str
) -> Iterator[tuple[dict[str, Any], Journal, Path, Path]]:
    root, pin = _ref(plan["owners"][name])
    original, identity = ROUTES[name](root, pin)
    with journal(root, identity) as records:
        custody.verify_receipt(pin, records)
        require(
            plan["parents"][name] == dict(plan_pin=identity, head=records.head),
            "r23_parent_changed",
        )
        yield original, records, root, pin


def _rows(log: Journal, horizon: int, stage: str | None = None) -> list[dict[str, Any]]:
    output = []
    forecasts = log.get("forecast")
    outcomes = log.get("experience")
    for key, forecast in forecasts.items():
        if forecast["horizon"] != horizon or (stage and forecast.get("stage") != stage):
            continue
        forecast = log.sealed_forecast(key)
        outcome = outcomes.get(key)
        require(
            outcome is not None
            and outcome["forecast_seal"] == forecast["seal"]
            and outcome["scores"] == forecast["scores"]
            and forecast["input_day"]
            < forecast["entry"]
            < forecast["target"]
            < forecast["available_day"],
            "r22_sealed_outcome_binding",
        )
        assert outcome is not None
        output.append(
            {
                k: forecast[k]
                for k in (
                    "ticker",
                    "horizon",
                    "input_day",
                    "entry",
                    "target",
                    "scores",
                    "regimes",
                    "models",
                )
            }
            | dict(
                actual_return=outcome["actual_return"],
                label=outcome["label"],
                entry_close=outcome["entry_close"],
                target_close=outcome["target_close"],
            )
        )
    return output


def _legacy(plan: dict[str, Any]) -> dict[str, Any]:
    root, pin = _ref(plan["owners"]["r3"])
    identity = read_pin(pin)
    require(identity == plan["parents"]["r3"]["plan_pin"], "r23_r3_pin")
    study = predictive_research.report(root, identity).to_dict()
    results = {}
    for item in study["result"]["evaluations"]:
        rows = [
            dict(
                input_day=r["input_date"],
                ticker=r["ticker"],
                entry=r["reference_date"],
                target=r["target_date"],
                scores=r["scores"],
                label=r["label"],
                actual_return=r["actual_return"],
                regimes=r["regimes"],
            )
            for r in item["rows"]
        ]
        outcomes = ["legacy_control", "challenger", "training_prior"]
        results[f"{item['cohort']}-h{item['horizon']}"] = dict(
            source=study["result_id"],
            portfolio_status="blocked_ex_post_binary_population",
            forecast_ids=item["trials"],
            rows=len(rows),
            models={arm: describe(rows, arm) for arm in outcomes},
        )
    return results


def _model_identity(value: Any) -> str:
    return str(value.get("model_id", value.get("id"))) if isinstance(value, dict) else str(value)


def _panels(plan: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    panels: dict[str, Any] = {}
    ranking: dict[str, Any] = {}
    r16: dict[str, Any] = {}
    for name in ROLES:
        with _source(plan, name) as (evidence, records, root, pin):
            histories = (1,) if name == "r19" else (1, 5)
            for h in histories:
                rows = _rows(records, h, "evaluation" if name == "r16" else None)
                models = ROLES[name]
                ranking[f"{name}-h{h}"] = dict(
                    rows=len(rows),
                    model_ids={
                        m: sorted(
                            {_model_identity(r["models"][m]) for r in rows if m in r["models"]}
                        )
                        for m in models
                    },
                    models={m: describe(rows, m) for m in models},
                    head=records.head,
                )
                panels[f"{name}-h{h}"] = dict(rows=rows, owner=records.head)
            if name == "r16":
                r16 = dict(root=root, plan=evidence)
                panels["calibration"] = dict(
                    rows=_rows(records, 1, "selection"),
                    owner=records.head,
                    gemma=evidence["request"]["gemma"],
                )
            if name == "r17":
                retained = pinned_document(
                    root / "earlier-prices/plan.json",
                    read_pin(pin.with_name("earlier-prices.pin")),
                    65536,
                )
                require(retained["owner"] == records.plan, "r22_r17_price_binding")
                marks = _marks(
                    Prices(root / "earlier-prices/source.sqlite3", retained["archive_sha"]),
                    evidence["days"],
                    evidence["tickers"],
                )
                for h in histories:
                    panels[f"r17-h{h}"].update(bars=marks, sessions=evidence["days"])
    days = r16["plan"]["days"]["evaluation"]
    marks = _marks(
        Prices(r16["root"] / "source.sqlite3", r16["plan"]["archive_sha"]),
        days,
        r16["plan"]["tickers"]["evaluation"],
    )
    for key in ("r16-h1", "r16-h5", "r18-h1", "r18-h5", "r19-h1"):
        panels[key].update(bars=marks, sessions=days)
    for panel_key, panel in panels.items():
        if panel_key == "calibration":
            continue
        for row in panel["rows"]:
            if row["actual_return"] is None:
                continue
            entry = panel["bars"].get((row["entry"], row["ticker"]))
            target = panel["bars"].get((row["target"], row["ticker"]))
            require(
                entry is not None
                and target is not None
                and entry.close == row["entry_close"]
                and target.close == row["target_close"],
                "r22_retained_price_binding",
            )
    return panels, ranking


def _marks(prices: Prices, days: list[str], tickers: list[str]) -> dict[tuple[str, str], DailyBar]:
    result = {
        (day, ticker): bar for day in days for ticker, bar in prices.session(day, tickers).items()
    }
    require(
        all(b.provider == "krx" and b.adjustment == "unadjusted" for b in result.values()),
        "r22_official_price_basis",
    )
    prices.verify()
    return result


def _one(
    log: Journal,
    root: Path,
    panel: dict[str, Any],
    name: str,
    arm: str,
    model: str,
    scenario: str,
    deadline: float,
) -> dict[str, Any]:
    key = digest([log.plan, panel["owner"], name, arm, model, scenario])
    cached = log.get("backtest").get(key)
    if cached is not None:
        retained = pinned_document(root / f"{key}.json", cached["detail_pin"], 4 * 1024**2)
        require(retained["scope"] == name, "r23_cached_backtest_scope")
        return cached
    require(
        monotonic() < deadline and len(log.get("backtest")) < BUDGET["backtests"],
        "r23_backtest_budget",
    )
    began = monotonic()
    result = backtest(
        panel["rows"], panel["bars"], panel["sessions"], panel["owner"], arm, model, scenario
    )
    detail = FrozenJSON.freeze(dict(scope=name, **result))
    artifact = root / f"{key}.json"
    if artifact.exists():
        require(FrozenJSON(artifact.read_text()) == detail, "r23_orphan_backtest_artifact_mismatch")
    else:
        write_new(artifact, detail.payload_json)
    stats = {k: v for k, v in result.items() if k not in ("curve", "blocks", "trades")}
    log.append(
        "backtest",
        key,
        dict(scope=name, detail_pin=detail.identifier, result=stats, seconds=monotonic() - began),
    )
    return log.get("backtest")[key]


def _baseline(log: Journal, root: Path, panels: dict[str, Any], deadline: float) -> None:
    if log.get("baseline"):
        return
    recorded: list[dict[str, Any]] = []
    for scope, calls in (
        ("r17-h1", BASE_ARMS),
        ("r17-h5", BASE_ARMS),
        ("r18-h1", tuple(("direction", m, "base") for m in ("fixed", "control", "distribution"))),
        ("r18-h5", tuple(("direction", m, "base") for m in ("fixed", "control", "distribution"))),
        ("r19-h1", (("direction", "general", "base"), ("direction", "control", "base"))),
    ):
        recorded.extend(_one(log, root, panels[scope], scope, *item, deadline) for item in calls)
    r = {
        (b["result"]["arm"], b["result"]["scenario"]): b["result"]
        for b in recorded
        if b["scope"] == "r17-h1" and b["result"]["model"] == "fixed"
    }
    gross, net = r["top", "gross"]["cumulative"], r["top", "base"]["cumulative"]
    log.append(
        "baseline",
        "economic",
        dict(
            input_ids=[b["detail_pin"] for b in recorded],
            gross_top=gross,
            net_top=net,
            top_cost_drag=gross - net if gross is not None and net is not None else None,
            top_turnover=r["top", "base"]["turnover"],
            evidence_role="exposed_research",
        ),
    )


def _calibrate(log: Journal, root: Path, panels: dict[str, Any], deadline: float) -> dict[str, Any]:
    import numpy as np
    from sklearn.linear_model import LogisticRegression

    path = root / "calibration.json"
    previous = log.get("fit").get("calibration")
    if previous is None:
        require(
            not log.get("fit_started"), "r23_interrupted_fit_requires_review_no_automatic_repeat"
        )
        train = [r for r in panels["calibration"]["rows"] if r["label"] is not None]
        test = panels["r16-h1"]["rows"]
        require(
            max(r["target"] for r in train) < min(r["input_day"] for r in test)
            and {r["label"] for r in train} == {0, 1},
            "r23_calibration_split",
        )
        with reserve_client(deadline).reserve_compute_lease("dsv-r23-calibration") as lease:
            require(
                min(lease.remaining_seconds(), deadline - monotonic()) > 8, "r23_compute_budget"
            )
            began = monotonic()
            log.append(
                "fit_started",
                "calibration",
                dict(
                    input_pin=digest(train),
                    rows=len(train),
                    first=min(r["input_day"] for r in train),
                    last=max(r["target"] for r in train),
                ),
            )
            X = np.array([r["scores"]["new_only"] for r in train]).reshape(-1, 1)
            estimator = LogisticRegression(C=1.0, solver="lbfgs", random_state=42)
            estimator.fit(X, [r["label"] for r in train])
            checkpoint = FrozenJSON.freeze(
                dict(slope=float(estimator.coef_[0, 0]), intercept=float(estimator.intercept_[0]))
            )
            write_new(path, checkpoint.payload_json)
            log.append(
                "fit",
                "calibration",
                dict(
                    checkpoint=checkpoint.identifier,
                    seconds=monotonic() - began,
                    lease_confirmed=True,
                ),
            )
    fit = pinned_document(path, log.get("fit")["calibration"]["checkpoint"], 8192)
    from donghak_stock_vision.models.linear import sigmoid

    test = panels["r16-h1"]["rows"]
    rows = [
        r
        | dict(
            scores=r["scores"]
            | dict(calibrated=sigmoid(fit["intercept"] + fit["slope"] * r["scores"]["new_only"]))
        )
        for r in test
    ]
    scoped = panels["r16-h1"] | dict(rows=rows, owner=digest([panels["r16-h1"]["owner"], fit]))
    run = _one(log, root, scoped, "r16-h1-calibrated", "direction", "calibrated", "base", deadline)
    return dict(
        raw=describe(test, "new_only")["metrics"],
        calibrated=describe(rows, "calibrated")["metrics"],
        strategy=run["result"],
        evidence_id=run["detail_pin"],
    )


def _advisory(
    log: Journal,
    panels: dict[str, Any],
    deadline: float,
    options: tuple[dict[str, Any], ...],
    evidence: dict[str, Any],
) -> str | None:
    if "candidate" in log.get("gemma"):
        return log.get("gemma")["candidate"].get("selected")
    if log.get("gemma_started") or deadline - monotonic() < 75:
        return None
    start = monotonic()
    config = ModelConfig(**panels["calibration"]["gemma"])
    require(
        config.model_id == "gemma4:e2b" and config.provider_id == "ollama" and config.timeout <= 60,
        "r23_gemma_local_contract",
    )
    refs = [
        dict(
            experience_id=evidence["seal"],
            observations={
                k: evidence[k] for k in ("gross_top", "net_top", "top_cost_drag", "top_turnover")
            },
        )
    ]
    prompt, schema = advice.prompt([], refs, 1, catalog=options)
    log.append("gemma_started", "candidate", dict(prompt_sha=digest(prompt), at=clock()))
    provider = TrisLocalAIProvider(config, coordinator())
    try:
        raw = provider.generate(prompt, schema)
        require(provider.inference_completed, "r23_gemma_unverified")
        action, why = advice.choose(raw, [], refs, catalog=options)
        result = dict(status="accepted", selected=action["id"], **why)
    except (OSError, ValueError) as error:
        result = dict(status="rejected", reason=type(error).__name__)
    finally:
        provider.close()
    log.append(
        "gemma", "candidate", dict(result, seconds=monotonic() - start, metadata=provider.metadata)
    )
    return result.get("selected")


def _cycle(
    log: Journal,
    plan: dict[str, Any],
    root: Path,
    panels: dict[str, Any],
    policy: str,
    index: int,
    deadline: float,
) -> None:
    key = f"{policy}-{index}"
    if key in log.get("cycle"):
        return
    base = log.get("baseline")["economic"]
    parent = log.get("cycle").get(f"{policy}-0")
    fixed = ("risk_regime", "calibrate")[index]
    action, cause = fixed, "fixed_control_order"
    origin = base["seal"]
    if policy == "adaptive":
        if index == 0:
            drag = base["top_cost_drag"]
            action = "stress_cost" if drag is not None and drag > 0.002 else "risk_regime"
            cause = "observed_cost_drag" if action == "stress_cost" else "review_regime_exposure"
            if plan["gemma"]:
                proposal = _advisory(log, panels, deadline, CATALOG[:2], base)
                if proposal is not None:
                    action, cause = proposal, "validated_gemma_hypothesis"
        elif parent is not None:
            origin = parent["seal"]
            risk = parent["result"].get("drawdown")
            cumulative = parent["result"].get("cumulative")
            if cumulative is None or cumulative < 0 or (risk is not None and risk > 0.05):
                action, cause = "concentrated_scores", "observed_loss_or_risk"
            else:
                action, cause = "calibrate", "observed_stability_check_calibration"
    available = {a["id"] for a in CATALOG}
    require(
        action in available and index < BUDGET["policy_slots"] and monotonic() < deadline,
        "r23_frozen_dispatch_budget",
    )
    if key not in log.get("proposal"):
        log.append(
            "proposal",
            key,
            dict(
                action=action,
                cause=cause,
                source_id=origin,
                no_feedback_action=fixed,
                checkpoint_reuse=True,
                actual_data_role="exposed_historical",
                scope="r16-h1" if action == "calibrate" else "r17-h1",
            ),
        )
    retained = log.get("proposal")[key]
    action = retained["action"]
    result = _action(log, root, panels, action, deadline)
    log.append(
        "cycle",
        key,
        dict(
            action=action,
            proposal_id=retained["seal"],
            source_id=retained["source_id"],
            feedback_changed_choice=retained["no_feedback_action"] != action,
            result=result,
        ),
    )


def _action(
    log: Journal, root: Path, panels: dict[str, Any], action: str, deadline: float
) -> dict[str, Any]:
    if action == "calibrate":
        return _calibrate(log, root, panels, deadline)
    arm, scenario = {
        "risk_regime": ("regime", "base"),
        "stress_cost": ("top", "conservative"),
        "concentrated_scores": ("weighted_tilt", "base"),
        "capped_scores": ("weighted", "base"),
    }[action]
    back = _one(log, root, panels["r17-h1"], "r17-h1", arm, "fixed", scenario, deadline)
    return dict(back["result"], evidence_id=back["detail_pin"])


def _sensitivity(log: Journal, root: Path, panels: dict[str, Any], deadline: float) -> None:
    actions = ["stress_cost", "weighted_tilt"]
    retained_actions = ["stress_cost", "concentrated_scores"]
    if not log.get("sensitivity_plan"):
        log.append(
            "sensitivity_plan",
            "r17-h1",
            dict(
                actions=actions,
                scope="r17-h1",
                prior_result=log.get("complete")["fixed"]["seal"],
                role="exposed_historical_sensitivity",
                registered_at=clock(),
            ),
        )
    design = log.get("sensitivity_plan")["r17-h1"]
    require(design["actions"] in (actions, retained_actions), "r23_sensitivity_contract")
    for action in design["actions"]:
        if action not in log.get("sensitivity"):
            executed = {
                "concentrated_scores": "capped_scores",
                "weighted_tilt": "concentrated_scores",
            }.get(action, action)
            result = _action(log, root, panels, executed, deadline)
            log.append("sensitivity", action, dict(plan_id=design["seal"], result=result))
    if design["actions"] == actions:
        return
    if "weighted_tilt" not in log.get("sensitivity_plan"):
        log.append(
            "sensitivity_plan",
            "weighted_tilt",
            dict(
                parent=design["seal"],
                allocation=["0.25", "0.125"],
                prior=log.get("sensitivity")["concentrated_scores"]["seal"],
                registered_at=clock(),
                role="exposed_historical_allocation_diagnostic",
            ),
        )
    tilt = log.get("sensitivity_plan")["weighted_tilt"]
    require(tilt["allocation"] == ["0.25", "0.125"], "r23_weighted_tilt_contract")
    if "weighted_tilt" not in log.get("sensitivity"):
        result = _action(log, root, panels, "concentrated_scores", deadline)
        log.append("sensitivity", "weighted_tilt", dict(plan_id=tilt["seal"], result=result))


def run(
    root: Path, pin: Path, seconds: int, pause_after: int | None, *, sensitivity: bool = False
) -> dict[str, Any]:
    require(
        1 <= seconds <= BUDGET["seconds"]
        and (pause_after is None or (not sensitivity and 1 <= pause_after <= 4)),
        "r23_supervision_budget",
    )
    plan, identity = _plan(root, pin)
    began = monotonic()
    with lock(root, ".r23-run.lock"), journal(root, identity, write=True) as log:
        custody.verify_receipt(pin, log)
        complete = bool(log.get("complete"))
        require(not sensitivity or complete, "r23_primary_policy_comparison_required")
        if complete and (not sensitivity or "weighted_tilt" in log.get("sensitivity")):
            return _view(log, plan)
        unfinished = log.get("invocation_started").keys() - log.get("invocation_done").keys()
        for key in sorted(unfinished):
            started = log.get("invocation_started")[key]
            elapsed = (
                datetime.fromisoformat(clock()) - datetime.fromisoformat(started["at"])
            ).total_seconds()
            require(elapsed >= 0, "r23_clock_regressed")
            log.append(
                "invocation_done",
                key,
                dict(
                    state="INTERRUPTED",
                    seconds=elapsed,
                    max_rss_mib=None,
                    reason="interrupted_unmeasured_wall_upper_bound",
                ),
            )
            custody.publish_receipt(pin, log)
        previous = sum(r["seconds"] for r in log.get("invocation_done").values())
        remaining = min(seconds, BUDGET["seconds"] - previous)
        require(remaining > 0, "r23_supervision_exhausted")
        resource = probe()
        reason = resource_reason(root, resource)
        if reason:
            return _view(log, plan) | dict(state="BLOCKED", reason=reason)
        deadline = began + remaining
        invocation = str(len(log.get("invocation_started")) + 1)
        log.append("invocation_started", invocation, dict(at=clock(), resources=resource))
        state = "PAUSED"
        error_reason = None
        try:
            panels, ranking = _panels(plan)
            if sensitivity:
                _sensitivity(log, root, panels, deadline)
                state = "COMPLETE"
            else:
                if not log.get("ranking"):
                    log.append("ranking", "historical", dict(primary=ranking, legacy=_legacy(plan)))
                _baseline(log, root, panels, deadline)
                initial = len(log.get("cycle"))
                for policy, index in (
                    ("control", 0),
                    ("adaptive", 0),
                    ("control", 1),
                    ("adaptive", 1),
                ):
                    _cycle(log, plan, root, panels, policy, index, deadline)
                    if pause_after is not None and len(log.get("cycle")) - initial >= pause_after:
                        break
                if len(log.get("cycle")) == 4:
                    log.append("complete", "fixed", dict(reason="fixed_catalog_budget_completed"))
                    state = "COMPLETE"
        except KeyboardInterrupt:
            state = "PAUSED"
            error_reason = "operator_interruption"
        except (ValueError, OSError) as error:
            message = str(error)
            error_reason = message if message.isidentifier() else type(error).__name__
            state = "BLOCKED"
        log.append(
            "invocation_done",
            invocation,
            dict(
                state=state, seconds=monotonic() - began, max_rss_mib=rss_mib(), reason=error_reason
            ),
        )
        custody.publish_receipt(pin, log)
        return _view(log, plan) | dict(state=state, reason=error_reason)


def _view(log: Journal, plan: dict[str, Any]) -> dict[str, Any]:
    histories = list(log.get("invocation_done").values())
    return dict(
        version=VERSION,
        run_id=log.plan,
        head=log.head,
        state="COMPLETE"
        if log.get("complete")
        else histories[-1]["state"]
        if histories
        else "READY",
        budgets=BUDGET,
        research_only=True,
        prospective_training_eligible=False,
        execution_authorized=False,
        rank_evidence=log.get("ranking"),
        prior_memory_head=plan["parents"]["r19"]["head"],
        problems=log.get("baseline"),
        proposals=log.get("proposal"),
        cycles=log.get("cycle"),
        backtests=list(log.get("backtest").values()),
        fit_count=len(log.get("fit")),
        gemma_calls=len(log.get("gemma_started")),
        gemma=log.get("gemma"),
        resources=histories,
        created_at=plan["created_at"],
        completed_cycles=len(log.get("cycle")),
        sensitivity=log.get("sensitivity"),
        reuse_counts=dict(
            retained_model_owners=len(ROLES),
            backtest_count_by_scope=dict(Counter(r["scope"] for r in log.get("backtest").values())),
        ),
    )


def report(root: Path, pin: Path) -> dict[str, Any]:
    plan, identity = _plan(root, pin)
    with journal(root, identity, write=False) as log:
        custody.verify_receipt(pin, log)
        value = _view(log, plan)
        return value | dict(
            shared_window=_shared_window(root, log),
            ending_reason=log.get("complete").get("fixed", {}).get("reason"),
        )


def _shared_window(root: Path, log: Journal) -> dict[str, Any]:
    groups: dict[str, dict[str, dict[str, float]]] = {}
    for key, event in log.get("backtest").items():
        detail = pinned_document(root / f"{key}.json", event["detail_pin"], 4 * 1024**2)
        scope = event["scope"]
        group = groups.setdefault(scope, {})
        arm = " / ".join(detail[k] for k in ("arm", "model", "scenario"))
        group[arm] = {p["timestamp"][:10]: float(p["total_equity"]) for p in detail["curve"]}
    out: dict[str, Any] = {}
    for scope, group in groups.items():
        common = sorted(set.intersection(*(set(curve) for curve in group.values())))
        if common:
            first, last = common[0], common[-1]
            out[scope] = dict(
                first=first,
                last=last,
                sessions=len(common),
                returns={a: curve[last] / curve[first] - 1 for a, curve in group.items()},
            )
    return out


def publish(root: Path, pin: Path, output: Path) -> dict[str, Any]:
    value = report(root, pin)
    require(
        value["state"] == "COMPLETE" and not output.is_relative_to(root),
        "r23_completed_publication_required",
    )
    # Publish aggregate evidence. Per-trade rows and provider diagnostics remain private.
    aggregate = {
        k: value[k]
        for k in (
            "version",
            "run_id",
            "head",
            "state",
            "rank_evidence",
            "problems",
            "proposals",
            "cycles",
            "backtests",
            "fit_count",
            "gemma_calls",
            "completed_cycles",
            "reuse_counts",
            "created_at",
            "prospective_training_eligible",
            "shared_window",
            "sensitivity",
            "ending_reason",
        )
    }
    publication = FrozenJSON.freeze(
        dict(version=PUBLICATION_VERSION, historicalResearch=aggregate, executionAuthorized=False)
    )
    require(
        len(publication.payload_json.encode()) <= PUBLICATION_MAX_BYTES, "r23_publication_bound"
    )
    write_new(output, publication.payload_json)
    return dict(publication_sha256=publication.identifier, run_id=value["run_id"])
