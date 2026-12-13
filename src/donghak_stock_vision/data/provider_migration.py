"""Provider roles and fixed arithmetic for a read-only source comparison."""

from collections import Counter
from typing import Any

PEERS = ("001060", "001620", "002020", "003555", "010100", "066570", "134790", "136490")
FIELDS = ("open", "high", "low", "close", "volume", "trading_value")
MIN_COMMON_SESSIONS = 60
MARKET_FILE_COMPARISON = "market_file_comparison_v1"
ROLES = ("primary_prediction", "historical_research", "outcome_evaluation", "cross_validation")


CANDIDATE_CAPABILITIES: dict[str, dict[str, Any]] = {
    "kis": dict(
        state="permission_unconfirmed",
        api_key=True,
        intervals=["1d"],
        symbol_query=True,
        whole_market_snapshot=False,
        historical_daily=True,
        ohlcv=True,
        trading_value=True,
        unadjusted=True,
        adjusted=True,
        corporate_actions="event_indicator_fields",
        records_per_response=100,
        official_calendar=False,
        publication_time=None,
        training_eligible=False,
        documentation="https://apiportal.koreainvestment.com/apiservice",
    ),
    "data_go": dict(
        state="permission_unconfirmed",
        api_key=True,
        intervals=["1d"],
        symbol_query=True,
        whole_market_snapshot="market_date_with_pagination",
        historical_daily=True,
        ohlcv=True,
        trading_value=True,
        unadjusted=None,
        adjusted=None,
        corporate_actions=None,
        official_calendar=False,
        publication_time="next_business_day_after_13:00_KST",
        training_eligible=False,
        documentation="https://www.data.go.kr/data/15094808/openapi.do",
    ),
    "krx_marketplace": dict(
        state="contract_unconfirmed",
        file_import="operator_pinned_unadjusted_daily_csv",
        contract_required=True,
        official_calendar=None,
        training_eligible=False,
        documentation="https://data.krx.co.kr/",
    ),
}


def summarize_pairs(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep missing fields and missing sides distinct from a numeric mismatch."""
    states = Counter(item["state"] for item in items)
    matches: Counter[str] = Counter()
    comparable: Counter[str] = Counter()
    maximum: dict[str, int | None] = dict.fromkeys(FIELDS)
    for item in items:
        for key, pair in item.get("fields", {}).items():
            verified = pair["match"]
            if verified is None:
                continue
            comparable[key] += 1
            matches[key] += int(verified)
            value = abs(pair["krx"] - pair["supplemental"])
            current_maximum = maximum[key]
            maximum[key] = value if current_maximum is None else max(value, current_maximum)
    common = sum(states[name] for name in ("exact_values", "partial_match", "mismatch"))
    return dict(
        common_rows=common,
        exact_available_rows=states["exact_values"],
        partial_rows=states["partial_match"],
        mismatch_rows=states["mismatch"],
        mismatch_rate=states["mismatch"] / common if common else None,
        supplemental_missing=states["supplemental_missing"],
        official_missing=states["verified_krx_missing"],
        unverified_adjustment=states["adjustment_unverified"],
        fully_comparable_rows=sum(
            all(item.get("fields", {}).get(k, {}).get("match") is not None for k in FIELDS)
            for item in items
        ),
        by_field={
            key: dict(compared=comparable[key], exact=matches[key], max_abs_delta=maximum[key])
            for key in FIELDS
        },
    )
