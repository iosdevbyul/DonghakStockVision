import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from donghak_stock_vision.ai_model_routes import Principal
from donghak_stock_vision.api.supplemental_market_routes import router
from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.providers import kis_daily as kis
from donghak_stock_vision.providers.base import RawPage
from donghak_stock_vision.storage import provider_migration as migration
from donghak_stock_vision.storage.krx_backfill import write_new

TICKER = "001620"
START = date(2025, 6, 2)
END = date(2025, 6, 3)


def _quote(ticker: str = TICKER) -> dict[str, Any]:
    prices = {key: "1000" for key in kis.COLUMNS.values()}
    prices["acml_tr_pbmn"] = "432109"
    prices["acml_vol"] = "450"
    return dict(
        rt_cd="0",
        output1={"stck_shrn_iscd": ticker},
        output2=[dict(stck_bsop_date="20250603", **prices)],
    )


def test_kis_venue_and_actual_turnover_are_bound() -> None:
    args = kis.query(TICKER, START, END)
    assert args["FID_COND_MRKT_DIV_CODE"] == "J"
    assert args["FID_ORG_ADJ_PRC"] == "1"
    now = datetime(2025, 6, 4, tzinfo=UTC)
    quote = _quote()
    bars = kis.parse(RawPage(json.dumps(quote).encode(), now), TICKER, START, END)
    assert bars[0].trading_value == 432109
    assert bars[0].provider == "kis"
    quote["output2"][0].pop("acml_tr_pbmn")
    with pytest.raises(ValueError, match="kis_missing_or_invalid_trading_value"):
        kis.parse(RawPage(json.dumps(quote).encode(), now), TICKER, START, END)
    with pytest.raises(ValueError, match="kis_symbol_or_rows_mismatch"):
        ksi = json.dumps(_quote("066570")).encode()
        kis.parse(RawPage(ksi, now), TICKER, START, END)
    quote["output2"].append(quote["output2"][0].copy() | {"acml_tr_pbmn": "12"})
    quote["output2"][0]["acml_tr_pbmn"] = "12"
    with pytest.raises(ValueError, match="kis_duplicate_or_out_of_scope_session"):
        kis.parse(RawPage(json.dumps(quote).encode(), now), TICKER, START, END)


def _grant(tmp: Path, *, expired: bool = False) -> tuple[Path, Path, Path]:
    root = tmp / "raw"
    approved = tmp / "review"
    pins = tmp / "pins"
    for d in (root, approved, pins):
        d.mkdir(mode=0o700)
    provider_evidence = {}
    for role in ("provider_terms", "provider_permission"):
        path = approved / (role + ".txt")
        write_new(path, "synthetic fixture only")
        provider_evidence[role] = dict(
            path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest()
        )
    now = datetime.now(UTC)
    value = FrozenJSON.freeze(
        dict(
            version=migration.APPROVAL,
            provider="kis",
            capture_root=str(root),
            operator_id="fixture",
            covered_symbols=[TICKER],
            start=START.isoformat(),
            end=END.isoformat(),
            reviewed_at=(now - timedelta(days=2)).isoformat(),
            expires_at=(now + timedelta(days=-1 if expired else 1)).isoformat(),
            roles=["cross_validation"],
            private_capture=True,
            app_key_sha256=hashlib.sha256(b"fixture-key").hexdigest(),
            market_reference="KOSPI/KRX",
            daily_request_limit=1,
            **provider_evidence,
        )
    )
    grant, pin = approved / "grant.json", pins / "grant.pin"
    write_new(grant, value.payload_json)
    write_new(pin, value.identifier)
    return root, grant, pin


def test_mock_capture_reserves_once_and_revalidates_original_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, grant, pin = _grant(tmp_path)
    called = []

    def send(req: httpx.Request) -> httpx.Response:
        called.append(req.url)
        assert req.method == "GET"
        assert req.headers["authorization"] == "Bearer fixture-token"
        assert req.url.params["FID_INPUT_ISCD"] == TICKER
        return httpx.Response(200, json=_quote())

    for name, value in (
        ("APP_KEY", "fixture-key"),
        ("APP_SECRET", "fixture-secret"),
        ("ACCESS_TOKEN", "fixture-token"),
    ):
        monkeypatch.setenv(f"DSV_KIS_{name}", value)
    preview = migration.capture(root, grant, pin, TICKER)
    assert preview["authenticated_requests"] == 0 and list(root.iterdir()) == []
    with patch.object(
        migration, "capture_client", return_value=httpx.Client(transport=httpx.MockTransport(send))
    ):
        captured = migration.capture(root, grant, pin, TICKER, execute=True)
        with pytest.raises(ValueError, match="candidate_attempt_already_reserved"):
            migration.capture(root, grant, pin, TICKER, execute=True)
    assert len(called) == 1 and captured["observations"] == 1
    official = dict(
        provider="krx",
        adjustment="unadjusted",
        open=1000,
        high=1000,
        low=1000,
        close=1000,
        volume=450,
        trading_value=432110,
    )
    with patch.object(
        migration,
        "receipted_krx",
        return_value=[("2025-06-03", "KOSPI", json.dumps(official), "f" * 64)],
    ):
        result = migration.candidate_report(
            root, grant, pin, tmp_path, {TICKER: captured["receipt_pin"]}
        )
    assert result["candidate_activated"] is False
    assert result["quote_coverage_gate"] is False
    assert result["comparisons"][TICKER]["by_field"]["trading_value"]["max_abs_delta"] == 1
    assert result["comparisons"][TICKER]["observed_at"]
    next(root.glob("*.bin")).write_bytes(b"modified fixture")
    with pytest.raises(ValueError, match="candidate_raw_hash_mismatch"):
        migration.candidate_report(root, grant, pin, tmp_path, {TICKER: captured["receipt_pin"]})


def test_expired_provider_approval_and_read_only_http_publication(tmp_path: Path) -> None:
    root, grant, pin = _grant(tmp_path, expired=True)
    preview = migration.capture(root, grant, pin, TICKER)
    assert "candidate_approval_expired" in preview["blockers"]
    with pytest.raises(ValueError, match="candidate_approval_or_date_blocked"):
        migration.capture(root, grant, pin, TICKER, execute=True)
    data = dict(
        version=migration.PUBLICATION,
        primary_provider="krx",
        reserved_prospective_training_eligible=False,
        operational_transition_authorized=False,
        candidates=dict(kis=dict(state="BLOCKED_AUTHORIZATION")),
    )
    file = root / "verified-status.json"
    identity = migration.publish_status(data, file)
    app = FastAPI()
    app.include_router(
        router(
            root,
            lambda token: (
                Principal("reader", frozenset({"research:read"})) if token == "fixture" else None
            ),
            migration=(file, identity),
        )
    )
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 10240))
    endpoint = "/api/v1/market-data/migration"
    assert client.get(endpoint).status_code == 401
    headers = {"Authorization": "Bearer fixture"}
    result = client.get(endpoint, headers=headers)
    assert result.status_code == 200
    assert result.json()["verification"]["primary_provider"] == "krx"
    assert client.post(endpoint, headers=headers).status_code == 405
    file.write_text(file.read_text().replace("BLOCKED_AUTHORIZATION", "ACTIVE"))
    assert client.get(endpoint, headers=headers).status_code == 503


def test_market_and_investment_routes_preserve_paths_and_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from donghak_stock_vision.api_cli import main

    market_key, research_key = "market-token-" + "x" * 32, "research-token-" + "y" * 32
    monkeypatch.setenv("DSV_TEST_R25_MARKET", market_key)
    monkeypatch.setenv("DSV_TEST_R25_RESEARCH", research_key)
    with (
        patch("donghak_stock_vision.direction_shadow_routes.DirectionPublication") as direction,
        patch(
            "donghak_stock_vision.api.investment_research_routes.read_publication", return_value={}
        ),
        patch("uvicorn.run") as serve,
    ):
        direction.return_value.read_r12.side_effect = ValueError("fixture_not_configured")
        direction.return_value.read_challenger.side_effect = ValueError("fixture_not_configured")
        main(
            [
                "--direction-only",
                "--direction-read-token-env",
                "DSV_TEST_R25_RESEARCH",
                "--direction-publication",
                str(tmp_path / "direction.json"),
                "--direction-publication-sha256",
                "1" * 64,
                "--investment-publication",
                str(tmp_path / "investment.json"),
                "--investment-publication-sha256",
                "2" * 64,
                "--supplemental-market-root",
                str(tmp_path),
                "--supplemental-read-token-env",
                "DSV_TEST_R25_MARKET",
            ]
        )
    client = TestClient(
        serve.call_args.args[0], base_url="http://127.0.0.1", client=("127.0.0.1", 10240)
    )
    market_auth = {"Authorization": f"Bearer {market_key}"}
    research_auth = {"Authorization": f"Bearer {research_key}"}
    market = "/api/v1/market-data/migration"
    research = "/api/v1/research/investment/intelligence"
    assert client.get(market, headers=market_auth).status_code == 200
    assert client.get(market, headers=research_auth).status_code == 401
    assert client.get(research, headers=research_auth).status_code == 200
    assert client.get(research, headers=market_auth).status_code == 401
