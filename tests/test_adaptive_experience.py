import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models import adaptive_experience as policy
from donghak_stock_vision.models import adaptive_research_policy as proposals
from donghak_stock_vision.signals.dataset import sample_weights
from donghak_stock_vision.storage import adaptive_experience_plan as plans
from donghak_stock_vision.storage.adaptive_experience_fitting import bank_at
from donghak_stock_vision.storage.adaptive_experience_report import comparison
from donghak_stock_vision.storage.experience_replay import dates, sample
from donghak_stock_vision.storage.experience_replay_journal import journal
from donghak_stock_vision.storage.krx_backfill import write_new


def outcome(day: str, label: int, score: float) -> dict[str, Any]:
    start = date.fromisoformat(day)
    entry, target, release = [(start + timedelta(days=i)).isoformat() for i in range(1, 4)]
    return dict(
        ticker="066570",
        input_day=day,
        entry=entry,
        target=target,
        available_day=release,
        label=label,
        scores=dict(rf=score),
        horizon=1,
        outcome_sessions=[target],
        status="binary",
    )


def test_failure_weighting_preserves_all_rows_and_source_mass() -> None:
    older = [outcome("2022-04-05", 0, 0.4), outcome("2022-04-06", 1, 0.6)]
    newer = [
        outcome("2025-09-04", 0, 0.9),
        outcome("2025-09-12", 0, 0.2),
        outcome("2025-09-16", 1, 0.2),
    ]
    a, b = [
        [sample(r["ticker"], r["input_day"], (0.5,), r) for r in source]
        for source in (older, newer)
    ]
    rows, factors = policy.training_population(a, b, newer, "false_positive", 0.30, 2.0)
    assert rows == a + b
    w = sample_weights(rows, factors=factors)
    assert sum(w[:2]) / sum(w) == pytest.approx(0.70)
    assert sum(w[2:]) / sum(w) == pytest.approx(0.30)
    assert w[2] == pytest.approx(w[3] * 2)
    assert w[3] == pytest.approx(w[4])
    with pytest.raises(ValueError, match="duplicate"):
        policy.training_population(a, a + b, older + newer, "natural", 0.30, 2.0)
    with pytest.raises(ValueError, match="invalid_sample_weight_factors"):
        sample_weights(rows, factors=[1.0, 1.0, -1.0, 1.0, 1.0])


def test_r14_maturity_and_original_bank_release_guard(tmp_path: Path) -> None:
    tmp_path.chmod(0o700)
    first = outcome("2025-09-01", 0, 0.6)
    features = (0.5,)
    hashes = dict(feature_hash=digest(features), source_pin=digest("fixture"))
    with journal(tmp_path, digest("r14"), write=True) as log:
        log.append("forecast", "p", hashes | dict(features=features))
        log.append(
            "experience",
            "p",
            first
            | hashes
            | dict(
                prediction_id="p",
                evaluation_id="e",
                forecast_seal=log.get("forecast")["p"]["seal"],
            ),
        )
        prior = sample(first["ticker"], first["input_day"], features, first)
        stored = dict(rows=[dict(sample=prior.to_dict(), release=first["available_day"])])
        assert bank_at(log, first["available_day"], 1, stored) == ([], [], [])
        a, b, selected = bank_at(log, "2025-09-05", 1, stored)
        assert a == b == [prior]
        assert selected[0]["evaluation_id"] == "e"
        assert bank_at(log, "2025-09-05", 5, stored)[1] == []


def test_preregistered_windows_purge_release_before_next_selection() -> None:
    start = date(2025, 11, 5)
    days = [
        (start + timedelta(days=i)).isoformat()
        for i in range(240)
        if (start + timedelta(days=i)).weekday() < 5
    ]
    windows = plans.windows(dict(days=days, anchors=list(range(len(days) - 8))))
    for h, rounds in windows.items():
        for earlier, later in zip(rounds, rounds[1:], strict=False):
            assert dates(days, days.index(earlier["last"]), int(h))[2] < later["start"]
            assert set(earlier["anchors"]).isdisjoint(later["anchors"])


def test_comparison_pairs_only_common_binary_rows() -> None:
    one = outcome("2025-09-01", 1, 0.75)
    two = outcome("2025-09-12", 0, 0.75)
    two["scores"]["control"] = 0.25
    neutral = one | dict(status="neutral", scores=dict(rf=0.4, control=0.6))
    result = comparison([one, two, neutral], ["rf", "control"])
    assert result["rows"] == result["anchors"] == 1
    assert result["models"]["rf"]["correct"] == 0
    assert result["models"]["control"]["correct"] == 1
    assert not policy.passes(result["models"]["control"], result["models"]["rf"])


def test_external_head_rejects_rolled_back_replay(tmp_path: Path) -> None:
    root, pins = tmp_path / "run", tmp_path / "pins"
    root.mkdir(mode=0o700)
    pins.mkdir(mode=0o700)
    plan = pins / "plan.pin"
    with journal(root, digest("r15"), write=True) as log:
        log.append("round", "a", {"actual": True})
        write_new(plans.head_path(plan), log.head)
        plans.verify_receipt(plan, log)
        log.append("round", "b", {"actual": True})
        plans.verify_receipt(plan, log)
        plans.publish_receipt(plan, log)
    empty = tmp_path / "rollback"
    empty.mkdir(mode=0o700)
    with journal(empty, digest("r15"), write=True) as older:
        older.append("round", "a", {"actual": True})
        with pytest.raises(ValueError, match="rollback"):
            plans.verify_receipt(plan, older)


def test_adaptive_catalog_rejects_repeat_and_off_catalog_candidate() -> None:
    history = [dict(candidate=policy.SEARCH[0], experiment_id=digest("prior"))]
    schema = proposals.prompt(history, [], 5, catalog=policy.SEARCH)[1]
    assert policy.SEARCH[0]["id"] not in schema["properties"]["candidate"]["enum"]
    for candidate in (policy.SEARCH[0]["id"], "c10-repeat"):
        with pytest.raises(ValueError, match="candidate_not_available"):
            proposals.choose(
                json.dumps(
                    dict(
                        candidate=candidate,
                        reason="respond_to_bias",
                        hypothesis="fewer_false_positives",
                        evidence="prior_1",
                    )
                ),
                history,
                [],
                catalog=policy.SEARCH,
            )
