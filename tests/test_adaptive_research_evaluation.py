"""R11 evaluation accounting without private KRX inputs."""

from typing import Any

import pytest

from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models import predictive_research as metrics
from donghak_stock_vision.models.adaptive_research_policy import CATALOG
from donghak_stock_vision.storage.adaptive_research_evaluation import describe
from donghak_stock_vision.storage.adaptive_research_fitting import fit_identity

PIN = digest("test-r11")
HORIZON = 5
CHOICE = next(c for c in CATALOG if c["id"] == "relative_only-c1.0")
Ledger = dict[str, dict[str, dict[str, Any]]]


def rows(prefix: str) -> list[dict[str, Any]]:
    labels = [0, 1, 0, 1]
    baseline = [0.2, 0.4, 0.6, 0.8]
    improved = [0.1, 0.9, 0.2, 0.8]
    return [
        dict(
            sample_id=f"{prefix}-{i}",
            ticker="000001",
            input_date=f"2023-01-{i + 2:02d}",
            reference_date=f"2023-01-{i + 1:02d}",
            target_date=f"2023-01-{i + 10:02d}",
            label=label,
            reference_price=100.0,
            actual_price=102.0 if label else 98.0,
            actual_return=0.02 if label else -0.02,
            regimes=["normal_volatility"],
            route="all",
            scores={"rf": base, "model": score},
            correct={"rf": (base >= 0.5) == label, "model": (score >= 0.5) == label},
        )
        for i, (label, base, score) in enumerate(zip(labels, baseline, improved, strict=True))
    ]


@pytest.fixture
def ledger() -> Ledger:
    kinds = (
        "r11_attempt",
        "r11_inference_started",
        "r11_inference",
        "r11_worker_started",
        "r11_audit",
        "r11_result",
        "r11_fit_binding",
        "oof_fit_started",
        "oof_checkpoint",
    )
    records: Ledger = {name: {} for name in kinds}
    for arm, cost in (("control", 1.5), ("experience", 3.0)):
        attempt, entry, response = f"{arm}-attempt", f"{arm}-entry", f"{arm}-receipt"
        slot = digest(dict(plan=PIN, arm=arm, step=0))
        fields = dict(plan=PIN, arm=arm, step=0, slot=slot)
        records["r11_inference_started"][entry] = fields | {"evidence": {"catalog": "catalog_only"}}
        records["r11_inference"][response] = fields | dict(
            started=entry,
            state="accepted",
            selection=dict(
                evidence_key="catalog", evidence_id="catalog_only", hypothesis="higher_ba"
            ),
            candidate=CHOICE,
            metadata=dict(inference_calls=1, inference_seconds=2.1),
        )
        records["r11_attempt"][attempt] = fields | dict(inference=response, candidate=CHOICE)
        records["r11_worker_started"][attempt] = dict(attempt=attempt, plan=PIN)
        records["r11_audit"][attempt] = dict(
            attempt=attempt,
            returncode=0,
            reason=None,
            wall_seconds=4.0,
            compute_reservation=dict(release_confirmed=True, queue_wait_seconds=0.2),
        )
        panels = []
        for role in ("0", "1"):
            identity = fit_identity(attempt, role, "all")
            panel = rows(role)
            common = dict(identity=identity, horizon=HORIZON, config={}, training_population=7)
            records["r11_fit_binding"][identity] = common | dict(
                attempt=attempt, fold=role, regime="all", applied=4, r10_exact_setting_ids=["r10"]
            )
            records["oof_fit_started"][identity] = dict(identity=identity, started_at="start")
            records["oof_checkpoint"][identity] = common | dict(
                model_id="identical-sha", fit_seconds=cost, started_at="start"
            )
            panels.append(
                dict(
                    role=role,
                    rows=panel,
                    covered=4,
                    models=[dict(identity=identity, model_id="identical-sha", reused=False)],
                    baseline=metrics.summary(panel, "rf"),
                    metrics=metrics.summary(panel, "model"),
                )
            )
        records["r11_result"][attempt] = dict(
            attempt=attempt, arm=arm, step=0, candidate=CHOICE, folds=panels
        )
    return records


def test_duplicate_sha_is_counted_by_fit_and_owned_by_arm(ledger: Ledger) -> None:
    actual = describe(ledger, 1, PIN, HORIZON)
    assert actual["model_fit_count"] == actual["fit_starts"] == 4
    assert actual["total_completed_experiments"] == 2
    assert actual["comparable_population"] and actual["state"] == "COMPLETE"
    for arm, cost in (("control", 3.0), ("experience", 6.0)):
        view = actual["arms"][arm]
        assert view["fit_seconds"] == cost
        assert view["checkpoint_reuses"] == 0
        assert view["new_fits"] == 2
        assert view["best"]["attempt"] == f"{arm}-attempt"
        assert view["best"]["retest_scope"] == "exact_r10"
        assert view["best"]["candidate"]["correct"] == 8
        assert view["best"]["paired"]["incorrect_to_correct"] == 4


def test_missing_checkpoint_is_rejected(ledger: Ledger) -> None:
    identity = fit_identity("control-attempt", "0", "all")
    del ledger["oof_checkpoint"][identity]
    with pytest.raises(KeyError, match=identity):
        describe(ledger, 1, PIN, HORIZON)


def test_fit_cannot_be_attributed_to_another_attempt(ledger: Ledger) -> None:
    control = ledger["r11_result"]["control-attempt"]["folds"][0]
    experience = ledger["r11_result"]["experience-attempt"]["folds"][0]
    experience["models"] = control["models"]
    with pytest.raises(ValueError, match="r11_checkpoint_fits_not_one_to_one"):
        describe(ledger, 1, PIN, HORIZON)


def test_repeated_fold_observations_rejected(ledger: Ledger) -> None:
    ledger["r11_result"]["control-attempt"]["folds"][1]["rows"] = rows("0")
    with pytest.raises(ValueError, match="r11_overlapping_fold_samples"):
        describe(ledger, 1, PIN, HORIZON)


@pytest.mark.parametrize("field", ["actual_price", "label", "rf", "sample_id"])
def test_arms_require_exact_population(ledger: Ledger, field: str) -> None:
    row = ledger["r11_result"]["control-attempt"]["folds"][0]["rows"][0]
    if field == "rf":
        row["scores"]["rf"] = 0.3
    else:
        row[field] = {"actual_price": 97.0, "label": 1, "sample_id": "other"}[field]
    with pytest.raises(ValueError, match="r11_comparison_population_mismatch"):
        describe(ledger, 1, PIN, HORIZON)


def test_worker_without_release_is_preserved_without_credit(ledger: Ledger) -> None:
    del ledger["r11_audit"]["control-attempt"]
    actual = describe(ledger, 1, PIN, HORIZON)
    assert actual["state"] == "BLOCKED"
    assert actual["model_fit_count"] == 4
    assert actual["arms"]["control"]["completed_experiments"] == 0
    assert actual["arms"]["control"]["activity"][0]["status"] == "unverified"
    assert actual["arms"]["experience"]["completed_experiments"] == 1
