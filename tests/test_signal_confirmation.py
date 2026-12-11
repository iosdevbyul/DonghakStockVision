import hashlib
from datetime import UTC, date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, Self

import pytest

from donghak_stock_vision.data.direction_shadow import R12
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.features.predictive_signals import MIN_PEERS, peer_panel
from donghak_stock_vision.features.predictive_signals import Path as SignalPath
from donghak_stock_vision.storage import challenger_shadow as shadow
from donghak_stock_vision.storage import direction_shadow as r12
from donghak_stock_vision.storage import signal_confirmation as study
from donghak_stock_vision.storage.adaptive_experience_plan import head_path
from donghak_stock_vision.storage.experience_replay_journal import DB, GENESIS
from donghak_stock_vision.storage.krx_backfill import write_new


def test_peer_availability_and_minimum() -> None:
    now = datetime(2026, 12, 6, tzinfo=UTC)
    moves = tuple(i / 1000 for i in range(20))
    roster = {str(i): SignalPath((), (), moves, str(i), now) for i in range(MIN_PEERS)}
    late = SignalPath((), (), moves, "late", now + timedelta(seconds=1))
    assert peer_panel(roster | {"late": late}, now) == {}
    panel = peer_panel(roster | {"late": late}, late.available)
    assert len(panel) == MIN_PEERS + 1
    assert all(p["available"] == late.available.isoformat() for p in panel.values())


def test_block_bootstrap_uses_whole_date_and_nonoverlapping_targets() -> None:
    days = [datetime(2023, 9, 1, tzinfo=UTC) + timedelta(days=i) for i in range(18)]
    rows = [
        dict(
            input_day=day.date().isoformat(),
            target=(day + timedelta(days=2)).date().isoformat(),
            ticker=t,
            label=i % 2,
            status="binary",
            scores={"rf": 0.5, "fixed": float(i % 2)},
        )
        for i, day in enumerate(days)
        for t in ("001620", "002020")
    ]
    result = study.uncertainty(rows, "rf")
    assert result["anchors"] == 6
    assert result["intervals"]["balanced_accuracy"] == [0.5, 0.5]


def test_challenger_requires_registration_and_seals_separately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve()
    pin = root / "plan.pin"
    write_new(head_path(pin), GENESIS)
    now = datetime(2026, 12, 6, tzinfo=UTC)
    future = "2026-12-07"
    later = "2026-12-08"
    after = datetime(2026, 12, 9, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromtimestamp(now.timestamp(), tz)

    monkeypatch.setattr(shadow, "datetime", Clock)
    day = now.date().isoformat()
    ticker = "001620"
    model = dict(model_id="fixed-id", sha="fixed-sha", feature_version="test", mask="new_only")
    config = dict(
        model=model,
        baseline_sha="legacy-sha",
        legacy_registration="baseline-reg",
        first_input_day=day,
        peers=[ticker],
        peer_minimum=5,
        policy="fixture",
        registered_at=now.isoformat(),
        targets=[ticker],
    )
    info = dict(
        input_day=day,
        entry_day=future,
        outcome_day=later,
        calendar_pin="verified_calendar",
        contributing_peers=[ticker],
        peer_hash="peer",
        eligible=[ticker],
        excluded={},
        source_pin="source",
    )
    original = dict(
        ticker=ticker,
        horizon=1,
        forecast_version=R12,
        input_trading_date=day,
        base_session=future,
        outcome_sessions=[later],
        calendar_pin=info["calendar_pin"],
        model=dict(sha256=config["baseline_sha"]),
        registration_id=config["legacy_registration"],
        generated_at=now.isoformat(),
        prediction_id="legacy-immutable-id",
        score=0.2,
    )
    event = dict(kind="prediction", payload=original)
    monkeypatch.setattr(shadow, "configuration", lambda *a: (config, "plan"))
    monkeypatch.setattr(shadow, "bound", lambda *a: {})
    monkeypatch.setattr(r12, "_r12_clock", lambda *a: None)
    monkeypatch.setattr(
        shadow,
        "_features",
        lambda *a: ({ticker: dict(available=now.isoformat(), pin="feature")}, info),
    )
    monkeypatch.setattr(shadow, "r12_stream", lambda *a: [event])
    monkeypatch.setattr(shadow, "_score", lambda *a: {ticker: 0.7})
    monkeypatch.setattr(shadow, "entry_deadline", lambda _: datetime(2026, 12, 7, tzinfo=UTC))

    with pytest.raises(ValueError, match="r17_pre_registration_reference"):
        shadow.record(root, pin, dict(input_trading_date="2026-01-01"), root, pin)
    assert not (root / DB).exists()
    assert shadow._pair(config, info | dict(outcome_day="wrong"), [event]) == {}
    request = dict(input_trading_date=day)
    result = shadow.record(root, pin, request, root, pin)
    assert result["created"] == 1 and result["counts"]["pending"] == 1
    row = result["predictions"][0]
    assert row["prediction_id"] != original["prediction_id"]
    assert row["rf_prediction_id"] == original["prediction_id"]
    assert row["threshold"] == 0.5 and row["forecast_hash"] == row["seal"]
    assert row["targetTradingDate"] == row["outcomeTradingDate"] == later
    assert result["common"]["challenger"]["accuracy"] is None
    repeated = shadow.record(root, pin, request, root, pin)
    assert repeated["created"] == 0 and repeated["predictions"][0] == row
    assert shadow.resolve(root, pin, request, root, pin)["counts"]["pending"] == 1
    assert original["score"] == 0.2

    paid = [
        DailyBar(
            ticker,
            date.fromisoformat(session),
            p,
            p,
            p,
            p,
            10,
            10 * p,
            "test",
            "KOSPI",
            "unadjusted",
            after,
        ).to_dict()
        for session, p in ((future, 100), (later, 102))
    ]
    mature = dict(
        kind="outcome",
        payload=dict(
            prediction_id=original["prediction_id"],
            state="evaluated",
            future=dict(bars=paid),
            future_pin="outcome-pin",
            checked_at=after.isoformat(),
            actual_label=1,
            correct=False,
            reason="evaluated",
        ),
    )
    monkeypatch.setattr(shadow, "r12_stream", lambda *a: [event, mature])
    with pytest.raises(ValueError, match="r17_paired_outcome_binding"):
        shadow.resolve(root, pin, request, root, pin)
    now = after
    resolved = shadow.resolve(root, pin, request, root, pin)
    assert resolved["counts"]["challenger_only"] == 1 and resolved["counts"]["pending"] == 0
    assert resolved["predictions"][0]["forecast_hash"] == row["forecast_hash"]
    assert resolved["common"]["challenger"]["accuracy"] == 1
    assert resolved["common"]["rf"]["accuracy"] == 0
    assert shadow.resolve(root, pin, request, root, pin) == resolved


@pytest.mark.parametrize("rolling", [False, True])
def test_challenger_publication_guard_and_pin(tmp_path: Path, rolling: bool) -> None:
    from fastapi.testclient import TestClient

    from donghak_stock_vision.ai_model_routes import Principal, ScopedBearerAuthority
    from donghak_stock_vision.api.app import create_app
    from donghak_stock_vision.backtest.data import FrozenJSON
    from donghak_stock_vision.direction_shadow_routes import DirectionPublication
    from donghak_stock_vision.models.direction_evaluation import summarize
    from donghak_stock_vision.storage.shadow_handoff import publish_r12_head

    root = tmp_path.resolve()
    legacy = root / "legacy.json"
    write_new(legacy, FrozenJSON.freeze(summarize([], [])).payload_json)
    path = root / (f"{'c' * 64}-publication.json" if rolling else "r17-publication.json")
    identifier = "a" * 64
    value: dict[str, Any] = dict(
        version=shadow.VERSION,
        prediction_scope="actual_future_research_challenger",
        performance_approved=False,
        registration_id="d" * 64,
        predictions=[dict(prediction_id=identifier, status="PENDING")],
        readiness=None,
    )
    write_new(path, FrozenJSON.freeze(value).payload_json)
    initial_pin = hashlib.sha256(path.read_bytes()).hexdigest()
    legacy_pin = hashlib.sha256(legacy.read_bytes()).hexdigest()
    if rolling:
        root.chmod(0o700)
        publish_r12_head(root, path, initial_pin, "2026-12-11T00:00:00+00:00")
        reader = DirectionPublication(
            legacy, legacy_pin, challenger_root=root, challenger_registration="d" * 64
        )
    else:
        reader = DirectionPublication(
            legacy, legacy_pin, challenger_path=path, challenger_sha=initial_pin
        )
    token = "offline-r17-reader-test-123456789"
    authority = ScopedBearerAuthority([(token, Principal("reader", frozenset({"research:read"})))])
    with TestClient(
        create_app(direction_reader=reader, direction_authorize=authority),
        client=("127.0.0.1", 1234),
        base_url="http://127.0.0.1",
    ) as client:
        url = "/api/v1/research/predictions/r17"
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get(url).status_code == 401
        assert client.get(url, headers=headers).json()["total"] == 1
        assert client.get(f"{url}/{identifier}", headers=headers).json()["status"] == "PENDING"
        assert client.get(f"{url}/{'b' * 64}", headers=headers).status_code == 404
        if rolling:
            path = root / f"{'e' * 64}-publication.json"
            write_new(path, FrozenJSON.freeze(value | {"predictions": []}).payload_json)
            publish_r12_head(
                root,
                path,
                hashlib.sha256(path.read_bytes()).hexdigest(),
                "2026-12-11T01:00:00+00:00",
            )
            assert client.get(url, headers=headers).json()["total"] == 0
        path.write_bytes(b"tampered")
        assert client.get(url, headers=headers).status_code == 503
        assert client.get("/api/v1/research/predictions/r12", headers=headers).status_code == 200
