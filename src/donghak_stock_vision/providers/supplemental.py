"""Capabilities and the documented keyless Korean equity history feed."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.provider_migration import CANDIDATE_CAPABILITIES
from donghak_stock_vision.providers.base import ProviderError, RawPage

SOURCE = "aikstockdata"
LICENSE = "https://aikstockdata.com/licenses/aiksd-public-1.1.txt"
ATTRIBUTION = "한국주식데이터(aikstockdata.com) — 원천: 금융위원회 공공데이터포털"
BASE = "https://aikstockdata.com/data/public"
SEOUL = ZoneInfo("Asia/Seoul")
MARKETS = ("KOSPI", "KOSDAQ", "KONEX")
INTERVALS = ("1m", "5m", "15m", "30m", "1h", "1d")
MAX_BODY = 512 * 1024
MIN_REFRESH = timedelta(hours=12)

PROVIDERS: dict[str, dict[str, Any]] = {
    **CANDIDATE_CAPABILITIES,
    "krx": dict(
        state="official_daily_existing_collector",
        api_key=True,
        intervals=["1d"],
        latest_quote=False,
        historical_daily=True,
        historical_intraday=False,
        research_roles=dict(
            historical_research="pinned_dataset_only",
            delayed_outcome="original_approved_contract_only",
            prospective_prediction="verified_before_existing_cutoff",
            machine_learning_training="pinned_dataset_only",
        ),
        terms="https://openapi.krx.co.kr/contents/OPP/INFO/service/OPPINFO004.cmd",
    ),
    SOURCE: dict(
        state="private_noncommercial",
        api_key=False,
        intervals=["1d"],
        latest_quote=False,
        latest_settled_close=True,
        historical_daily=True,
        historical_intraday=False,
        quote_delay="T+1",
        access_paths=["symbol_history_json", "catalog_daily_csv"],
        daily_csv_trading_value=True,
        symbol_history_trading_value=False,
        model_input_eligible=False,
        research_roles=dict(
            private_cross_validation="permitted_with_existing_receipt",
            historical_research="permission_unconfirmed",
            delayed_outcome="permission_unconfirmed",
            prospective_prediction="ineligible",
            machine_learning_training="permission_unconfirmed",
        ),
        market_status=False,
        terms=LICENSE,
        attribution=ATTRIBUTION,
    ),
    "yahoo": dict(
        state="permission_unconfirmed",
        intervals=None,
        access_adapters=["financedatareader", "yfinance"],
        terms="https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html",
    ),
    "naver": dict(
        state="permission_unconfirmed",
        intervals=None,
        terms="https://policy.naver.com/policy/disclaimer.html",
    ),
    "pykrx": dict(
        state="upstream_permission_required",
        krx_market_login_required=True,
        upstream_sources=["krx_marketplace", "naver"],
        terms="https://github.com/sharebook-kr/pykrx",
    ),
    "financedatareader": dict(
        state="upstream_permission_required",
        intervals=None,
        default_krx_upstream="naver",
        terms="https://github.com/FinanceData/FinanceDataReader/blob/master/src/FinanceDataReader/data.py",
    ),
}


def ticker_code(value: str) -> str:
    require(re.fullmatch(r"[0-9]{6}", value) is not None, "invalid_ticker_code")
    return value


def yahoo_symbol(ticker: str, exchange: str) -> str:
    require(exchange in ("KOSPI", "KOSDAQ"), "yahoo_mapping_unsupported_market")
    return ticker_code(ticker) + (".KS" if exchange == "KOSPI" else ".KQ")


@dataclass(frozen=True)
class Bar:
    trading_date: date
    open: int | None
    high: int | None
    low: int | None
    close: int
    volume: int | None
    trading_value: int | None = None


@dataclass(frozen=True)
class ParsedHistory:
    version: str
    rows: tuple[tuple[int, Bar], ...]
    invalid: int
    missing_ohlcv: int


@dataclass(frozen=True)
class Response:
    status: int
    page: RawPage | None
    etag: str | None = None
    last_modified: str | None = None
    retry_at: datetime | None = None


class SupplementalProvider(Protocol):
    name: str

    def fetch(self, ticker: str, *, etag: str | None, last_modified: str | None) -> Response: ...

    def parse(self, page: RawPage, ticker: str) -> ParsedHistory: ...


class _RejectRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Request | None:
        return None


class AikstockdataProvider:
    name = SOURCE

    def fetch(
        self, ticker: str, *, etag: str | None = None, last_modified: str | None = None
    ) -> Response:
        headers = {"Accept": "application/json", "User-Agent": "DonghakStockVision-R13/1"}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        request = Request(self.url(ticker), headers=headers)
        try:
            with build_opener(_RejectRedirect()).open(request, timeout=10) as result:
                if result.status != 200 or result.headers.get_content_type() != "application/json":
                    return Response(result.status, None)
                body = result.read(MAX_BODY + 1)
                if len(body) > MAX_BODY:
                    raise ProviderError("response_size_exceeded")
                return Response(
                    200,
                    RawPage(body, datetime.now(UTC)),
                    result.headers.get("ETag"),
                    result.headers.get("Last-Modified"),
                )
        except HTTPError as error:
            with error:
                return Response(
                    error.code, None, retry_at=_retry_after(error.headers.get("Retry-After"))
                )
        except (URLError, TimeoutError, OSError):
            raise ProviderError("transport_error") from None

    @staticmethod
    def url(ticker: str) -> str:
        return f"{BASE}/s/{ticker_code(ticker)}_history.json"

    def parse(self, page: RawPage, ticker: str) -> ParsedHistory:
        data = history_document(page.body, ticker)
        columns = data["columns"]
        positions = {name: columns.index(name) for name in columns}
        rows: list[tuple[int, Bar]] = []
        invalid = missing = 0
        previous: date | None = None
        for index, row in enumerate(data["rows"]):
            try:
                require(isinstance(row, list) and len(row) == len(columns), "invalid_row_shape")
                day = _source_date(row[positions["date"]])
                require(
                    day < page.collected_at.astimezone(SEOUL).date()
                    and (previous is None or day > previous),
                    "unordered_or_future_row",
                )
                previous = day
                values = {
                    key: row[positions[key]] if key in positions else None
                    for key in ("open", "high", "low", "close", "volume")
                }
                require(
                    all(v is None or (type(v) is int and 0 <= v < 2**63) for v in values.values())
                    and values["close"] is not None,
                    "invalid_ohlcv_value",
                )
                o, h, low, c, v = (values[k] for k in ("open", "high", "low", "close", "volume"))
                assert c is not None
                if o is not None and h is not None and low is not None:
                    require(low <= min(o, c) <= max(o, c) <= h, "inconsistent_ohlc_range")
                missing += int(None in (o, h, low, v))
                rows.append((index, Bar(day, o, h, low, c, v)))
            except (TypeError, ValueError):
                invalid += 1
        return ParsedHistory(data["schema_version"], tuple(rows), invalid, missing)


def _source_date(value: str) -> date:
    require(
        isinstance(value, str) and re.fullmatch(r"[0-9]{8}", value) is not None,
        "invalid_source_date",
    )
    return date.fromisoformat(value)


def history_document(raw: bytes, ticker: str) -> dict[str, Any]:
    require(len(raw) <= MAX_BODY, "response_size_exceeded")
    data: dict[str, Any] = json.loads(raw)
    require(
        isinstance(data, dict) and data.get("code") == ticker_code(ticker), "source_ticker_mismatch"
    )
    license_fields = data.get("license")
    require(
        isinstance(license_fields, dict)
        and license_fields.get("id") == "aiksd-public-1.1"
        and license_fields.get("url") == LICENSE,
        "source_permission_changed",
    )
    cols = data.get("columns")
    require(
        data.get("schema_version") == "1.0"
        and isinstance(cols, list)
        and cols
        in (["date", "close", "volume"], ["date", "close", "volume", "open", "high", "low"])
        and isinstance(data.get("rows"), list)
        and len(data["rows"]) <= 20000
        and data.get("count") == len(data["rows"]),
        "unexpected_history_contract",
    )
    return data


def _retry_after(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        now = datetime.now(UTC)
        if value.isdigit():
            return now + timedelta(seconds=int(value))
        at = parsedate_to_datetime(value)
        return at.astimezone(UTC) if at.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None
