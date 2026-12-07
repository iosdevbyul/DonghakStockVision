from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from donghak_stock_vision.data.learning import Sample
from donghak_stock_vision.features.predictive_signals import NAMES
from donghak_stock_vision.models import experience_distribution as policy
from donghak_stock_vision.signals.dataset import sample_weights
from donghak_stock_vision.storage.distribution_experience_report import boundary
from donghak_stock_vision.storage.experience_replay import sample


def observations(prior: bool) -> tuple[list[Sample], list[dict[str, Any]]]:
    rows, results = [], []
    first = date(2023 if prior else 2025, 9, 1)
    for i in range(40):
        day = first + timedelta(days=i // 2)
        ticker_index = (i % 7) if i >= 14 else i % 2
        ticker = f"{ticker_index + (10 if prior else 1):06}"
        # Keep both securities on the same day and preserve independent market-day anchors.
        vector = [i / 200 for _ in NAMES]
        vector[4] = (0.006, 0.018, 0.03)[i % 3]
        vector[9] = (-0.04, 0.01, 0.04)[i % 3]
        anchor = day.isoformat()
        label = int(i % (3 if prior else 2) == 0)
        row = dict(
            label=label,
            entry=(day + timedelta(days=1)).isoformat(),
            target=(day + timedelta(days=2)).isoformat(),
            available_day=(day + timedelta(days=3)).isoformat(),
            outcome_sessions=[(day + timedelta(days=2)).isoformat()],
            scores=dict(fixed=0.5),
        )
        rows.append(sample(ticker, anchor, tuple(vector), row))
        results.append(row)
    return rows, results


def test_effective_weights_and_all_caps_share_the_full_population() -> None:
    prior, _ = observations(True)
    recent, evidence = observations(False)
    all_rows, factors, profile = policy.weighted(prior, recent, evidence, 0.05, "combined")
    assert all_rows == prior + recent
    actual = sample_weights(all_rows, factors=factors)
    adjusted = [
        w * len(all_rows) / (2 * sum(s.label == a.label for s in all_rows))
        for w, a in zip(actual, all_rows, strict=True)
    ]
    fraction = sum(adjusted[len(prior) :]) / sum(adjusted)
    assert profile["effective"] == pytest.approx(fraction)
    assert profile["input_mass"] != pytest.approx(fraction)
    for key, cap in policy.CAPS.items():
        assert max(profile["concentration"][key].values()) <= cap + 1e-8
    assert 1 < profile["ess"]["experience"] <= len(recent)
    with pytest.raises(ValueError, match="r15_duplicate_or_single_class_training"):
        policy.weighted(prior, recent + recent[:1], evidence + evidence[:1], 0.05, "blend")


def test_infeasible_cap_does_not_drop_observations() -> None:
    with pytest.raises(ValueError, match="r18_infeasible_cap"):
        policy.capped([2, 1, 7], ["a", "a", "b"], 0.3)


def test_boundary_counts_both_flip_directions_and_real_errors() -> None:
    results = [
        dict(label=y, scores={"fixed": a, "r18": b})
        for y, a, b in [(1, 0.499, 0.5), (1, 0.51, 0.49), (0, 0.4, 0.42), (1, 0.45, 0.38)]
    ]
    metric = boundary(results, "r18")
    assert metric["directions"] == {"down_to_up": 1, "up_to_down": 1}
    assert metric["errors"] == dict(both_correct=1, candidate_only=1, fixed_only=1, both_wrong=1)
    assert sum(metric["candidate"]["buckets"]) == 4
    assert metric["agreement"] == metric["changed_accuracy"] == 0.5


def test_chronological_pool_uses_newly_released_results_and_only_matured_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from donghak_stock_vision.storage import distribution_experience as study
    from donghak_stock_vision.storage.experience_replay_journal import journal

    old_root, next_root = tmp_path.resolve() / "old", tmp_path.resolve() / "next"
    old_root.mkdir(mode=0o700)
    next_root.mkdir(mode=0o700)
    ticker = "001620"

    def row(key: str, day: str, start: str, end: str, available: str) -> dict[str, Any]:
        return dict(
            ticker=ticker,
            prediction_id=key,
            evaluation_id=key,
            input_day=day,
            entry=start,
            target=end,
            available_day=available,
            released_day=available,
            outcome_sessions=[end],
            horizon=1,
            label=1,
            scores={"new_only": 0.51},
        )

    prefix = row("prior", "2025-10-28", "2025-10-29", "2025-10-30", "2025-10-31")
    concealed = row("unavailable", "2025-11-03", "2025-11-04", "2025-11-05", "2025-11-07")
    fresh = row("new", "2025-11-05", "2025-11-06", "2025-11-07", "2025-11-10")
    monkeypatch.setattr(study, "rows_for", lambda *args: [prefix, concealed])
    with (
        journal(old_root, "prior", write=True) as prior,
        journal(next_root, "next", write=True) as new,
    ):
        prior.append("forecast", "prior", dict(features=[0.0 for _ in NAMES]))
        prior.append("forecast", "unavailable", dict(features=[0.0 for _ in NAMES]))
        new.append("forecast", "new", dict(features=[0.0 for _ in NAMES]))
        new.append("experience", "new", fresh)
        picked, _, ids = study.experience(new, prior, {ticker}, 1, "2025-11-06", "2025-11-05")
        assert ids == ["prior"] and picked[0]["scores"]["fixed"] == 0.51
        _, _, on_release = study.experience(new, prior, {ticker}, 1, "2025-11-10", "2025-11-05")
        assert "new" not in on_release
        _, _, mature = study.experience(new, prior, {ticker}, 1, "2025-11-11", "2025-11-05")
        assert "new" in mature


def test_inactive_cap_reuses_the_exact_weight_recipe() -> None:
    prior, _ = observations(True)
    recent, evidence = observations(False)
    _, plain, plain_profile = policy.weighted(prior, recent, evidence, 0.05, "blend")
    _, capped_factors, capped_profile = policy.weighted(prior, recent, evidence, 0.05, "date_cap")
    assert max(plain_profile["concentration"]["date"].values()) < policy.CAPS["date"]
    assert capped_factors == plain and capped_profile == plain_profile
