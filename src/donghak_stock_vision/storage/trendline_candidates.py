"""Read-only, unqualified descriptive KOSPI close-based trendline candidates."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.storage.market_data_files import sessions
from donghak_stock_vision.storage.operational_market import _private

VERSION = "confirmed_trendline_sma20_shadow_v1"
MIN_MARKET_ROWS = 800
MIN_START = date(2026, 10, 1)
LOOKBACK = 60


@dataclass(frozen=True)
class Bar:
    day: date
    open: int
    high: int
    low: int
    close: int
    volume: int

    def valid(self) -> bool:
        return (
            all(type(v) is int for v in (self.open, self.high, self.low, self.close, self.volume))
            and 0
            < self.low
            <= min(self.open, self.close)
            <= max(self.open, self.close)
            <= self.high
            and self.volume > 0
        )


def _segment(bars: list[Bar | None]) -> list[Bar]:
    result: list[Bar] = []
    for bar in bars:
        if bar is None or not bar.valid():
            result.clear()
            continue
        if result and abs(Fraction(bar.open, result[-1].close) - 1) > Fraction(31, 100):
            result.clear()
        result.append(bar)
    return result


def evaluate(bars: list[Bar | None]) -> dict[str, Any]:
    """Only use data through the last verified session; missing dates reset all state."""
    segment = _segment(bars)
    n = len(segment)
    if n < 21:
        return {"status": "insufficient_contiguous_history", "contiguous_sessions": n}
    # A swing high's five confirming sessions must already be present. Strict ties are not pivots.
    pivots = [
        (i, segment[i].high)
        for i in range(max(5, n - 1 - LOOKBACK), n - 5)
        if all(segment[i].high > segment[j].high for j in range(i - 5, i + 6) if i != j)
    ]
    if len(pivots) < 2:
        return {"status": "insufficient_confirmed_highs", "contiguous_sessions": n}
    (a, high_a), (b, high_b) = pivots[-2:]
    if high_b >= high_a:
        return {"status": "last_highs_not_descending", "contiguous_sessions": n}

    def resistance(i: int) -> Fraction:
        return high_a + Fraction((high_b - high_a) * (i - a), b - a)

    previous, current = segment[-2:]
    prev_line, line = resistance(n - 2), resistance(n - 1)
    prev_sma = Fraction(sum(x.close for x in segment[-21:-1]), 20)
    sma = Fraction(sum(x.close for x in segment[-20:]), 20)
    volume_ratio = Fraction(current.volume * 20, sum(x.volume for x in segment[-21:-1]))
    base = (
        line > 0
        and previous.close <= prev_line
        and current.close > line
        and current.close > current.open
        and volume_ratio >= Fraction(3, 2)
    )
    cross = previous.close <= prev_sma and current.close > sma
    return {
        "status": "candidate" if base and cross else "trendline_only" if base else "no_breakout",
        "contiguous_sessions": n,
        "trendline_breakout": base,
        "sma20_cross": cross,
        "pivot_highs": [
            {
                "day": segment[a].day.isoformat(),
                "high": high_a,
                "confirmed": segment[a + 5].day.isoformat(),
            },
            {
                "day": segment[b].day.isoformat(),
                "high": high_b,
                "confirmed": segment[b + 5].day.isoformat(),
            },
        ],
        "reference_close": current.close,
        "trendline": float(line),
        "previous_trendline": float(prev_line),
        "sma20": float(sma),
        "previous_sma20": float(prev_sma),
        "relative_volume20": float(volume_ratio),
    }


def _bar(payload: str, ticker: str, day: date) -> Bar | None:
    try:
        value = json.loads(payload)
        if (
            value["ticker"] != ticker
            or value["trading_date"] != day.isoformat()
            or value["provider"] != "krx"
            or value["market"] != "KOSPI"
            or value["adjustment"] != "unadjusted"
        ):
            return None
        numbers = [value[k] for k in ("open", "high", "low", "close", "volume")]
        if not all(type(x) is int for x in numbers):
            return None
        result = Bar(day, *numbers)
        return result if result.valid() else None
    except (ValueError, TypeError, KeyError):
        return None


def scan(
    path: Path,
    start: date,
    end: date,
    references: list[tuple[Path, Path, Path]],
    *,
    today: date | None = None,
) -> dict[str, Any]:
    """Read original operating observations only, fail closed on missing latest market date."""
    today = today or datetime.now(SEOUL).date()
    require(MIN_START <= start <= end < today, "completed_operating_calendar_required")
    require(path.is_absolute() and path.resolve() == path, "canonical_official_database")
    _private(path, directory=False)
    calendar = sessions(references, start, end)
    require(bool(calendar), "no_expected_sessions")
    dates = sorted(calendar)
    latest = dates[-1]
    report: dict[str, Any] = {
        "version": VERSION,
        "research_only": True,
        "performance_qualified": False,
        "model_promotion_eligible": False,
        "forward_signal_eligible": False,
        "order_execution_eligible": False,
        "source": "KRX operational unadjusted daily observations (structurally valid, unqualified)",
        "expected_latest_session": latest.isoformat(),
        "calendar_pins": sorted(set(calendar.values())),
        "expected_sessions": len(dates),
        "candidates": [],
    }
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        records = db.execute(
            """SELECT ticker,trading_date,payload,reported_name,validation_status,primary_raw_id
               FROM market_observations WHERE market='KOSPI' AND trading_date BETWEEN ? AND ?
               ORDER BY trading_date,ticker""",
            (start.isoformat(), end.isoformat()),
        )
        by_ticker: dict[str, dict[date, Bar | None]] = {}
        names: dict[str, str | None] = {}
        sources: dict[int, tuple[str, str]] = {}
        per_day: Counter[date] = Counter()
        valid_per_day: Counter[date] = Counter()
        roster: set[str] = set()
        for ticker, stamp, payload, name, status, raw_id in records:
            day = date.fromisoformat(stamp)
            if day not in calendar:
                continue
            if raw_id not in sources:
                ref = db.execute(
                    "SELECT provider,source_date,sha256,body FROM raw_pages WHERE id=?",
                    (raw_id,),
                ).fetchone()
                require(ref is not None, "missing_official_raw_source")
                provider, source_date, raw_sha, body = ref
                require(
                    provider == "krx"
                    and source_date == stamp
                    and hashlib.sha256(body).hexdigest() == raw_sha,
                    "unverified_official_raw_source",
                )
                sources[raw_id] = (source_date, raw_sha)
            require(sources[raw_id][0] == stamp, "official_source_date_mismatch")
            parsed = (
                _bar(payload, ticker, day) if status == "structurally_valid_unqualified" else None
            )
            by_ticker.setdefault(ticker, {})[day] = parsed
            per_day[day] += 1
            if parsed is not None:
                valid_per_day[day] += 1
            if day == latest:
                names[ticker] = name
                roster.add(ticker)
        report["source_raw_pins"] = sorted({sha for _, sha in sources.values()})
        report["latest_market_rows"] = per_day[latest]
        report["missing_market_sessions"] = [
            x.isoformat() for x in dates if per_day[x] < MIN_MARKET_ROWS
        ]
        # Diagnostic coverage only. Keep the established market-row threshold
        # and candidate calculation unchanged, even when some bars are invalid.
        report["market_session_coverage"] = [
            {
                "trading_date": day.isoformat(),
                "observed_rows": per_day[day],
                "valid_ohlcv_rows": valid_per_day[day],
                "invalid_ohlcv_rows": per_day[day] - valid_per_day[day],
                "minimum_market_rows": MIN_MARKET_ROWS,
                "row_status": (
                    "missing"
                    if not per_day[day]
                    else "partial"
                    if per_day[day] < MIN_MARKET_ROWS
                    else "minimum_met"
                ),
            }
            for day in dates
        ]
        if per_day[latest] < MIN_MARKET_ROWS:
            report["status"] = "latest_market_session_incomplete"
            report["evaluated_tickers"] = 0
            return report
        counts: Counter[str] = Counter()
        candidates: list[dict[str, Any]] = []
        trendline_only = 0
        for ticker in sorted(roster):
            bars = [
                by_ticker[ticker].get(day) if per_day[day] >= MIN_MARKET_ROWS else None
                for day in dates
            ]
            result = evaluate(bars)
            counts[result["status"]] += 1
            if result["status"] in ("trendline_only", "candidate"):
                trendline_only += 1
            if result["status"] == "candidate":
                candidates.append({"ticker": ticker, "name": names[ticker], **result})
        evaluated = sum(
            count
            for status, count in counts.items()
            if status not in ("insufficient_contiguous_history", "insufficient_confirmed_highs")
        )
        report.update(
            status="research_scan_completed" if evaluated else "insufficient_market_history",
            roster_tickers=len(roster),
            evaluated_tickers=evaluated,
            status_counts=dict(counts),
            trendline_breakouts=trendline_only,
            sma20_confirmed_candidates=len(candidates),
            candidates=candidates,
        )
    return report
