"""R11 evaluation accounting without access to private KRX inputs."""

from typing import Any

import pytest

from donghak_stock_vision.storage.adaptive_research_evaluation import describe


def rows(prefix: str) -> list[dict[str, Any]]:
    labels = [0, 1, 0, 1]
    baseline = [0.2, 0.4, 0.6, 0.8]
    improved = [0.1, 0.9, 0.2, 0.8]
    result: list[dict[str, Any]] = [
        {
            "sample_id": f"{prefix}-{i}",
            "input_date": f"2023-01-{i + 2:02d}",
            "label": label,
            "scores": {"rf": base, "model": score},
            "correct": {"rf": (base >= 0.5) == label, "model": (score >= 0.5) == label},
        }
        for i, (label, base, score) in enumerate(zip(labels, baseline, improved, strict=True))
    ]
    return result


def fixtures() -> tuple[
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
]:
    results: dict[str, dict[str, Any]] = {}
    checkpoints: dict[str, dict[str, Any]] = {}
    inferences: dict[str, dict[str, Any]] = {}
    audits: dict[str, dict[str, Any]] = {}
    for arm in ("control", "experience"):
        attempt = f"{arm}-attempt"
        model_id = f"{arm}-model"
        results[arm] = {
            "attempt": attempt,
            "arm": arm,
            "step": 0,
            "candidate": {"id": "relative_only-c1", "value": 1.0},
            "folds": [
                {"role": "0", "rows": rows(arm), "covered": 4, "models": [model_id]}
            ],
        }
        checkpoints[arm] = {"model_id": model_id, "fit_seconds": 1.5}
        inferences[arm] = {"arm": arm, "state": "accepted"}
        audits[arm] = {"attempt": attempt}
    return results, checkpoints, inferences, audits


def test_chronological_report_preserves_attempts_and_counts() -> None:
    results, checkpoints, inferences, audits = fixtures()
    actual = describe(results, checkpoints, inferences, audits, 1)
    assert actual["model_fit_count"] == 2
    assert actual["total_completed_experiments"] == 2
    for arm in ("control", "experience"):
        view = actual["arms"][arm]
        assert view["completed_experiments"] == 1
        assert view["best"]["attempt"] == f"{arm}-attempt"
        assert view["best"]["known_family_retest"] is True
        assert view["best"]["candidate"]["correct"] == 4
        assert view["best"]["paired"]["incorrect_to_correct"] == 2


def test_missing_checkpoint_rejected() -> None:
    results, checkpoints, inferences, audits = fixtures()
    del checkpoints["control"]
    with pytest.raises(Exception, match="r11_checkpoint_fits_not_one_to_one"):
        describe(results, checkpoints, inferences, audits, 1)


def test_repeated_fold_observations_rejected() -> None:
    results, checkpoints, inferences, audits = fixtures()
    results["control"]["folds"].append(
        {"role": "1", "rows": rows("control"), "covered": 0, "models": []}
    )
    with pytest.raises(Exception, match="r11_overlapping_fold_samples"):
        describe(results, checkpoints, inferences, audits, 1)
