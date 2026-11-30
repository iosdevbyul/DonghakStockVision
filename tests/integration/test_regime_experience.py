"""Advisory records are measured comparisons, not selectable experiments."""

from typing import Any

import pytest

from donghak_stock_vision.storage.regime_experience import compact, delta


def panel() -> dict[str, Any]:
    baseline = dict(
        n=100,
        correct=50,
        balanced_accuracy=0.5,
        pr_auc_ap=0.5,
        roc_auc=0.5,
        brier_score=0.25,
    )
    candidate = baseline | dict(
        correct=55,
        balanced_accuracy=0.55,
        pr_auc_ap=0.56,
        roc_auc=0.57,
        brier_score=0.24,
    )
    return {"summaries": {"rf": {"metrics": baseline}, "blend": {"metrics": candidate}}}


def test_measured_delta() -> None:
    assert delta(panel(), "rf", "blend") == dict(
        n=100,
        correct_delta=5,
        ba_delta=0.05,
        ap_delta=0.06,
        auc_delta=0.07,
        brier_delta=-0.01,
    )


def test_reject_unmatched_counts() -> None:
    value = panel()
    value["summaries"]["blend"]["metrics"]["n"] = 99
    with pytest.raises(ValueError, match="experience_population_mismatch"):
        delta(value, "rf", "blend")


def test_compact_advice_does_not_forge_experiment_identity() -> None:
    result = compact(
        dict(
            lessons=[
                dict(
                    topic="relative_features",
                    recommendation="Test separately.",
                    panels=[delta(panel(), "rf", "blend")],
                ),
                dict(
                    topic="distribution_shift",
                    recommendation="Check stability.",
                    oof_up_rate=0.46,
                    development_up_rate=0.54,
                ),
            ]
        )
    )
    assert result == [
        dict(
            topic="relative_features",
            advice="Test separately.",
            auc_deltas=[0.07],
            ba_deltas=[0.05],
        ),
        dict(topic="distribution_shift", advice="Check stability.", up_rates=[0.46, 0.54]),
    ]
    assert all("experimentId" not in item for item in result)
