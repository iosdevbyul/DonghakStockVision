from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.data.schema import DailyBar
from donghak_stock_vision.features import predictive_signals as features
from donghak_stock_vision.models import signal_discovery as policy
from donghak_stock_vision.storage.experience_replay import released
from donghak_stock_vision.storage.experience_replay_journal import Prices, journal
from donghak_stock_vision.storage.experience_replay_source import PRICES, stage
from donghak_stock_vision.storage.research_studies import _file_sha256
from donghak_stock_vision.storage.signal_discovery_report import rows_for


def make_bars() -> list[DailyBar]:
    start = date(2025, 1, 2)
    dates = [
        start + timedelta(days=i) for i in range(114) if (start + timedelta(days=i)).weekday() < 5
    ]
    return [
        DailyBar(
            "066570",
            d,
            c - 2,
            c + 3,
            c - 4,
            c,
            100 + i % 5,
            (100 + i % 5) * c,
            "krx",
            "KOSPI",
            "unadjusted",
            datetime(2025, 9, 1, tzinfo=UTC),
        )
        for i, d in enumerate(dates)
        for c in [1000 + ((i * 11) % 29) - 10]
    ]


def test_new_groups_need_a_causal_contiguous_input_prefix() -> None:
    bars = make_bars()
    past, future = bars[:-1], bars[-1]
    snap = dict(
        quality={"coverage": {}, "sessions": [b.trading_date.isoformat() for b in bars]},
        session_basis="verified_sessions",
        unavailable_dates={},
    )
    anchor = past[-1].trading_date.isoformat()
    at = past[-1].collected_at
    record = features.path(past, snap, anchor, at)
    assert len(record.moves) == 20 and len(record.signals) == 8
    with pytest.raises(ValueError, match="temporal_scope"):
        features.path(past + [future], snap, anchor, at)
    with pytest.raises(ValueError, match="temporal_scope"):
        features.path(past, snap, anchor, at - timedelta(seconds=1))
    with pytest.raises(ValueError, match="missing_verified_session"):
        features.path(past[:-7] + past[-6:], snap, anchor, at)


def test_peer_group_has_no_future_member_or_subject_in_its_reference() -> None:
    now = datetime(2026, 4, 20, tzinfo=UTC)
    moves = tuple((i % 5 - 2) * 0.01 for i in range(20))
    old = (0.0,) * (len(features.NAMES) - 11)
    first = features.Path(old, (0.0,) * 8, tuple(2 * x for x in moves), "subject", now)
    peer = features.Path(old, (0.0,) * 8, moves, "peer", now)
    future = features.Path(old, (0.0,) * 8, moves, "late", now + timedelta(seconds=1))
    insufficient = {"A": first, **{str(i): peer for i in range(4)}, "late": future}
    assert features.peer_panel(insufficient, now) == {}
    correct = insufficient | {"4": peer}
    base = features.peer_panel(correct, now)["A"]
    assert len(base["values"]) == len(features.NAMES)
    assert base["values"][-3] == pytest.approx(2)
    assert base["values"][-2] == pytest.approx(0)
    assert base["peers"] == 5
    assert features.peer_panel({k: v for k, v in correct.items() if k != "late"}, now)["A"] == base


def test_control_masks_preserve_estimator_input_width() -> None:
    values = (1.0,) * len(features.NAMES)
    assert sum(policy.mask(values, "legacy")) == 8
    assert sum(policy.mask(values, "new_only")) == 11
    assert sum(policy.mask(values, "combined")) == 19
    for choice in policy.SELECT:
        assert len(policy.mask(values, choice["id"])) == len(values)
        assert 8 < sum(policy.mask(values, choice["id"])) < 19


def test_r16_reuses_durable_forecasts_and_adds_outcome_exclusion_reason(tmp_path: Path) -> None:
    tmp_path.chmod(0o700)
    bars = make_bars()[:4]
    root = tmp_path / "run"
    pin = stage(root, tmp_path / "head.pin", {}, {"066570": [bars[0].to_dict(), bars[1].to_dict()]})
    path = root / PRICES
    price = Prices(path, _file_sha256(path))
    days = [b.trading_date.isoformat() for b in bars]
    with journal(root, pin, write=True) as j:
        row: dict[str, Any] = dict(
            stage="evaluation",
            ticker="066570",
            horizon=1,
            input_day=days[0],
            entry=days[1],
            target=days[2],
            outcome_sessions=[days[2]],
            available_day=days[3],
            scores={"rf": 0.6},
            models={},
            regimes=[],
            source_pin=digest("original"),
            features=[0.1],
            feature_hash=digest(0.1),
        )
        j.append("forecast", "a", row)
        with pytest.raises(ValueError, match="outcome_not_available"):
            released(j, price, "a", days[2], detailed=True)
        assert rows_for(j, "evaluation", 1) == []
        released(j, price, "a", days[3], detailed=True)
        assert rows_for(j, "evaluation", 1)[0]["reason"] == "missing_price_session"
        assert rows_for(j, "selection", 1) == []


def test_explicit_standard_signal_path_preserves_legacy_and_version_pins() -> None:
    from dataclasses import replace

    bars = make_bars()
    snap = dict(
        quality={"coverage": {}, "sessions": [b.trading_date.isoformat() for b in bars]},
        session_basis="verified_sessions",
        unavailable_dates={},
    )
    day = bars[-1].trading_date.isoformat()
    at = bars[-1].collected_at
    legacy = features.path(bars, snap, day, at)
    assert legacy == features.path(bars, snap, day, at, feature_version=features.VERSION)
    standard = features.path(bars, snap, day, at, feature_version=features.STANDARD_SIGNAL_VERSION)
    assert standard.feature_version == features.STANDARD_SIGNAL_VERSION
    assert legacy.legacy != standard.legacy
    assert legacy.signals == standard.signals and legacy.moves == standard.moves
    assert legacy.pin == standard.pin  # raw input identity, not the feature pin
    with pytest.raises(ValueError, match="feature_version"):
        features.path(bars, snap, day, at, feature_version="unknown")
    legacy_panel = {str(i): replace(legacy, pin=str(i)) for i in range(6)}
    standard_panel = {str(i): replace(standard, pin=str(i)) for i in range(6)}
    old = features.peer_panel(legacy_panel, at)
    new = features.peer_panel(standard_panel, at)
    assert set(old) == set(new)
    assert all(
        len(new[k]["values"]) == 57
        and old[k]["values"][-11:] == new[k]["values"][-11:]
        and old[k]["pin"] != new[k]["pin"]
        and new[k]["feature_version"] == features.STANDARD_SIGNAL_VERSION
        for k in new
    )
    with pytest.raises(ValueError, match="mixed_feature_versions"):
        features.peer_panel(legacy_panel | {"0": standard}, at)
