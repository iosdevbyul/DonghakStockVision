"""Retrospective R10 routing: select on earlier OOF rows, never on evaluation rows."""

from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.models import predictive_research as policy
from donghak_stock_vision.models.failure_feedback import readout

REGIMES = ("down_trend", "sideways", "up_trend")
WEIGHTS = (0.0, 0.25, 0.5, 0.75, 1.0)


def trend(row: dict[str, Any]) -> str:
    matches = [name for name in REGIMES if name in row["regimes"]]
    require(len(matches) <= 1, "r10_ambiguous_trend")
    return matches[0] if matches else "unknown"


def scored(rows: list[dict[str, Any]], weights: dict[str, float]) -> list[dict[str, Any]]:
    output = []
    for row in rows:
        weight = weights.get(trend(row), 1.0)
        require(weight in WEIGHTS, "r10_weight_outside_grid")
        scores = row["scores"]
        value = weight * scores["rf"] + (1 - weight) * scores["second"]
        values = scores | {"adaptive": value}
        output.append(
            row
            | dict(
                scores=values,
                predictions={k: int(v >= 0.5) for k, v in values.items()},
                correct={k: int(v >= 0.5) == row["label"] for k, v in values.items()},
            )
        )
    return output


def select(rows: list[dict[str, Any]], horizon: int) -> dict[str, Any]:
    """Fixed candidate grid, existing minimum evidence, conservative RF fallback."""
    require(horizon in (1, 5), "r10_horizon")
    require(len({r["sample_id"] for r in rows}) == len(rows), "r10_duplicate_selection")
    choices: dict[str, float] = {}
    evidence: dict[str, Any] = {}
    for name in REGIMES:
        panel = [r for r in rows if trend(r) == name]
        baseline = policy.summary(panel, "rf")
        enough = policy.meets_population(baseline)
        base = baseline["metrics"]
        candidates: list[dict[str, Any]] = []
        for weight in WEIGHTS:
            m = readout(scored(panel, {name: weight}), "adaptive")
            passed = bool(
                enough
                and weight != 1.0
                and m["balanced_accuracy"]
                >= base["balanced_accuracy"] + policy.POLICY["balanced_accuracy_margin"]
                and m["accuracy"] >= base["accuracy"]
                and m["pr_auc_ap"] >= base["pr_auc_ap"]
                and m["brier_score"] <= base["brier_score"]
                and policy.direction_guard(base, m, horizon)
                and m["recall"] >= 0.40
                and m["down_recall"] >= 0.40
            )
            candidates.append(dict(weight=weight, metrics=m, eligible=passed))
        eligible = [v for v in candidates if v["eligible"]]
        best = max(
            eligible,
            key=lambda v: (
                v["metrics"]["balanced_accuracy"],
                -v["metrics"]["brier_score"],
                v["weight"],
            ),
            default=None,
        )
        choices[name] = best["weight"] if best else 1.0
        evidence[name] = dict(
            population=baseline["evidence"],
            sufficient=enough,
            candidates=candidates,
            reason="selected" if best else "rf_fallback",
        )
    return dict(weights=choices, evidence=evidence)


def require_disjoint(earlier: list[dict[str, Any]], later: list[dict[str, Any]]) -> None:
    require(
        bool(earlier)
        and bool(later)
        and not {r["sample_id"] for r in earlier} & {r["sample_id"] for r in later}
        and max(r["target_date"] for r in earlier) < min(r["input_date"] for r in later),
        "r10_chronological_overlap",
    )
