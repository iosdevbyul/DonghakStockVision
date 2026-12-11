"""Preregister and inspect the fixed R12/R17 paired H1 evaluation window."""

import hashlib
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import fields, require, sha
from donghak_stock_vision.data.direction_shadow import entry_deadline
from donghak_stock_vision.data.learning import digest, timestamp
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.models.adaptive_experience import GATE, compact, evidence, passes
from donghak_stock_vision.storage import challenger_shadow as challenger
from donghak_stock_vision.storage import direction_shadow as r12
from donghak_stock_vision.storage import signal_confirmation_source as confirmation
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.distribution_experience_report import interval
from donghak_stock_vision.storage.krx_authorization import bounded
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.shadow_prediction import _calendar

VERSION = "r20_fixed_prospective_validation_v1"
WINDOW = 80
MIN_ANCHORS = 20
MIN_CLASS = 10
MIN_COVERAGE = 0.8


def _apply_closures(calendar: dict[str, str], reference: tuple[Path, Path]) -> str:
    document, pin_path = reference
    require(document.parent != pin_path.parent, "r20_independent_closure_pin_required")
    pin = read_pin(pin_path)
    reviewed = fields(pinned_document(document, pin, 128 * 1024), "version closures documents")
    require(
        reviewed["version"] == "reviewed_cash_market_closures_v1", "r20_closure_evidence_version"
    )
    sources = reviewed["documents"]
    require(type(sources) is dict and 1 <= len(sources) <= 8, "r20_closure_sources_bound")
    hosts = {}
    for key, item in sources.items():
        spec = fields(item, "url raw sha256")
        url = urlsplit(spec["url"])
        raw = Path(spec["raw"])
        require(
            url.scheme == "https"
            and url.hostname in {"kind.krx.co.kr", "regulation.krx.co.kr", "www.kasa.go.kr"}
            and not url.username
            and not url.password
            and raw.is_absolute()
            and raw.resolve() == raw,
            "r20_official_closure_source_required",
        )
        require(
            hashlib.sha256(bounded(raw, 4 * 1024**2)).hexdigest() == sha(spec["sha256"]),
            "r20_closure_source_hash_mismatch",
        )
        hosts[key] = url.hostname
    closures = reviewed["closures"]
    require(type(closures) is dict and 1 <= len(closures) <= 32, "r20_closure_dates_bound")
    for day, source_keys in closures.items():
        require(
            calendar.get(day) in ("session", "holiday")
            and type(source_keys) is list
            and all(key in hosts for key in source_keys)
            and (
                "kind.krx.co.kr" in {hosts[key] for key in source_keys}
                or {"regulation.krx.co.kr", "www.kasa.go.kr"} <= {hosts[key] for key in source_keys}
            ),
            "r20_closure_day_or_authority",
        )
        calendar[day] = "holiday"
    return pin


def register(
    output: Path,
    pin: Path,
    study: Path,
    study_pin: Path,
    request: dict[str, Any],
    start: date,
    *,
    calendar_reference: tuple[Path, Path] | None = None,
    closures_reference: tuple[Path, Path] | None = None,
    supersedes_reference: tuple[Path, Path] | None = None,
) -> dict[str, Any]:
    """Freeze an evaluation schedule without registering or enabling a live candidate."""
    ancestor, study_identity = confirmation.checked(study, study_pin)
    registered, legacy_id = challenger._legacy(request)
    model = ancestor["models"]["1"]
    baseline = registered["models"]["1"]
    require(
        baseline["sha256"] == ancestor["baseline"]["1"]["sha256"]
        and baseline["experiment_id"] == ancestor["baseline"]["1"]["experiment_id"]
        and set(registered["tickers"]) <= set(model["historical_evaluation_peers"])
        and model["peer_minimum"] == 5,
        "r20_models_or_peers",
    )
    now = datetime.now(UTC)
    calendar, _ = _calendar(request, maximum_months=6)
    planning_pin = None
    if calendar_reference is not None:
        document, document_pin = calendar_reference
        planning_pin = read_pin(document_pin)
        selected = fields(pinned_document(document, planning_pin, 128 * 1024), "calendars")
        planned, _ = _calendar(selected, maximum_months=6)
        require(
            all(calendar[day] == planned[day] for day in calendar.keys() & planned.keys()),
            "r20_planning_calendar_conflict",
        )
        calendar |= planned
    first = start.isoformat()
    prior = None
    revision: dict[str, Any] = {}
    if supersedes_reference is not None:
        previous, old_pin_file = supersedes_reference
        old_pin = read_pin(old_pin_file)
        prior = pinned_document(previous, old_pin, 128 * 1024)
        require(
            closures_reference is not None
            and prior["version"] == VERSION
            and min(prior["session_map"]) == first
            and prior["legacy_registration"] == legacy_id
            and prior["rf_sha"] == baseline["sha256"]
            and prior["challenger_sha"] == model["sha"],
            "r20_corrective_plan_parent_binding",
        )
        revision["supersedes"] = old_pin
    if closures_reference is not None:
        revision["closure_evidence_pin"] = _apply_closures(calendar, closures_reference)
    days = sorted(day for day, status in calendar.items() if status == "session" and day >= first)
    require(
        start > now.astimezone(SEOUL).date() and len(days) >= WINDOW + 2 and days[0] == first,
        "r20_future_official_window_required",
    )
    require(
        all(not day.endswith("-01-01") for day in days[: WINDOW + 2]),
        "r20_calendar_conflicts_with_new_year_closure",
    )
    protected = (
        study,
        Path(ancestor["request"]["r16_root"]),
        Path(request["operational"]["root"]),
        Path(request["research"]["database"]).parent,
        Path(request["registration"]).parent,
    )
    require(
        all(
            p.is_absolute()
            and p.resolve() == p
            and not p.exists()
            and not any(p.is_relative_to(owner) for owner in protected)
            for p in (output, pin)
        )
        and output.parent != pin.parent,
        "r20_validation_output_isolation",
    )
    challenger._estimator(model)
    sessions = {day: [days[i + 1], days[i + 2]] for i, day in enumerate(days[:WINDOW])}
    require(
        prior is None or sessions != prior["session_map"], "r20_correction_must_change_schedule"
    )
    plan = FrozenJSON.freeze(
        dict(
            version=VERSION,
            registered_at=now.isoformat(),
            study=study_identity,
            legacy_registration=legacy_id,
            rf_id=baseline["experiment_id"],
            rf_sha=baseline["sha256"],
            challenger_id=model["model_id"],
            challenger_sha=model["sha"],
            feature_version=model["feature_version"],
            mask=model["mask"],
            tickers=sorted(registered["tickers"]),
            peers=sorted(model["historical_evaluation_peers"]),
            minimum_peers=5,
            horizon=1,
            threshold=0.5,
            neutral_bps=20,
            session_map=sessions,
            ending_outcome_day=days[WINDOW + 1],
            calendar_pin=digest(calendar),
            planning_calendar_pin=planning_pin,
            minimum_anchors=MIN_ANCHORS,
            minimum_class=MIN_CLASS,
            minimum_coverage=MIN_COVERAGE,
            metric_gate=GATE,
            uncertainty="399_paired_circular_blocks_on_nonoverlapping_dates",
            role="reserved_independent_prospective",
            training_eligible=False,
            activated=False,
        )
        | revision
    )
    write_new(output, plan.payload_json)
    write_new(pin, plan.identifier)
    return plan.to_dict() | dict(plan_pin=plan.identifier)


def summarize(
    plan: dict[str, Any],
    recorded: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    schedule = plan["session_map"]
    permitted = {(d, t) for d in schedule for t in plan["tickers"]}
    rf = {
        (row["day"], ticker)
        for row in recorded["daily_coverage"]
        for ticker in row["rf"]
        if (row["day"], ticker) in permitted
    }
    seen: set[tuple[str, str]] = set()
    status: Counter[str] = Counter()
    comparisons = []
    evidence_refs = []
    registered_at = timestamp(plan["registered_at"])
    for row in recorded["predictions"]:
        item = row["input_day"], row["ticker"]
        if item not in permitted:
            continue
        recorded_at = timestamp(row["recorded_at"])
        require(
            item not in seen
            and row["horizon"] == 1
            and row["model_id"] == plan["challenger_id"]
            and row["model_sha"] == plan["challenger_sha"]
            and row["feature_version"] == plan["feature_version"]
            and row["threshold"] == plan["threshold"]
            and sorted(row["peer_universe"]) == plan["peers"]
            and len(set(row["participating_peers"]) - {row["ticker"]}) >= plan["minimum_peers"]
            and set(row["participating_peers"]) <= set(plan["peers"])
            and schedule[row["input_day"]] == [row["entry_day"], row["outcome_day"]]
            and registered_at < recorded_at <= now
            and timestamp(row["available_at"]) <= recorded_at < entry_deadline(row["entry_day"]),
            "r20_paired_forecast_binding",
        )
        seen.add(item)
        rf.add(item)
        outcome = row["outcome"]
        status[row["status"]] += 1
        if outcome is None:
            continue
        require(
            outcome["forecast_hash"] == row["forecast_hash"]
            and r12._session_ready(row["outcome_day"]) <= timestamp(outcome["checked_at"]) <= now,
            "r20_paired_outcome_clock_or_seal",
        )
        label = outcome["actual_label"]
        evidence_refs.append(
            dict(
                prediction_id=row["prediction_id"],
                rf_prediction_id=row["rf_prediction_id"],
                forecast_hash=row["forecast_hash"],
                model_sha=row["model_sha"],
                source_pin=row["source_pin"],
                recorded_at=row["recorded_at"],
                available_at=row["available_at"],
                outcome_day=row["outcome_day"],
                outcome_pin=outcome["future_pin"],
                actual_return=outcome["actual_return"],
                actual_label=label,
                predicted=row["predicted"],
                status=row["status"],
                checked_at=outcome["checked_at"],
                training_eligible=False,
            )
        )
        if label in (0, 1):
            comparisons.append(
                dict(
                    ticker=row["ticker"],
                    input_day=row["input_day"],
                    target=row["outcome_day"],
                    status="binary",
                    label=label,
                    scores={"rf": row["rf_score"], "challenger": row["score"]},
                )
            )
    metrics = {k: compact(comparisons, k) for k in ("rf", "challenger")}
    basis = evidence(comparisons)
    anchors = basis["nonoverlapping_calendar_anchors"]
    enough = (
        anchors >= plan["minimum_anchors"]
        and min(Counter(x["label"] for x in comparisons)[i] for i in (0, 1))
        >= plan["minimum_class"]
    )
    participation = len(seen) / len(permitted)
    ended = now >= r12._session_ready(plan["ending_outcome_day"])
    pending = status["PENDING"]
    eligible = ended and enough and not pending and participation >= plan["minimum_coverage"]
    basis_days = set(basis["calendar_dates"])
    disjoint = [row for row in comparisons if row["input_day"] in basis_days]
    matched = {k: compact(disjoint, k) for k in ("rf", "challenger")}
    return dict(
        plan=VERSION,
        independent_role=plan["role"],
        training_eligible=False,
        state="FINAL_COMPARISON"
        if eligible
        else "INSUFFICIENT_EVIDENCE"
        if ended and not pending
        else "OBSERVING",
        coverage=dict(
            planned=len(permitted),
            observed_rf=len(rf),
            paired=len(seen),
            rf_only=len(rf - seen),
            paired_rate=participation,
        ),
        outcomes=dict(status),
        common_binary=len(comparisons),
        anchors=anchors,
        common=metrics,
        disjoint=matched,
        pending=pending,
        metric_gate_passed=(
            passes(metrics["challenger"], metrics["rf"])
            and passes(matched["challenger"], matched["rf"])
        )
        if eligible
        else None,
        uncertainty=interval(comparisons, "challenger", "rf") if eligible else None,
        reserved_evidence=evidence_refs,
        performance_approved=False,
    )


def report(
    output: Path, pin: Path, root: Path | None, challenger_pin: Path | None
) -> dict[str, Any]:
    plan = pinned_document(output, read_pin(pin), 128 * 1024)
    require(
        plan["version"] == VERSION
        and plan["metric_gate"] == GATE
        and plan["minimum_anchors"] == MIN_ANCHORS
        and plan["minimum_class"] == MIN_CLASS
        and plan["minimum_coverage"] == MIN_COVERAGE
        and plan["training_eligible"] is False,
        "r20_validation_plan_contract",
    )
    require((root is None) == (challenger_pin is None), "r20_challenger_reference_pair_required")
    if root is None or challenger_pin is None:
        return summarize(plan, dict(daily_coverage=[], predictions=[]), datetime.now(UTC)) | dict(
            registration="UNREGISTERED", metric_gate_passed=None
        )
    config, _ = challenger.configuration(root, challenger_pin)
    require(
        config["legacy_registration"] == plan["legacy_registration"]
        and config["baseline_sha"] == plan["rf_sha"]
        and config["baseline_id"] == plan["rf_id"]
        and config["study_pin"] == plan["study"]
        and sorted(config["targets"]) == plan["tickers"]
        and sorted(config["peers"]) == plan["peers"]
        and config["model"]["model_id"] == plan["challenger_id"]
        and config["model"]["sha"] == plan["challenger_sha"],
        "r20_validation_registration_binding",
    )
    return summarize(plan, challenger.report(root, challenger_pin), datetime.now(UTC)) | dict(
        registration="VERIFIED"
    )
