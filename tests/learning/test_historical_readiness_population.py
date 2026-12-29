from datetime import UTC, date, datetime, timedelta

from donghak_stock_vision.data.learning import Sample
from donghak_stock_vision.data.research_split import ResearchDateRange
from donghak_stock_vision.models.directional import readiness
from donghak_stock_vision.models.experiment import Fold, purged_fold
from donghak_stock_vision.signals.dataset import counts


def test_historical_readiness_excludes_embargo_and_heldout_validation() -> None:
    start = date(2020, 1, 1)
    days = [
        start + timedelta(days=i) for i in range(470) if (start + timedelta(days=i)).weekday() < 5
    ]
    fold = Fold(
        ResearchDateRange(days[0], days[251]),
        ResearchDateRange(days[272], days[332]),
    )
    samples = [
        Sample(
            str(t),
            days[i],
            datetime.combine(days[i], datetime.min.time(), UTC),
            (0.0,) * 8,
            "up",
            (i + t) % 2,
            days[i + 1],
            days[i + 20],
            None,
            "labeled",
            "synthetic",
            tuple(days[i + 1 : i + 21]),
        )
        for i in [*range(252), *range(272, 313)]
        for t in range(5)
    ]
    old = readiness(samples, (fold,))
    assert not old["failures"]
    train, val, _ = purged_fold(samples, fold, "up")
    expected_train = [
        s for s in train if s.label_end is not None and s.label_end <= fold.training.end
    ]
    expected_val = [s for s in val if s.ticker != "4"]
    measured = readiness(samples, (fold,), historical=True, heldout_symbols=frozenset({"4"}))
    assert measured["folds"][0]["counts"] == {
        "train": counts(expected_train),
        "validation": counts(expected_val),
    }
    assert measured["folds"][0]["purged"] == 100
    assert measured["failures"] == ["fold_0_train_insufficient", "fold_0_validation_insufficient"]
    assert readiness(samples, (fold,)) == old
