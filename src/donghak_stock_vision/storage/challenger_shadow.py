"""Manual H1 research consumer of R12's pinned source, forecast and outcome owners."""

import hashlib
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.direction_shadow import R12, entry_deadline
from donghak_stock_vision.data.learning import digest, timestamp
from donghak_stock_vision.data.schema import SEOUL, DailyBar
from donghak_stock_vision.features import predictive_signals as features
from donghak_stock_vision.models.adaptive_experience import compact
from donghak_stock_vision.models.experiment import Candidate, predict_candidate
from donghak_stock_vision.models.signal_discovery import mask
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import direction_shadow as r12
from donghak_stock_vision.storage import signal_confirmation_source as confirmation
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.experience_replay_journal import DB, GENESIS, Journal, journal
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_checkpoint import verified_estimator
from donghak_stock_vision.storage.research_resources import lock

VERSION = "r17_h1_prospective_challenger_v1"
PLAN = "challenger-registration.json"


def configuration(root: Path, pin: Path) -> tuple[dict[str, Any], str]:
    require(
        root.is_absolute()
        and root.resolve() == root
        and root.is_dir()
        and root.stat().st_mode & 0o077 == 0
        and not pin.is_relative_to(root),
        "r17_private_challenger_root",
    )
    owner = read_pin(pin)
    out = pinned_document(root / PLAN, owner, 128 * 1024)
    require(
        out["version"] == VERSION
        and out["model"]["horizon"] == 1
        and out["model"]["feature_version"] == features.VERSION
        and out["model"]["features"] == list(features.NAMES)
        and out["model"]["mask"] == "new_only"
        and out["model"]["peer_minimum"] == features.MIN_PEERS
        and out["model"]["threshold"] == 0.5
        and out["model"]["neutral_bps"] == 20,
        "r17_challenger_plan_contract",
    )
    return out, owner


def _legacy(request: dict[str, Any]) -> tuple[dict[str, Any], str]:
    signed = r12.registration(Path(request["registration"]), Path(request["registration_pin_file"]))
    reg = signed.to_dict()
    require(
        reg["version"] == R12
        and reg["source_kind"] == "local_provider_capture"
        and request["mode"] == "research_forward_candidate",
        "r17_real_r12_required",
    )
    r12._request(request, reg)
    return reg, signed.identifier


def register(
    root: Path,
    pin: Path,
    study: Path,
    study_pin: Path,
    r12_root: Path,
    request: dict[str, Any],
) -> dict[str, Any]:
    archived, identity = confirmation.checked(study, study_pin)
    reg, legacy = _legacy(request)
    model = archived["models"]["1"]
    baseline = archived["baseline"]["1"]
    operational = Path(request["operational"]["root"])
    require(
        reg["models"]["1"]["sha256"] == baseline["sha256"]
        and reg["models"]["1"]["experiment_id"] == baseline["experiment_id"]
        and set(reg["tickers"]) <= set(model["historical_evaluation_peers"])
        and len(model["historical_evaluation_peers"]) >= features.MIN_PEERS + 1,
        "r17_challenger_baseline_or_roster",
    )
    protected = [
        r12_root,
        operational,
        study,
        Path(archived["request"]["r16_root"]),
        Path(request["research"]["database"]).parent,
    ]
    require(
        r12_root.is_absolute()
        and r12_root.resolve() == r12_root
        and r12_root.is_dir()
        and all(
            x.is_absolute() and x.resolve() == x and not x.exists()
            for x in (root, pin, custody.head_path(pin))
        )
        and not pin.is_relative_to(root)
        and pin.parent.is_dir()
        and pin.parent.stat().st_mode & 0o077 == 0
        and all(not root.is_relative_to(p) and not pin.is_relative_to(p) for p in protected),
        "r17_challenger_output_isolation",
    )
    _estimator(model)
    now = datetime.now(UTC)
    config = FrozenJSON.freeze(
        dict(
            version=VERSION,
            study_pin=identity,
            model=model,
            baseline_sha=baseline["sha256"],
            baseline_id=baseline["experiment_id"],
            targets=reg["tickers"],
            peers=model["historical_evaluation_peers"],
            peer_minimum=features.MIN_PEERS,
            policy="r16_fixed_evaluation_roster_leave_one_out",
            legacy_registration=legacy,
            r12_root=str(r12_root),
            operational_root=str(operational),
            registered_at=now.isoformat(),
            first_input_day=max("2026-12-05", now.astimezone(SEOUL).date().isoformat()),
            operating_model_change=False,
            scheduled=False,
        )
    )
    root.mkdir(mode=0o700)
    write_new(root / PLAN, config.payload_json)
    write_new(pin, config.identifier)
    write_new(custody.head_path(pin), GENESIS)
    return sanitized(config.to_dict(), config.identifier)


def sanitized(config: dict[str, Any], owner: str) -> dict[str, Any]:
    m = config["model"]
    return dict(
        registration_id=owner,
        model_id=m["model_id"],
        model_sha=m["sha"],
        feature_version=m["feature_version"],
        feature_mask=m["mask"],
        horizon=1,
        threshold=0.5,
        peer_universe=config["peers"],
        minimum_peers=config["peer_minimum"],
        peer_policy=config["policy"],
        first_input_day=config["first_input_day"],
        created_at=config["registered_at"],
        prediction_scope="actual_future_research_challenger",
        scheduled=False,
        promotion_authorized=False,
        execution_authorized=False,
    )


def bound(config: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    legacy, owner = _legacy(request)
    m = legacy["models"]["1"]
    require(
        owner == config["legacy_registration"]
        and m["sha256"] == config["baseline_sha"]
        and m["experiment_id"] == config["baseline_id"]
        and request["operational"]["root"] == config["operational_root"],
        "r17_registered_r12_binding",
    )
    return legacy


def _features(
    request: dict[str, Any],
    reg: dict[str, Any],
    config: dict[str, Any],
    now: datetime,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    entry, results, calendar = r12._schedule(request, 1)
    day = request["input_trading_date"]
    rows, proof = r12._inputs(
        request, reg | dict(tickers=config["peers"], models={"1": reg["models"]["1"]}), now
    )
    sessions = sorted(
        d
        for d, s in calendar.items()
        if s == "session" and request["context_window"]["start"] <= d <= day
    )[-63:]
    snapshot = dict(
        session_basis="verified_sessions",
        quality={"coverage": {}, "sessions": sessions},
        unavailable_dates={},
    )
    paths = {}
    exclusions = {}
    lengths = {}
    for ticker, bars in rows.items():
        by_day = {b.trading_date.isoformat(): b for b in bars}
        history = []
        for d in reversed(sessions):
            b = by_day.get(d)
            if b is None or b.volume <= 0:
                break
            history.append(b)
        lengths[ticker] = len(history)
        history.reverse()
        if len(history) < 35:
            exclusions[ticker] = "insufficient_contiguous_history"
            continue
        try:
            paths[ticker] = features.path(history, snapshot, day, now)
        except ValueError as err:
            exclusions[ticker] = str(err)
    panel = features.peer_panel(paths, now)
    for target in config["targets"]:
        if target not in panel and target not in exclusions:
            exclusions[target] = "insufficient_aligned_peers"
    peer_hash = digest([(t, paths[t].pin, paths[t].available.isoformat()) for t in sorted(paths)])
    info = dict(
        input_day=day,
        entry_day=entry,
        outcome_day=results[-1],
        cutoff=entry_deadline(entry).isoformat(),
        eligible=sorted(set(config["targets"]) & panel.keys()),
        excluded=exclusions,
        contiguous_sessions=lengths,
        contributing_peers=sorted(paths),
        peer_hash=peer_hash,
        calendar_pin=r12._calendar_pin(request, 1),
        source_pin=digest([request["operational"]["pin"], proof, day, peer_hash]),
    )
    return panel, info


def readiness(
    config: dict[str, Any], request: dict[str, Any], *, forecast: bool = False
) -> dict[str, Any]:
    now = datetime.now(UTC)
    status = dict(isolated_preview=forecast, recorded=False, checked_at=now.isoformat())
    try:
        legacy = bound(config, request)
        r12._r12_clock(request, now)
        panel, info = _features(request, legacy, config, now)
    except (ValueError, OSError) as error:
        code = str(error)
        safe = code if re.fullmatch(r"[a-z][a-z0-9_]{2,100}", code) else "r17_input_unavailable"
        return status | dict(readiness="BLOCKED", blockers=[safe])
    blockers = []
    if request["input_trading_date"] < config["first_input_day"]:
        blockers.append("r17_pre_registration_reference")
    if not info["eligible"]:
        blockers.append("r17_no_feature_ready_target")
    if info["eligible"] and not forecast:
        try:
            _estimator(config["model"])
        except (ValueError, OSError):
            blockers.append("r17_fixed_checkpoint_unavailable")
    if forecast and info["eligible"]:
        scores = _score(config, panel, info["eligible"], request["input_trading_date"], now)
        info["isolated_scores"] = {
            t: dict(
                score=p,
                direction="up" if p >= 0.5 else "down",
                features=panel[t]["pin"],
                available_at=panel[t]["available"],
            )
            for t, p in scores.items()
        }
    return (
        info
        | status
        | dict(readiness="BLOCKED" if blockers else "AWAITING_PAIRED_R12", blockers=blockers)
    )


def _estimator(spec: dict[str, Any]) -> Any:
    return verified_estimator(
        Path(spec["checkpoint"]),
        spec["sha"],
        "random_forest",
        spec["versions"],
        feature_names=features.NAMES,
    )


def _score(
    config: dict[str, Any],
    panel: dict[str, dict[str, Any]],
    targets: list[str],
    day: str,
    now: datetime,
) -> dict[str, float]:
    m = config["model"]
    model = _estimator(m)
    rows = [r12._sample(t, day, mask(tuple(panel[t]["values"]), "new_only"), now) for t in targets]
    probs = predict_candidate(Candidate(**m["candidate"]), model, rows)
    return dict(zip(targets, probs, strict=True))


def r12_stream(
    config: dict[str, Any], request: dict[str, Any], path: Path, pin: Path
) -> list[dict[str, Any]]:
    parent = Path(config["r12_root"])
    require(
        path.is_absolute()
        and path.resolve() == path
        and path.is_relative_to(parent)
        and path.name == "forecasts.sqlite3"
        and pin.is_relative_to(path.parent),
        "r17_r12_stream_owner",
    )
    bound(config, request)
    _, events = r12.verify(request, path, read_pin(pin))
    return events


def _pair(
    config: dict[str, Any], info: dict[str, Any], events: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    return {
        p["ticker"]: p
        for e in events
        if e["kind"] == "prediction"
        for p in [e["payload"]]
        if p["horizon"] == 1
        and p["forecast_version"] == R12
        and p["input_trading_date"] == info["input_day"]
        and p["base_session"] == info["entry_day"]
        and p["outcome_sessions"] == [info["outcome_day"]]
        and p["calendar_pin"] == info["calendar_pin"]
        and p["model"]["sha256"] == config["baseline_sha"]
        and p["registration_id"] == config["legacy_registration"]
    }


def record(
    root: Path,
    pin: Path,
    request: dict[str, Any],
    r12_path: Path,
    r12_pin: Path,
) -> dict[str, Any]:
    config, identity = configuration(root, pin)
    legacy = bound(config, request)
    now = datetime.now(UTC)
    day = request["input_trading_date"]
    require(day >= config["first_input_day"], "r17_pre_registration_reference")
    with lock(root, ".challenger.lock"), journal(root, identity, write=True) as store:
        custody.verify_receipt(pin, store)
        custody_rows = store.get("forecast")
        existing = {(p["ticker"], p["input_day"]) for p in custody_rows.values()}
        if all((t, day) in existing for t in config["targets"]):
            return readout(config, identity, store) | dict(created=0)
        r12._r12_clock(request, now)
        panel, info = _features(request, legacy, config, now)
        events = r12_stream(config, request, r12_path, r12_pin)
        matched = _pair(config, info, events)
        eligible = sorted(t for t in info["eligible"] if t in matched and (t, day) not in existing)
        scores = _score(config, panel, eligible, day, now) if eligible else {}
        for t, p in scores.items():
            actual = datetime.now(UTC)
            cutoff = entry_deadline(info["entry_day"])
            original = matched[t]
            available = timestamp(panel[t]["available"])
            require(
                available <= actual < cutoff
                and timestamp(original["generated_at"]) <= actual
                and timestamp(original["generated_at"]) < cutoff,
                "r17_forecast_clock",
            )
            legacy_id = original["prediction_id"]
            identifier = digest([VERSION, identity, t, day, legacy_id, config["model"]["sha"]])
            store.append(
                "forecast",
                identifier,
                dict(
                    prediction_id=identifier,
                    ticker=t,
                    horizon=1,
                    input_day=day,
                    entry_day=info["entry_day"],
                    outcome_day=info["outcome_day"],
                    recorded_at=actual.isoformat(),
                    available_at=available.isoformat(),
                    threshold=0.5,
                    score=p,
                    predicted=int(p >= 0.5),
                    model_id=config["model"]["model_id"],
                    model_sha=config["model"]["sha"],
                    feature_version=features.VERSION,
                    feature_hash=panel[t]["pin"],
                    peer_universe=config["peers"],
                    participating_peers=[s for s in info["contributing_peers"] if s != t],
                    peer_hash=info["peer_hash"],
                    source_pin=info["source_pin"],
                    rf_prediction_id=legacy_id,
                    rf_score=original["score"],
                    rf_payload_pin=digest(original),
                    calendar_pin=info["calendar_pin"],
                ),
            )
        coverage = dict(
            day=day,
            rf=sorted(matched),
            feature_ready=info["eligible"],
            targets=config["targets"],
            excluded=info["excluded"],
        )
        key = digest(coverage)
        if key not in store.get("coverage"):
            store.append("coverage", key, coverage)
        custody.publish_receipt(pin, store)
        return readout(config, identity, store) | dict(created=len(scores))


def resolve(
    root: Path, pin: Path, request: dict[str, Any], r12_path: Path, r12_pin: Path
) -> dict[str, Any]:
    config, identity = configuration(root, pin)
    events = r12_stream(config, request, r12_path, r12_pin)
    baseline = {
        e["payload"]["prediction_id"]: e["payload"] for e in events if e["kind"] == "prediction"
    }
    mature = {
        e["payload"]["prediction_id"]: e["payload"]
        for e in events
        if e["kind"] == "outcome" and e["payload"]["state"] != "pending"
    }
    with lock(root, ".challenger.lock"), journal(root, identity, write=True) as store:
        custody.verify_receipt(pin, store)
        for key, row in store.get("forecast").items():
            if key in store.get("experience") or row["rf_prediction_id"] not in mature:
                continue
            original = baseline[row["rf_prediction_id"]]
            outcome = mature[row["rf_prediction_id"]]
            now = datetime.now(UTC)
            require(
                digest(original) == row["rf_payload_pin"]
                and outcome["future"] is not None
                and timestamp(outcome["checked_at"]) <= now
                and r12._session_ready(row["outcome_day"]) <= timestamp(outcome["checked_at"])
                and timestamp(row["recorded_at"]) < entry_deadline(row["entry_day"])
                and timestamp(row["recorded_at"]) < timestamp(outcome["checked_at"]),
                "r17_paired_outcome_binding",
            )
            dates = [b["trading_date"] for b in outcome["future"]["bars"]]
            require(dates == [row["entry_day"], row["outcome_day"]], "r17_paired_prices")
            store.sealed_forecast(key)
            label = outcome["actual_label"]
            challenger = None if label is None else row["predicted"] == label
            rf = outcome["correct"]
            category = (
                "neutral"
                if outcome["reason"] == "neutral_cost_band"
                else "unavailable"
                if label is None
                else "both_correct"
                if rf and challenger
                else "rf_only"
                if rf
                else "challenger_only"
                if challenger
                else "both_wrong"
            )
            prices = list(map(DailyBar.from_dict, outcome["future"]["bars"]))
            store.append(
                "experience",
                key,
                dict(
                    forecast_hash=row["seal"],
                    rf_prediction_id=row["rf_prediction_id"],
                    actual_label=label,
                    actual_return=(prices[-1].close - prices[0].close) / prices[0].close
                    if category != "unavailable"
                    else None,
                    future_pin=outcome["future_pin"],
                    category=category,
                    reason=outcome["reason"],
                    checked_at=now.isoformat(),
                    challenger_correct=challenger,
                    rf_correct=rf,
                    training_eligible=False,
                ),
            )
        custody.publish_receipt(pin, store)
        return readout(config, identity, store)


def readout(config: dict[str, Any], identity: str, store: Journal | None) -> dict[str, Any]:
    forecasts = store.get("forecast") if store else {}
    outcomes = store.get("experience") if store else {}
    coverage = list(store.get("coverage").values()) if store else []
    rows = [
        dict(
            label=o["actual_label"],
            scores={"rf": forecasts[k]["rf_score"], "challenger": forecasts[k]["score"]},
        )
        for k, o in outcomes.items()
        if o["actual_label"] in (0, 1)
    ]
    rf_scope = {(x["day"], t) for x in coverage for t in x["rf"]}
    challenger_scope = {(p["input_day"], p["ticker"]) for p in forecasts.values()}
    return sanitized(config, identity) | dict(
        version=VERSION,
        coverage=dict(
            rf=len(rf_scope), challenger=len(forecasts), rf_only=len(rf_scope - challenger_scope)
        ),
        counts=dict(Counter(o["category"] for o in outcomes.values()))
        | dict(pending=len(forecasts) - len(outcomes), evaluated_binary=len(rows)),
        common={r: compact(rows, r) for r in ("rf", "challenger")},
        predictions=[
            {k: v for k, v in f.items() if k != "rf_payload_pin"}
            | dict(
                forecast_hash=f["seal"],
                targetTradingDate=f["outcome_day"],
                outcomeTradingDate=f["outcome_day"],
                status="PENDING" if key not in outcomes else outcomes[key]["category"],
                outcome=outcomes.get(key),
            )
            for key, f in reversed(tuple(forecasts.items()))
        ],
        daily_coverage=coverage,
        history_excluded=True,
        training_eligible=False,
        performance_approved=False,
    )


def report(root: Path, pin: Path) -> dict[str, Any]:
    config, identity = configuration(root, pin)
    path = root / DB
    if not path.exists():
        require(read_pin(custody.head_path(pin)) == GENESIS, "r17_missing_sealed_journal")
        return readout(config, identity, None)
    with journal(root, identity) as store:
        custody.verify_receipt(pin, store)
        return readout(config, identity, store)


def publish(root: Path, pin: Path, output: Path, status: dict[str, Any] | None) -> dict[str, Any]:
    require(
        output.parent == root and output.name.endswith("-publication.json"),
        "r17_challenger_publication_location",
    )
    require(status is None or not status["isolated_preview"], "r17_preview_is_not_publication")
    value = FrozenJSON.freeze(report(root, pin) | dict(readiness=status))
    require(len(value.payload_json.encode()) < 4 * 1024**2, "r17_challenger_publication_bound")
    write_new(output, value.payload_json)
    return dict(
        sha256=hashlib.sha256(output.read_bytes()).hexdigest(), publication=value.identifier
    )
