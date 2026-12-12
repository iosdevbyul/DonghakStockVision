"""KIS historical KRX-session daily quotes with the original (unadjusted) prices."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.schema import SEOUL, DailyBar, validate_range, validate_ticker
from donghak_stock_vision.providers.base import ProviderError, RawPage
from donghak_stock_vision.providers.forward_capture import transport_failure

PROVIDER = "kis"
VERSION = "kis_domestic_daily_unadjusted_v1"
ORIGIN = "https://openapi.koreainvestment.com:9443"
ENDPOINT = "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice"
TR_ID = "FHKST03010100"
MAX_RESPONSE = 512 * 1024
MAX_CALENDAR_DAYS = 100
COLUMNS = dict(
    open="stck_oprc",
    high="stck_hgpr",
    low="stck_lwpr",
    close="stck_clpr",
    volume="acml_vol",
    trading_value="acml_tr_pbmn",
)


@dataclass(frozen=True, repr=False)
class Credentials:
    app_key: str
    app_secret: str
    access_token: str

    def headers(self) -> dict[str, str]:
        require(
            all(
                0 < len(v) <= 4096
                and v.isascii()
                and v.isprintable()
                and not any(c.isspace() for c in v)
                for v in (self.app_key, self.app_secret, self.access_token)
            ),
            "kis_credentials_not_ready",
        )
        return {
            "Accept": "application/json",
            "appkey": self.app_key,
            "appsecret": self.app_secret,
            "authorization": f"Bearer {self.access_token}",
            "tr_id": TR_ID,
            "custtype": "P",
        }


def query(ticker: str, start: date, end: date) -> dict[str, str]:
    validate_ticker(ticker)
    validate_range(start, end)
    require((end - start).days < MAX_CALENDAR_DAYS, "kis_one_page_range_required")
    return dict(
        FID_COND_MRKT_DIV_CODE="J",
        FID_INPUT_ISCD=ticker,
        FID_INPUT_DATE_1=start.strftime("%Y%m%d"),
        FID_INPUT_DATE_2=end.strftime("%Y%m%d"),
        FID_PERIOD_DIV_CODE="D",
        FID_ORG_ADJ_PRC="1",
    )


@dataclass(frozen=True)
class Capture:
    started_at: datetime
    completed_at: datetime
    status: int | None
    error: str | None
    body: bytes


def fetch(
    client: httpx.Client, credential: Credentials, ticker: str, start: date, end: date
) -> Capture:
    """Issue one attempt; the calling custody layer owns reservation and retry policy."""
    params, headers = query(ticker, start, end), credential.headers()
    began = datetime.now(UTC)
    status = None
    try:
        with client.stream(
            "GET", ORIGIN + ENDPOINT, headers=headers, params=params, follow_redirects=False
        ) as response:
            status = response.status_code
            error = (
                "authentication_rejected"
                if status in {401, 403}
                else "quota_limited"
                if status == 429
                else "provider_http_error"
                if status != 200
                else None
            )
            if response.headers.get("content-type", "").split(";", 1)[0].strip().lower() != (
                "application/json"
            ):
                return Capture(began, datetime.now(UTC), status, error or "non_json_response", b"")
            payload = bytearray()
            for chunk in response.iter_bytes():
                if len(payload) + len(chunk) > MAX_RESPONSE:
                    return Capture(began, datetime.now(UTC), status, "response_limit", b"")
                payload.extend(chunk)
            return Capture(began, datetime.now(UTC), status, error, bytes(payload))
    except httpx.DecodingError:
        return Capture(began, datetime.now(UTC), status, "response_decoding_error", b"")
    except httpx.TransportError as error:
        return Capture(
            began, datetime.now(UTC), status, transport_failure(error)["exception_type"], b""
        )


def _number(value: Any, field: str) -> int:
    require(
        isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value) is not None,
        f"kis_missing_or_invalid_{field}",
    )
    return int(value)


def parse(page: RawPage, ticker: str, start: date, end: date) -> list[DailyBar]:
    query(ticker, start, end)
    require(0 < len(page.body) <= MAX_RESPONSE, "kis_invalid_body")
    try:
        payload = json.loads(page.body)
    except (ValueError, UnicodeError):
        raise ProviderError("kis_invalid_json") from None
    require(isinstance(payload, dict), "kis_invalid_document")
    if payload.get("rt_cd") != "0":
        # Keep provider messages and any request metadata out of public diagnostics.
        raise ProviderError(
            "quota_limited" if payload.get("msg_cd") == "EGW00201" else "provider_rejected"
        )
    header, rows = payload.get("output1"), payload.get("output2")
    require(
        isinstance(header, dict)
        and header.get("stck_shrn_iscd") == ticker
        and isinstance(rows, list)
        and 0 < len(rows) <= MAX_CALENDAR_DAYS,
        "kis_symbol_or_rows_mismatch",
    )
    hours = page.collected_at.astimezone(SEOUL)
    seen: set[date] = set()
    result: list[DailyBar] = []
    for row in rows:
        require(isinstance(row, dict), "kis_invalid_row")
        stamp = row.get("stck_bsop_date")
        require(
            isinstance(stamp, str) and re.fullmatch(r"[0-9]{8}", stamp) is not None,
            "kis_invalid_date",
        )
        day = date.fromisoformat(stamp)
        require(
            start <= day <= end and day < hours.date() and day not in seen,
            "kis_duplicate_or_out_of_scope_session",
        )
        seen.add(day)
        result.append(
            DailyBar(
                ticker=ticker,
                trading_date=day,
                provider=PROVIDER,
                market="KOSPI",
                adjustment="unadjusted",
                collected_at=page.collected_at,
                **{field: _number(row.get(key), field) for field, key in COLUMNS.items()},
            )
        )
    return sorted(result, key=lambda item: item.trading_date)
