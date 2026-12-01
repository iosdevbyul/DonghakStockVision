"""Research-only model routing from previously observed chronological panels."""

from typing import Any

from donghak_stock_vision.models import predictive_research as policy
from donghak_stock_vision.models.failure_feedback import readout
from donghak_stock_vision.models.regime_ensemble import REGIMES, trend

CANDIDATES = ("relative_only", "combined", "specialist", "specialist_blend")


def eligible(base: dict[str, Any], candidate: dict[str, Any], horizon: int) -> bool:
    return bool(
        candidate["balanced_accuracy"] is not None
        and candidate["balanced_accuracy"]
        >= base["balanced_accuracy"] + policy.POLICY["balanced_accuracy_margin"]
        and candidate["accuracy"] >= base["accuracy"]
        and candidate["pr_auc_ap"] >= base["pr_auc_ap"]
        and candidate["brier_score"] <= base["brier_score"]
        and candidate["recall"] >= 0.4
        and candidate["down_recall"] >= 0.4
        and policy.direction_guard(base, candidate, horizon)
    )


def select(panels: list[list[dict[str, Any]]], horizon: int) -> dict[str, Any]:
    choices: dict[str, str] = {}
    details: dict[str, Any] = {}
    for name in REGIMES:
        rows = [r for panel in panels for r in panel if trend(r) == name]
        candidates = []
        for arm in CANDIDATES:
            matched = [r for r in rows if arm in r["scores"]]
            if arm.startswith("specialist"):
                matched = [r for r in matched if r["specialist_available"]]
            base = policy.summary(matched, "rf")
            measured = policy.summary(matched, arm)
            enough = policy.meets_population(base)
            fold_checks = []
            for panel in panels:
                ids = {r["sample_id"] for r in panel}
                part = [r for r in matched if r["sample_id"] in ids]
                left = policy.summary(part, "rf")
                if policy.meets_population(left):
                    right = readout(part, arm)
                    fold_checks.append(
                        right["balanced_accuracy"] >= left["metrics"]["balanced_accuracy"]
                    )
            passed = bool(
                enough
                and eligible(base["metrics"], measured["metrics"], horizon)
                and all(fold_checks)
            )
            candidates.append(
                dict(
                    arm=arm,
                    rows=len(matched),
                    evidence=base["evidence"],
                    metrics=measured["metrics"],
                    baseline=base["metrics"],
                    sufficient=enough,
                    eligible=passed,
                    fold_checks=fold_checks,
                )
            )
        best = max(
            (v for v in candidates if v["eligible"]),
            key=lambda v: (
                v["metrics"]["balanced_accuracy"] - v["baseline"]["balanced_accuracy"],
                -v["metrics"]["brier_score"],
                v["arm"],
            ),
            default=None,
        )
        choices[name] = best["arm"] if best else "rf"
        details[name] = candidates
    return dict(choices=choices, evidence=details)


def route(rows: list[dict[str, Any]], choices: dict[str, str]) -> list[dict[str, Any]]:
    output = []
    for row in rows:
        arm = choices.get(trend(row), "rf")
        if arm.startswith("specialist") and not row["specialist_available"]:
            arm = "rf"
        scores = row["scores"] | {"adaptive": row["scores"][arm]}
        output.append(
            row
            | dict(
                selected_arm=arm,
                scores=scores,
                predictions={k: int(v >= 0.5) for k, v in scores.items()},
                correct={k: int(v >= 0.5) == row["label"] for k, v in scores.items()},
            )
        )
    return output
