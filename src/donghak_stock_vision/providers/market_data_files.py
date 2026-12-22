"""Parse published and officially exported equity snapshots without changing price definitions."""

import csv
import io
import re
from collections.abc import Iterator
from datetime import date
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.provider_migration import FIELDS, PEERS
from donghak_stock_vision.providers.supplemental import BASE, LICENSE, SOURCE

PUBLIC_CSV = "aikstockdata_daily_csv"
OFFICIAL_CSV = "krx_manual_csv"
CATALOG = f"{BASE}/index.json"
FILE_PATTERN = f"{BASE}/daily/quotes_{{YYYYMMDD}}.csv"
FILE_LIMIT = 4 * 1024**2
PUBLIC_FIELDS = dict(zip(FIELDS, ("mkp", "hipr", "lopr", "clpr", "trqu", "trPrc"), strict=True))
OFFICIAL_FIELDS = dict(
    zip(FIELDS, ("시가", "고가", "저가", "종가", "거래량", "거래대금"), strict=True)
)


def catalog_dates(catalog: dict[str, Any]) -> set[date]:
    license_info = catalog.get("license")
    archive = catalog.get("daily_archive")
    require(
        isinstance(license_info, dict)
        and license_info.get("id") == "aiksd-public-1.1"
        and license_info.get("url") == LICENSE
        and isinstance(archive, dict)
        and archive.get("quotes_csv_pattern") == FILE_PATTERN,
        "public_file_catalog_contract",
    )
    assert isinstance(archive, dict)
    values = archive.get("quotes_available_dates")
    require(
        isinstance(values, list)
        and len(values) <= 366
        and all(isinstance(v, str) and re.fullmatch(r"[0-9]{8}", v) for v in values),
        "public_file_catalog_dates",
    )
    assert isinstance(values, list)
    dates = {date.fromisoformat(v) for v in values}
    require(len(dates) == len(values), "duplicate_public_file_catalog_date")
    return dates


def public_url(day: date) -> str:
    return FILE_PATTERN.replace("{YYYYMMDD}", day.strftime("%Y%m%d"))


def _integer(value: str, *, published: bool) -> int | None:
    value = value.strip()
    if value in ("", "-"):
        return None
    if not published:
        require(
            re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+", value) is not None,
            "invalid_official_file_field",
        )
        value = value.replace(",", "")
    require(re.fullmatch(r"[0-9]{1,20}", value) is not None, "invalid_market_file_field")
    return int(value)


def _csv_rows(
    body: bytes, day: date, adapter: str, *, bound_market: str | None = None
) -> Iterator[tuple[str, str, dict[str, str]]]:
    require(0 < len(body) <= FILE_LIMIT, "market_csv_size")
    require(adapter in (PUBLIC_CSV, OFFICIAL_CSV), "unknown_market_file_adapter")
    published = adapter == PUBLIC_CSV
    fields = PUBLIC_FIELDS if published else OFFICIAL_FIELDS
    date_field, market_field = ("basDt", "mrktCtg") if published else ("일자", "시장구분")
    try:
        raw = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        require(not published, "public_csv_utf8_expected")
        raw = body.decode("cp949")
    require("\x00" not in raw, "market_csv_invalid_text")
    csv_rows = csv.DictReader(io.StringIO(raw, newline=""), strict=True)
    header = csv_rows.fieldnames
    require(
        header is not None
        and len(set(header)) == len(header)
        and {"종목코드", *fields.values()} <= set(header)
        and (market_field in header or (not published and bound_market is not None))
        and (not published or date_field in header),
        "market_csv_schema",
    )
    # Official all-market single-session downloads can omit the date column. The
    # Source Owner's independently pinned grant then binds the file to that session.
    assert header is not None
    if bound_market is not None and market_field not in header:
        # Current KRX single-market layouts differ by the KOSDAQ department field.
        # This only guards against swapped files. A pinned UI receipt is still required.
        require(("소속부" in header) == (bound_market == "KOSDAQ"), "official_market_layout")
    bound_date = date_field in header
    for index, row in enumerate(csv_rows, 1):
        require(index <= 6000 and None not in row, "market_csv_row_bound")
        require(all(value is not None for value in row.values()), "market_csv_truncated_row")
        if bound_date:
            require(
                row[date_field]
                in (day.isoformat(), day.strftime("%Y%m%d"), day.strftime("%Y/%m/%d")),
                "market_file_date_mismatch",
            )
        yield row.get(market_field, bound_market or ""), row["종목코드"], row


def _prices(row: dict[str, str], adapter: str) -> dict[str, int | None]:
    published = adapter == PUBLIC_CSV
    fields = PUBLIC_FIELDS if published else OFFICIAL_FIELDS
    values = {name: _integer(row[key], published=published) for name, key in fields.items()}
    require(values["close"] is not None, "market_file_missing_close")
    low, high = values["low"], values["high"]
    price = (values["open"], values["close"], low, high)
    if any(value == 0 for value in price):
        require(
            values["volume"] == 0 and all(values[k] == 0 for k in ("open", "high", "low")),
            "market_file_zero_price_with_trading",
        )
    elif low is not None and high is not None:
        require(
            low <= high and all(v is None or low <= v <= high for v in price),
            "market_file_invalid_ohlc",
        )
    return values


def parse_day(body: bytes, day: date, adapter: str) -> dict[str, dict[str, int | None]]:
    result = {}
    for market, ticker, row in _csv_rows(body, day, adapter):
        if market != "KOSPI" or ticker not in PEERS:
            continue
        require(ticker not in result, "market_file_duplicate_symbol")
        result[ticker] = _prices(row, adapter)
    require(bool(result), "market_file_peer_rows_missing")
    return result


def parse_official_market(body: bytes, day: date, market: str) -> dict[str, dict[str, int | None]]:
    """Validate the complete export, not just the comparison pilot's eight peers."""
    require(market in {"KOSPI", "KOSDAQ"}, "official_market_required")
    result = {}
    for label, ticker, row in _csv_rows(body, day, OFFICIAL_CSV, bound_market=market):
        require(label == market, "official_market_mismatch")
        require(re.fullmatch(r"[A-Z0-9]{6}", ticker) is not None, "invalid_official_ticker")
        require(ticker not in result, "market_file_duplicate_symbol")
        values = _prices(row, OFFICIAL_CSV)
        require(
            all(v is not None and v < 2**63 for v in values.values()),
            "official_incomplete_or_oversize_price",
        )
        require(
            (values["volume"] == 0) == (values["trading_value"] == 0),
            "official_volume_turnover_mismatch",
        )
        result[ticker] = values
    return result


def parse_public_markets(body: bytes, day: date) -> dict[tuple[str, str], dict[str, int | None]]:
    result = {}
    for market, ticker, row in _csv_rows(body, day, PUBLIC_CSV):
        require(market in ("KOSPI", "KOSDAQ", "KONEX"), "unrecognized_public_market")
        if market == "KONEX":
            continue
        require(re.fullmatch(r"[A-Z0-9]{6}", ticker) is not None, "invalid_public_market_symbol")
        key = market, ticker
        require(key not in result, "market_file_duplicate_symbol")
        values = _prices(row, PUBLIC_CSV)
        require(
            all(value is None or value < 2**63 for value in values.values()),
            "public_price_value_out_of_range",
        )
        result[key] = values
    require({market for market, _ in result} == {"KOSPI", "KOSDAQ"}, "public_market_missing")
    return result


def evidence_labels(adapter: str) -> dict[str, str | None]:
    return dict(
        provider=SOURCE if adapter == PUBLIC_CSV else "krx",
        publisher="aikstockdata" if adapter == PUBLIC_CSV else "krx_marketplace",
        upstream="fsc_15094808" if adapter == PUBLIC_CSV else "krx",
        adjustment=None if adapter == PUBLIC_CSV else "unadjusted",
        session_definition=None if adapter == PUBLIC_CSV else "KRX/KOSPI",
    )
