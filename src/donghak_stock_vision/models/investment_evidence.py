"""Research score diagnostics on the original conditional-score semantics."""

from collections import defaultdict
from statistics import fmean, median, pstdev, quantiles
from typing import Any

from donghak_stock_vision.models.adaptive_experience import compact
from donghak_stock_vision.models.signal_discovery import rho

BANDS = (0.0, 0.45, 0.48, 0.49, 0.5, 0.51, 0.52, 0.55, 1.01)


def describe(rows: list[dict[str, Any]], model: str) -> dict[str, Any]:
    usable = [r for r in rows if r["actual_return"] is not None]
    groups: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in usable:
        groups[row["input_day"]].append(row)
    daily = []
    for day, panel in sorted(groups.items()):
        scores = [r["scores"][model] for r in panel]
        results = [r["actual_return"] for r in panel]
        ic = rho(scores, results)
        if ic is None:
            continue
        order = sorted(panel, key=lambda r: (-r["scores"][model], r["ticker"]))
        k = min(2, len(order) // 2)
        daily.append(
            dict(
                day=day,
                n=len(panel),
                ic=ic,
                mean=fmean(results),
                top=fmean(r["actual_return"] for r in order[:k]),
                bottom=fmean(r["actual_return"] for r in order[-k:]),
            )
        )
    targets: dict[str, str] = {}
    for row in rows:
        day = row["input_day"]
        targets[day] = max(targets.get(day, ""), row["target"])
    disjoint: set[str] = set()
    previous = ""
    for day, target in sorted(targets.items()):
        if day > previous:
            disjoint.add(day)
            previous = target

    def summary(panel: list[dict[str, Any]]) -> dict[str, Any]:
        values = [r["actual_return"] for r in panel]
        n_dates = len({r["input_day"] for r in panel})
        return dict(
            n=len(values),
            dates=n_dates,
            nonoverlap=len({r["input_day"] for r in panel} & disjoint),
            positive=fmean(r > 0 for r in values) if values else None,
            average=fmean(values) if values else None,
            median=median(values) if values else None,
            quartiles=quantiles(values, n=4, method="inclusive") if len(values) > 1 else [],
            loss=fmean(r < 0 for r in values) if values else None,
            worst=min(values) if values else None,
            net_base=fmean((1 + r) * (1 - 0.00315) / (1 + 0.00115) - 1 for r in values)
            if values
            else None,
            statistically_thin=len(values) < 20 or n_dates < 10,
        )

    def ranks(days: list[dict[str, Any]]) -> dict[str, Any]:
        ic = [r["ic"] for r in days]
        return dict(
            dates=len(days),
            mean_ic=fmean(ic) if days else None,
            ic_sd=pstdev(ic) if days else None,
            positive_ic=fmean(v > 0 for v in ic) if days else None,
            average_cohort=fmean(r["mean"] for r in days) if days else None,
            top=fmean(r["top"] for r in days) if days else None,
            bottom=fmean(r["bottom"] for r in days) if days else None,
            spread=fmean(r["top"] - r["bottom"] for r in days) if days else None,
            top_relative=fmean(r["top"] - r["mean"] for r in days) if days else None,
        )

    by_ticker = {
        ticker: fmean(r["actual_return"] for r in usable if r["ticker"] == ticker)
        for ticker in sorted({r["ticker"] for r in usable})
    }
    binary = [r for r in usable if r["label"] in (0, 1)]
    return dict(
        metrics=compact(binary, model),
        score_semantics="conditional_uncalibrated_score",
        missing_outcomes=len(rows) - len(usable),
        rank=ranks(daily),
        rank_disjoint=ranks([r for r in daily if r["day"] in disjoint]),
        ticker_weighted_return=fmean(by_ticker.values()) if by_ticker else None,
        bands=[
            dict(
                lower=lo,
                upper=min(hi, 1),
                **summary([r for r in usable if lo <= r["scores"][model] < hi]),
            )
            for lo, hi in zip(BANDS[:-1], BANDS[1:], strict=True)
        ],
        direction={
            direction: summary(
                [r for r in usable if (r["scores"][model] >= 0.5) == (direction == "up")]
            )
            for direction in ("up", "down")
        },
        correctness={
            status: summary(
                [
                    r
                    for r in binary
                    if (int(r["scores"][model] >= 0.5) == r["label"]) == (status == "correct")
                ]
            )
            for status in ("correct", "wrong")
        },
        regimes={
            g: summary([r for r in usable if g in r["regimes"]])
            for g in sorted({g for r in usable for g in r["regimes"]})
        },
    )
