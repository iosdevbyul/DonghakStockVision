"""Pinned walk-forward splitting, row joins and one-shot fit custody."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.storage import oof_research as owner


def population(horizon: int) -> tuple[list[str], list[Sample]]:
    dates = [date(2022, 1, 1) + timedelta(days=i) for i in range(369)]
    rows = [
        Sample(
            f"{j + 1:06d}",
            day,
            datetime.combine(dates[i + 1], datetime.min.time(), UTC),
            (float(j),),
            "up",
            (i + j) % 2,
            dates[i + 2],
            dates[i + horizon + 1],
            datetime(2026, 1, 1, tzinfo=UTC),
            "labeled",
            digest([i, j]),
            tuple(dates[i + 2 : i + horizon + 2]),
        )
        for i, day in enumerate(dates[: -horizon - 1])
        for j in range(8)
    ]
    return [d.isoformat() for d in dates], rows


@pytest.mark.parametrize(("horizon", "expected"), [(1, 3), (5, 2)])
def test_fold_is_expanding_purged_and_embargoed(horizon: int, expected: int) -> None:
    days, rows = population(horizon)
    result = design.folds(days, rows, horizon)
    assert len(result) == expected
    all_validation: set[str] = set()
    for f, train, holdout in result:
        assert f["training_population"] == design.population(train)
        assert f["validation_population"] == design.population(holdout)
        assert f["anchors"] >= 20 and f["purged_training_rows"] > 0
        assert f["training_end_exclusive"] < f["start"]
        assert all(
            r.label_end is not None and r.label_end.isoformat() < f["training_end_exclusive"]
            for r in train
        )
        for a, b in f["prior_embargoes"]:
            assert all(
                r.trading_date.isoformat() > b
                or r.label_end is not None
                and r.label_end.isoformat() < a
                for r in train
            )
        represented = {design.key(s) for s in holdout}
        assert not all_validation & represented
        all_validation.update(represented)
    with pytest.raises(ValueError, match="oof_source_alignment"):
        design.folds(days, [*rows, rows[-1]], horizon)


def test_join_validates_every_base_score() -> None:
    _, rows = population(1)
    row = rows[0]
    k = design.key(row)
    assert design.vectors([row], {"second": {k: 0.8}, "rf": {k: 0.2}})[0].values == (0.2, 0.8)
    with pytest.raises(ValueError, match="oof_missing_or_duplicate_scores"):
        design.vectors([row], {"rf": {k: 0.2}, "second": {}})
    with pytest.raises(ValueError, match="oof_invalid_score"):
        design.vectors([row], {"rf": {k: 0.2}, "second": {k: float("nan")}})


def test_unsigned_fit_is_never_repeated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, rows = population(1)
    monkeypatch.setattr(
        owner,
        "_one",
        lambda root, kind, key: {"identity": key} if kind == "oof_fit_started" else None,
    )
    config: dict[str, Any] = {"candidate": owner.META.to_dict()}
    with pytest.raises(ValueError, match="oof_unsigned_fit"):
        owner._fit(tmp_path, {}, digest("prior-attempt"), 1, config, rows[:2], meta=True)
