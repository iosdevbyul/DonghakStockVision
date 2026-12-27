"""Unit and CLI evidence for the separate fundamental research screen."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from donghak_stock_vision.signals.fundamental_screen import screen
from donghak_stock_vision.fundamental_screen_cli import main

ASOF = "2026-12-24T18:00:00+09:00"


def fixture(ticker: str = "005930") -> dict[str, Any]:
    # Synthetic records exercising exact arithmetic and source-time contracts.
    annual = []
    for year in (2025, 2024, 2023, 2022):
        annual.append(
            {
                "year": year,
                "period_end": f"{year}-12-31",
                "known_at": f"{year + 1}-03-20T08:00:00+09:00",
                "source": f"fixture-filing-{year}",
                "basis": "consolidated",
                "currency": "KRW",
                "comparable": True,
                "net_income": 20,
                "equity": 100,
                "liabilities": 40,
                "current_assets": 60,
                "current_liabilities": 20,
                "operating_income": 20,
                "revenue": 100,
                "dps": 2,
                "eps": 10,
            }
        )
    return {
        "ticker": ticker,
        "name": "Synthetic " + ticker,
        "market": "KOSPI",
        "currency": "KRW",
        "sector": "fixture-sector",
        "financial_sector": False,
        "security_type": "common",
        "source": "fixture-security",
        "known_at": ASOF,
        "annual": annual,
        "price": {
            "close": 100,
            "session_date": "2026-12-24",
            "currency": "KRW",
            "known_at": ASOF,
            "source": "fixture-price",
        },
        "largest_revenue_business": {
            "description": "Synthetic industrial equipment",
            "known_at": ASOF,
            "source": "fixture-business",
            "fiscal_year": 2025,
            "verified_largest_revenue": True,
        },
    }


def payload(stocks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "as_of": ASOF,
        "market": "KOSPI",
        "stocks": stocks if stocks is not None else [fixture()],
        "industries": [
            {
                "market": "KOSPI",
                "currency": "KRW",
                "sector": "fixture-sector",
                "session_date": "2026-12-24",
                "known_at": ASOF,
                "source": "fixture-industry",
                "coverage_complete": True,
                "peer_count": 30,
                "positive_per_count": 25,
                "average_operating_margin": "0.15",
                "average_positive_per": 20,
            }
        ],
    }


def first(result: dict[str, object]) -> Any:
    return result["rows"][0]  # type: ignore[index]


def test_all_three_stages_and_provenance() -> None:
    result = screen(payload())
    assert result["stage1"] == result["stage2"] == result["candidates"] == ["005930"]
    row = first(result)
    assert row["name"] == "Synthetic 005930"
    assert row["metrics"]["roe"] == "0.2"
    assert row["metrics"]["per_discount"] == "0.5"
    assert row["sources"]["annual"][0]["source"] == "fixture-filing-2025"
    assert row["sources"]["largest_revenue_business"]["user_understanding"] == "manual_review"
    assert result["investment_execution"] is False


@pytest.mark.parametrize(
    ("field", "value", "check"),
    [
        ("net_income", 15, "roe"),
        ("liabilities", 50, "debt_ratio"),
        ("current_assets", 40, "current_ratio"),
        ("dps", 1, "dividend_yield"),
    ],
)
def test_strict_stage_one_boundaries(field: str, value: int, check: str) -> None:
    x = payload()
    x["stocks"][0]["annual"][0][field] = value
    result = screen(x)
    assert result["stage1"] == []
    assert first(result)["checks"][check] == "fail"


@pytest.mark.parametrize(
    ("field", "value", "check"),
    [
        ("equity", 0, "roe"),
        ("current_liabilities", 0, "current_ratio"),
        ("liabilities", -1, "debt_ratio"),
        ("net_income", "NaN", "roe"),
        ("dps", None, "dividend_yield"),
        ("current_assets", "Infinity", "current_ratio"),
    ],
)
def test_invalid_or_missing_metric_is_unknown(field: str, value: object, check: str) -> None:
    x = payload()
    x["stocks"][0]["annual"][0][field] = value
    result = screen(x)
    assert result["candidates"] == []
    assert first(result)["checks"][check] == "unknown"


def test_three_years_and_four_years_are_distinct() -> None:
    x = payload()
    x["stocks"][0]["annual"].pop()
    result = screen(x)
    assert result["stage1"] == ["005930"]
    assert result["stage2"] == []
    assert first(result)["checks"]["profit_three_years"] == "pass"
    assert first(result)["checks"]["debt_not_increased"] == "unknown"


@pytest.mark.parametrize(
    ("change", "check"),
    [
        ("loss", "profit_three_years"),
        ("debt", "debt_not_increased"),
        ("dividend", "dividends_not_cut"),
        ("margin", "industry_margin"),
        ("business", "largest_revenue_business"),
    ],
)
def test_stage_two_checks(change: str, check: str) -> None:
    x = payload()
    st = x["stocks"][0]
    if change == "loss":
        st["annual"][2]["net_income"] = -1
    elif change == "debt":
        st["annual"][3]["liabilities"] = 30
    elif change == "dividend":
        st["annual"][1]["dps"] = 3
    elif change == "margin":
        st["annual"][0]["operating_income"] = 14
    else:
        st["largest_revenue_business"]["verified_largest_revenue"] = False
    result = screen(x)
    assert result["stage1"] == ["005930"]
    assert result["stage2"] == []
    assert first(result)["checks"][check] in ("fail", "unknown")


@pytest.mark.parametrize(
    ("close", "expected"), [(100, True), (150, True), (99, False), (151, False)]
)
def test_inclusive_discount_band(close: int, expected: bool) -> None:
    x = payload()
    # Keep dividend yield safely above one percent even for the expensive boundary.
    x["stocks"][0]["price"]["close"] = close
    result = screen(x)
    assert bool(result["candidates"]) == expected


def test_profit_decline_blocks_even_cheap_stock() -> None:
    x = payload()
    x["stocks"][0]["annual"][1]["net_income"] = 21
    result = screen(x)
    assert result["stage2"] == ["005930"]
    assert result["candidates"] == []
    assert first(result)["checks"]["earnings_not_decreasing"] == "fail"


@pytest.mark.parametrize("eps", [0, -1, None])
def test_invalid_eps_not_value(eps: object) -> None:
    x = payload()
    x["stocks"][0]["annual"][0]["eps"] = eps
    result = screen(x)
    assert result["candidates"] == []
    assert first(result)["checks"]["per_discount_band"] == "unknown"


@pytest.mark.parametrize("change", ["future", "wrong_market", "wrong_date", "small", "incomplete"])
def test_sector_snapshot_checks(change: str) -> None:
    x = payload()
    s = x["industries"][0]
    if change == "future":
        s["known_at"] = "2026-12-25T09:00:00+09:00"
    elif change == "wrong_market":
        s["market"] = "NASDAQ"
    elif change == "wrong_date":
        s["session_date"] = "2026-12-23"
    elif change == "small":
        s["positive_per_count"] = 2
    else:
        s["coverage_complete"] = False
    result = screen(x)
    assert result["stage2"] == []
    assert first(result)["checks"]["industry_margin"] == "unknown"


def test_future_filing_not_used() -> None:
    x = payload()
    x["stocks"][0]["annual"][0]["known_at"] = "2027-01-01T09:00:00+09:00"
    result = screen(x)
    assert result["candidates"] == []
    assert first(result)["checks"]["annual_evidence"] == "unknown"


def test_future_price_not_used() -> None:
    x = payload()
    x["stocks"][0]["price"]["known_at"] = "2026-12-25T09:00:00+09:00"
    assert screen(x)["stage1"] == []


def test_duplicate_and_wrong_security_and_financial_sector() -> None:
    x = payload([fixture(), fixture(), fixture("000001"), fixture("000002")])
    x["stocks"][2]["security_type"] = "preferred"
    x["stocks"][3]["financial_sector"] = True
    result = screen(x)
    assert result["stage1"] == []
    assert all(row["checks"]["universe_eligible"] == "fail" for row in result["rows"])  # type: ignore[attr-defined]


def test_rank_limits_deterministic_not_forced() -> None:
    stocks = [fixture(f"{i:06d}") for i in range(40, 0, -1)]
    result = screen(payload(stocks))
    assert result["stage1"] == [f"{i:06d}" for i in range(1, 31)]
    assert result["stage2"] == result["candidates"] == ["000001", "000002", "000003"]
    assert screen(payload([]))["candidates"] == []


def test_independent_no_input_mutation() -> None:
    x = payload()
    original = copy.deepcopy(x)
    screen(x)
    assert original == x


def test_market_and_timezone_required() -> None:
    x = payload()
    x["market"] = "NASDAQ"
    with pytest.raises(ValueError, match="KOSPI"):
        screen(x)
    x["market"] = "KOSPI"
    x["as_of"] = "2026-12-24T18:00:00"
    with pytest.raises(ValueError, match="timezone"):
        screen(x)


def test_cli_json_and_read_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = tmp_path / "input.json"
    p.write_text(json.dumps(payload()), encoding="utf-8")
    before = p.read_bytes()
    assert main(["--input", str(p)]) == 0
    assert json.loads(capsys.readouterr().out)["candidates"] == ["005930"]
    assert p.read_bytes() == before
    p.write_text("invalid", encoding="utf-8")
    assert main(["--input", str(p)]) == 2


def test_reported_incomparable_latest_not_silently_replaced() -> None:
    x = payload()
    x["stocks"][0]["annual"][0]["comparable"] = False
    result = screen(x)
    assert result["candidates"] == []
    assert first(result)["checks"]["annual_evidence"] == "unknown"
    assert result["coverage_status"] == "incomplete_input"


def test_missing_security_metadata_distinguished_from_ineligible() -> None:
    x = payload()
    x["stocks"][0]["sector"] = None
    result = screen(x)
    assert first(result)["checks"]["universe_eligible"] == "unknown"
    assert result["coverage_status"] == "incomplete_input"


def test_korean_session_date_uses_local_timezone() -> None:
    x = payload()
    x["as_of"] = "2026-12-24T09:00:00+00:00"
    assert screen(x)["candidates"] == ["005930"]
    assert screen(x)["as_of"] == ASOF


def test_report_known_before_fiscal_period_end_rejected() -> None:
    x = payload()
    x["stocks"][0]["annual"][0]["known_at"] = "2025-06-01T09:00:00+09:00"
    result = screen(x)
    assert result["candidates"] == []
    assert first(result)["checks"]["annual_evidence"] == "unknown"
