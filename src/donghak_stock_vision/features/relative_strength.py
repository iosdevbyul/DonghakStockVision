"""Cohort-relative indicators computed from feature-only snapshots, never labeled subsets."""

import math
import statistics
from collections import defaultdict
from dataclasses import replace
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.research import FEATURES_V2

PEER_FIELDS = ("return1", "return5", "return20", "volatility10", "relative_volume10")
RELATIVE_NAMES = tuple(
    f"peer_{name}_{stat}" for name in PEER_FIELDS for stat in ("excess", "rank")
) + ("peer_breadth5", "peer_dispersion5", "peer_coverage")
MIN_PEERS = 5


def build_peer_features(
    cache: dict[str, list[dict[str, Any]]],
) -> dict[tuple[str, str], tuple[tuple[float, ...], str]]:
    """Use all available feature rows, including neutral and immature outcomes."""
    dates: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for ticker, entries in cache.items():
        seen: set[str] = set()
        for entry in entries:
            day = entry["date"]
            require(day not in seen, "r10_duplicate_peer_date")
            seen.add(day)
            if "values" in entry:
                require(
                    len(entry["values"]) == len(FEATURES_V2)
                    and all(math.isfinite(v) for v in entry["values"]),
                    "r10_peer_feature_shape",
                )
                dates[day][ticker] = entry
    output: dict[tuple[str, str], tuple[tuple[float, ...], str]] = {}
    for day, panel in sorted(dates.items()):
        if len(panel) < MIN_PEERS:
            continue
        names = sorted(panel)
        pin = digest(
            [(t, panel[t]["input_hash"], panel[t]["available_at"]) for t in names]
        )
        columns = {
            field: [panel[t]["values"][FEATURES_V2.index(field)] for t in names]
            for field in PEER_FIELDS
        }
        for i, ticker in enumerate(names):
            relative = []
            for values in columns.values():
                own = values[i]
                rank = (sum(v < own for v in values) + 0.5 * sum(v == own for v in values))
                relative.extend((own - statistics.fmean(values), rank / len(values)))
            returns = columns["return5"]
            relative.extend(
                (
                    sum(v > 0 for v in returns) / len(returns),
                    statistics.pstdev(returns),
                    len(names) / len(cache),
                )
            )
            output[ticker, day] = (tuple(relative), pin)
    return output


def augment(
    rows: list[Sample],
    peer: dict[tuple[str, str], tuple[tuple[float, ...], str]],
) -> list[Sample]:
    """No silent row drops or label-dependent peer population."""
    output = []
    for row in rows:
        key = row.ticker, row.trading_date.isoformat()
        require(key in peer, "r10_insufficient_peer_coverage")
        values, pin = peer[key]
        require(len(row.values) == len(FEATURES_V2), "r10_original_feature_shape")
        output.append(
            replace(
                row,
                values=row.values + values,
                input_hash=digest(dict(original=row.input_hash, peer=pin)),
            )
        )
    return output
