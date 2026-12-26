"""R16 uses the existing estimators and compute owner with a wider feature schema."""

import hashlib
import os
import time
from collections import Counter, deque
from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, canonical, digest
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.features import predictive_signals as signals
from donghak_stock_vision.models import signal_discovery as design
from donghak_stock_vision.models.adaptive_experience import training_population
from donghak_stock_vision.models.experiment import (
    Candidate,
    estimator_bytes,
    fit_candidate,
    predict_candidate,
)
from donghak_stock_vision.storage.adaptive_experience_fitting import rss_mib
from donghak_stock_vision.storage.experience_replay import clock, sample
from donghak_stock_vision.storage.experience_replay_journal import Journal, Prices
from donghak_stock_vision.storage.research_checkpoint import verified_estimator


def frames(
    price: Prices,
    data: dict[str, Any],
    scope: str,
    *,
    feature_version: str = signals.VERSION,
) -> Iterator[tuple[int, str, dict[str, dict[str, Any]], dict[str, str]]]:
    require(
        feature_version in (signals.VERSION, signals.STANDARD_SIGNAL_VERSION), "r16_feature_version"
    )
    days, tickers = data["days"][scope], data["tickers"][scope]
    histories: dict[str, deque[DailyBar]] = {t: deque(maxlen=63) for t in tickers}
    canonical_bars: dict[str, deque[str]] = {t: deque(maxlen=63) for t in tickers}
    snapshot = {
        "session_basis": "verified_sessions",
        "quality": {"coverage": {}, "sessions": days},
        "unavailable_dates": {},
    }
    for i, day in enumerate(days):
        got = price.session(day, tickers)
        found: dict[str, signals.Path] = {}
        rejected = {}
        for ticker, history in histories.items():
            b = got.get(ticker)
            if b is None or b.volume <= 0:
                history.clear()
                canonical_bars[ticker].clear()
                rejected[ticker] = "missing_price" if b is None else "zero_volume_no_trade"
                continue
            history.append(b)
            canonical_bars[ticker].append(canonical(b.to_dict()))
            if len(history) < 35:
                rejected[ticker] = "warmup_or_gap"
                continue
            try:
                found[ticker] = signals.path(
                    list(history),
                    snapshot,
                    day,
                    max(row.collected_at for row in history),
                    feature_version=feature_version,
                    input_pin=hashlib.sha256(
                        ("[" + ",".join(canonical_bars[ticker]) + "]").encode()
                    ).hexdigest(),
                )
            except ValueError as error:
                rejected[ticker] = str(error)
        panel = signals.peer_panel(found, max(r.available for r in found.values())) if found else {}
        rejected.update({t: "peer_context_unavailable" for t in found if t not in panel})
        yield i, day, panel, rejected


def training(
    price: Prices, data: dict[str, Any], bank: dict[str, Any]
) -> tuple[
    dict[int, list[Sample]],
    dict[str, Any],
]:
    by_key = {}
    missing: Counter[str] = Counter()
    for _, day, panel, rejected in frames(price, data, "training"):
        by_key.update({(t, day): row for t, row in panel.items()})
        missing.update(rejected.values())
    panels = {}
    for h in (1, 5):
        retained = []
        for row in bank["training"][str(h)]:
            original = Sample.from_dict(row["sample"])
            key = original.ticker, original.trading_date.isoformat()
            signal = by_key.get(key)
            if signal is None:
                continue
            require(row["release"] < data["selection_start"], "r16_training_not_released")
            retained.append(
                replace(
                    original,
                    values=tuple(signal["values"]),
                    input_hash=digest([row["original_id"], signal["pin"]]),
                )
            )
        require(
            len(retained) >= 1000
            and len({s.trading_date for s in retained}) >= 252
            and len({s.ticker for s in retained}) == 32
            and min(sum(s.label == n for s in retained) for n in (0, 1)) >= 50,
            "r16_training_evidence_minima",
        )
        panels[h] = retained
    return panels, dict(
        feature_ready_rows=len(by_key),
        excluded=dict(missing),
        raw_label_excluded=bank["excluded"],
        fitted={str(h): len(p) for h, p in panels.items()},
    )


def reserve_client(deadline: float) -> Any:
    from tris_local_ai.configuration import Configuration
    from tris_local_ai.coordinator import CoordinatorClient

    config = Configuration.load()
    remaining = max(1.0, deadline - time.monotonic() - 25)
    return CoordinatorClient(
        replace(config, queue_timeout=min(config.queue_timeout, 35.0, remaining)),
        client="donghak-stock-vision",
    )


def key_for(h: int, role: str) -> str:
    return f"h{h}-{role}"


def r16_fit(
    log: Journal,
    root: Path,
    data: dict[str, Any],
    h: int,
    role: str,
    mask: str,
    rows: list[Sample],
    day: str,
    deadline: float,
    recent: list[dict[str, Any]] | None = None,
    lease: Any = None,
) -> bool:
    key = key_for(h, role)
    if key in log.get("fit"):
        return True
    require(key not in log.get("fit_started"), "r16_interrupted_fit_retained")
    if time.monotonic() + 22 >= deadline:
        return False
    cap = data["limits"]["fit_per_horizon"]
    require(
        sum(v["horizon"] == h for v in log.get("fit_started").values()) < cap
        and rss_mib() <= data["limits"]["max_rss_mib"],
        "r16_fit_budget_or_resources",
    )
    baseline = data["model_refs"][str(h)]
    candidate = Candidate(**baseline["config"]["candidate"])
    factors = None
    if recent:
        addition = [
            sample(
                e["ticker"],
                e["input_day"],
                tuple(log.sealed_forecast(e["prediction_id"])["features"]),
                e,
            )
            for e in recent
        ]
        rows, factors = training_population(
            rows, addition, recent, "blend", design.DESIGN["experience_mass"], 2.0
        )
    fingerprints = [digest(s.to_dict()) for s in rows]
    require(len(set(fingerprints)) == len(rows), "r16_repeated_training_sample")
    prepared = [replace(s, values=design.mask(s.values, mask)) for s in rows]
    reservation = (
        nullcontext(lease)
        if lease is not None
        else reserve_client(deadline).reserve_compute_lease("dsv-r16-signal-discovery-fit")
    )
    with reservation as owned:
        if min(owned.remaining_seconds(), deadline - time.monotonic()) < 7:
            return False
        log.append(
            "fit_started",
            key,
            dict(
                horizon=h,
                role=role,
                day=day,
                mask=mask,
                candidate=candidate.to_dict(),
                sample_sha=digest(fingerprints),
                feature_version=signals.VERSION,
                feature_names=list(signals.NAMES),
                source_pin=data["source_pin"],
                training_rows=len(rows),
                training_tickers=sorted({s.ticker for s in rows}),
                class_counts={str(n): sum(s.label == n for s in rows) for n in (0, 1)},
                started_at=clock(),
                experience_ids=[r["evaluation_id"] for r in recent or []],
                weight_hash=digest(factors),
            ),
        )
        began = time.monotonic()
        model = fit_candidate(
            candidate, prepared, feature_names=list(signals.NAMES), weight_factors=factors
        )
        elapsed = time.monotonic() - began
        require(owned.remaining_seconds() > 0, "r16_lease_elapsed")
    body = estimator_bytes(model)
    dest = root / f"{key}.pkl"
    with os.fdopen(
        os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb"
    ) as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    log.append(
        "fit",
        key,
        dict(
            model_sha=hashlib.sha256(body).hexdigest(),
            model_id=digest([log.plan, key, fingerprints]),
            wall_seconds=elapsed,
            finished_at=clock(),
        ),
    )
    return True


class Scores:
    def __init__(self, log: Journal, root: Path, data: dict[str, Any]) -> None:
        self.log, self.root, self.data = log, root, data
        self.models: dict[str, Any] = {}

    def panel(
        self, h: int, roles: list[str], day: str, features: dict[str, dict[str, Any]]
    ) -> tuple[
        dict[str, list[float]],
        dict[str, Any],
    ]:
        base = self.data["model_refs"][str(h)]
        candidate = Candidate(**base["config"]["candidate"])
        samples = [sample(t, day, tuple(r["values"])) for t, r in features.items()]
        rf_key = f"rf-{h}"
        if rf_key not in self.models:
            self.models[rf_key] = verified_estimator(
                Path(base["checkpoint"]), base["sha256"], candidate.family, base["versions"]
            )
        old = [
            replace(
                s, values=design.mask(s.values, "legacy")[: len(base["config"]["goal"]["features"])]
            )
            for s in samples
        ]
        measures = dict(
            rf=predict_candidate(candidate, self.models[rf_key], old),
            prior=[base["baseline"]] * len(samples),
            always_up=[1.0] * len(samples),
            always_down=[0.0] * len(samples),
        )
        models = dict(
            rf=dict(model_id=base["experiment_id"], sha=base["sha256"], fit_end=base["fit_end"])
        )
        for role in roles:
            key = key_for(h, role)
            fitted = self.log.get("fit")[key]
            recipe = self.log.get("fit_started")[key]
            require(
                recipe["feature_version"] == signals.VERSION
                and recipe["feature_names"] == list(signals.NAMES)
                and recipe["day"] <= day,
                "r16_fit_feature_or_time_mismatch",
            )
            if key not in self.models:
                self.models[key] = verified_estimator(
                    self.root / f"{key}.pkl",
                    fitted["model_sha"],
                    candidate.family,
                    self.data["versions"],
                    feature_names=signals.NAMES,
                )
            scored = [replace(s, values=design.mask(s.values, recipe["mask"])) for s in samples]
            measures[role] = predict_candidate(candidate, self.models[key], scored)
            models[role] = dict(model_id=fitted["model_id"], sha=fitted["model_sha"])
        return measures, models
