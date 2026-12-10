"""Closed R19 action registry and decisions over measured chronological feedback."""

from typing import Any

from donghak_stock_vision.data.learning import digest

CATALOG = (
    dict(id="feature_01", policy="feature", mass=0.01, focus="feature_shift"),
    dict(id="ticker_025", policy="ticker_representative", mass=0.025, focus="ticker_errors"),
    dict(id="false_up_025", policy="false_up_cost", mass=0.025, focus="rising_false_positives"),
    dict(id="date_025", policy="date_equal", mass=0.025, focus="nonoverlap_support"),
    dict(id="regime_025", policy="regime_prior", mass=0.025, focus="regime_regression"),
)
CONTROL = dict(id="feature_025", policy="feature", mass=0.025, focus="prior_r18_hypothesis")
GENERAL = dict(id="blend_05", policy="blend", mass=0.05, focus="matched_reference")
PROBLEMS = {
    "rising_false_positives": ("FPR", "Reduce upward false calls and preserve both recalls."),
    "rise_recall": ("recall", "Recover missed upward outcomes."),
    "fall_recall": ("down_recall", "Preserve downward recall."),
    "ticker_errors": ("per_ticker", "Limit concentration in previously experienced securities."),
    "regime_regression": ("per_regime", "Reduce dependence on changing volatility regimes."),
    "feature_shift": ("PSI", "Limit the leverage of atypical experience."),
    "correctness_loss": ("paired_errors", "Reduce newly introduced errors after updating."),
    "boundary_instability": ("directions", "Check whether near-threshold flips correct errors."),
    "feature_signal_decay": ("AP", "Check reproducibility of the existing feature contribution."),
    "model_overlap": ("agreement", "Test whether predictions provide distinct information."),
    "calibration": ("Brier", "Measure probability error without changing the threshold."),
    "coverage": ("coverage", "Find missing eligible input or receipt evidence."),
    "nonoverlap_support": (
        "anchors",
        "Determine whether blocked time intervals support evaluation.",
    ),
    "stock_generalization": ("other_tickers", "Check the separately held-out ticker subset."),
    "fit_efficiency": ("fits", "Compare new evidence per verified model fit."),
}


def discoveries(
    summary: dict[str, Any],
    evidence: str,
    period: str,
    capacity: int,
) -> list[dict[str, Any]]:
    fixed, adapted, general = [summary["metrics"][k] for k in ("fixed", "distribution", "control")]
    items = {
        "rising_false_positives": [fixed["fpr"], adapted["fpr"], general["fpr"]],
        "rise_recall": [fixed["recall"], adapted["recall"]],
        "fall_recall": [fixed["down_recall"], adapted["down_recall"]],
        "correctness_loss": summary["errors"],
        "boundary_instability": summary["directions"],
        "calibration": [fixed["brier_score"], adapted["brier_score"]],
        "nonoverlap_support": [summary["anchors"], capacity],
    }
    items.update(summary["extra"])
    out = []
    for key, observed in items.items():
        metric, hypothesis = PROBLEMS[key]
        actions = [a["id"] for a in CATALOG if a["focus"] == key]
        out.append(
            dict(
                problem_id=digest([key, evidence, period, observed]),
                problem_type=key,
                horizon=1,
                evidence_ids=[evidence],
                observed_metrics={metric: observed},
                affected_scope=period,
                severity="high"
                if key in ("rising_false_positives", "correctness_loss")
                else "review",
                uncertainty="exposed_development_chronology",
                research_value="direct_intervention" if actions else "diagnostic",
                proposed_hypothesis=hypothesis,
                eligible_research_actions=actions,
                required_data="pinned_r16_features_and_matured_source",
                estimated_compute_cost="one_single_core_rf_fit" if actions else "read_only",
            )
        )
    return out


def propose(
    choices: tuple[dict[str, Any], ...],
    summary: dict[str, Any] | None,
) -> tuple[dict[str, Any], str]:
    by_id = {x["id"]: x for x in choices}
    if not summary:
        return choices[0], "no_prior_result"
    fixed = summary["metrics"]["fixed"]
    candidate = summary["metrics"]["distribution"]
    if candidate["fpr"] > fixed["fpr"] + 0.01 or summary["errors"].get("fixed_only", 0) > summary[
        "errors"
    ].get("candidate_only", 0):
        ranking = ("false_up_025", "ticker_025", "regime_025")
        reason = "observed_false_up_or_new_errors"
    elif summary["anchors"] < 20:
        ranking = ("date_025", "regime_025", "ticker_025")
        reason = "observed_sparse_nonoverlap"
    else:
        ranking = ("ticker_025", "feature_01", "regime_025")
        reason = "measure_transfer_after_prior_result"
    return next((by_id[k] for k in ranking if k in by_id), choices[0]), reason
