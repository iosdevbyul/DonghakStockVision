"""Small deterministic tests for R10 routing, not evidence of market performance."""

import pytest

from donghak_stock_vision.models.regime_ensemble import require_disjoint
from donghak_stock_vision.models.regime_specialists import route, select


def row(key: str, day: str, end: str, *, available: bool = True) -> dict[str, object]:
    return dict(
        sample_id=key,
        ticker="synthetic",
        input_date=day,
        target_date=end,
        label=1,
        regimes=["sideways"],
        scores={
            "rf": 0.3,
            "relative_only": 0.7,
            "combined": 0.6,
            "specialist": 0.8,
            "specialist_blend": 0.55,
        },
        specialist_available=available,
    )


def test_first_panel_falls_back_without_prior_evidence() -> None:
    selected = select([], 1)
    assert set(selected["choices"].values()) == {"rf"}
    result = route([row("a", "2023-01-02", "2023-01-04")], selected["choices"])
    assert result[0]["selected_arm"] == "rf"
    assert result[0]["scores"]["adaptive"] == 0.3


def test_unavailable_specialist_falls_back_to_rf() -> None:
    result = route(
        [row("a", "2023-01-02", "2023-01-04", available=False)],
        {"sideways": "specialist"},
    )
    assert result[0]["selected_arm"] == "rf"
    assert result[0]["correct"]["adaptive"] is False


def test_available_specialist_and_blend_use_locked_choice() -> None:
    rows = [row("a", "2023-01-02", "2023-01-04")]
    assert route(rows, {"sideways": "specialist"})[0]["scores"]["adaptive"] == 0.8
    assert route(rows, {"sideways": "specialist_blend"})[0]["scores"]["adaptive"] == 0.55


def test_chronological_boundary_and_duplicate_rejection() -> None:
    earlier = [row("a", "2023-01-02", "2023-01-04")]
    require_disjoint(earlier, [row("b", "2023-01-05", "2023-01-09")])
    with pytest.raises(ValueError, match="r10_chronological_overlap"):
        require_disjoint(earlier, [row("b", "2023-01-04", "2023-01-06")])
    with pytest.raises(ValueError, match="r10_chronological_overlap"):
        require_disjoint(earlier, [row("a", "2023-01-05", "2023-01-09")])
