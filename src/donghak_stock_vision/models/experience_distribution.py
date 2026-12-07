"""Weight interventions over a fixed, already matured experience population."""

from collections import Counter, defaultdict
from math import sqrt
from statistics import fmean, median, pvariance
from typing import Any

import numpy as np

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample
from donghak_stock_vision.features.predictive_signals import GROUPS, NAMES
from donghak_stock_vision.models.adaptive_experience import training_population
from donghak_stock_vision.models.stock_generalization import regime
from donghak_stock_vision.signals.dataset import sample_weights

SIGNALS = tuple(n for group in GROUPS.values() for n in group)
COLUMNS = tuple(NAMES.index(n) for n in SIGNALS)
CAPS = {"ticker": 0.30, "date": 0.10, "trend": 0.65, "volatility": 0.60}
MASS_GRID = (0.01, 0.025, 0.05, 0.10, 0.20)
STATIC = {
    "ticker_equal": (0.05, "ticker_equal"),
    "ticker_cap": (0.05, "ticker_cap"),
    "ticker_representative": (0.05, "ticker_representative"),
    "regime_equal": (0.05, "regime_equal"),
    "regime_cap": (0.05, "regime_cap"),
    "regime_prior": (0.05, "regime_prior"),
    "recent_clipped": (0.05, "recent_clipped"),
    "date_equal": (0.05, "date_equal"),
    "date_cap": (0.05, "date_cap"),
    "feature": (0.05, "feature"),
    "combined": (0.05, "combined"),
    "missed_up": (0.05, "missed_up"),
    "false_up_cost": (0.05, "false_up_cost"),
}
NEXT = (
    dict(id="combined_025", mass=0.025, policy="combined"),
    dict(id="feature_025", mass=0.025, policy="feature"),
    dict(id="date_cap_01", mass=0.01, policy="date_cap"),
)


def dimensions(rows: list[Sample]) -> dict[str, list[str]]:
    regimes = [regime(s) for s in rows]
    return {
        "ticker": [s.ticker for s in rows],
        "date": [s.trading_date.isoformat() for s in rows],
        "trend": [r[0] for r in regimes],
        "volatility": [r[1] for r in regimes],
        "volume": [
            "volume_contraction" if s.values[6] <= -0.6931471805599453 else r[2]
            for s, r in zip(rows, regimes, strict=True)
        ],
    }


def sums(values: list[float], groups: list[str]) -> dict[str, float]:
    result: defaultdict[str, float] = defaultdict(float)
    for value, group in zip(values, groups, strict=True):
        result[group] += value
    return dict(result)


def ess(values: list[float]) -> float:
    return sum(values) ** 2 / sum(w * w for w in values)


def capped(values: list[float], groups: list[str], cap: float) -> list[float]:
    """Redistribute a bounded share among groups while preserving their within-group ratios."""
    masses = sums(values, groups)
    require(len(masses) * cap >= 1, "r18_infeasible_cap")
    remaining = dict(masses)
    targets: dict[str, float] = {}
    while remaining:
        scale = (1 - sum(targets.values())) / sum(remaining.values())
        exceeding = [group for group, w in remaining.items() if w * scale > cap]
        if not exceeding:
            targets.update({group: value * scale for group, value in remaining.items()})
            break
        for group in exceeding:
            targets[group] = cap
            del remaining[group]
    return [v * targets[g] / masses[g] for v, g in zip(values, groups, strict=True)]


def feature_factors(prior: list[Sample], recent: list[Sample]) -> list[float]:
    old = np.array([s.values for s in prior])[:, COLUMNS]
    new = np.array([s.values for s in recent])[:, COLUMNS]
    q25, q50, q75 = np.percentile(old, [25, 50, 75], axis=0)
    distance = np.mean(np.minimum(np.abs(new - q50) / np.maximum(q75 - q25, 1e-8), 5), axis=1)
    return [float(v) for v in np.clip(1.25 / (0.5 + distance), 0.5, 1.5)]


def _adjust(
    weights: list[float],
    prior: list[Sample],
    recent: list[Sample],
    evidence: list[dict[str, Any]],
    policy: str,
) -> list[float]:
    before = dimensions(prior)
    current = dimensions(recent)
    target = weights
    if policy in ("ticker_equal", "date_equal", "regime_equal"):
        group = current[
            {"ticker_equal": "ticker", "date_equal": "date", "regime_equal": "volatility"}[policy]
        ]
        totals = sums(target, group)
        target = [w / totals[g] for w, g in zip(target, group, strict=True)]
    if policy in ("regime_prior", "ticker_representative"):
        old, new = Counter(before["volatility"]), Counter(current["volatility"])
        factors = {
            g: min(1.5, max(0.5, old[g] * len(recent) / (n * len(prior)))) for g, n in new.items()
        }
        target = [w * factors[g] for w, g in zip(target, current["volatility"], strict=True)]
    if policy in ("feature", "ticker_representative", "combined"):
        target = [a * b for a, b in zip(target, feature_factors(prior, recent), strict=True)]
    if policy == "recent_clipped":
        days = sorted(set(current["date"]))
        rank = {d: i / max(1, len(days) - 1) for i, d in enumerate(days)}
        target = [w * (0.75 + 0.5 * rank[d]) for w, d in zip(target, current["date"], strict=True)]
    if policy in ("missed_up", "false_up_cost"):
        # Retain every correct and incorrect outcome. Isolate the two directional interventions.
        label = 1 if policy == "missed_up" else 0
        target = [
            w * (1.5 if r["label"] == label and int(r["scores"]["fixed"] >= 0.5) != label else 1)
            for w, r in zip(target, evidence, strict=True)
        ]
    constraints = {
        "date_cap": ("date",),
        "ticker_cap": ("ticker",),
        "ticker_representative": ("ticker",),
        "regime_cap": ("trend", "volatility"),
        "combined": tuple(CAPS),
    }.get(policy, ())
    total = sum(target)
    target = [w / total for w in target]
    for _ in range(80 if constraints else 0):
        for key in constraints:
            target = capped(target, current[key], CAPS[key])
        if all(max(sums(target, current[k]).values()) <= CAPS[k] + 1e-8 for k in constraints):
            break
    else:
        require(not constraints, "r18_infeasible_joint_caps")
    return target


def weighted(
    prior: list[Sample],
    recent: list[Sample],
    evidence: list[dict[str, Any]],
    mass: float,
    policy: str,
) -> tuple[list[Sample], list[float], dict[str, Any]]:
    require(
        mass in MASS_GRID and policy in {"blend", *(p for _, p in STATIC.values())},
        "r18_registered_weight_policy",
    )
    rows, factors = training_population(prior, recent, evidence, "blend", mass, 1.0)
    assert factors is not None
    n = len(prior)
    counts = Counter(s.label for s in rows)
    class_multiplier = [len(rows) / (2 * counts[s.label]) for s in rows]
    original = sample_weights(rows, factors=factors)
    effective = [w * c for w, c in zip(original, class_multiplier, strict=True)]
    unguided_ess = ess(effective[n:])
    if policy != "blend":
        goal = _adjust(effective[n:], prior, recent, evidence, policy)
        original_mass = sum(effective[n:])
        # Preserve the exact blend recipe when a constraint leaves its shares unchanged.
        if any(
            abs(w - a / original_mass) > 1e-12 for w, a in zip(goal, effective[n:], strict=True)
        ):
            factors[n:] = [
                f * original_mass * w / a
                for f, w, a in zip(factors[n:], goal, effective[n:], strict=True)
            ]
    actual = sample_weights(rows, factors=factors)
    effective = [w * c for w, c in zip(actual, class_multiplier, strict=True)]
    reference = effective[:n]
    addition = effective[n:]
    share = sum(addition) / sum(effective)
    fraction = [w / sum(addition) for w in addition]
    profile = dict(
        requested=mass,
        input_mass=sum(actual[n:]) / sum(actual),
        effective=share,
        prior_effective=1 - share,
        class_effective=sums([w / sum(effective) for w in effective], [str(s.label) for s in rows]),
        experience_class=sums(fraction, [str(s.label) for s in recent]),
        concentration={k: sums(fraction, v) for k, v in dimensions(recent).items()},
        ess=dict(prior=ess(reference), experience=ess(addition), overall=ess(effective)),
        experience_weight=[min(addition), median(addition), fmean(addition), max(addition)],
        experience_to_prior_ratio=fmean(addition) / fmean(reference),
        unguided_experience_ess=unguided_ess,
    )
    return rows, factors, profile


def distribution(prior: list[Sample], recent: list[Sample]) -> dict[str, Any]:
    old = np.array([s.values for s in prior])[:, COLUMNS]
    new = np.array([s.values for s in recent])[:, COLUMNS]
    result: dict[str, Any] = {}
    for i, name in enumerate(SIGNALS):
        a, b = old[:, i].tolist(), new[:, i].tolist()
        q = np.percentile(a, [0, 5, 25, 50, 75, 95, 100]).tolist()
        scale = sqrt((pvariance(a) + pvariance(b)) / 2)
        edges = sorted(set(np.percentile(a, [20, 40, 60, 80]).tolist()))
        e = np.bincount(np.searchsorted(edges, a), minlength=len(edges) + 1) + 0.5
        f = np.bincount(np.searchsorted(edges, b), minlength=len(edges) + 1) + 0.5
        ae, bf = e / e.sum(), f / f.sum()
        result[name] = dict(
            prior_q=q,
            experience_q=np.percentile(b, [0, 5, 25, 50, 75, 95, 100]).tolist(),
            means=[fmean(a), fmean(b)],
            variance=[pvariance(a), pvariance(b)],
            outside=fmean(v < q[0] or v > q[-1] for v in b),
            tail=fmean(v < q[1] or v > q[-2] for v in b),
            smd=(fmean(b) - fmean(a)) / scale if scale else None,
            psi=float(np.sum((bf - ae) * np.log(bf / ae))),
        )
    left, right = dimensions(prior), dimensions(recent)
    conditional = {}
    for key in ("ticker", "trend", "volatility", "volume"):
        conditional[key] = {
            group: dict(
                n=groups.count(value),
                median=np.median(matrix[np.array(groups) == value], axis=0).tolist(),
            )
            for population, groups, matrix in (
                ("prior", left[key], old),
                ("experience", right[key], new),
            )
            for value in sorted(set(groups))
            for group in [population + ":" + value]
        }
    with np.errstate(invalid="ignore", divide="ignore"):
        correlations = [
            [
                [float(v) if np.isfinite(v) else None for v in row]
                for row in np.corrcoef(a, rowvar=False)
            ]
            for a in (old, new)
        ]
    return dict(features=result, conditional=conditional, correlations=correlations)
