"""Causal path-risk, signed liquidity and leave-one-out peer responses."""

import math
import statistics as st
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.features.engine import check_segment
from donghak_stock_vision.features.research import FEATURES_V2, standard_vector, vector

VERSION = "r16_causal_signal_groups_v1"
STANDARD_SIGNAL_VERSION = "r16_causal_signal_groups_wilder_sma_seed_v2"
GROUPS = {
    "path_risk": (
        "downside_energy_share",
        "three_move_energy_share",
        "gap_energy_share",
        "negative_run_rate",
    ),
    "signed_liquidity": (
        "close_location_value_flow",
        "signed_volume_imbalance",
        "turnover_impact_regime",
        "volume_return_covariation",
    ),
    "peer_response": (
        "leave_one_out_beta20",
        "peer_residual_volatility_share",
        "peer_joint_down_rate",
    ),
}
NAMES = FEATURES_V2 + tuple(name for group in GROUPS.values() for name in group)
MIN_PEERS = 5  # Other contemporaneously observed securities, excluding the subject.


@dataclass(frozen=True)
class Path:
    legacy: tuple[float, ...]
    signals: tuple[float, ...]
    moves: tuple[float, ...]
    pin: str
    available: datetime
    feature_version: str = VERSION


def path(
    history: list[DailyBar],
    snapshot: dict[str, Any],
    anchor: str,
    as_of: datetime,
    *,
    input_pin: str | None = None,
    feature_version: str = VERSION,
) -> Path:
    require(
        len(history) >= 35
        and history[-1].trading_date.isoformat() == anchor
        and all(
            row.trading_date.isoformat() <= anchor and row.collected_at <= as_of for row in history
        ),
        "r16_feature_temporal_scope",
    )
    require(feature_version in (VERSION, STANDARD_SIGNAL_VERSION), "r16_feature_version")
    calculate = standard_vector if feature_version == STANDARD_SIGNAL_VERSION else vector
    original = calculate(history, snapshot, as_of)
    recent = history[-21:]
    check_segment(recent, snapshot)
    bars = recent[1:]
    moves = tuple(math.log(b.close / a.close) for a, b in zip(recent, bars, strict=False))
    energy = [r * r for r in moves]
    require(sum(energy) > 0, "r16_constant_price_path")
    gaps = [math.log(b.open / a.close) ** 2 for a, b in zip(recent, bars, strict=False)]
    bodies = [math.log(b.close / b.open) ** 2 for b in bars]
    impacts = [1e8 * abs(r) / b.trading_value for r, b in zip(moves, bars, strict=True)]
    locations = [
        (2 * b.close - b.high - b.low) / (b.high - b.low) if b.high > b.low else 0.0 for b in bars
    ]
    volumes = [math.log(b.volume) for b in bars]
    volume_covariation = (
        st.correlation(moves, volumes) if len(set(volumes)) > 1 and len(set(moves)) > 1 else 0.0
    )
    signals = (
        sum(r * r for r in moves if r < 0) / sum(energy),
        sum(sorted(energy)[-3:]) / sum(energy),
        sum(gaps) / max(sum(gaps) + sum(bodies), 1e-12),
        sum(a < 0 and b < 0 for a, b in zip(moves, moves[1:], strict=False)) / 19,
        sum(v * b.trading_value for v, b in zip(locations, bars, strict=True))
        / sum(b.trading_value for b in bars),
        sum(((r > 0) - (r < 0)) * b.volume for r, b in zip(moves, bars, strict=True))
        / sum(b.volume for b in bars),
        math.log((st.median(impacts[-5:]) + 1e-8) / (st.median(impacts[:-5]) + 1e-8)),
        volume_covariation,
    )
    return Path(
        original,
        signals,
        moves,
        input_pin or digest([b.to_dict() for b in history]),
        max(b.collected_at for b in history),
        feature_version,
    )


def peer_panel(paths: dict[str, Path], as_of: datetime) -> dict[str, dict[str, Any]]:
    panel = {ticker: item for ticker, item in paths.items() if item.available <= as_of}
    if len(panel) <= MIN_PEERS:
        return {}
    versions = {item.feature_version for item in panel.values()}
    require(
        len(versions) == 1 and versions <= {VERSION, STANDARD_SIGNAL_VERSION},
        "r16_mixed_feature_versions",
    )
    version = next(iter(versions))
    result = {}
    names = sorted(panel)
    for ticker, item in panel.items():
        peers = [panel[t] for t in names if t != ticker]
        reference = tuple(st.fmean(v) for v in zip(*(r.moves for r in peers), strict=True))
        variance = st.variance(reference)
        subject = st.stdev(item.moves)
        if variance <= 1e-15 or subject <= 1e-10:
            continue
        beta = st.covariance(item.moves, reference) / variance
        residual = (
            st.stdev(a - beta * b for a, b in zip(item.moves, reference, strict=True)) / subject
        )
        values = (
            item.legacy
            + item.signals
            + (
                beta,
                residual,
                sum(a < 0 and b < 0 for a, b in zip(item.moves, reference, strict=True)) / 20,
            )
        )
        require(all(math.isfinite(v) for v in values), "r16_nonfinite_features")
        pin = digest([version, ticker, [(t, panel[t].pin) for t in names], values])
        result[ticker] = dict(
            values=values,
            pin=pin,
            peers=len(peers),
            available=max(v.available for v in panel.values()).isoformat(),
        )
        if version == STANDARD_SIGNAL_VERSION:
            result[ticker]["feature_version"] = version
    return result
