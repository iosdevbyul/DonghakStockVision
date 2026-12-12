from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI
from fastapi.testclient import TestClient

from donghak_stock_vision.ai_model_routes import Principal
from donghak_stock_vision.api.investment_research_routes import PATH, read_publication, router
from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.score_portfolio import _select, backtest
from donghak_stock_vision.data.investment_research import PUBLICATION_VERSION
from donghak_stock_vision.data.schema import SEOUL, DailyBar
from donghak_stock_vision.direction_shadow_routes import DirectionPublication
from donghak_stock_vision.models.investment_evidence import describe


def _bar(day: str, close: int, volume: int = 100_000) -> DailyBar:
    trading_day = date.fromisoformat(day)
    return DailyBar(
        "001620",
        trading_day,
        close,
        close,
        close,
        close,
        volume,
        volume * close,
        "krx",
        "KOSPI",
        "unadjusted",
        datetime.combine(trading_day + timedelta(days=1), datetime.min.time(), SEOUL),
    )


def test_simulation_reserves_pre_entry_and_marks_unfillable_exit() -> None:
    days = ["2025-03-04", "2025-03-05", "2025-03-06"]
    rows = [
        dict(
            ticker="001620",
            input_day=days[0],
            entry=days[1],
            target=days[2],
            horizon=1,
            scores={"fixed": 0.6},
            regimes=["up_trend"],
            label=1,
        )
    ]
    bars = {(d, "001620"): _bar(d, n) for d, n in zip(days, (1000, 1000, 1100), strict=True)}
    gross = backtest(rows, bars, days, "a" * 64, "top", "fixed", "gross")
    net = backtest(rows, bars, days, "a" * 64, "top", "fixed", "base")
    assert gross["realized_trades"] == net["realized_trades"] == 1
    assert gross["cumulative"] > net["cumulative"] > 0
    assert gross["blocks"][0]["opening"] == 10_000_000
    bars[days[2], "001620"] = _bar(days[2], 1100, volume=500)
    unavailable = backtest(rows, bars, days, "a" * 64, "top", "fixed", "base")
    assert unavailable["blocked"] == "unfilled_scheduled_exit"
    assert unavailable["cumulative"] is unavailable["ending"] is None

    grace_day = "2025-03-07"
    bars[grace_day, "001620"] = _bar(grace_day, 1050)
    delayed = backtest(
        rows,
        bars,
        [*days, grace_day],
        "a" * 64,
        "top",
        "fixed",
        "base",
        exit_grace_sessions=2,
    )
    assert delayed["blocked"] is None
    assert delayed["delayed_exits"] == 1
    assert delayed["trades"][0]["target"] == days[2]
    assert delayed["trades"][0]["exit"] == grace_day
    assert delayed["curve"][-2]["timestamp"].startswith(days[2])
    assert float(delayed["curve"][-2]["total_equity"]) > 10_000_000


def test_rank_does_not_drop_neutral_and_keeps_missing_outcomes_separate() -> None:
    rows = [
        dict(
            input_day="2025-03-01",
            target="2025-03-05",
            ticker=ticker,
            scores={"fixed": score},
            label=label,
            actual_return=result,
            regimes=["sideways"],
        )
        for ticker, score, label, result in [
            ("001620", 0.60, 1, 0.01),
            ("002020", 0.50, None, 0.0),
            ("010100", 0.40, 0, -0.01),
            ("066570", 0.90, None, None),
        ]
    ]
    result = describe(rows, "fixed")
    assert result["rank"]["mean_ic"] == 1
    assert result["missing_outcomes"] == 1
    assert sum(b["n"] for b in result["bands"]) == 3


def test_publication_pin_and_existing_research_scope(tmp_path: Path) -> None:
    class ReadOnly:
        def read_r12(self) -> Any:
            raise ValueError("not configured")

        def read_challenger(self) -> Any:
            raise ValueError("not configured")

    p = tmp_path / "published.json"
    paper = FrozenJSON.freeze(
        dict(
            version=PUBLICATION_VERSION,
            executionAuthorized=False,
            historicalResearch=dict(state="COMPLETE", prospective_training_eligible=False),
        )
    )
    p.write_text(paper.payload_json)
    p.chmod(0o600)
    app = FastAPI()
    app.include_router(
        router(
            lambda: read_publication(p, paper.identifier),
            cast(DirectionPublication, ReadOnly()),
            lambda token: (
                Principal("reader", frozenset({"research:read"})) if token == "private" else None
            ),
            None,
        )
    )
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 54321))
    assert client.get(PATH).status_code == 401
    good = client.get(PATH, headers={"Authorization": "Bearer private"})
    assert good.status_code == 200
    assert good.json()["operationalEvidence"]["r12"]["state"] == "UNAVAILABLE"
    assert client.post(PATH, headers={"Authorization": "Bearer private"}).status_code == 405
    p.write_text(paper.payload_json.replace("COMPLETE", "PAUSED"))
    assert client.get(PATH, headers={"Authorization": "Bearer private"}).status_code == 503


def test_score_tilt_preserves_distinct_weights_after_cap() -> None:
    rows = [
        dict(ticker="001620", scores={"fixed": 0.53}),
        dict(ticker="002020", scores={"fixed": 0.55}),
        dict(ticker="010100", scores={"fixed": 0.51}),
    ]
    assert [(r["ticker"], w) for r, w in _select(rows, "weighted_tilt", "fixed")] == [
        ("002020", Decimal(".25")),
        ("001620", Decimal(".125")),
    ]
