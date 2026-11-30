"""Regression guards for temporal roles, calibration diagnostics and frozen thresholds."""

from datetime import date, timedelta
from typing import Any

import pytest

from donghak_stock_vision.models import stacking_calibration as owner
from donghak_stock_vision.models.failure_feedback import readout


def _dates(n: int) -> list[str]:
    return [(date(2022, 1, 1) + timedelta(days=i)).isoformat() for i in range(n)]


def _panel(days: list[str], start: int, end: int) -> list[dict[str, Any]]:
    return [
        dict(
            sample_id=f"{i}/{t}",
            ticker=f"{t + 1:06d}",
            input_date=days[i],
            target_date=days[i + 2],
            label=(i + t) % 2,
        )
        for i in range(start, end - 1)
        for t in range(8)
    ]


def test_chronological_roles_exclude_target_overlap_and_require_three_panels() -> None:
    days = _dates(240)
    panels = [_panel(days, 0, 70), _panel(days, 72, 142), _panel(days, 144, 214)]
    assert [r["role"] for r in owner.roles(panels, days, 1)] == [
        "meta",
        "calibration",
        "validation",
    ]
    with pytest.raises(ValueError, match="r9_role_minimum"):
        owner.roles(panels[:2], days, 5)
    with pytest.raises(ValueError, match="r9_role_chronology"):
        owner.roles([panels[0], _panel(days, 70, 140), panels[2]], days, 1)


def test_probability_metrics_remain_fixed_when_only_threshold_changes() -> None:
    rows = [
        dict(label=y, scores={"model": p})
        for y, p in [(0, 0.41), (1, 0.46), (1, 0.49), (0, 0.44)] * 10
    ]
    a = readout(rows, "model")
    b = readout(rows, "model", threshold=0.45)
    assert a["up_predictions"] == 0 and b["up_predictions"] == 20
    assert a["balanced_accuracy"] == 0.5 and b["balanced_accuracy"] == 1
    assert a["pr_auc_ap"] == b["pr_auc_ap"]
    assert a["brier_score"] == b["brier_score"]
    assert owner.calibration(rows, "model")["slope"] is not None
    constant = [dict(label=r["label"], scores={"model": 0.46}) for r in rows]
    assert owner.calibration(constant, "model")["slope"] is None


def test_threshold_grid_abstains_when_no_pair_of_recalls_passes() -> None:
    rows = [dict(label=y, scores={"model": 0.46, "rf": 0.65 if y else 0.35}) for y in [0, 1] * 20]
    selection = owner.threshold_selection(rows)
    assert selection["selected"] is None
    assert [x["threshold"] for x in selection["candidates"]] == list(owner.THRESHOLDS)
    assert all(not x["eligible"] for x in selection["candidates"])


def test_drift_and_prior_transform_are_descriptive_and_monotonic() -> None:
    assert owner.drift([0.4, 0.6], [0.4, 0.6]) == dict(ks=0, wasserstein=0, psi=0)
    shift = owner.drift([0.4, 0.4], [0.6, 0.6])
    assert shift["ks"] == 1
    assert shift["wasserstein"] == pytest.approx(0.2)
    original = [0.1, 0.5, 0.9]
    corrected = owner.prior_adjust(original, 0.4, 0.5)
    assert sorted(corrected) == corrected
    assert all(b > a for a, b in zip(original, corrected, strict=True))
