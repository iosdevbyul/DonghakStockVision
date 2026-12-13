import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.data.provider_migration import FIELDS
from donghak_stock_vision.providers.market_data_files import (
    FILE_PATTERN,
    OFFICIAL_CSV,
    PUBLIC_CSV,
    parse_day,
)
from donghak_stock_vision.providers.supplemental import LICENSE
from donghak_stock_vision.storage import market_data_files as files
from donghak_stock_vision.storage.krx_backfill import write_new

DAY = date(2026, 11, 23)
MISSING = date(2026, 12, 7)
PIN = "1" * 64
PUBLIC_BODY = (
    "basDt,종목코드,mrktCtg,mkp,hipr,lopr,clpr,trqu,trPrc\n"
    "20261123,001620,KOSPI,1100,1200,1000,1100,50,54321\n"
).encode()
OFFICIAL_BODY = (
    "종목코드,시장구분,시가,고가,저가,종가,거래량,거래대금\n"
    '001620,KOSPI,"1,100","1,200","1,000","1,100",50,"54,321"\n'
).encode("cp949")


def test_public_file_has_reported_turnover_and_binds_calendar_day() -> None:
    bar = parse_day(PUBLIC_BODY, DAY, PUBLIC_CSV)["001620"]
    assert set(bar) == set(FIELDS)
    assert bar["trading_value"] == 54321
    assert bar["trading_value"] != 1100 * 50
    with pytest.raises(ValueError, match="date_mismatch"):
        parse_day(PUBLIC_BODY, MISSING, PUBLIC_CSV)
    missing_turnover = PUBLIC_BODY.replace(b"54321", b"")
    assert parse_day(missing_turnover, DAY, PUBLIC_CSV)["001620"]["trading_value"] is None
    with pytest.raises(ValueError, match="duplicate_symbol"):
        parse_day(PUBLIC_BODY + PUBLIC_BODY.splitlines()[-1] + b"\n", DAY, PUBLIC_CSV)


def test_public_catalog_is_read_only_in_preview_and_routes_one_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "file-root"
    root.mkdir(mode=0o700)
    meta = tmp_path / "catalog.json"
    meta.write_text(
        json.dumps(
            {
                "license": {"id": "aiksd-public-1.1", "url": LICENSE},
                "daily_archive": {
                    "quotes_csv_pattern": FILE_PATTERN,
                    "quotes_available_dates": ["20261123"],
                },
            }
        )
    )
    meta.chmod(0o600)
    catalog_hash = hashlib.sha256(meta.read_bytes()).hexdigest()
    calendar = {DAY: PIN, MISSING: PIN}
    urls = []

    def send(req: httpx.Request) -> httpx.Response:
        urls.append(str(req.url))
        return httpx.Response(200, content=PUBLIC_BODY, headers={"Content-Type": "text/csv"})

    monkeypatch.setattr(
        files, "capture_client", lambda: httpx.Client(transport=httpx.MockTransport(send))
    )
    preview = files.capture_public(root, meta, catalog_hash, calendar)
    assert preview["unpublished"] == [MISSING.isoformat()]
    assert preview["arrival_state"] == "NEW_PUBLIC_FILES"
    assert preview["unreserved_published_dates"] == [DAY.isoformat()]
    assert not urls and not list(root.iterdir())
    captured = files.capture_public(root, meta, catalog_hash, calendar, execute=True)
    assert captured["network_requests"] == 1
    assert urls == ["https://aikstockdata.com/data/public/daily/quotes_20261123.csv"]
    assert (
        files.capture_public(root, meta, catalog_hash, calendar, execute=True)["network_requests"]
        == 0
    )

    current = files.capture_public(root, meta, catalog_hash, calendar)
    assert current["arrival_state"] == "NO_NEW_FILES"
    assert current["already_reserved"] == 1
    assert current["unreserved_published_dates"] == []

    original = {"adjustment": "unadjusted"} | parse_day(PUBLIC_BODY, DAY, PUBLIC_CSV)["001620"]
    original["trading_value"] = 54322
    monkeypatch.setattr(
        files,
        "receipted_krx",
        lambda _, ticker, *_range: (
            [(DAY.isoformat(), "KOSPI", json.dumps(original), PIN)] if ticker == "001620" else []
        ),
    )
    pin = captured["receipts"][0]["receipt_pin"]
    result = files.compare_files(root, tmp_path, PUBLIC_CSV, DAY, MISSING, calendar, {DAY: pin})
    assert result["actual_symbols"] == 1
    assert result["recovery_rows"] == 0
    assert result["recovery_expected_rows"] == 8
    assert result["totals"]["by_field"]["trading_value"]["max_abs_delta"] == 1
    assert result["totals"]["mismatch_rows"] == 1
    assert result["candidate_activated"] is result["training_eligible"] is False
    (root / f"{PUBLIC_CSV}-{DAY}.bin").write_bytes(b"changed")
    with pytest.raises(ValueError, match="market_file_sha_mismatch"):
        files.compare_files(root, tmp_path, PUBLIC_CSV, DAY, MISSING, calendar, {DAY: pin})


def test_manual_csv_requires_pinned_private_proof(tmp_path: Path) -> None:
    root, docs, pins = (tmp_path / name for name in ("files", "docs", "pins"))
    for path in (root, docs, pins):
        path.mkdir(mode=0o700)
    body, permission = docs / "official.csv", docs / "permission.bin"
    body.write_bytes(OFFICIAL_BODY)
    permission.write_bytes(b"fixture for custody validation only")
    for path in (body, permission):
        path.chmod(0o600)
    grant = FrozenJSON.freeze(
        {
            "version": files.MANUAL_GRANT,
            "operator_id": "fixture-operator",
            "role": "cross_validation",
            "downloaded_at": "2026-11-23T08:00:00+00:00",
            "reviewed_at": "2026-11-23T09:00:00+00:00",
            "day": DAY.isoformat(),
            "source_url": "https://data.krx.co.kr/",
            "file": str(body),
            "sha256": hashlib.sha256(OFFICIAL_BODY).hexdigest(),
            "permission": str(permission),
            "permission_sha256": hashlib.sha256(permission.read_bytes()).hexdigest(),
            "price_definition": "krx_kospi_unadjusted_daily",
        }
    )
    document, pin_path = docs / "grant.json", pins / "owner.pin"
    write_new(document, grant.payload_json)
    write_new(pin_path, grant.identifier)
    with pytest.raises(ValueError, match="owner_scope"):
        files.import_official(root, document, pin_path, {MISSING: PIN})
    result = files.import_official(root, document, pin_path, {DAY: PIN})
    assert result["observations"] == 1
    assert result["http_status"] is None
    assert parse_day(OFFICIAL_BODY, DAY, OFFICIAL_CSV)["001620"]["trading_value"] == 54321
    assert datetime.fromisoformat(result["completed_at"]).tzinfo == UTC
