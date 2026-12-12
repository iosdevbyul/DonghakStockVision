"""Rescore fixed historical opportunities with the existing virtual account book."""

from collections import defaultdict
from datetime import date, datetime, time
from decimal import ROUND_CEILING, Decimal
from math import sqrt
from statistics import fmean, pstdev
from typing import Any

from donghak_stock_vision.backtest import baseline_book as book
from donghak_stock_vision.backtest.baseline_costs import BaselineCostPolicy
from donghak_stock_vision.backtest.contracts import RunManifest
from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.ledger import (
    LedgerCommand,
    LedgerPolicy,
    LedgerState,
    initialize,
)
from donghak_stock_vision.backtest.performance import drawdown
from donghak_stock_vision.backtest.research_contract import OrderSide
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.data.schema import SEOUL, DailyBar

INITIAL = Decimal("10000000")
COSTS = BaselineCostPolicy(Decimal(1), "down_per_component_KRW")
SCENARIOS = {"gross": (0, 0), "base": (20, 0), "conservative": (30, 10)}
POLICY = LedgerPolicy(
    FrozenJSON.freeze(
        dict(
            version="r22_virtual_close_v1",
            currency="KRW",
            cost_method="average",
            settlement="immediate_virtual",
            costs="supplied_fill_buy_capitalize_sell_expense",
            cost_quantum="0.01",
            cost_rounding="half_up",
            reservation_shortfall="reject",
            expiry_boundary="exclusive",
        )
    )
)


def _clock(day: str) -> datetime:
    return datetime.combine(date.fromisoformat(day), time(16), SEOUL)


def _account(amount: Decimal, first: str, last: str, owner: str, scenario: str) -> LedgerState:
    stamp = _clock(first).isoformat()
    origin = dict(
        information_mode="historical_research",
        data_origin="real",
        usage_restriction="research_only",
    )
    ref = dict(artifact_id=owner, version="r22_virtual_close_v1", content_hash=owner, **origin)
    manifest = RunManifest.from_dict(
        dict(
            schema_version=1,
            scope="research",
            execution_mode="backtest",
            executable=False,
            operational_eligible=False,
            **origin,
            start_at=stamp,
            end_at=_clock(last).isoformat(),
            execution_policy_id=POLICY.identifier,
            availability_assumption_id=digest("historical_session_close"),
            random_seed=None,
            initial_account=dict(
                account_id="r22-virtual-account",
                revision=0,
                observed_at=stamp,
                received_at=stamp,
                complete=True,
                virtual=True,
                currency="KRW",
                available_cash_krw=str(amount),
                reserved_cash_krw="0",
                positions=[],
                valuation_id=owner,
            ),
            market_snapshots=[ref],
            models=[ref],
            analyses=[ref],
            quality_manifest=ref,
            calendar=ref,
            universe=ref,
            versions=dict(
                code_hash=digest("r22_close_v1"),
                environment_hash=digest(scenario),
                feature_version="retained",
                label_version="retained",
                engine_version="r22",
            ),
            time_basis=dict(
                comparison_timezone="UTC",
                trading_timezone="Asia/Seoul",
                boundary="inclusive",
                ordering_policy_id=owner,
            ),
        )
    )
    body: dict[str, Any] = dict(
        kind="initialize",
        order_id=None,
        sequence=1,
        effective_at=stamp,
        known_at=stamp,
        source_id=owner,
        data={},
    )
    return initialize(
        manifest,
        owner,
        POLICY,
        LedgerCommand(FrozenJSON.freeze(dict(body, event_id=digest(body)))),
        cutoff=stamp,
    )


def anchors(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Freeze disjoint opportunities using forecast dates only."""
    grouped: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["input_day"]].append(row)
    result = []
    previous = ""
    for day, panel in sorted(grouped.items()):
        first, target = panel[0]["entry"], panel[0]["target"]
        require(
            day < first < target
            and all((r["entry"], r["target"]) == (first, target) for r in panel)
            and len({r["ticker"] for r in panel}) == len(panel),
            "r22_opportunity_binding",
        )
        if day > previous:
            result.append(panel)
            previous = target
    return result


def _fill_amount(close: int, qty: int, side: OrderSide, scenario: str) -> tuple[Decimal, ...]:
    reference = Decimal(close)
    if scenario == "gross":
        return reference, reference * qty, Decimal(0), Decimal(0)
    sell_bps, spread_bps = SCENARIOS[scenario]
    price = COSTS.adverse_price(reference, side)
    notional = price * qty
    fee = COSTS.commission(notional) + (notional * spread_bps / 10000).to_integral_value(
        rounding=ROUND_CEILING
    )
    tax = (
        (notional * sell_bps / 10000).to_integral_value(rounding=ROUND_CEILING)
        if side == OrderSide.SELL
        else Decimal(0)
    )
    return price, notional, fee, tax


def _select(
    panel: list[dict[str, Any]], arm: str, model: str
) -> list[tuple[dict[str, Any], Decimal]]:
    if arm == "cash":
        return []
    eligible = sorted(panel, key=lambda r: r["ticker"])
    if arm in ("direction", "regime"):
        eligible = [
            r
            for r in eligible
            if r["scores"][model] >= 0.5 and (arm != "regime" or "down_trend" not in r["regimes"])
        ]
    if arm in ("top", "weighted", "weighted_tilt"):
        eligible.sort(key=lambda r: -r["scores"][model])
        eligible = eligible[:2]
    weights: tuple[Decimal, ...]
    if arm == "weighted_tilt":
        weights = (Decimal(".25"), Decimal(".125"))
    elif arm == "weighted":
        # Retained first sensitivity arm: both ranks reached the 25% cap.
        weights = (Decimal(".25"), Decimal(".25"))
    else:
        weights = (
            (min(Decimal(".20"), Decimal(1) / len(eligible)),) * len(eligible) if eligible else ()
        )
    return list(zip(eligible, weights[: len(eligible)], strict=True))


def backtest(
    rows: list[dict[str, Any]],
    bars: dict[tuple[str, str], DailyBar],
    sessions: list[str],
    owner: str,
    arm: str,
    model: str,
    scenario: str,
    *,
    exit_grace_sessions: int = 0,
) -> dict[str, Any]:
    require(
        scenario in SCENARIOS
        and arm in ("cash", "equal", "direction", "regime", "top", "weighted", "weighted_tilt"),
        "r22_backtest_catalog",
    )
    require(exit_grace_sessions in (0, 1, 2), "r24_exit_grace_bound")
    days = anchors(rows)
    require(bool(days) and sessions == sorted(set(sessions)), "r22_backtest_sessions")
    cash = INITIAL
    marks: dict[str, float] = {}
    exposures: dict[str, float] = {}
    trades: list[dict[str, Any]] = []
    blocks = []
    blocked = None
    notional_sum = Decimal(0)
    costs = Decimal(0)
    rejected = 0
    delayed = 0
    skipped = 0
    previous_exit = ""
    for panel in days:
        first = panel[0]
        day, entry, target = (first[k] for k in ("input_day", "entry", "target"))
        if day <= previous_exit:
            skipped += 1
            continue
        path = [s for s in sessions if day <= s <= target]
        require(
            len(path) == first["horizon"] + 2 and path[:2] == [day, entry] and path[-1] == target,
            "r22_delayed_close_calendar",
        )
        if exit_grace_sessions:
            path.extend([s for s in sessions if s > target][:exit_grace_sessions])
        state = _account(cash, day, path[-1], owner, scenario)
        positions = []
        # Freeze selection, quantities and limits from the input session.
        for r, weight in _select(panel, arm, model):
            ticker = r["ticker"]
            anchor = bars.get((day, ticker))
            if anchor is None or anchor.volume <= 0:
                rejected += 1
                continue
            limit = Decimal(anchor.close) * Decimal("1.10")
            qty = min(int(cash * weight / limit), anchor.volume // 1000)
            if qty == 0:
                rejected += 1
                continue
            source = digest([owner, day, ticker, arm, model, "entry"])
            at = _clock(day)
            state, order = book.reserve(
                state,
                side="BUY",
                ticker=ticker,
                quantity=qty,
                source=source,
                effective=at,
                known=at,
                notional=limit * qty,
                fee=Decimal(0),
            )
            positions.append((ticker, qty, limit, r, source, order))
        opening = cash
        marks[day], exposures[day] = float(cash), 0.0
        held: dict[str, tuple[int, Decimal, dict[str, Any], Decimal]] = {}
        for ticker, qty, limit, row, source, order in positions:
            at = _clock(entry)
            bar = bars.get((entry, ticker))
            if bar is None or bar.volume < qty * 100:
                state = book.release(state, order, at, at)
                rejected += 1
                continue
            price, notional, fee, tax = _fill_amount(bar.close, qty, OrderSide.BUY, scenario)
            if notional + fee + tax > limit * qty:
                state = book.release(state, order, at, at)
                rejected += 1
                continue
            state, _ = book.confirm_fill(
                state,
                order_id=order,
                source=source,
                ticker=ticker,
                quantity=qty,
                reference=Decimal(bar.close),
                price=price,
                fee=fee,
                tax=tax,
                effective=at,
                known=at,
            )
            total = notional + fee
            held[ticker] = (qty, total, row, Decimal(bar.close))
            notional_sum += notional
            costs += total - Decimal(bar.close) * qty
        for current in path[1:]:
            values = {ticker: bars.get((current, ticker)) for ticker in held}
            if any(b is None for b in values.values()):
                blocked = "missing_held_mark"
                break
            if current >= target:
                for ticker, (qty, basis, row, purchase) in tuple(held.items()):
                    b = values[ticker]
                    assert b is not None
                    if b.volume < qty * 100:
                        if exit_grace_sessions:
                            continue
                        blocked = "unfilled_scheduled_exit"
                        break
                    price, notional, fee, tax = _fill_amount(b.close, qty, OrderSide.SELL, scenario)
                    source = digest([owner, day, ticker, arm, model, "exit"])
                    at = _clock(current)
                    state, order = book.reserve(
                        state,
                        side="SELL",
                        ticker=ticker,
                        quantity=qty,
                        source=source,
                        effective=at,
                        known=at,
                        notional=notional,
                        fee=fee,
                    )
                    state, _ = book.confirm_fill(
                        state,
                        order_id=order,
                        source=source,
                        ticker=ticker,
                        quantity=qty,
                        reference=Decimal(b.close),
                        price=price,
                        fee=fee,
                        tax=tax,
                        effective=at,
                        known=at,
                    )
                    del held[ticker]
                    delayed += int(current > target)
                    pnl = notional - fee - tax - basis
                    gross = (Decimal(b.close) - purchase) * qty
                    notional_sum += notional
                    costs += Decimal(b.close) * qty - notional + fee + tax
                    trades.append(
                        dict(
                            ticker=ticker,
                            input_day=day,
                            entry=entry,
                            target=target,
                            **({"exit": current} if exit_grace_sessions else {}),
                            pnl=float(pnl),
                            gross=float(gross),
                            return_net=float(pnl / basis),
                            correct=(
                                int(row["scores"][model] >= 0.5) == row["label"]
                                if row.get("label") is not None
                                else None
                            ),
                            regimes=row["regimes"],
                        )
                    )
                if blocked:
                    break
            market_value = sum(
                (
                    Decimal(b.close) * held[t][0]
                    for t, b in values.items()
                    if t in held and b is not None
                ),
                Decimal(0),
            )
            cash = Decimal(state.to_dict()["available_cash_krw"])
            equity = cash + market_value
            marks[current] = float(equity)
            exposures[current] = float(market_value / equity) if equity else 0.0
            if current >= target and not held:
                previous_exit = current
                break
        if exit_grace_sessions and held and blocked is None:
            blocked = "exit_grace_exhausted"
        blocks.append(dict(input_day=day, opening=float(opening), sealed_ledger=state.identifier))
        if blocked:
            break
    # All inactive intervals earn zero. Use verified sessions for daily risk on the covered prefix.
    curve: list[dict[str, Any]] = []
    sequence = [s for s in sessions if min(marks) <= s <= max(marks)]
    value = float(INITIAL)
    allocations = []
    for d in sequence:
        value = marks.get(d, value)
        curve.append(
            dict(
                timestamp=_clock(d).isoformat(),
                sequence=len(curve),
                stage="daily",
                complete=True,
                total_equity=str(value),
            )
        )
        allocations.append(exposures.get(d, 0.0))
    change = [
        float(b["total_equity"]) / float(a["total_equity"]) - 1
        for a, b in zip(curve[:-1], curve[1:], strict=True)
    ]
    vol = pstdev(change) if change else 0.0
    downside = sqrt(fmean(min(0, r) ** 2 for r in change)) if change else 0.0
    bad = [t for t in trades if t["pnl"] < 0]
    mdd = drawdown(curve, {"ratio_quantum": "0.00000001", "ratio_rounding": "half_up"})
    return dict(
        **(
            dict(
                exit_grace_sessions=exit_grace_sessions,
                delayed_exits=delayed,
                opportunities_skipped_while_held=skipped,
            )
            if exit_grace_sessions
            else {}
        ),
        arm=arm,
        model=model,
        scenario=scenario,
        blocks=blocks,
        curve=curve,
        trades=trades,
        blocked=blocked,
        rejected_entries=rejected,
        sessions=len(curve),
        initial=float(INITIAL),
        ending=value if blocked is None else None,
        cumulative=value / float(INITIAL) - 1 if blocked is None else None,
        drawdown=float(mdd["ratio"]) if blocked is None else None,
        observed_drawdown=float(mdd["ratio"]),
        turnover=float(notional_sum / INITIAL),
        turnover_initial_capital_basis=True,
        trading_cost=float(costs),
        avg_invested=fmean(allocations),
        avg_cash=1 - fmean(allocations),
        daily_volatility=vol,
        downside_deviation=downside,
        sharpe_annualized=fmean(change) / vol * sqrt(252) if vol else None,
        sortino_annualized=fmean(change) / downside * sqrt(252) if downside else None,
        realized_trades=len(trades),
        win_rate=sum(t["pnl"] > 0 for t in trades) / len(trades) if trades else None,
        average_pnl=fmean(t["pnl"] for t in trades) if trades else None,
        profit_factor=sum(t["pnl"] for t in trades if t["pnl"] > 0) / -sum(t["pnl"] for t in bad)
        if bad
        else None,
        worst_trade=min((t["return_net"] for t in trades), default=None),
        costs_caused_loss=sum(t["gross"] > 0 > t["pnl"] for t in trades),
        correct_but_lost=sum(t["correct"] is True and t["pnl"] < 0 for t in trades),
    )
