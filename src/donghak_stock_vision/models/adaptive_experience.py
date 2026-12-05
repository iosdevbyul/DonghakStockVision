"""Preregistered R15 comparisons, matched scoring and research-only selection."""

from collections import Counter
from statistics import median
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample
from donghak_stock_vision.models.evaluation_evidence import calendar_evidence
from donghak_stock_vision.models.experiment import Candidate
from donghak_stock_vision.models.failure_feedback import readout
from donghak_stock_vision.models.stock_generalization import regime
from donghak_stock_vision.signals.dataset import sample_weights

MASK = "v2_legacy"
ROUND_DAYS = {
    "1": ["2025-11-05", "2026-01-20", "2026-04-07"],
    "5": ["2026-03-06", "2026-04-23", "2026-05-26"],
}
BUDGET = dict(
    fits={"1": 9, "5": 12},
    gemma_per_horizon=2,
    policy_slots=2,
    seconds_per_invocation=240,
    total_seconds=480,
    one_fit_thread=True,
    peak_rss_mib=640,
    min_new_experiences=8,
    min_new_anchors=2,
)
GATE = dict(
    min_ap_gain=0.01, min_ba_gain=0.01, max_brier_cost=0.005, max_fpr_cost=0.05, min_recall=0.05
)
POLICIES = ("control", "experience")


def linear(name: str, data: str, c: float = 1.0, weight: str | None = "balanced") -> dict[str, Any]:
    return dict(
        id=name,
        data=data,
        mask=MASK,
        candidate=Candidate(
            "r15_lr", "linear", c, dict(solver="lbfgs", class_weight=weight)
        ).to_dict(),
    )


FIXED = (
    linear("prior-only", "prior"),
    linear("experience-only", "experience"),
    linear("combined-natural", "natural"),
    linear("combined-30pct", "blend"),
    linear("combined-fp-cost", "false_positive"),
)
H5_ABLATIONS = (
    linear("combined-c001", "natural", 0.01),
    linear("combined-c01", "natural", 0.1),
    linear("combined-no-class-weight", "natural", weight=None),
)
SEARCH = (
    dict(
        id="forest-combined",
        data="natural",
        mask=MASK,
        candidate=Candidate(
            "r15_rf",
            "random_forest",
            3,
            dict(n_estimators=32, min_samples_leaf=10, max_features="sqrt"),
        ).to_dict(),
    ),
    dict(
        id="boost-combined",
        data="natural",
        mask=MASK,
        candidate=Candidate(
            "r15_hist",
            "hist_gradient_boosting",
            7,
            dict(max_iter=80, learning_rate=0.03, l2_regularization=2.0),
        ).to_dict(),
    ),
    linear("strong-reg-30pct", "blend", 0.01),
    linear("strong-reg-fp-cost", "false_positive", 0.1),
    linear("no-class-weight-30pct", "blend", 0.1, None),
)
STAGES = {c["id"]: c for c in (*FIXED, *H5_ABLATIONS, *SEARCH)}


def training_population(
    prior: list[Sample],
    recent: list[Sample],
    recent_evidence: list[dict[str, Any]],
    policy: str,
    fraction: float,
    fp_multiplier: float,
) -> tuple[list[Sample], list[float] | None]:
    require(len(recent) == len(recent_evidence), "r15_experience_alignment")
    if policy == "prior":
        rows = prior
    elif policy == "experience":
        rows = recent
    else:
        require(policy in ("natural", "blend", "false_positive"), "r15_unknown_training_policy")
        rows = prior + recent
    require(
        len({(s.ticker, s.trading_date) for s in rows}) == len(rows)
        and {s.label for s in rows} == {0, 1},
        "r15_duplicate_or_single_class_training",
    )
    if policy in ("prior", "experience", "natural"):
        return rows, None
    base = sample_weights(rows)
    old, new = base[: len(prior)], base[len(prior) :]
    multiplier = [
        fp_multiplier
        if policy == "false_positive"
        and row["label"] == 0
        and row["scores"].get("r14_lr", row["scores"]["rf"]) >= 0.5
        else 1.0
        for row in recent_evidence
    ]
    recent_mass = sum(w * f for w, f in zip(new, multiplier, strict=True))
    return rows, [(1 - fraction) / sum(old)] * len(old) + [
        fraction * f / recent_mass for f in multiplier
    ]


def describe(
    rows: list[Sample], recent: list[Sample], factors: list[float] | None
) -> dict[str, Any]:
    weights = sample_weights(rows, factors=factors)
    anchors = calendar_evidence(
        [
            dict(
                ticker=s.ticker,
                day=s.trading_date.isoformat(),
                end=s.label_end.isoformat(),
                label=s.label,
            )
            for s in rows
            if s.label_end is not None
        ]
    )
    ids = {(s.ticker, s.trading_date) for s in recent}
    return dict(
        n=len(rows),
        experience=sum((s.ticker, s.trading_date) in ids for s in rows),
        experience_weight_mass=sum(
            w for s, w in zip(rows, weights, strict=True) if (s.ticker, s.trading_date) in ids
        )
        / sum(weights),
        tickers=len({s.ticker for s in rows}),
        anchors=anchors["nonoverlapping_calendar_anchors"],
        positive=sum(s.label == 1 for s in rows),
        negative=sum(s.label == 0 for s in rows),
        start=min(s.trading_date.isoformat() for s in rows),
        end=max(s.label_end.isoformat() for s in rows if s.label_end is not None),
    )


def distribution(rows: list[Sample]) -> dict[str, Any]:
    require(bool(rows), "r15_empty_distribution")
    return dict(
        rows=len(rows),
        up_rate=sum(s.label == 1 for s in rows) / len(rows),
        median_volatility=median(s.values[4] for s in rows),
        median_volume_log=median(s.values[6] for s in rows),
        regimes=dict(Counter(r for s in rows for r in regime(s))),
    )


def binary(rows: list[dict[str, Any]], *roles: str) -> list[dict[str, Any]]:
    return [r for r in rows if r["status"] == "binary" and set(roles) <= r["scores"].keys()]


def compact(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    metrics = readout(rows, key)
    cm = metrics["confusion_matrix"]
    return {
        k: metrics[k]
        for k in (
            "n",
            "accuracy",
            "balanced_accuracy",
            "pr_auc_ap",
            "brier_score",
            "recall",
            "down_recall",
            "fpr",
            "up_prediction_rate",
            "correct",
            "incorrect",
            "confusion_matrix",
        )
    } | dict(fnr=cm["fn"] / (cm["tp"] + cm["fn"]) if cm["tp"] + cm["fn"] else None)


def evidence(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return calendar_evidence(
        [
            dict(ticker=r["ticker"], day=r["input_day"], end=r["target"], label=r["label"])
            for r in rows
        ]
    )


def passes(challenger: dict[str, Any], incumbent: dict[str, Any]) -> bool:
    keys = ("pr_auc_ap", "balanced_accuracy", "brier_score", "fpr", "recall")
    if any(m[k] is None for m in (challenger, incumbent) for k in keys):
        return False
    return bool(
        challenger["pr_auc_ap"] >= incumbent["pr_auc_ap"] + GATE["min_ap_gain"]
        and challenger["balanced_accuracy"] >= incumbent["balanced_accuracy"] + GATE["min_ba_gain"]
        and challenger["brier_score"] <= incumbent["brier_score"] + GATE["max_brier_cost"]
        and challenger["fpr"] <= incumbent["fpr"] + GATE["max_fpr_cost"]
        and challenger["recall"] >= GATE["min_recall"]
    )


def rank_on(rows: list[dict[str, Any]], role: str) -> tuple[float, float, float]:
    metrics = compact(rows, role)
    return (
        metrics["pr_auc_ap"] if metrics["pr_auc_ap"] is not None else -1.0,
        metrics["balanced_accuracy"] if metrics["balanced_accuracy"] is not None else -1.0,
        -metrics["brier_score"] if metrics["brier_score"] is not None else -1.0,
    )


def fallback(history: list[dict[str, Any]], choices: list[dict[str, Any]]) -> dict[str, Any]:
    previous = history[-1]["observed"] if history else {}
    return next(
        (
            c
            for c in choices
            if c["id"]
            == (
                "strong-reg-fp-cost"
                if (previous.get("fpr") or 0) > 0.30
                else "no-class-weight-30pct"
            )
        ),
        choices[0],
    )
