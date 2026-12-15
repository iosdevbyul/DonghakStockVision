import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.providers.market_data_files import parse_official_market
from donghak_stock_vision.storage import official_intake as store
from donghak_stock_vision.storage.price_inventory import KRX_WHOLE, query

DAY = date(2026, 11, 23)
CALENDAR = {DAY: "c" * 64}
HEADER = "종목코드,시가,고가,저가,종가,거래량,거래대금"
ROW = '00088K,20,23,19,22,100,"2,109"'


def _file(path: Path, data: bytes) -> str:
    path.write_bytes(data)
    path.chmod(0o600)
    return hashlib.sha256(data).hexdigest()


def _setup(root: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    for f in ("inbox", "store", "pins", "archive"):
        (root / f).mkdir(mode=0o700)
    monkeypatch.setattr(store, "MINIMUM_COMPLETE", {"KOSPI": 1, "KOSDAQ": 1})
    grant: dict[str, Any] = dict(
        version=store.GRANT,
        operator_id="test",
        role="cross_validation",
        reviewed_at="2026-11-25T00:00:00Z",
        permission=str(root / "proof"),
        permission_sha256=_file(root / "proof", b"test fixture only"),
        receipts=[],
    )
    for market, name, body in [
        ("KOSPI", "first.csv", HEADER + "\n" + ROW),
        (
            "KOSDAQ",
            "data_20261124.csv",
            HEADER + ",소속부\n" + ROW.replace("00088K", "0001A0") + ",벤처기업부",
        ),
    ]:
        grant["receipts"].append(
            dict(
                file=name,
                sha256=_file(root / "inbox" / name, body.encode("cp949")),
                market=market,
                filter="전체" if market == "KOSDAQ" else "KOSPI",
                trading_date=DAY.isoformat(),
                source=store.URL,
                observations=1,
                retrieved_at="2026-11-23T20:45:00Z",
                ui_first_ticker="0001A0" if market == "KOSDAQ" else "00088K",
                ui_first_values=[20, 23, 19, 22, 100, 2109],
            )
        )
    return grant


def _run(root: Path, grant: dict[str, Any], prior: Path | None = None) -> dict[str, Any]:
    doc = FrozenJSON.freeze(grant)
    _file(root / "doc", doc.payload_json.encode())
    _file(root / "pins" / "pin", doc.identifier.encode())
    return store.import_folder(
        root / ("archive" if prior else "store"),
        root / "inbox",
        root / "doc",
        root / "pins" / "pin",
        CALENDAR,
        prior=prior,
    )


def test_export_and_repeat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    grant = _setup(tmp_path, monkeypatch)
    folders = (tmp_path / "store", tmp_path / "inbox")
    db = folders[0] / store.DB
    assert len(store.preview(*folders, None)["pending"]) == 2
    assert not db.exists()
    _file(folders[1] / "unrelated.csv", b"unbound")
    report = _run(tmp_path, grant)
    assert report["observations"] == 2 and report["unbound_files"] == ["unrelated.csv"]
    snapshot = db.read_bytes()
    assert _run(tmp_path, grant)["observations"] == 0 and db.read_bytes() == snapshot
    assert _run(tmp_path, grant, db)["already_stored"] == 2
    assert not (tmp_path / "archive" / store.DB).exists()
    assert len(store.preview(*folders, None)["already_stored"]) == 2
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT price_definition FROM source_scope").fetchone() == (KRX_WHOLE,)
        assert conn.execute("SELECT raw FROM artifacts WHERE market='KOSPI'").fetchone() == (
            (folders[1] / "first.csv").read_bytes(),
        )
    cfg = tmp_path / "profile.json"
    _file(cfg, json.dumps({"official_daily": str(db)}).encode())
    rows = query(cfg, DAY, DAY)
    assert len(rows) == 2 and {r["market"] for r in rows} == {"KOSPI", "KOSDAQ"}
    for row in rows:
        assert row["trade_value"] == 2109 and row["source_url"] == store.URL
        assert row["allowed_scope"] == store.SCOPE and row["trading_date"] == DAY.isoformat()
        assert "regular-session" in row["price_definition"]
        assert row["observed_at"] == "2026-11-23T20:45:00+00:00"


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("source", "https://example.com/"),
        ("filter", "KOSDAQ GLOBAL"),
        ("observations", 50),
        ("sha256", "0" * 64),
        ("retrieved_at", "2026-11-23T10:00:00Z"),
        ("trading_date", "2026-11-22"),
        ("ui_first_ticker", "123456"),
        ("ui_first_values", [20, 23, 19, 22, 100, 2200]),
        ("file", "../other.csv"),
    ],
)
def test_bad_second_export_does_not_save_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, bad: Any
) -> None:
    grant = _setup(tmp_path, monkeypatch)
    grant["receipts"][1][field] = bad
    with pytest.raises(ValueError):
        _run(tmp_path, grant)
    assert not (tmp_path / "store" / store.DB).exists()


def test_rights_and_safety(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    grant = _setup(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="invalid_official_folder_grant"):
        _run(tmp_path, grant | {"role": "training"})
    with pytest.raises(ValueError, match="sha_mismatch"):
        _run(tmp_path, grant | {"permission_sha256": "0" * 64})
    grant["receipts"][1]["market"] = "KOSPI"
    grant["receipts"][1]["filter"] = "KOSPI"
    with pytest.raises(ValueError, match="market_layout"):
        _run(tmp_path, grant)


def test_conflicting_revision_never_replaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grant = _setup(tmp_path, monkeypatch)
    _run(tmp_path, grant)
    db = tmp_path / "store" / store.DB
    previous = db.read_bytes()
    row = grant["receipts"][0]
    row["sha256"] = _file(
        tmp_path / "inbox" / row["file"], (HEADER + "\n" + ROW + "\n").encode("cp949")
    )
    with pytest.raises(ValueError, match="session_conflict"):
        _run(tmp_path, grant)
    assert db.read_bytes() == previous


@pytest.mark.parametrize(
    "body",
    [
        HEADER + ",일자\n" + ROW + ",20261122",
        HEADER + ",시장구분\n" + ROW + ",KOSPI\n" + ROW.replace("00088K", "123456") + ",KOSDAQ",
        HEADER + "\n" + ROW + "\n" + ROW,
        HEADER + "\n" + ROW.replace(",23,", ",21,"),
        HEADER + "\n" + ROW.replace(",100,", ",0,"),
        HEADER + "\n" + ROW.replace('"2,109"', "-"),
    ],
)
def test_invalid_export(body: str) -> None:
    with pytest.raises(ValueError):
        parse_official_market(body.encode(), DAY, "KOSPI")
