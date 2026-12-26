"""Pinned official cash-market closure overlays shared by planning and forecasting."""

import hashlib
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from donghak_stock_vision.backtest.validation import fields, require, sha
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.krx_authorization import bounded
from donghak_stock_vision.storage.krx_backfill import read_pin


def apply_reviewed_closures(
    calendar: dict[str, str],
    reference: tuple[Path, Path],
    *,
    allow_outside_range: bool = False,
) -> str:
    """Verify official closure evidence, then correct only covered calendar dates.

    A rolling forecast may use a subset of a longer reviewed closure calendar.
    Never extend the calendar or change a weekend to a session.
    """
    document, pin_path = reference
    require(document.parent != pin_path.parent, "r20_independent_closure_pin_required")
    pin = read_pin(pin_path)
    reviewed = fields(pinned_document(document, pin, 128 * 1024), "version closures documents")
    require(
        reviewed["version"] == "reviewed_cash_market_closures_v1", "r20_closure_evidence_version"
    )
    sources = reviewed["documents"]
    require(type(sources) is dict and 1 <= len(sources) <= 8, "r20_closure_sources_bound")
    hosts = {}
    for key, item in sources.items():
        spec = fields(item, "url raw sha256")
        url = urlsplit(spec["url"])
        raw = Path(spec["raw"])
        require(
            url.scheme == "https"
            and url.hostname in {"kind.krx.co.kr", "regulation.krx.co.kr", "www.kasa.go.kr"}
            and not url.username
            and not url.password
            and raw.is_absolute()
            and raw.resolve() == raw,
            "r20_official_closure_source_required",
        )
        require(
            hashlib.sha256(bounded(raw, 4 * 1024**2)).hexdigest() == sha(spec["sha256"]),
            "r20_closure_source_hash_mismatch",
        )
        hosts[key] = url.hostname
    closures = reviewed["closures"]
    require(type(closures) is dict and 1 <= len(closures) <= 32, "r20_closure_dates_bound")
    for day, source_keys in closures.items():
        require(
            type(day) is str
            and date.fromisoformat(day).isoformat() == day
            and type(source_keys) is list
            and all(key in hosts for key in source_keys)
            and (
                "kind.krx.co.kr" in {hosts[key] for key in source_keys}
                or {"regulation.krx.co.kr", "www.kasa.go.kr"} <= {hosts[key] for key in source_keys}
            ),
            "r20_closure_day_or_authority",
        )
        if allow_outside_range and calendar and (day < min(calendar) or day > max(calendar)):
            continue
        require(calendar.get(day) in ("session", "holiday"), "r20_closure_day_or_authority")
        calendar[day] = "holiday"
    return pin
