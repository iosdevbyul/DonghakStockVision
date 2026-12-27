"""Separate, point-in-time quality/value research screen; no trading or prediction."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import cast
from zoneinfo import ZoneInfo

D = Decimal


def record(value: object) -> Mapping[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        return {}
    return cast(Mapping[str, object], value)


def records(value: object) -> list[Mapping[str, object]]:
    if not isinstance(value, list):
        return []
    return [record(item) for item in value]


def text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def number(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        result = D(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() and (not result or abs(result.adjusted()) <= 30) else None


def instant(value: object) -> datetime | None:
    try:
        result = datetime.fromisoformat(text(value))
        return result if result.utcoffset() is not None else None
    except ValueError:
        return None


def day(value: object) -> date | None:
    try:
        return date.fromisoformat(text(value))
    except ValueError:
        return None


def known(row: Mapping[str, object], cutoff: datetime) -> bool:
    when = instant(row.get("known_at"))
    return bool(text(row.get("source")) and when is not None and when <= cutoff)


def ratio(a: Decimal | None, b: Decimal | None) -> Decimal | None:
    if a is None or b is None or b <= 0:
        return None
    return a / b


def fmt(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


@dataclass
class Candidate:
    ticker: str
    name: str
    market: str
    sector: str
    metrics: dict[str, Decimal | None] = field(default_factory=dict)
    checks: dict[str, str] = field(default_factory=dict)
    sources: dict[str, object] = field(default_factory=dict)
    stages: dict[str, str] = field(default_factory=dict)

    def check(self, label: str, outcome: bool | None) -> None:
        self.checks[label] = "unknown" if outcome is None else ("pass" if outcome else "fail")

    def passes(self, labels: tuple[str, ...]) -> bool:
        return all(self.checks.get(label) == "pass" for label in labels)

    def metric_check(self, key: str, value: Decimal | None, threshold: Decimal, op: str) -> None:
        self.metrics[key] = value
        if value is None:
            self.check(key, None)
        else:
            self.check(key, value > threshold if op == "gt" else value < threshold)

    def sort_value(self, key: str) -> Decimal:
        value = self.metrics.get(key)
        return value if value is not None else D("-Infinity")

    def output(self) -> dict[str, object]:
        return {
            "ticker": self.ticker,
            "name": self.name,
            "market": self.market,
            "sector": self.sector,
            "metrics": {k: fmt(v) for k, v in self.metrics.items()},
            "checks": self.checks,
            "stages": self.stages,
            "sources": self.sources,
        }


S1 = ("roe", "debt_ratio", "current_ratio", "dividend_yield")
S2 = (
    "profit_three_years",
    "debt_not_increased",
    "industry_margin",
    "dividends_not_cut",
    "largest_revenue_business",
)
S3 = ("per_discount_band", "earnings_not_decreasing")


def fiscal_rows(stock: Mapping[str, object], cutoff: datetime) -> list[Mapping[str, object]]:
    """Exclude future/unverified facts; duplicate fiscal periods require review."""
    rows = records(stock.get("annual"))
    years: list[int] = []
    published_years: list[int] = []
    valid: list[Mapping[str, object]] = []
    for row in rows:
        year = row.get("year")
        end = day(row.get("period_end"))
        reported = instant(row.get("known_at"))
        if type(year) is int and reported is not None and reported <= cutoff:
            published_years.append(year)
        if (
            type(year) is int
            and end is not None
            and end.year == year
            and end <= cutoff.date()
            and known(row, cutoff)
            and reported is not None
            and reported.astimezone(ZoneInfo("Asia/Seoul")).date() >= end
            and row.get("comparable") is True
            and text(row.get("basis")) == "consolidated"
            and text(row.get("currency")) == "KRW"
        ):
            years.append(year)
            valid.append(row)
    if len(years) != len(set(years)) or (
        published_years and (not years or max(published_years) > max(years))
    ):
        return []
    return sorted(valid, key=lambda row: cast(int, row["year"]), reverse=True)


def consecutive(rows: list[Mapping[str, object]], count: int) -> bool:
    if len(rows) < count:
        return False
    years = [cast(int, r["year"]) for r in rows[:count]]
    return years == list(range(years[0], years[0] - count, -1))


def sector_evidence(
    stock: Mapping[str, object],
    sectors: list[Mapping[str, object]],
    cutoff: datetime,
) -> Mapping[str, object]:
    matches = [
        row
        for row in sectors
        if row.get("market") == stock.get("market")
        and row.get("sector") == stock.get("sector")
        and row.get("currency") == "KRW"
        and day(row.get("session_date")) == cutoff.date()
        and known(row, cutoff)
        and row.get("coverage_complete") is True
        and type(row.get("positive_per_count")) is int
        and cast(int, row["positive_per_count"]) >= 3
        and type(row.get("peer_count")) is int
        and cast(int, row["peer_count"]) >= cast(int, row["positive_per_count"])
    ]
    return matches[0] if len(matches) == 1 else {}


def evaluate(
    stock: Mapping[str, object],
    sectors: list[Mapping[str, object]],
    cutoff: datetime,
    duplicate: bool,
) -> Candidate:
    c = Candidate(
        text(stock.get("ticker")),
        text(stock.get("name")),
        text(stock.get("market")),
        text(stock.get("sector")),
    )
    eligible = (
        not duplicate
        and bool(re.fullmatch(r"[0-9]{6}", c.ticker))
        and bool(c.name and c.sector)
        and c.market == "KOSPI"
        and stock.get("currency") == "KRW"
        and stock.get("security_type") == "common"
        and stock.get("financial_sector") is False
        and known(stock, cutoff)
    )
    missing_identity = (
        not all(
            (
                c.ticker,
                c.name,
                c.market,
                c.sector,
                text(stock.get("security_type")),
                text(stock.get("currency")),
            )
        )
        or type(stock.get("financial_sector")) is not bool
        or not known(stock, cutoff)
    )
    c.check("universe_eligible", None if missing_identity and not duplicate else eligible)
    if not eligible:
        return c
    annual = fiscal_rows(stock, cutoff)
    if not annual:
        c.check("annual_evidence", None)
        return c
    latest = annual[0]
    end = day(latest["period_end"])
    if end is None or (cutoff.date() - end).days > 550:
        c.check("annual_evidence", None)
        return c
    c.check("annual_evidence", True)
    c.sources["annual"] = [
        {"year": r["year"], "known_at": r["known_at"], "source": r["source"]} for r in annual[:4]
    ]
    c.sources["security"] = {"known_at": stock["known_at"], "source": stock["source"]}
    price_row = record(stock.get("price"))
    price = (
        number(price_row.get("close"))
        if known(price_row, cutoff)
        and day(price_row.get("session_date")) == cutoff.date()
        and price_row.get("currency") == "KRW"
        else None
    )
    c.sources["price"] = {
        "source": price_row.get("source"),
        "known_at": price_row.get("known_at"),
        "session_date": price_row.get("session_date"),
    }
    equity, income = number(latest.get("equity")), number(latest.get("net_income"))
    previous_equity = number(annual[1].get("equity")) if consecutive(annual, 2) else None
    average = (
        (equity + previous_equity) / 2
        if equity is not None and equity > 0 and previous_equity is not None and previous_equity > 0
        else None
    )
    debt = number(latest.get("liabilities"))
    current_assets = number(latest.get("current_assets"))
    current_liabilities = number(latest.get("current_liabilities"))
    dps = number(latest.get("dps"))
    c.metric_check("roe", ratio(income, average), D(".15"), "gt")
    c.metric_check(
        "debt_ratio",
        ratio(debt, equity) if debt is not None and debt >= 0 else None,
        D(".5"),
        "lt",
    )
    c.metric_check(
        "current_ratio",
        ratio(current_assets, current_liabilities)
        if current_assets is not None and current_assets >= 0
        else None,
        D("2"),
        "gt",
    )
    c.metric_check(
        "dividend_yield",
        ratio(dps, price) if dps is not None and dps >= 0 else None,
        D(".01"),
        "gt",
    )
    if consecutive(annual, 3):
        profits = [number(r.get("net_income")) for r in annual[:3]]
        payouts = [number(r.get("dps")) for r in annual[:3]]
        c.check(
            "profit_three_years",
            all(v is not None and v > 0 for v in profits)
            if all(v is not None for v in profits)
            else None,
        )
        a, b, z = payouts
        c.check(
            "dividends_not_cut",
            a >= b >= z >= 0 if a is not None and b is not None and z is not None else None,
        )
        c.sources["annual_periods"] = [r["year"] for r in annual[:4]]
    else:
        c.check("profit_three_years", None)
        c.check("dividends_not_cut", None)
    old_ratio = None
    if consecutive(annual, 4):
        old_debt = number(annual[3].get("liabilities"))
        old_ratio = (
            ratio(old_debt, number(annual[3].get("equity")))
            if old_debt is not None and old_debt >= 0
            else None
        )
    current_ratio = c.metrics["debt_ratio"]
    c.metrics["debt_ratio_three_years_ago"] = old_ratio
    c.check(
        "debt_not_increased",
        current_ratio <= old_ratio if current_ratio is not None and old_ratio is not None else None,
    )
    sector = sector_evidence(stock, sectors, cutoff)
    margin = ratio(number(latest.get("operating_income")), number(latest.get("revenue")))
    average_margin = number(sector.get("average_operating_margin"))
    c.metrics["operating_margin"] = margin
    c.metrics["sector_operating_margin"] = average_margin
    gap = margin - average_margin if margin is not None and average_margin is not None else None
    c.metrics["margin_advantage"] = gap
    c.check("industry_margin", gap >= 0 if gap is not None else None)
    c.sources["industry"] = {
        "source": sector.get("source"),
        "session_date": sector.get("session_date"),
        "known_at": sector.get("known_at"),
        "peer_count": sector.get("peer_count"),
        "positive_per_count": sector.get("positive_per_count"),
    }
    business = record(stock.get("largest_revenue_business"))
    supported = (
        known(business, cutoff)
        and bool(text(business.get("description")))
        and business.get("verified_largest_revenue") is True
        and business.get("fiscal_year") == latest.get("year")
    )
    # User comprehension is a separate review, not inferred by the program.
    c.check("largest_revenue_business", True if supported else None)
    c.sources["largest_revenue_business"] = {
        "source": business.get("source"),
        "description": business.get("description"),
        "known_at": business.get("known_at"),
        "user_understanding": "manual_review",
    }
    eps = number(latest.get("eps"))
    per = ratio(price, eps) if price is not None and price > 0 else None
    avg_per = number(sector.get("average_positive_per"))
    relative = ratio(per, avg_per)
    discount = 1 - relative if relative is not None else None
    c.metrics["per"] = per
    c.metrics["sector_average_positive_per"] = avg_per
    c.metrics["per_discount"] = discount
    c.check("per_discount_band", D(".25") <= discount <= D(".5") if discount is not None else None)
    c.check("deep_discount_review", discount <= D(".5") if discount is not None else None)
    previous_income = number(annual[1].get("net_income")) if consecutive(annual, 2) else None
    c.check(
        "earnings_not_decreasing",
        income >= previous_income if income is not None and previous_income is not None else None,
    )
    return c


def screen(payload: object) -> dict[str, object]:
    """Evaluate a dated KOSPI snapshot; all ratios are decimal fractions, not percentages."""
    data = record(payload)
    cutoff = instant(data.get("as_of"))
    if cutoff is None:
        raise ValueError("as_of must have an explicit timezone")
    cutoff = cutoff.astimezone(ZoneInfo("Asia/Seoul"))
    if data.get("market") != "KOSPI":
        raise ValueError("This first independent module supports only KOSPI")
    stocks = records(data.get("stocks"))
    sectors = records(data.get("industries"))
    duplicates = Counter(text(stock.get("ticker")) for stock in stocks)
    candidates = [
        evaluate(stock, sectors, cutoff, duplicates[text(stock.get("ticker"))] > 1)
        for stock in stocks
    ]
    stage1 = sorted(
        [c for c in candidates if c.passes(("universe_eligible", "annual_evidence", *S1))],
        key=lambda c: (-c.sort_value("roe"), c.ticker),
    )[:30]
    stage2 = sorted(
        [c for c in stage1 if c.passes(S2)],
        key=lambda c: (-c.sort_value("margin_advantage"), -c.sort_value("roe"), c.ticker),
    )[:3]
    final = [c for c in stage2 if c.passes(S3)]
    for c in candidates:
        c.stages = {
            "stage1": "selected"
            if c in stage1
            else (
                "rank_cut"
                if c.passes(("universe_eligible", "annual_evidence", *S1))
                else "not_qualified"
            ),
            "stage2": "selected"
            if c in stage2
            else (
                "rank_cut"
                if c in stage1 and c.passes(S2)
                else "not_qualified"
                if c in stage1
                else "not_reached"
            ),
            "stage3": "selected"
            if c in final
            else ("not_qualified" if c in stage2 else "not_reached"),
        }
    return {
        "mode": "read_only_fundamental_screen",
        "as_of": cutoff.isoformat(),
        "market": "KOSPI",
        "input_count": len(stocks),
        "stage1": [c.ticker for c in stage1],
        "stage2": [c.ticker for c in stage2],
        "candidates": [c.ticker for c in final],
        "candidate_count": len(final),
        "incomplete_candidates": sum(
            any(v == "unknown" for v in c.checks.values()) for c in candidates
        ),
        "coverage_status": (
            "incomplete_input"
            if not candidates
            or any(any(v == "unknown" for v in c.checks.values()) for c in candidates)
            else "provided_snapshot_evaluated"
        ),
        "rank_policy": (
            "stage1 ROE descending; stage2 margin advantage then ROE descending; ticker tie"
        ),
        "ratios": "decimal fractions (0.15 = 15%); business understanding requires user review",
        "rows": [c.output() for c in candidates],
        "investment_execution": False,
    }
