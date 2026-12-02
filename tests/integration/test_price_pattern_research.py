"""Historical pattern leakage, ablation and checkpoint custody on fixtures."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.features.price_patterns import price_window
from donghak_stock_vision.models.price_pattern_research import Analog, candidate, normalized, search
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage.price_pattern_fit import add_scores
from donghak_stock_vision.storage.research_checkpoint import verified_estimator

AT = datetime(2026, 1, 1, tzinfo=UTC)
BEGIN = date(2023, 1, 2)


def fixture_sample(i: int, ticker: str = "005930") -> Sample:
    day = BEGIN + timedelta(days=i)
    end = day + timedelta(days=3)
    return Sample(
        ticker,
        day,
        AT,
        (i / 100.0, i % 2),
        "up" if i % 2 else "down",
        i % 2,
        day + timedelta(days=2),
        end,
        AT,
        "labeled",
        digest(i),
        (day + timedelta(days=2), end),
    )


def test_normalized_price_path_reuses_prefix_and_preserves_late_availability() -> None:
    bars = [
        DailyBar(
            "005930",
            BEGIN + timedelta(days=i),
            100 + i,
            103 + i,
            98 + i,
            101 + i,
            100 + i,
            1000 + i,
            "fixture",
            "KOSPI",
            "unadjusted",
            AT,
        )
        for i in range(5)
    ]
    a, path = price_window(bars, AT)
    scaled = [
        replace(b, open=b.open * 5, high=b.high * 5, low=b.low * 5, close=b.close * 5) for b in bars
    ]
    b, second = price_window(scaled, AT)
    assert a == pytest.approx(b)
    assert normalized(path, returns=False) == pytest.approx(normalized(second, returns=False))
    assert normalized(path, returns=True) != normalized(path, returns=False)
    with pytest.raises(ValueError, match="window_unavailable"):
        price_window([*bars[:-1], replace(bars[-1], collected_at=AT + timedelta(days=1))], AT)


def test_search_excludes_open_or_overlapping_outcomes_and_future_collection() -> None:
    def analog(i: int, dist: float, ticker: str = "000660") -> Analog:
        return Analog(fixture_sample(i, ticker), str(i), BEGIN.isoformat(), (dist,), i / 1000)

    valid = [analog(0, 0.1), analog(1, 0.2), analog(6, 0.3), analog(12, 0.4)]
    pending = analog(16, 0.0)
    pending = replace(
        pending, sample=replace(pending.sample, label_available_at=AT + timedelta(days=1))
    )
    same_ticker = analog(20, 0.01, "005930")
    query = analog(30, 0.0, "005930")
    matches = search([*valid, pending, same_ticker, query], [query], AT)[0]
    assert matches is not None
    assert matches["ids"] == ["0", "6", "12"]
    assert matches["n"] == 3 and matches["down"] == 3
    assert search([*valid[:2], pending, same_ticker], [query], AT) == [None]


def test_rf_fallback_uses_exact_retained_score() -> None:
    rows = [{"scores": {"rf": 0.22}, "direct": {}}, {"scores": {"rf": 0.75}, "direct": {}}]
    add_scores(rows, "path20", [None, 0.4])
    assert [r["scores"]["path20"] for r in rows] == [0.22, 0.4]
    assert [r["direct"]["path20"] for r in rows] == [False, True]


def test_projected_model_verification_and_exact_checkpoint_reuse(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir(mode=0o700)
    oof._put(tmp_path, "test_plan", {"version": "fixture"})
    names = ["fraction", "alternating"]
    cfg = dict(candidate=candidate("rf_price_pattern").to_dict(), features=names)
    plan: dict[str, Any] = dict(code=provenance(), total_fit_ceiling=1)
    data = [fixture_sample(i) for i in range(100)]
    fitted, ckpt = oof._fit(tmp_path, plan, "identity", 1, cfg, data, projected=True)
    assert fitted.n_features_in_ == 2
    reused, same = oof._fit(tmp_path, plan, "identity", 1, cfg, data, projected=True)
    assert reused.n_features_in_ == 2 and same == ckpt
    assert len(oof._records(tmp_path, "oof_fit_started")) == 1
    with pytest.raises(ValueError, match="checkpoint_estimator_contract"):
        verified_estimator(
            tmp_path / ckpt["checkpoint"],
            ckpt["model_id"],
            "random_forest",
            plan["code"]["versions"],
            feature_names=("only-one",),
        )
    with pytest.raises(ValueError, match="checkpoint_pin_mismatch"):
        verified_estimator(
            tmp_path / ckpt["checkpoint"],
            "0" * 64,
            "random_forest",
            plan["code"]["versions"],
            feature_names=tuple(names),
        )


def test_report_keeps_pinned_oof_references_and_rejects_misaligned_scores() -> None:
    from donghak_stock_vision.storage.price_pattern_readout import METHODS, RETAINED_OOF, _combine

    rows: list[dict[str, Any]] = []
    for i, label in enumerate((0, 1)):
        day = (BEGIN + timedelta(days=i)).isoformat()
        end = (BEGIN + timedelta(days=i + 2)).isoformat()
        rf = 0.25 if label == 0 else 0.75
        scores = dict.fromkeys(METHODS, rf)
        scores["second"] = 0.5
        scores["equal_weight"] = (rf + 0.5) / 2
        rows.append(
            dict(
                sample_id=str(i),
                input_date=day,
                target_date=end,
                ticker="005930",
                motif="sideways",
                regimes=["sideways"],
                actual_return=0.02 if label else -0.01,
                reference_price=100,
                actual_price=102 if label else 99,
                windows=[5],
                relative_available=True,
                label=label,
                scores=scores,
                direct={k: False for k in METHODS if k not in RETAINED_OOF},
                predictions={k: int(p >= 0.5) for k, p in scores.items()},
                correct={k: int(p >= 0.5) == label for k, p in scores.items()},
                analogs=dict.fromkeys(
                    (
                        "path5",
                        "path10",
                        "path20",
                        "path60",
                        "returns20",
                        "mixed20",
                        "other_ticker20",
                    )
                ),
            )
        )
    result = dict(
        horizon=1,
        folds=[dict(rows=rows)],
        references={},
        archive_labeled=2,
        excluded_source_rows={},
    )
    measured = _combine(result)
    assert measured["models"]["second"]["applied"] == 2
    assert measured["models"]["equal_weight"]["metrics"]["correct"] == 2
    rows[0]["scores"]["equal_weight"] = 0.4
    with pytest.raises(ValueError, match="price_pattern_score_or_fallback_binding"):
        _combine(result)


def test_archived_execution_code_verifies_content_without_loading_it(tmp_path: Path) -> None:
    from donghak_stock_vision.storage.price_pattern_study import _verify_archive

    package = tmp_path / "donghak_stock_vision"
    package.mkdir()
    path = package / "worker.py"
    content = "raise RuntimeError('archive must remain read-only')"
    path.write_text(content)
    plan = dict(code=dict(implementation_hash=digest({"worker.py": content})))
    _verify_archive(tmp_path.resolve(), plan)
    path.write_text("tampered")
    with pytest.raises(ValueError, match="price_pattern_execution_archive_hash"):
        _verify_archive(tmp_path.resolve(), plan)
