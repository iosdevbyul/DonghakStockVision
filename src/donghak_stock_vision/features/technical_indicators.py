"""Causal daily chart indicators for the bounded technical restart.

Missing or unsafe inputs remain None, not zero or fictional market observations.
This module neither changes legacy feature contracts nor reads or writes market storage.
"""

from __future__ import annotations

import math
import statistics as st
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

Value = float | None
BASE_NAMES = (
    "return1",
    "return3",
    "return5",
    "sma10_gap",
    "volatility10",
    "range",
    "relative_volume10",
    "relative_value10",
)
CHART_NAMES = (
    "return20",
    "return60",
    "sma5_gap",
    "sma20_gap",
    "sma60_gap",
    "sma120_gap",
    "sma20_cross",
    "sma60_cross",
    "sma20_slope",
    "golden_cross",
    "ema21_gap",
    "ema200_gap",
    "ema21_cross",
    "ema200_cross",
    "macd",
    "macd_signal",
    "macd_histogram",
    "bollinger_position",
    "bollinger_width",
    "rsi14",
    "atr14",
    "adx14",
    "stochastic_k14",
    "stochastic_d3",
    "williams_r14",
    "mfi14",
    "obv_change20",
    "relative_volume20",
    "relative_value20",
    "volume_surge20",
    "vwap_gap",
    "volume_poc_gap",
    "volatility20",
    "high20_gap",
    "high252_gap",
    "breakout20",
    "bullish_body",
    "upper_wick",
    "lower_wick",
    "confirmed_downtrend_breakout",
)
CONTEXT_NAMES = (
    "market_relative5",
    "industry_relative5",
    "foreign_net5",
    "institution_net5",
    "us_semiconductor_previous",
    "usdkrw_previous",
    "kospi_breadth_previous",
    "peer_relative5",
    "peer_breadth5",
)
NAMES = BASE_NAMES + CHART_NAMES + CONTEXT_NAMES


@dataclass(frozen=True)
class TechnicalBar:
    day: date
    close: float
    open: Value
    high: Value
    low: Value
    volume: Value
    value: Value
    basis: str

    def valid_price(self) -> bool:
        return bool(self.basis) and math.isfinite(self.close) and self.close > 0

    def valid_ohlc(self) -> bool:
        if self.open is None or self.high is None or self.low is None:
            return False
        return (
            all(math.isfinite(x) for x in (self.open, self.high, self.low, self.close))
            and 0
            < self.low
            <= min(self.open, self.close)
            <= max(self.open, self.close)
            <= self.high
        )


@dataclass(frozen=True)
class PricedTrade:
    day: date
    basis: str
    price: float
    quantity: int


@dataclass(frozen=True)
class ContextValue:
    available_on: date
    value: float


def _ema(values: list[float], n: int) -> list[float]:
    if len(values) < n:
        return []
    result = [st.fmean(values[:n])]
    for value in values[n:]:
        result.append(result[-1] + 2 / (n + 1) * (value - result[-1]))
    return result


def _wilder(values: list[float], n: int) -> list[float]:
    if len(values) < n:
        return []
    result = [st.fmean(values[:n])]
    for value in values[n:]:
        result.append((result[-1] * (n - 1) + value) / n)
    return result


def _safe_mean(values: list[Value]) -> Value:
    if any(v is None or not math.isfinite(v) or v <= 0 for v in values):
        return None
    return st.fmean(v for v in values if v is not None)


def _gap(x: float, y: Value) -> Value:
    return x / y - 1 if y is not None and y > 0 else None


def _cross(close: list[float], average: list[float]) -> Value:
    if len(average) < 2:
        return None
    return float(close[-2] <= average[-2] and close[-1] > average[-1])


def _oscillators(out: dict[str, Value], rows: list[TechnicalBar]) -> None:
    close = [row.close for row in rows]
    moves = [b - a for a, b in zip(close, close[1:], strict=False)]
    gain = _wilder([max(x, 0) for x in moves], 14)
    loss = _wilder([max(-x, 0) for x in moves], 14)
    if gain and loss:
        out["rsi14"] = gain[-1] / (gain[-1] + loss[-1]) if gain[-1] + loss[-1] else 0.5

    triples: list[tuple[float, float, float]] = []
    for row in reversed(rows):
        if not row.valid_ohlc() or row.high is None or row.low is None:
            break
        triples.append((row.high, row.low, row.close))
    triples.reverse()
    tr: list[float] = []
    plus: list[float] = []
    minus: list[float] = []
    for (ph, pl, pc), (h, low, _) in zip(triples, triples[1:], strict=False):
        tr.append(max(h - low, abs(h - pc), abs(low - pc)))
        u, d = h - ph, pl - low
        plus.append(u if u > max(0, d) else 0)
        minus.append(d if d > max(0, u) else 0)
    atr, p, m = _wilder(tr, 14), _wilder(plus, 14), _wilder(minus, 14)
    if atr:
        out["atr14"] = atr[-1] / close[-1]
        dx = [
            abs(pv - mv) / (pv + mv) if av > 0 and pv + mv > 0 else 0.0
            for av, pv, mv in zip(atr, p, m, strict=True)
        ]
        adx = _wilder(dx, 14)
        if adx:
            out["adx14"] = adx[-1]
    ks = []
    for end in range(max(14, len(triples) - 2), len(triples) + 1):
        segment = triples[end - 14 : end]
        hi, lo = max(x[0] for x in segment), min(x[1] for x in segment)
        if hi > lo:
            ks.append((segment[-1][2] - lo) / (hi - lo))
        else:
            ks = []
    if ks:
        out["stochastic_k14"] = ks[-1]
        out["williams_r14"] = ks[-1] - 1
        if len(ks) == 3:
            out["stochastic_d3"] = st.fmean(ks)
    if len(triples) >= 15:
        r = rows[-15:]
        if all(x.volume is not None and x.volume > 0 and math.isfinite(x.volume) for x in r):
            tp = [(h + low + c) / 3 for h, low, c in triples[-15:]]
            positive = negative = 0.0
            for i in range(1, len(r)):
                vol = r[i].volume
                assert vol is not None
                flow = tp[i] * vol
                positive += flow if tp[i] > tp[i - 1] else 0
                negative += flow if tp[i] < tp[i - 1] else 0
            if positive + negative:
                out["mfi14"] = positive / (positive + negative)


def _price_trend(out: dict[str, Value], rows: list[TechnicalBar]) -> None:
    c = [b.close for b in rows]
    n = len(c)
    for period in (1, 3, 5, 20, 60):
        if n > period:
            out[f"return{period}"] = math.log(c[-1] / c[-period - 1])
    for period in (10, 20):
        if n > period:
            r = [math.log(b / a) for a, b in zip(c[-period - 1 : -1], c[-period:], strict=True)]
            out[f"volatility{period}"] = st.stdev(r)
    for period in (5, 10, 20, 60, 120):
        if n >= period:
            out[f"sma{period}_gap"] = _gap(c[-1], st.fmean(c[-period:]))
        if n > period and period in (20, 60):
            avg = [st.fmean(c[-period - 1 : -1]), st.fmean(c[-period:])]
            out[f"sma{period}_cross"] = _cross(c, avg)
            if period == 20:
                out["sma20_slope"] = avg[-1] / avg[0] - 1
    if n > 60:
        sma20, sma60 = st.fmean(c[-20:]), st.fmean(c[-60:])
        out["golden_cross"] = float(st.fmean(c[-21:-1]) <= st.fmean(c[-61:-1]) and sma20 > sma60)
    for period in (21, 200):
        average = _ema(c, period)
        if average:
            out[f"ema{period}_gap"] = _gap(c[-1], average[-1])
            out[f"ema{period}_cross"] = _cross(c, average)
    e12, e26 = _ema(c, 12), _ema(c, 26)
    if e26:
        macd = [a - b for a, b in zip(e12[-len(e26) :], e26, strict=True)]
        out["macd"] = macd[-1] / c[-1]
        signal = _ema(macd, 9)
        if signal:
            out["macd_signal"] = signal[-1] / c[-1]
            out["macd_histogram"] = (macd[-1] - signal[-1]) / c[-1]
    if n >= 20:
        mean, sd = st.fmean(c[-20:]), st.pstdev(c[-20:])
        out["bollinger_width"] = 4 * sd / mean
        if sd:
            out["bollinger_position"] = (c[-1] - mean) / (2 * sd)
    for p in (20, 252):
        if n > p:
            high = [x.high for x in rows[-p - 1 : -1]]
            if all(x is not None and math.isfinite(x) and x > 0 for x in high):
                level = max(x for x in high if x is not None)
                out[f"high{p}_gap"] = _gap(c[-1], level)
                if p == 20:
                    out["breakout20"] = float(c[-2] <= level < c[-1])
    # Confirmed swing highs known five completed bars after each pivot, no forward data.
    if n >= 21:
        hs = [b.high for b in rows[-61:]]
        if all(x is not None and math.isfinite(x) and x > 0 for x in hs):
            h = [x for x in hs if x is not None]
            pivots = [
                i
                for i in range(5, len(h) - 5)
                if all(h[i] > h[j] for j in range(i - 5, i + 6) if j != i)
            ]
            if len(pivots) >= 2:
                a, b = pivots[-2:]
                if h[b] < h[a]:
                    slope = (h[b] - h[a]) / (b - a)
                    line = h[a] + (len(h) - 1 - a) * slope
                    if line > 0:
                        out["confirmed_downtrend_breakout"] = float(
                            c[-2] <= line - slope and c[-1] > line
                        )


def _liquidity(
    out: dict[str, Value], rows: list[TechnicalBar], trades: Iterable[PricedTrade]
) -> None:
    current = rows[-1]
    c, v, tv = current.close, current.volume, current.value
    for period in (10, 20):
        if len(rows) > period:
            for name, val, prior in (
                ("volume", v, [r.volume for r in rows[-period - 1 : -1]]),
                ("value", tv, [r.value for r in rows[-period - 1 : -1]]),
            ):
                mean = _safe_mean(prior)
                if val is not None and math.isfinite(val) and val > 0 and mean:
                    ratio = val / mean
                    out[f"relative_{name}{period}"] = math.log(ratio) if period == 10 else ratio
    ratio20 = out["relative_volume20"]
    if ratio20 is not None:
        out["volume_surge20"] = float(ratio20 >= 1.5)
    if len(rows) > 20 and _safe_mean([r.volume for r in rows[-20:]]) is not None:
        s = 0.0
        total = 0.0
        for a, b in zip(rows[-21:-1], rows[-20:], strict=True):
            assert b.volume is not None
            s += ((b.close > a.close) - (b.close < a.close)) * b.volume
            total += b.volume
        out["obv_change20"] = s / total
    if current.valid_ohlc() and current.high is not None and current.low is not None:
        assert current.open is not None
        out["range"] = (current.high - current.low) / c
        out["bullish_body"] = (c - current.open) / c
        out["upper_wick"] = (current.high - max(c, current.open)) / c
        out["lower_wick"] = (min(c, current.open) - current.low) / c
        if v is not None and tv is not None and v > 0 and tv > 0:
            vwap = tv / v
            if math.isfinite(vwap) and current.low <= vwap <= current.high:
                out["vwap_gap"] = _gap(c, vwap)
    tape = list(trades)
    if tape and v is not None and current.valid_ohlc():
        assert current.high is not None and current.low is not None
        if (
            all(
                t.day == current.day
                and t.basis == current.basis
                and math.isfinite(t.price)
                and current.low <= t.price <= current.high
                and type(t.quantity) is int
                and t.quantity > 0
                for t in tape
            )
            and sum(t.quantity for t in tape) == v
        ):
            histogram: dict[float, int] = defaultdict(int)
            for t in tape:
                histogram[t.price] += t.quantity
            poc = min(histogram, key=lambda p: (-histogram[p], p))
            out["volume_poc_gap"] = _gap(c, poc)
            trade_vwap = sum(p * q for p, q in histogram.items()) / v
            if out["vwap_gap"] is None:
                out["vwap_gap"] = _gap(c, trade_vwap)


def snapshot(
    history: Iterable[TechnicalBar],
    expected_sessions: Iterable[date],
    as_of: date,
    *,
    trades: Iterable[PricedTrade] = (),
    context: dict[str, ContextValue] | None = None,
) -> dict[str, Value]:
    """Use only a contiguous same-basis suffix ending at as_of. No future rows."""
    bars, days = list(history), list(expected_sessions)
    if days != sorted(set(days)) or any(d > as_of for d in days) or not days or days[-1] != as_of:
        raise ValueError("invalid_session_calendar")
    if [b.day for b in bars] != sorted({b.day for b in bars}) or any(b.day > as_of for b in bars):
        raise ValueError("noncausal_or_duplicate_bar")
    out: dict[str, Value] = dict.fromkeys(NAMES)
    table = {b.day: b for b in bars}
    segment: list[TechnicalBar] = []
    for day in reversed(days):
        b = table.get(day)
        if b is None or not b.valid_price():
            break
        if segment and (
            b.basis != segment[-1].basis or abs(math.log(segment[-1].close / b.close)) > 0.20
        ):
            break
        segment.append(b)
    if not segment:
        return out
    rows = list(reversed(segment))
    _price_trend(out, rows)
    _oscillators(out, rows)
    _liquidity(out, rows, trades)
    for key, val in (context or {}).items():
        if key not in CONTEXT_NAMES:
            raise ValueError("unknown_context")
        if val.available_on > as_of or not math.isfinite(val.value):
            raise ValueError("unavailable_context")
        out[key] = val.value
    return {k: v if v is not None and math.isfinite(v) else None for k, v in out.items()}
