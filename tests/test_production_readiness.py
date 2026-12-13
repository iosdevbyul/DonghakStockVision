from datetime import UTC, date, datetime

from donghak_stock_vision.api.investment_metrics import exposition
from donghak_stock_vision.data.krx_service_contract import provider_status
from donghak_stock_vision.storage.krx_recurring import CALENDAR_POLICY, collection_eligible


def test_legacy_provider_notice_is_separate_from_local_account_expiry() -> None:
    account = {
        "transport": "provider_https",
        "version": CALENDAR_POLICY,
        "max_observation_lag_days": 31,
        "valid_until": "2027-09-28T15:00:00+00:00",
    }
    reference = date(2027, 1, 28)
    last_service = datetime(2027, 1, 29, 14, 59, tzinfo=UTC)
    first_unavailable = datetime(2027, 1, 29, 15, tzinfo=UTC)
    assert collection_eligible(account, reference, last_service)
    assert not collection_eligible(account, reference, first_unavailable)
    assert provider_status(account, last_service)["provider_service_ended"] is False
    status = provider_status(account, first_unavailable)
    assert status["provider_service_ended"] is True
    assert status["account_policy_valid_until"] == account["valid_until"]
    assert status["replacement_meets_existing_forecast_cutoff"] is False


def test_monitoring_uses_known_low_cardinality_statuses() -> None:
    market = {
        "missingTradingDates": ["2026-12-07"],
        "lastPersistedTradingDate": "2026-12-11",
        "recentCaptures": [
            {"attempts": [{"exception_type": "read_timeout", "validation": "not_run"}]},
            {"attempts": [{"exception_type": "arbitrary untrusted label", "validation": "failed"}]},
        ],
    }
    output = exposition(
        market,
        {
            "r12": {
                "state": "AVAILABLE",
                "total": 8,
                "counts": {"PENDING": 4},
                "outcomeArrivalCounts": {
                    "arrivedAfterMaturity": 1,
                    "awaitingVerifiedResult": 3,
                },
            },
            "r17": {"state": "UNAVAILABLE"},
        },
        {"state": "EVIDENCE_SATURATED", "fit_count": 1, "backtest_count": 1, "results": {}},
        {"newest_trading_date": "2026-12-04", "actual_days": 30},
    )
    assert 'dsv_forecast_status_count{track="r12",status="pending"} 4\n' in output
    assert 'dsv_collection_recent_transport_error_count{error_type="read_timeout"} 1\n' in output
    assert 'dsv_collection_recent_transport_error_count{error_type="other"} 1\n' in output
    assert "arbitrary" not in output and 'track="r17"' not in output
    assert 'dsv_research_run_state{state="EVIDENCE_SATURATED"} 1\n' in output

    assert "dsv_r12_outcomes_arrived_after_maturity 1\n" in output
    assert "dsv_r12_outcomes_awaiting_verified_price 3\n" in output
    assert "dsv_market_file_observed_sessions 30\n" in output
    assert "dsv_market_file_trade_date_gap_days 7\n" in output
