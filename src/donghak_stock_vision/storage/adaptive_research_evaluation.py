"""Paired R11 metrics and one-shot custody over a coherent ledger snapshot."""

from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models import predictive_research as policy
from donghak_stock_vision.models.failure_feedback import paired, readout

SELECTION_RULE = "fold_nonregression_then_BA_then_AP_descriptive_only"
ARMS = ("control", "experience")
METRICS = (
    "accuracy",
    "balanced_accuracy",
    "pr_auc_ap",
    "roc_auc",
    "brier_score",
    "recall",
    "down_recall",
    "fpr",
)
FACTS = (
    "sample_id",
    "ticker",
    "input_date",
    "reference_date",
    "target_date",
    "reference_price",
    "actual_price",
    "actual_return",
    "label",
    "regimes",
)


def _delta(model: dict[str, Any], baseline: dict[str, Any]) -> dict[str, float | None]:
    return {
        key: model[key] - baseline[key]
        if model.get(key) is not None and baseline.get(key) is not None
        else None
        for key in METRICS
    }


def _index(records: dict[str, dict[str, Any]], field: str) -> dict[str, dict[str, Any]]:
    indexed = {v[field]: v | {"record_id": k} for k, v in records.items()}
    require(len(indexed) == len(records), "r11_duplicate_artifact")
    return indexed


def _hypothesis(code: str, model: dict[str, Any], rf: dict[str, Any], stable: bool) -> bool:
    outcomes: dict[str, bool] = {
        "higher_ap": model["pr_auc_ap"] > rf["pr_auc_ap"],
        "higher_ba": model["balanced_accuracy"] > rf["balanced_accuracy"],
        "lower_brier": model["brier_score"] < rf["brier_score"],
        "stable_folds": stable,
        "fewer_false_positives": model["fpr"] < rf["fpr"] and model["recall"] >= rf["recall"],
    }
    return outcomes[code]


def _trial(
    attempt: str,
    result: dict[str, Any],
    bindings: dict[str, dict[str, Any]],
    checkpoints: dict[str, dict[str, Any]],
    horizon: int,
    selection: dict[str, Any],
) -> dict[str, Any]:
    panels = result["folds"]
    require(
        [f["role"] for f in panels] == (["0", "1", "2"] if horizon == 1 else ["0", "1"]),
        "r11_evaluation_folds",
    )
    all_rows: list[dict[str, Any]] = []
    folds = []
    used: set[str] = set()
    reused = 0
    exact = 0
    for fold in panels:
        rows = fold["rows"]
        require(bool(rows), "r11_empty_fold")
        require(
            len({r["sample_id"] for r in rows}) == len(rows)
            and all(
                "model" in r["scores"] and "rf" in r["scores"] and all(k in r for k in FACTS)
                for r in rows
            ),
            "r11_invalid_paired_rows",
        )
        routes = {r["route"] for r in rows if r["route"] != "rf_fallback"}
        require(
            fold["covered"] == sum(r["route"] != "rf_fallback" for r in rows)
            and all(
                r["scores"]["model"] == r["scores"]["rf"]
                for r in rows
                if r["route"] == "rf_fallback"
            ),
            "r11_prediction_coverage",
        )
        modeled: set[str] = set()
        for member in fold["models"]:
            key = member["identity"]
            binding = bindings[key]
            model = checkpoints[key]
            regime = binding["regime"]
            require(
                key not in used
                and regime not in modeled
                and binding["attempt"] == attempt
                and binding["fold"] == fold["role"]
                and key == digest(dict(attempt=attempt, role=fold["role"], regime=regime))
                and member["model_id"] == model["model_id"]
                and sum(r["route"] == regime for r in rows) == binding["applied"]
                and type(member["reused"]) is bool,
                "r11_checkpoint_fits_not_one_to_one",
            )
            modeled.add(regime)
            used.add(key)
            reused += member["reused"]
            exact += bool(binding["r10_exact_setting_ids"])
        require(routes == modeled, "r11_unowned_prediction_route")
        rf, model = readout(rows, "rf"), readout(rows, "model")
        delta = _delta(model, rf)
        folds.append(
            dict(
                role=fold["role"],
                n=len(rows),
                baseline=rf,
                candidate=model,
                delta=delta,
                corrections=paired(rows, "rf", "model"),
                training_applied=fold["covered"],
                rf_fallback_rows=len(rows) - fold["covered"],
                checkpoint_count=len(fold["models"]),
                population=digest([(tuple(r[k] for k in FACTS), r["scores"]["rf"]) for r in rows]),
                stability=policy.compare(
                    rows, {"rf": fold["baseline"], "model": fold["metrics"]}, "rf", "model", horizon
                )["status"],
            )
        )
        all_rows.extend(rows)
    require(
        len({r["sample_id"] for r in all_rows}) == len(all_rows), "r11_overlapping_fold_samples"
    )
    require(
        used == {k for k, b in bindings.items() if b["attempt"] == attempt and k in checkpoints},
        "r11_checkpoint_fits_not_one_to_one",
    )
    rf, model = readout(all_rows, "rf"), readout(all_rows, "model")
    valid = [f["delta"]["balanced_accuracy"] >= 0 and f["delta"]["pr_auc_ap"] >= 0 for f in folds]
    covered = sum(f["training_applied"] for f in folds)
    return dict(
        attempt=attempt,
        step=result["step"],
        candidate_id=result["candidate"]["id"],
        n=len(all_rows),
        baseline=rf,
        candidate=model,
        delta=_delta(model, rf),
        paired=paired(all_rows, "rf", "model"),
        folds=folds,
        nonregressing_folds=sum(valid),
        fold_count=len(valid),
        folds_consistently_nonregressing=all(valid),
        qualified_every_fold=all(f["stability"] == "INTERNAL_IMPROVEMENT_OBSERVED" for f in folds),
        checkpoint_count=len(used),
        checkpoint_reuses=reused,
        exact_r10_settings=exact,
        retest_scope="exact_r10"
        if exact and exact == len(used)
        else "mixed_r10"
        if exact
        else "different",
        training_applied=covered,
        rf_fallback_rows=len(all_rows) - covered,
        applied_rate=covered / len(all_rows),
        specialist_covered=covered if result["candidate"]["specialist"] else 0,
        choice=selection,
        hypothesis_supported=_hypothesis(selection["hypothesis"], model, rf, all(valid)),
    )


def _rank(trials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        trials,
        key=lambda t: (
            -t["nonregressing_folds"],
            -t["delta"]["balanced_accuracy"],
            -t["delta"]["pr_auc_ap"],
            t["candidate_id"],
        ),
    )


def describe(
    rows: dict[str, dict[str, dict[str, Any]]],
    budget: int,
    pin: str,
    horizon: int,
) -> dict[str, Any]:
    requests = rows["r11_attempt"]
    entries = _index(rows["r11_inference_started"], "slot")
    responses = _index(rows["r11_inference"], "slot")
    attempts = _index(requests, "slot")
    started = _index(rows["r11_worker_started"], "attempt")
    audits = _index(rows["r11_audit"], "attempt")
    results = _index(rows["r11_result"], "attempt")
    bindings = _index(rows["r11_fit_binding"], "identity")
    fit_started = _index(rows["oof_fit_started"], "identity")
    checkpoints = _index(rows["oof_checkpoint"], "identity")
    owners = {digest(dict(plan=pin, arm=a, step=s)): (a, s) for a in ARMS for s in range(budget)}
    require(
        set(responses) <= entries.keys() <= owners.keys()
        and attempts.keys() <= responses.keys()
        and set(audits) | set(results) <= started.keys() <= requests.keys()
        and checkpoints.keys() <= fit_started.keys() <= bindings.keys(),
        "r11_audit_cardinality",
    )
    for slot, event in entries.items():
        require(
            (event["arm"], event["step"]) == owners[slot] and event["plan"] == pin, "r11_slot_owner"
        )
        if slot in responses:
            v = responses[slot]
            require(
                v["started"] == event["record_id"]
                and (v["arm"], v["step"]) == owners[slot]
                and v["plan"] == pin
                and v["state"] in ("accepted", "rejected"),
                "r11_response_owner",
            )
            if v["state"] == "accepted":
                selection = v["selection"]
                require(
                    event["evidence"].get(selection["evidence_key"]) == selection["evidence_id"],
                    "r11_evidence_owner",
                )
    for slot, event in attempts.items():
        answer = responses[slot]
        require(
            answer["state"] == "accepted"
            and event["inference"] == answer["record_id"]
            and event["candidate"] == answer["candidate"]
            and event["plan"] == pin
            and (event["arm"], event["step"]) == owners[slot],
            "r11_attempt_owner",
        )
        attempt = event["record_id"]
        if attempt in results:
            item = results[attempt]
            require(
                (item["arm"], item["step"]) == owners[slot]
                and item["candidate"] == event["candidate"],
                "r11_result_owner",
            )
    for k, b in bindings.items():
        require(
            b["attempt"] in started
            and b["horizon"] == horizon
            and k == digest(dict(attempt=b["attempt"], role=b["fold"], regime=b["regime"])),
            "r11_fit_owner",
        )
        if k in checkpoints:
            model = checkpoints[k]
            require(
                all(model[key] == b[key] for key in ("horizon", "config", "training_population"))
                and model["started_at"] == fit_started[k]["started_at"],
                "r11_checkpoint_fit_receipt",
            )
    trials_by_arm: dict[str, list[dict[str, Any]]] = {a: [] for a in ARMS}
    population_measurements = set()
    for attempt, r in results.items():
        slot = requests[attempt]["slot"]
        trial = _trial(attempt, r, bindings, checkpoints, horizon, responses[slot]["selection"])
        population_measurements.add(tuple(f["population"] for f in trial["folds"]))
        audit = audits.get(attempt)
        if (
            audit
            and audit["compute_reservation"]["release_confirmed"]
            and audit["returncode"] == 0
            and not audit["reason"]
        ):
            trials_by_arm[r["arm"]].append(trial)
    require(len(population_measurements) <= 1, "r11_comparison_population_mismatch")
    report = {}
    unresolved = bool(entries.keys() - responses.keys() or started.keys() - audits.keys())
    unresolved |= any(v.get("uncertain") for v in responses.values())
    unresolved |= any(not a["compute_reservation"]["release_confirmed"] for a in audits.values())
    for arm in ARMS:
        trials = sorted(trials_by_arm[arm], key=lambda t: t["step"])
        finished = {t["attempt"] for t in trials}
        activity = []
        own_audits = []
        own_responses = []
        accepted_candidates = []
        for slot, (owner, step) in owners.items():
            if owner != arm:
                continue
            response = responses.get(slot)
            a = attempts.get(slot)
            attempt = a["record_id"] if a else None
            audit = audits.get(attempt) if attempt else None
            if audit is not None:
                own_audits.append(audit)
            if response is not None:
                own_responses.append(response)
                if response["state"] == "accepted":
                    accepted_candidates.append(response["candidate"]["id"])
            status = (
                "completed"
                if attempt in finished
                else "blocked"
                if audit is not None and not audit["compute_reservation"]["release_confirmed"]
                else "failed"
                if audit is not None or response and response["state"] == "rejected"
                else "unverified"
                if slot in entries
                else "pending"
            )
            reason = (audit or {}).get("reason") or (response or {}).get("failure")
            if status == "failed" and reason is None:
                reason = "r11_missing_verified_result"
            activity.append(
                dict(
                    step=step,
                    slot=slot,
                    status=status,
                    attempt=attempt,
                    inference=response,
                    compute=audit,
                    reason=reason,
                )
            )
        require(len(set(accepted_candidates)) == len(accepted_candidates), "r11_candidate_repeated")
        owns = {k for k, b in bindings.items() if requests[b["attempt"]]["arm"] == arm}
        completed_fits = owns & checkpoints.keys()
        timings = [x["metadata"].get("inference_seconds") for x in own_responses]
        costs = [a["compute_reservation"].get("queue_wait_seconds") for a in own_audits]
        trajectory = []
        for trial in trials:
            s = trial["step"]
            best = _rank([v for v in trials if v["step"] <= s])[0]
            trajectory.append(
                dict(
                    step=s,
                    best=best["attempt"],
                    best_BA=best["candidate"]["balanced_accuracy"],
                    correct_delta=best["candidate"]["correct"] - best["baseline"]["correct"],
                )
            )
        report[arm] = dict(
            trials=trials,
            activity=activity,
            trajectory=trajectory,
            requested_experiments=budget,
            completed_experiments=len(trials),
            failed_experiments=sum(a["status"] == "failed" for a in activity),
            blocked_experiments=sum(a["status"] in ("blocked", "unverified") for a in activity),
            inference_requests=sum(v["arm"] == arm for v in entries.values()),
            accepted_inferences=len(accepted_candidates),
            rejected_inferences=sum(v["state"] == "rejected" for v in own_responses),
            verified_inference_calls=sum(
                v["metadata"].get("inference_calls", 0) for v in own_responses
            ),
            gemma_inference_seconds=sum(v for v in timings if v is not None),
            gemma_unreported_timing=sum(v is None for v in timings),
            fit_starts=len(owns & fit_started.keys()),
            fit_completions=len(completed_fits),
            new_fits=len(completed_fits),
            checkpoint_reuses=sum(v["checkpoint_reuses"] for v in trials),
            fit_seconds=sum(checkpoints[k]["fit_seconds"] for k in completed_fits),
            worker_seconds=sum(a["wall_seconds"] for a in own_audits),
            lease_wait_seconds=sum(v for v in costs if v is not None),
            lease_unreported_wait=sum(v is None for v in costs),
            best=_rank(trials)[0] if trials else None,
            selection_rule=SELECTION_RULE,
        )
    total = sum(v["completed_experiments"] for v in report.values())
    return dict(
        arms=report,
        state="BLOCKED" if unresolved else "COMPLETE" if total == 2 * budget else "INCOMPLETE",
        model_fit_count=len(checkpoints),
        fit_starts=len(fit_started),
        total_completed_experiments=total,
        comparable_population=len(population_measurements) == 1 and all(trials_by_arm.values()),
        comparison_scope="historical_reused_development_no_causal_or_future_claim",
    )
