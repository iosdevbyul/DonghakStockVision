"""R13 custody, score-free comparison surface and API guard regression."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from donghak_stock_vision.ai_model_routes import Principal
from donghak_stock_vision.api.app import create_app
from donghak_stock_vision.api.supplemental_market_routes import router
from donghak_stock_vision.providers.base import RawPage
from donghak_stock_vision.providers.supplemental import (
    LICENSE,
    AikstockdataProvider,
    Response,
    yahoo_symbol,
)
from donghak_stock_vision.storage import supplemental_market as market


def document(ticker: str, rows: list[list[Any]], *, license_id: str = "aiksd-public-1.1") -> bytes:
    return json.dumps(
        dict(
            code=ticker,
            schema_version="1.0",
            license=dict(id=license_id, url=LICENSE),
            columns=["date", "close", "volume", "open", "high", "low"],
            count=len(rows),
            rows=rows,
        )
    ).encode()


class Stub(AikstockdataProvider):
    def __init__(self, *responses: Response) -> None:
        self.responses = iter(responses)
        self.requests: list[tuple[str, str | None, str | None]] = []

    def fetch(
        self, ticker: str, *, etag: str | None = None, last_modified: str | None = None
    ) -> Response:
        self.requests.append((ticker, etag, last_modified))
        return next(self.responses)


def test_pinned_source_incremental_read_and_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "market"
    capture = datetime(2026, 1, 10, tzinfo=UTC)
    earlier = ["20260106", 100, 200, 101, 103, 97]
    later = ["20260107", 99, 300, 101, 104, 98]
    invalid = ["20260108", 106, 400, 102, 105, 98]
    q = Stub(
        Response(200, RawPage(document("005930", [earlier]), capture), etag='"v1"'),
        Response(200, RawPage(document("005930", [earlier, later, invalid]), capture), etag='"v2"'),
        Response(304, None),
        Response(200, RawPage(document("005930", [["20260106", 99, 200, 101, 103, 97]]), capture)),
    )
    assert market.collect(root, ["005930:KOSPI"], provider=q)[0]["new"] == 1
    assert market.collect(root, ["005930:KOSPI"], provider=q)[0]["requests"] == 0
    monkeypatch.setattr(market, "MIN_REFRESH", timedelta())
    delta = market.collect(root, ["005930:KOSPI"], provider=q)[0]
    assert (delta["new"], delta["duplicates"], delta["invalid"]) == (1, 1, 1)
    assert market.collect(root, ["005930:KOSPI"], provider=q)[0]["status"] == "not_modified"
    assert (
        q.requests[1:]
        == [("005930", '"v1"', None), ("005930", '"v2"', None), ("005930", '"v2"', None)][:2]
    )
    conflict = market.collect(root, ["005930:KOSPI"], provider=q)[0]
    assert conflict["conflicts"] == 1
    page = market.bars(root, ticker="005930", start=date(2026, 1, 6), limit=1)
    assert page["items"][0]["close"] == 100
    assert page["items"][0]["timestamp"] is None
    assert page["items"][0]["trading_value"] is None
    assert page["items"][0]["observed_at"] == capture.isoformat()
    assert page["next_offset"] == 1 and page["total"] == 2
    assert market.bars(root, as_of=capture - timedelta(seconds=1))["items"] == []
    assert market.bars(root, interval="1m")["total"] == 0
    assert market.coverage(root)[0]["last_date"] == "2026-01-07"
    with market.connect(root) as con:
        assert con.execute("SELECT COUNT(*) FROM raw_capture_receipts").fetchone()[0] == 3


def test_rate_limit_and_permission_skip_external_calls(tmp_path: Path) -> None:
    root = tmp_path / "market"
    provider = Stub(Response(429, None, retry_at=datetime.now(UTC) + timedelta(days=2)))
    result = market.collect(root, ["005930:KOSPI", "000660:KOSPI"], provider=provider)
    assert [row["status"] for row in result] == ["rate_limited", "backoff"]
    assert len(provider.requests) == 1
    assert market.collect(root, ["005930:KOSPI"], provider=provider)[0]["requests"] == 0
    for source in ("yahoo", "naver", "financedatareader"):
        with pytest.raises(ValueError, match="provider_collection_unavailable"):
            market.collect(root, ["005930:KOSPI"], source=source, provider=provider)
    with pytest.raises(ValueError, match="provider_interval_unsupported"):
        market.collect(root, ["005930:KOSPI"], interval="1m", provider=provider)
    assert yahoo_symbol("005930", "KOSPI") == "005930.KS"
    assert yahoo_symbol("247540", "KOSDAQ") == "247540.KQ"
    with pytest.raises(ValueError, match="yahoo_mapping_unsupported_market"):
        yahoo_symbol("005930", "KONEX")


def test_unrecognized_license_not_retained_and_api_reads_private_prices(tmp_path: Path) -> None:
    root = tmp_path / "market"
    capture = datetime(2026, 1, 10, tzinfo=UTC)
    row = ["20260107", 99, 300, 101, 104, 98]
    provider = Stub(
        Response(200, RawPage(document("000660", [row], license_id="changed"), capture)),
        Response(200, RawPage(document("005930", [row]), capture)),
    )
    result = market.collect(root, ["000660:KOSPI", "005930:KOSPI"], provider=provider)
    assert [x["status"] for x in result] == ["permissions_unverified", "ok"]
    with market.connect(root) as con:
        assert con.execute("SELECT COUNT(*) FROM raw_pages").fetchone()[0] == 1

    def authorize(token: str) -> Principal | None:
        return Principal("reader", frozenset({"research:read"})) if token == "local" else None

    api = create_app(supplemental_routes=router(root, authorize))
    paths = "/api/v1/market-data"
    with TestClient(api, base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
        assert client.get(f"{paths}/bars").status_code == 401
        auth = {"Authorization": "Bearer local"}
        quoted = client.get(f"{paths}/quotes?ticker=005930", headers=auth).json()
        assert quoted["items"][0]["kind"] == "latest_settled_snapshot"
        assert quoted["items"][0]["trading_date"] == "2026-01-07"
        assert quoted["training_eligible"] is False
        assert client.get(f"{paths}/coverage", headers=auth).status_code == 200
        assert client.get(f"{paths}/collection/status", headers=auth).status_code == 200
        assert client.get("/api/v1/health").status_code == 200


def test_missing_supplemental_archive_does_not_hide_other_api_routes(tmp_path: Path) -> None:
    def authorize(token: str) -> Principal | None:
        return Principal("reader", frozenset({"research:read"})) if token == "local" else None

    app = create_app(supplemental_routes=router(tmp_path / "missing", authorize))
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
        auth = {"Authorization": "Bearer local"}
        assert client.get("/api/v1/market-data/bars", headers=auth).status_code == 503
        assert client.get("/api/v1/market-data/providers", headers=auth).status_code == 200
        assert client.get("/api/v1/health").status_code == 200
