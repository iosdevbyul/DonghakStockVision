"""Public lifetime and timing constraints of the legacy KRX collection endpoint."""

from datetime import date, datetime
from typing import Any

from donghak_stock_vision.data.schema import SEOUL

LEGACY_KEY_ISSUANCE_ENDS = date(2026, 12, 25)
LEGACY_LAST_SERVICE_DAY = date(2027, 1, 29)
NOTICE = "https://openapi.krx.co.kr/contents/OPP/MAIN/main/index.cmd"
REPLACEMENT = "https://www.data.go.kr/data/15094808/openapi.do"


def provider_status(policy: dict[str, Any], at: datetime) -> dict[str, Any]:
    """Keep a grant expiry distinct from the provider's endpoint sunset."""
    if policy.get("transport") != "provider_https":
        return {}
    day = at.astimezone(SEOUL).date()
    return dict(
        provider_service_ended=day > LEGACY_LAST_SERVICE_DAY,
        provider_service_through=LEGACY_LAST_SERVICE_DAY.isoformat(),
        provider_key_issuance_ends=LEGACY_KEY_ISSUANCE_ENDS.isoformat(),
        account_policy_valid_until=policy["valid_until"],
        provider_notice=NOTICE,
        replacement_reference=REPLACEMENT,
        replacement_meets_existing_forecast_cutoff=False,
    )
