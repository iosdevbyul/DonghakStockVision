"""Descriptive, paired R11 historical-development A/B readout.

Arms may select different candidates: this is a research-efficiency comparison,
not a paired treatment effect or an independent future validation.
"""

from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.models.failure_feedback import paired, readout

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


def _delta(model: dict[str, Any], baseline: dict[str, Any]) -> dict[str, float | None]:
    return {
        key: (
            model[key] - baseline[key]
            if model.get(key) is not None and baseline.get(key) is not None
            else None
        )
        for key in METRICS
    }


def _trial(attempt: str, result: dict[str, Any]) -> dict[str, Any]:
    panels = result["folds"]
    require(bool(panels), "r11_no_evaluation_folds")
    all_rows: list[dict[str, Any]] = []
    fold_reports: list[dict[str, Any]] = []
    for fold in panels:
        rows = fold["rows"]
        require(bool(rows), "r11_empty_fold")
        require(
            len({row["sample_id"] for row in rows}) == len(rows)
            and all("model" in row["scores"] and "rf" in row["scores"] for row in rows),
            "r11_invalid_paired_rows",
        )
        left, right = readout(rows, "rf"), readout(rows, "model")
        fold_reports.append(
            dict(
                role=fold["role"],
                n=len(rows),
                baseline=left,
                candidate=right,
                delta=_delta(right, left),
                corrections=paired(rows, "rf", "model"),
                specialist_covered=fold["covered"],
                checkpoints=len(fold["models"]),
            )
        )
        all_rows.extend(rows)
    # A repeated sample in overlapping folds must never inflate pooled metrics.
    require(
        len({row["sample_id"] for row in all_rows}) == len(all_rows),
        "r11_overlapping_fold_samples",
    )
    baseline = readout(all_rows, "rf")
    candidate = readout(all_rows, "model")
    delta = _delta(candidate, baseline)
    valid = [
        fold["delta"]["balanced_accuracy"] is not None
        and fold["delta"]["pr_auc_ap"] is not None
        and fold["delta"]["balanced_accuracy"] >= 0
        and fold["delta"]["pr_auc_ap"] >= 0
        for fold in fold_reports
    ]
    return dict(
        attempt=attempt,
        step=result["step"],
        candidate_id=result["candidate"]["id"],
        known_family_retest=result["candidate"]["value"] == 1.0,
        n=len(all_rows),
        baseline=baseline,
        candidate=candidate,
        delta=delta,
        paired=paired(all_rows, "rf", "model"),
        folds=fold_reports,
        nonregressing_folds=sum(valid),
        fold_count=len(valid),
        folds_consistently_nonregressing=all(valid),
        checkpoint_count=sum(len(f["models"]) for f in panels),
        specialist_covered=sum(f["covered"] for f in panels),
        specialist_total=sum(len(f["rows"]) for f in panels),
    )


def describe(
    results: dict[str, dict[str, Any]],
    checkpoints: dict[str, dict[str, Any]],
    inferences: dict[str, dict[str, Any]],
    audits: dict[str, dict[str, Any]],
    budget: int,
) -> dict[str, Any]:
    report: dict[str, Any] = {}
    used_models: list[str] = []
    for arm in ("control", "experience"):
        chosen = sorted(
            ((attempt, r) for attempt, r in results.items() if r["arm"] == arm),
            key=lambda x: x[1]["step"],
        )
        require(
            len({r["step"] for _, r in chosen}) == len(chosen)
            and all(0 <= r["step"] < budget for _, r in chosen),
            "r11_repeated_step",
        )
        trials = [_trial(attempt, r) for attempt, r in chosen]
        for _, r in chosen:
            used_models.extend(
                model_id for fold in r["folds"] for model_id in fold["models"]
            )
        accepted = [
            event
            for event in inferences.values()
            if event["arm"] == arm and event["state"] == "accepted"
        ]
        matching_audits = [
            audit for audit in audits.values() if audit["attempt"] in {a for a, _ in chosen}
        ]
        require(
            len(accepted) >= len(trials)
            and len(matching_audits) <= len(trials),
            "r11_audit_cardinality",
        )
        ranked = sorted(
            (
                t for t in trials
                if t["delta"]["balanced_accuracy"] is not None
                and t["delta"]["pr_auc_ap"] is not None
            ),
            key=lambda t: (
                -t["nonregressing_folds"],
                -t["delta"]["balanced_accuracy"],
                -t["delta"]["pr_auc_ap"],
                t["candidate_id"],
            ),
        )
        report[arm] = dict(
            trials=trials,
            completed_experiments=len(trials),
            requested_experiments=budget,
            accepted_inferences=len(accepted),
            audited_workers=len(matching_audits),
            fit_seconds=sum(
                model["fit_seconds"]
                for model in checkpoints.values()
                if model["model_id"] in {
                    m for _, r in chosen for f in r["folds"] for m in f["models"]
                }
            ),
            best=ranked[0] if ranked else None,
            selection_rule="fold_nonregression_then_BA_then_AP_descriptive_only",
        )
    require(
        len(set(used_models)) == len(used_models)
        and set(used_models) == {c["model_id"] for c in checkpoints.values()},
        "r11_checkpoint_fits_not_one_to_one",
    )
    return dict(
        arms=report,
        model_fit_count=len(checkpoints),
        total_completed_experiments=sum(a["completed_experiments"] for a in report.values()),
        comparison_scope="historical_reused_development_no_causal_or_future_claim",
        known_family_retest_note="C=1.0 is a new execution of an existing candidate family, not a new discovery",
    )
