import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from donghak_stock_vision.providers.market_data_files import CATALOG, FILE_PATTERN
from donghak_stock_vision.providers.supplemental import LICENSE
from donghak_stock_vision.storage import continuous_prices
from donghak_stock_vision.storage.price_inventory import query

DAY = date(2026, 12, 14)
BODY = (
    "basDt,종목코드,mrktCtg,mkp,hipr,lopr,clpr,trqu,trPrc\n"
    "20261214,00088K,KOSPI,20,23,19,22,100,2100\n"
    "20261214,123456,KOSDAQ,100,130,90,110,800,88000\n"
    "20261214,012345,KONEX,30,34,29,32,100,3000\n"
).encode()


def _configure(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root.chmod(0o700)
    monkeypatch.setattr(continuous_prices, "sessions", lambda *_: {DAY: "calendar-pin"})
    monkeypatch.setattr(continuous_prices, "MINIMUM_COMPLETE", {"KOSPI": 1, "KOSDAQ": 1})


def _catalog(published: bool) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "license": {"id": "aiksd-public-1.1", "url": LICENSE},
            "daily_archive": {
                "quotes_csv_pattern": FILE_PATTERN,
                "quotes_available_dates": ["20261214"] if published else [],
            },
        },
    )


def test_wait_capture_then_deduplicate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(tmp_path, monkeypatch)
    paths: list[str] = []
    published = False

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(str(request.url))
        if str(request.url) == CATALOG:
            return _catalog(published)
        assert request.url.path.endswith("quotes_20261214.csv")
        return httpx.Response(200, content=BODY, headers={"Content-Type": "text/csv"})

    def run() -> dict[str, object]:
        return continuous_prices.run(
            tmp_path,
            DAY,
            tmp_path,
            tmp_path,
            now=datetime(2026, 12, 15, tzinfo=UTC),
            transport=httpx.MockTransport(respond),
        )

    waiting = run()
    assert waiting["unpublished"] == ["2026-12-14"]
    assert waiting["price_requests"] == 0
    published = True
    assert run()["price_requests"] == 1
    assert run()["price_requests"] == 0
    assert len(paths) == 4
    db_path = tmp_path / "public-prices.sqlite3"
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT raw FROM price_files").fetchone() == (BODY,)
    cfg = tmp_path / "sources.json"
    cfg.write_text(json.dumps({"public_daily": str(db_path)}))
    cfg.chmod(0o600)
    results = query(cfg, DAY, DAY, ticker="00088K")
    assert len(results) == 1
    assert results[0]["close"] == 22
    assert results[0]["raw_sha256"] == hashlib.sha256(BODY).hexdigest()


def test_transport_retry_is_delayed_and_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(tmp_path, monkeypatch)
    attempted = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal attempted
        if str(request.url) == CATALOG:
            return _catalog(True)
        attempted += 1
        raise httpx.ReadTimeout("injected")

    def run() -> dict[str, object]:
        return continuous_prices.run(
            tmp_path,
            DAY,
            tmp_path,
            tmp_path,
            now=datetime(2026, 12, 15, tzinfo=UTC),
            transport=httpx.MockTransport(respond),
        )

    assert run()["state"] == "PARTIAL"
    assert run()["price_requests"] == 0
    with closing(sqlite3.connect(tmp_path / "public-prices.sqlite3")) as db, db:
        db.execute("UPDATE price_files SET completed_at='2026-12-14T00:00:00+00:00'")
    assert run()["state"] == "PARTIAL"
    assert run()["price_requests"] == 0
    assert attempted == 2
