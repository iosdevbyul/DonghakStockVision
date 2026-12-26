"""Regression: a forecast crossing a year end needs verified future sessions."""

import calendar
import hashlib
import json
from datetime import date, datetime
from pathlib import Path

import pytest

from donghak_stock_vision.backtest.official_evidence import KIND_URL, normalize_month
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.storage.direction_shadow import _schedule
from donghak_stock_vision.storage.shadow_handoff import _forecast_calendar_request
from donghak_stock_vision.storage.shadow_prediction import _calendar


def month(root: Path, year: int, number: int, holidays: set[int]) -> dict[str, str]:
    def css(n: int) -> str:
        weekday = date(year, number, n).weekday()
        return "sat" if weekday == 5 else "sun" if weekday == 6 else ""

    def label(n: int) -> str:
        if n not in holidays:
            return ""
        return " 성탄절" if n == 25 else " 연말휴장일"

    body = (
        '<table id="calBig">'
        + "".join(
            f'<tr><td class="{css(n)}">{n}{label(n)}</td></tr>'
            for n in range(1, calendar.monthrange(year, number)[1] + 1)
        )
        + "</table>"
    ).encode()
    meta = dict(
        url=KIND_URL,
        status=200,
        raw_sha256=hashlib.sha256(body).hexdigest(),
        params=dict(
            method="searchTraidingCalendar", ldMktTpCd="1", selYear=str(year), selMonth=str(number)
        ),
    )
    raw = root / f"{year}-{number}.html"
    info = root / f"{year}-{number}.json"
    raw.write_bytes(body)
    info.write_text(json.dumps(meta))
    return dict(
        raw=str(raw), source=str(info), normalized_pin=normalize_month(body, meta).identifier
    )


def closure(
    root: Path, *, source_url: str = "https://kind.krx.co.kr/example.pdf", outside: bool = True
) -> dict[str, str]:
    raw = root / "notice"
    raw.write_bytes(b"synthetic closure fixture, never a real source")
    payload = dict(
        version="reviewed_cash_market_closures_v1",
        documents={
            "notice": dict(
                url=source_url, raw=str(raw), sha256=hashlib.sha256(raw.read_bytes()).hexdigest()
            )
        },
        closures={"2027-01-01": ["notice"]} | ({"2027-02-08": ["notice"]} if outside else {}),
    )
    doc = root / "closures.json"
    doc.write_text(json.dumps(payload))
    doc.chmod(0o600)
    pin_root = root / "pins"
    pin_root.mkdir()
    pin = pin_root / "closures.pin"
    pin.write_text(digest(payload))
    pin.chmod(0o600)
    return dict(document=str(doc), pin_file=str(pin))


def test_cross_year_forecast_requires_future_month_and_reviewed_closure(tmp_path: Path) -> None:
    dec = month(tmp_path, 2026, 12, {25, 31})
    jan = month(tmp_path, 2027, 1, set())
    req = dict(
        version="direction_shadow_request_v3",
        input_trading_date="2026-12-24",
        context_window={"start": "2026-12-01"},
        calendars=[dec],
    )
    assert _schedule(req, 1)[:2] == ("2026-12-28", ["2026-12-29"])
    with pytest.raises(ValueError, match="direction_calendar_horizon_missing"):
        _schedule(req, 5)
    req["calendars"] = [dec, jan]
    assert "2027-01-01" in _schedule(req, 5)[1]
    ref = closure(tmp_path)
    req["calendar_closures"] = ref
    # The December collection policy stays untouched while forecasting uses the
    # independently pinned January month in its template.
    req = _forecast_calendar_request(
        req, {"calendars": [dec]}, datetime.fromisoformat("2026-12-27T00:00:00+09:00")
    )
    assert req["calendars"] == [dec, jan]
    assert req["calendar_closures"] == ref
    days, _ = _calendar(req, maximum_months=6)
    assert days["2027-01-01"] == "holiday"
    assert "2027-02-08" not in days
    assert _schedule(req, 5)[:2] == (
        "2026-12-28",
        ["2026-12-29", "2026-12-30", "2027-01-04", "2027-01-05", "2027-01-06"],
    )
    assert _schedule(req | {"input_trading_date": "2026-12-30"}, 1)[:2] == (
        "2027-01-04",
        ["2027-01-05"],
    )
    # An old request's horizon pin does not change when no correction is in its range.
    from donghak_stock_vision.storage.direction_shadow import _calendar_pin

    assert _calendar_pin(req, 1) == _calendar_pin(req | {"calendars": [dec]}, 1)
    Path(ref["pin_file"]).write_text("0" * 64)
    with pytest.raises(ValueError, match="r15_document_pin"):
        _schedule(req, 5)


def test_unverified_closure_rejected(tmp_path: Path) -> None:
    dec = month(tmp_path, 2026, 12, {25, 31})
    jan = month(tmp_path, 2027, 1, set())
    ref = closure(tmp_path, source_url="https://example.com/notice")
    req = dict(
        version="direction_shadow_request_v3",
        input_trading_date="2026-12-24",
        context_window={"start": "2026-12-01"},
        calendars=[dec, jan],
        calendar_closures=ref,
    )
    with pytest.raises(ValueError, match="r20_official_closure_source_required"):
        _schedule(req, 5)
