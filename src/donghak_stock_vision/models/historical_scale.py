"""Preregistered time and ticker scale comparisons within existing source roles."""

from collections import Counter
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample
from donghak_stock_vision.models.failure_feedback import evidence
from donghak_stock_vision.models.linear import sigmoid
from donghak_stock_vision.models.stacking_calibration import logit

WINDOWS = (84, 154)
CLASSIFIERS = ("original24", "expanded32", "short84", "short154", "heldout", "balanced32")
REGRESSORS = ("ridge24", "ridge32", "huber24", "huber32")
ANALOGS = ("analog_same", "analog16", "analog24", "analog32")
RETURN_BASES = ("zero", "train_mean24", "train_median24", "train_mean32", "train_median32")
RETURN_METHODS = (*RETURN_BASES, *ANALOGS, *REGRESSORS)
DIRECTION_REFERENCES = (
    "rf",
    "prior",
    "majority",
    "momentum",
    "reversion",
    "r11_relative",
    "lr_relative_price",
    "mixed20",
    "hist_price_pattern",
    "multi16",
    "multi24",
)
DIRECTION_METHODS = (*DIRECTION_REFERENCES, *CLASSIFIERS, "pooled", "individual", *ANALOGS)


def last_sessions(
    rows: list[Sample], sessions: list[str], cutoff: str, length: int
) -> list[Sample]:
    require(length in WINDOWS and cutoff in sessions, "historical_scale_window")
    index = sessions.index(cutoff)
    return [s for s in rows if s.trading_date.isoformat() >= sessions[max(0, index - length)]]


def split_tickers(rows: list[Sample], holdout: set[str]) -> list[Sample]:
    return [s for s in rows if s.ticker not in holdout]


def eligible_training(rows: list[Sample], feature_rows: set[tuple[str, str]]) -> list[Sample]:
    return [
        s
        for s in rows
        if s.label is not None and (s.ticker, s.trading_date.isoformat()) in feature_rows
    ]


def scope(rows: list[Sample]) -> dict[str, Any]:
    binary = [s for s in rows if s.label is not None]
    calendar = evidence(
        [
            dict(
                ticker=s.ticker,
                input_date=s.trading_date.isoformat(),
                target_date=s.label_end.isoformat(),
                label=s.label,
            )
            for s in binary
            if s.label_end
        ]
    )
    dates = sorted({s.trading_date.isoformat() for s in rows})
    return dict(
        tickers=len({s.ticker for s in rows}),
        sessions=len(dates),
        rows=len(rows),
        labels=len(binary),
        neutral=len(rows) - len(binary),
        start=dates[0] if dates else None,
        end=dates[-1] if dates else None,
        nonoverlap=calendar["nonoverlapping_calendar_anchors"],
    )


def pooled_priors(rows: list[Sample]) -> dict[str, float]:
    labeled = [s for s in rows if s.label is not None]
    if not labeled:
        return {}
    population = Counter(s.ticker for s in labeled)
    positive = Counter(s.ticker for s in labeled if s.label == 1)
    prior = (sum(positive.values()) + 1) / (len(labeled) + 2)
    return {
        t: logit((positive[t] + 40 * prior) / (n + 40)) - logit(prior)
        for t, n in population.items()
    }


def pooled_score(score: float, offset: float) -> float:
    return sigmoid(logit(score) + offset)
