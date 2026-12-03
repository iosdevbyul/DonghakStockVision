"""Forecast projections, matched history and finite model receipts."""

import json
import statistics as st
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest, timestamp
from donghak_stock_vision.models import forecast_reliability as policy
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.models import predictive_research as quality
from donghak_stock_vision.models.experiment import Candidate, predict_candidate
from donghak_stock_vision.models.price_pattern_research import Analog, search
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage.autonomous_research import clock
from donghak_stock_vision.storage.regime_specialist_research import population

Features = dict[tuple[str, str], dict[str, tuple[tuple[float, ...], str]]]
CLASSES = ("single16", "multi16", "multi24")
RETURNS = ("return_mean", "return_analog", "ridge", "huber")


def key(s: Sample) -> tuple[str, str]:
    return s.ticker, s.trading_date.isoformat()


def attached(originals: list[Sample], layouts: Features, group: str) -> list[Sample]:
    return [
        replace(s, values=entry[0], input_hash=digest(dict(source=s.input_hash, history=entry)))
        for s in originals
        if (entry := layouts.get(key(s), {}).get(group)) is not None
    ]


def classification(
    root: Path,
    plan: dict[str, Any],
    h: int,
    fold: int,
    name: str,
    train: list[Sample],
    valid: list[Sample],
    layout: Features,
    *,
    balanced: bool = False,
) -> dict[tuple[str, str], float]:
    group = "single" if name == "single16" else "multi"
    tr = [s for s in attached(train, layout, group) if s.label is not None]
    ev = attached(valid, layout, group)
    if not ev or not quality.meets_population(population(tr)):
        return {}
    choice = Candidate(
        name, "linear", 1.0, {"solver": "lbfgs", "class_weight": "balanced" if balanced else None}
    )
    config = dict(candidate=choice.to_dict(), features=list(policy.NAMES[group]))
    identity = digest(dict(plan=plan["pin"], horizon=h, fold=fold, candidate=name))
    model, _ = oof._fit(root, plan, identity, h, config, tr, projected=True)
    return {key(s): v for s, v in zip(ev, predict_candidate(choice, model, ev), strict=True)}


def library(
    originals: list[Sample],
    layout: Features,
    outcomes: dict[str, float],
    group: str,
) -> list[Analog]:
    return [
        Analog(
            s,
            identity,
            entry[1],
            policy.search_vector(entry[0], multi=group == "multi"),
            outcomes.get(identity),
        )
        for s in originals
        if (entry := layout.get(key(s), {}).get(group)) is not None and (identity := design.key(s))
    ]


def distances(
    training: list[Analog],
    queries: list[Analog],
    at: str,
    *,
    trend: bool = False,
    same_ticker: bool = False,
) -> dict[str, dict[str, Any] | None]:
    return dict(
        zip(
            (a.sample_id for a in queries),
            search(
                training,
                queries,
                timestamp(at),
                detailed=True,
                include_neutral=True,
                match_trend=trend,
                same_ticker=same_ticker,
                max_neighbors=policy.SEARCH_K,
            ),
            strict=True,
        )
    )


def distance_scale(training: list[Analog], at: str) -> float:
    step = max(1, len(training) // 48)
    measured = distances(training, training[::step], at)
    values = [v["distances"][0] for v in measured.values() if v]
    return max(0.05, st.median(values)) if values else 1.0


def mean_return(values: list[float]) -> dict[str, float]:
    low, mid, high = (float(v) for v in np.quantile(values, [0.1, 0.5, 0.9]))
    return dict(mean=st.fmean(values), low=low, median=mid, high=high)


def predictive_interval(point: float, residuals: list[float]) -> dict[str, float]:
    lo, mid, hi = (float(v) for v in np.quantile(residuals, [0.1, 0.5, 0.9]))
    return dict(mean=point, low=point + lo, median=point + mid, high=point + hi)


def regression(
    root: Path,
    plan: dict[str, Any],
    h: int,
    fold: int,
    name: str,
    early: list[Sample],
    cal: list[Sample],
    valid: list[Sample],
    layout: Features,
    outcomes: dict[str, float],
    *,
    variant: str | None = None,
) -> dict[tuple[str, str], dict[str, float]]:
    from sklearn.linear_model import HuberRegressor, Ridge
    from sklearn.preprocessing import StandardScaler
    from threadpoolctl import threadpool_limits

    a, b, v = (attached(rows, layout, "multi") for rows in (early, cal, valid))
    if len(a) < 200 or len(b) < 100 or not v:
        return {}
    require(
        max(s.label_end for s in a if s.label_end) < min(s.trading_date for s in b)
        and max(s.label_end for s in b if s.label_end) < min(s.trading_date for s in v),
        "forecast_regression_temporal_binding",
    )
    at = timestamp(plan["registered_at"])
    require(
        all(s.label_available_at and s.label_available_at <= at for s in a + b),
        "forecast_return_label_availability",
    )
    require(name in ("ridge", "huber"), "forecast_return_candidate")
    identity = digest(dict(plan=plan["pin"], horizon=h, fold=fold, candidate=variant or name))
    require(
        oof._one(root, "oof_fit_started", identity) is None
        and len(oof._records(root, "oof_fit_started")) < plan["total_fit_ceiling"],
        "forecast_fit_budget",
    )
    y = {key(s): outcomes[design.key(s)] for s in early + cal}
    started = timestamp(clock()).isoformat()
    oof._put(root, "oof_fit_started", dict(identity=identity, horizon=h, started_at=started))
    began = time.monotonic()
    with threadpool_limits(limits=1):
        scaler = StandardScaler()
        x = scaler.fit_transform([s.values for s in a])
        # Basis points prevent tiny target magnitudes from dominating robust convergence.
        model = (
            Ridge(alpha=10.0)
            if name == "ridge"
            else HuberRegressor(alpha=0.01, epsilon=1.35, max_iter=350)
        )
        model.fit(x, [y[key(s)] * 10000 for s in a])
        residuals = [
            y[key(s)] - float(p) / 10000
            for s, p in zip(b, model.predict(scaler.transform([s.values for s in b])), strict=True)
        ]
        points = model.predict(scaler.transform([s.values for s in v]))
    payload = dict(
        scale=scaler.scale_.tolist(),
        center=scaler.mean_.tolist(),
        coefficients=model.coef_.tolist(),
        intercept=float(model.intercept_),
        interval_offsets=predictive_interval(0.0, residuals),
        multiplier=10000,
    )
    config = dict(
        candidate=variant or name,
        features=list(policy.NAMES["multi"]),
        parameters=plan["catalog"]["returns"][name],
    )
    checkpoint = r3._checkpoint(
        root, identity, json.dumps(payload, sort_keys=True, allow_nan=False).encode()
    )
    oof._put(
        root,
        "oof_checkpoint",
        dict(
            identity=identity,
            horizon=h,
            config=config,
            training_population=design.population(a),
            calibration_population=design.population(b),
            started_at=started,
            finished_at=clock(),
            fit_seconds=time.monotonic() - began,
            **checkpoint,
        ),
    )
    interval = payload["interval_offsets"]
    return {
        key(s): dict(
            mean=float(p) / 10000,
            **{name: float(p) / 10000 + interval[name] for name in ("low", "median", "high")},
        )
        for s, p in zip(v, points, strict=True)
    }
