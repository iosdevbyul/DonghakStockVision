"""Same-population ablations, training-only analog indices and fit custody."""

import itertools
import math
import statistics
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.price_patterns import PRICE_NAMES, WINDOWS
from donghak_stock_vision.features.relative_strength import RELATIVE_NAMES
from donghak_stock_vision.features.research import FEATURES_V2
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.models import predictive_research as metrics
from donghak_stock_vision.models import price_pattern_research as policy
from donghak_stock_vision.models.experiment import predict_candidate
from donghak_stock_vision.models.failure_feedback import readout
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage.regime_specialist_research import population

Window = tuple[tuple[float, ...], tuple[float, ...], str]
Windows = dict[tuple[str, str], dict[int, Window]]
Peers = dict[tuple[str, str], tuple[tuple[float, ...], str]]
NAMES = dict(
    existing=FEATURES_V2,
    relative=RELATIVE_NAMES,
    price=PRICE_NAMES,
    pattern=policy.PATTERN_FIELDS,
)


def row_key(s: Sample) -> tuple[str, str]:
    return s.ticker, s.trading_date.isoformat()


def price_values(windows: dict[int, Window]) -> tuple[float, ...] | None:
    return (
        tuple(v for n in WINDOWS for v in windows[n][0]) if set(windows) == set(WINDOWS) else None
    )


def _representation(
    name: str, window: Window, relative: tuple[float, ...] | None
) -> tuple[float, ...] | None:
    stats, path, _ = window
    scaled = policy.normalized(path, returns=name == "returns20")
    if name != "mixed20":
        return scaled
    if relative is None:
        return None
    # Fixed natural units avoid fitting a shared scale on query or evaluation rows.
    return (*scaled[3::4], stats[1] / 0.02, stats[4], relative[3], relative[5], relative[10])


def _analog(
    name: str, n: int, s: Sample, windows: Windows, peers: Peers, outcomes: dict[str, float]
) -> policy.Analog | None:
    key = row_key(s)
    source = windows.get(key, {}).get(n)
    if source is None:
        return None
    x = _representation(name, source, peers[key][0] if key in peers else None)
    sid = design.key(s)
    return None if x is None else policy.Analog(s, sid, source[2], x, outcomes.get(sid))


def analogs(
    train: list[Sample],
    valid: list[Sample],
    windows: Windows,
    peers: Peers,
    outcomes: dict[str, float],
    at: datetime,
) -> tuple[list[dict[str, Any] | None], dict[str, list[dict[str, Any] | None]], dict[str, int]]:
    saved: dict[str, list[dict[str, Any] | None]] = {}
    sizes = {}
    for name in policy.SEARCHES:
        n = next((w for w in WINDOWS if name.endswith(str(w))), 20)
        library = [_analog(name, n, s, windows, peers, outcomes) for s in train]
        available = [a for a in library if a is not None]
        require(all(a.sample_id in outcomes for a in available), "price_pattern_missing_return")
        sizes[name] = len(available)
        queries = train + valid if name == "path20" else valid
        saved[name] = policy.search(
            available,
            [_analog(name, n, s, windows, peers, {}) for s in queries],
            at,
            cross_ticker=name == "other_ticker20",
        )
    training = saved["path20"][: len(train)]
    saved["path20"] = saved["path20"][len(train) :]
    return training, saved, sizes


def feature_rows(
    rows: list[Sample],
    windows: Windows,
    peers: Peers,
    pattern: list[dict[str, Any] | None],
) -> list[tuple[Sample, dict[str, tuple[float, ...]], str] | None]:
    output: list[FeatureRow | None] = []
    for s, evidence in zip(rows, pattern, strict=True):
        key = row_key(s)
        price = price_values(windows.get(key, {}))
        values = policy.pattern_values(evidence)
        if price is None or values is None or key not in peers:
            output.append(None)
            continue
        relative, peer_pin = peers[key]
        groups = dict(price=price, pattern=values, existing=s.values, relative=relative)
        require(
            all(
                len(x) == len(NAMES[k]) and all(math.isfinite(v) for v in x)
                for k, x in groups.items()
            ),
            "price_pattern_invalid_feature_vector",
        )
        output.append(
            (
                s,
                groups,
                digest(dict(input=s.input_hash, peer=peer_pin, groups=groups, analog=evidence)),
            )
        )
    return output


FeatureRow = tuple[Sample, dict[str, tuple[float, ...]], str]


def project(rows: list[FeatureRow], groups: tuple[str, ...]) -> list[Sample]:
    return [
        replace(
            s,
            values=tuple(itertools.chain.from_iterable(values[g] for g in groups)),
            input_hash=digest(dict(inputs=pin, groups=groups)),
        )
        for s, values, pin in rows
    ]


def fit(
    root: Path,
    plan: dict[str, Any],
    attempt: str,
    horizon: int,
    fold: int,
    name: str,
    train: list[FeatureRow],
    valid: list[FeatureRow],
) -> tuple[list[float] | None, dict[str, Any] | None, dict[str, float]]:
    if not valid or not metrics.meets_population(population([r[0] for r in train])):
        return None, None, {}
    groups = policy.LEARNED.get(name, ("price", "pattern"))
    projected = project(train, groups)
    heldout = project(valid, groups)
    config = dict(
        candidate=policy.candidate(name).to_dict(),
        features=list(itertools.chain.from_iterable(NAMES[g] for g in groups)),
    )
    identity = digest(dict(attempt=attempt, horizon=horizon, fold=fold, candidate=name))
    require(oof._one(root, "oof_fit_started", identity) is None, "price_pattern_duplicate_fit")
    model, checkpoint = oof._fit(root, plan, identity, horizon, config, projected, projected=True)
    scores = predict_candidate(policy.candidate(name), model, heldout)
    permutation = (
        permutation_delta(heldout, scores, model, name, groups)
        if name == "lr_price_pattern"
        else {}
    )
    result = dict(
        identity=identity,
        fold=fold,
        horizon=horizon,
        candidate=name,
        checkpoint=checkpoint["model_id"],
        training_population=checkpoint["training_population"],
        direct_population=design.population(heldout),
        train=len(train),
        evaluated=len(valid),
        fit_seconds=checkpoint["fit_seconds"],
    )
    oof._put(root, "price_pattern_fit", result)
    return scores, result, permutation


def permutation_delta(
    rows: list[Sample],
    scores: list[float],
    model: Any,
    name: str,
    groups: tuple[str, ...],
) -> dict[str, float]:
    cases = [{"label": s.label, "scores": {"model": p}} for s, p in zip(rows, scores, strict=True)]
    base = readout(cases, "model")["balanced_accuracy"]
    if base is None:
        return {}
    by_ticker: dict[str, list[int]] = defaultdict(list)
    for i, row in enumerate(rows):
        by_ticker[row.ticker].append(i)
    output = {}
    offset = 0
    for group in groups:
        next_offset = offset + len(NAMES[group])
        changed = list(rows)
        for indices in by_ticker.values():
            # Rotate intact chronological sequences within ticker; no fit or threshold update.
            if len(indices) < 4:
                continue
            shift = len(indices) // 2
            for target, donor in zip(indices, indices[shift:] + indices[:shift], strict=True):
                v, moved = rows[target].values, rows[donor].values
                changed[target] = replace(
                    rows[target], values=v[:offset] + moved[offset:next_offset] + v[next_offset:]
                )
        shuffled = predict_candidate(policy.candidate(name), model, changed)
        after = readout(
            [
                {"label": s.label, "scores": {"model": p}}
                for s, p in zip(rows, shuffled, strict=True)
            ],
            "model",
        )["balanced_accuracy"]
        output[group] = base - after
        offset = next_offset
    return output


def correlation(train: list[FeatureRow]) -> list[dict[str, Any]]:
    """Show the largest train-only cross-group duplicate pairs."""
    if not train:
        return []
    groups = ("existing", "relative", "price", "pattern")
    columns = [
        (group, j, f"{group}/{feature}")
        for group in groups
        for j, feature in enumerate(NAMES[group])
    ]
    data = np.asarray([[values[g][i] for g, i, _ in columns] for _, values, _ in train]).T
    keep = np.flatnonzero(data.std(axis=1) > 1e-12)
    if len(keep) < 2:
        return []
    corr: Any = np.corrcoef(data[keep])
    pairs: list[dict[str, Any]] = [
        dict(a=columns[j][2], b=columns[k][2], correlation=float(corr[x, y]))
        for x, j in enumerate(keep)
        for y, k in enumerate(keep)
        if y > x and columns[j][0] != columns[k][0]
    ]
    return sorted(pairs, key=lambda v: -abs(v["correlation"]))[:8]


def add_scores(
    rows: list[dict[str, Any]],
    name: str,
    probabilities: list[float | None],
) -> None:
    for row, score in zip(rows, probabilities, strict=True):
        row["direct"][name] = score is not None
        row["scores"][name] = row["scores"]["rf"] if score is None else score


def relative_failure(rows: list[dict[str, Any]]) -> dict[str, Any]:
    direct = [r for r in rows if r["direct"]["lr_price_pattern"]]
    require(bool(direct), "price_pattern_no_direct_failure_evidence")
    model, rf = (readout(direct, key) for key in ("lr_price_pattern", "rf"))
    distance = statistics.median(r["analogs"]["path20"]["distance"] for r in direct)
    strata = [
        [r for r in direct if (r["analogs"]["path20"]["distance"] > distance) == side]
        for side in (False, True)
    ]
    errors = [
        1 - readout(group, "lr_price_pattern")["accuracy"] if group else None for group in strata
    ]
    near, far = errors
    gap = far - near if near is not None and far is not None else 0.0
    name = (
        "ridge_price_pattern"
        if min(map(len, strata)) >= 100 and gap >= 0.04
        else "balanced_price_pattern"
    )
    return dict(
        candidate=name,
        evidence="all_initial_folds_reused_exploratory",
        rows=len(direct),
        recall_delta=model["recall"] - rf["recall"],
        down_recall_delta=model["down_recall"] - rf["down_recall"],
        distance_median=distance,
        near=len(strata[0]),
        far=len(strata[1]),
        near_error=errors[0],
        far_error=errors[1],
        rule="ridge_if_far_minus_near_error_ge_0.04_and_each_at_least_100_else_class_balanced",
    )
