"""Chronological fold construction and score joins for historical stacking."""

import math
from dataclasses import replace
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.models import predictive_research as policy
from donghak_stock_vision.models.failure_feedback import evidence
from donghak_stock_vision.signals.dataset import counts

# Observed sessions, independent per horizon. These are data feasibility choices.
FOLD_SESSIONS = {1: (90, 80, 3), 5: (70, 140, 2)}
ROLES = ("rf", "second")


def population(rows: list[Sample]) -> str:
    return digest([row.to_dict() for row in rows])


def key(row: Sample) -> str:
    return digest(row.to_dict())


def folds(
    sessions: list[str], rows: list[Sample], horizon: int
) -> list[tuple[dict[str, Any], list[Sample], list[Sample]]]:
    require(
        horizon in FOLD_SESSIONS
        and sessions == sorted(set(sessions))
        and len(rows) == len({(r.ticker, r.trading_date) for r in rows}),
        "oof_source_alignment",
    )
    start, width, number = FOLD_SESSIONS[horizon]
    require(start + width * number + horizon * (number - 1) <= len(sessions), "oof_fold_sessions")
    positions = {day: i for i, day in enumerate(sessions)}
    dates = []
    for row in rows:
        require(
            row.label_end is not None
            and row.label_start is not None
            and row.label_start <= row.label_end
            and row.label in (0, 1)
            and row.trading_date.isoformat() in positions
            and row.label_end.isoformat() in positions
            and len(row.label_sessions) == horizon,
            "oof_source_label",
        )
        assert row.label_end is not None
        a, b = positions[row.trading_date.isoformat()], positions[row.label_end.isoformat()]
        require(a < b, "oof_source_interval")
        dates.append((a, b))
    result = []
    embargoes: list[tuple[int, int]] = []
    seen: set[str] = set()
    for index in range(number):
        left = start + (width + horizon) * index
        right = left + width - 1
        # Disallow label overlap with this fold and all previous reserved embargo intervals.
        train = [
            r
            for r, (a, b) in zip(rows, dates, strict=True)
            if b < left - horizon and all(b < lo or a > hi for lo, hi in embargoes)
        ]
        valid = [r for r, (a, b) in zip(rows, dates, strict=True) if left <= a and b <= right]
        admissible_count = sum(a < left for a, _ in dates)
        boundary = sum(left <= a <= right < b for a, b in dates)
        new = {key(r) for r in valid}
        require(not seen & new, "oof_duplicate_fold_sample")
        seen.update(new)
        split = counts(train)
        observations = [
            dict(
                ticker=r.ticker,
                input_date=r.trading_date.isoformat(),
                target_date=r.label_end.isoformat() if r.label_end else "",
                label=r.label,
            )
            for r in valid
        ]
        anchors = evidence(observations)
        require(
            split["rows"] >= policy.POLICY["minimum_evaluation_rows"]
            and min(split["positive"], split["negative"])
            >= policy.POLICY["minimum_evaluation_class_rows"]
            and policy.meets_population(
                dict(evidence=anchors, trading_dates=counts(valid)["dates"])
            ),
            "oof_fold_minimum_evidence",
        )
        spec = dict(
            horizon=horizon,
            fold=index,
            start=sessions[left],
            end=sessions[right],
            training_end_exclusive=sessions[left - horizon],
            embargo_sessions=horizon,
            prior_embargoes=[[sessions[a], sessions[b]] for a, b in embargoes],
            purged_training_rows=admissible_count - len(train),
            excluded_validation_boundary=boundary,
            training=split,
            validation=counts(valid),
            anchors=anchors["nonoverlapping_calendar_anchors"],
            training_population=population(train),
            validation_population=population(valid),
        )
        result.append((spec, train, valid))
        if index + 1 < number:
            embargoes.append((right + 1, right + horizon))
    return result


def vectors(samples: list[Sample], by_role: dict[str, dict[str, float]]) -> list[Sample]:
    canon = [key(r) for r in samples]
    require(
        set(by_role) == set(ROLES)
        and len(canon) == len(set(canon))
        and all(set(p) == set(canon) for p in by_role.values()),
        "oof_missing_or_duplicate_scores",
    )
    scores = [tuple(by_role[role][k] for role in ROLES) for k in canon]
    require(
        all(math.isfinite(p) and 0 <= p <= 1 for row in scores for p in row),
        "oof_invalid_score",
    )
    return [replace(row, values=probs) for row, probs in zip(samples, scores, strict=True)]
