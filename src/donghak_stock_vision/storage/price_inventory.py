"""Unified read-only access to separately retained, independently receipted price sources."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.storage.operational_market import _private

SOURCES = {
    "legacy",
    "continuation",
    "additional",
    "official_daily",
    "public_daily",
    "krx_operational",
}
KRX_WHOLE = "KRX unadjusted regular-session OHLC; all-session KRX volume and turnover"
DEFINITION = f"""CASE p.source
   WHEN 'aikstockdata_daily' THEN 'FSC daily report; session and adjustment unspecified'
   WHEN 'aikstockdata_history' THEN 'FSC per-symbol history; session unspecified'
   WHEN 'aikstockdata_hf' THEN 'FSC close and volume export; unadjusted, session unspecified'
   WHEN 'cashlogy_csv' THEN 'FSC vendor bars; unadjusted, session unspecified'
   WHEN 'machinelearner_csv' THEN 'Machine Learner bars; adjustment and session unspecified'
   WHEN 'krx_manual_whole_market_csv'
     THEN '{KRX_WHOLE}'
   WHEN 'krx_public_csv_kosdaq_global'
     THEN 'KRX KOSDAQ GLOBAL only; regular-session OHLC; all-session volume and turnover'
   ELSE 'Unspecified source definition' END"""


def _external(alias: str) -> str:
    base = alias == "legacy"
    url = "source_url" if base else "url"
    role = "allowed_scope" if base else "role"
    return f"""SELECT p.market,p.ticker,p.trading_date,{DEFINITION} AS price_definition,
                p.open,p.high,p.low,p.close,p.volume,p.trade_value,p.source,
                a.sha256 AS raw_sha256,a.observed_at,a.{url} AS source_url,
                s.{role} AS allowed_scope,s.terms,a.path AS artifact_path
               FROM {alias}.prices p JOIN {alias}.artifacts a ON a.path=p.artifact
               JOIN {alias}.source_scope s USING(source)
               WHERE p.source <> 'kexport_reference_close'"""


def _public_daily() -> str:
    return """SELECT p.market,p.ticker,p.day AS trading_date,
                'FSC daily report; session and adjustment unspecified' AS price_definition,
                p.open,p.high,p.low,p.close,p.volume,p.trade_value,
                'aikstockdata_daily' AS source,f.body_sha AS raw_sha256,
                f.completed_at AS observed_at,f.source_url,
                'Private noncommercial validation, FSC KOGL Type 4' AS allowed_scope,
                'https://aikstockdata.com/licenses/aiksd-public-1.1.txt' AS terms,
                'public-prices.sqlite3:price_files:' || f.day || ':' || f.attempt AS artifact_path
               FROM public_daily.public_bars p JOIN public_daily.price_files f USING(day,attempt)
               WHERE f.status='VERIFIED'"""


def _official() -> str:
    return """SELECT p.market,p.ticker,p.trading_date,
                'KRX operating daily; ' ||
                    COALESCE(json_extract(p.payload,'$.adjustment'),'unspecified')
                    AS price_definition,
                json_extract(p.payload,'$.open') AS open,json_extract(p.payload,'$.high') AS high,
                json_extract(p.payload,'$.low') AS low,json_extract(p.payload,'$.close') AS close,
                json_extract(p.payload,'$.volume') AS volume,
                json_extract(p.payload,'$.trading_value') AS trade_value,
                'krx_operational' AS source,r.sha256 AS raw_sha256,
                r.collected_at AS observed_at,NULL AS source_url,
                'Existing official operating source permissions' AS allowed_scope,
                'https://openapi.krx.co.kr/' AS terms,
                'operational.sqlite3:raw_pages:' || r.id AS artifact_path
               FROM krx_operational.market_observations p JOIN krx_operational.raw_pages r
                 ON r.id=p.primary_raw_id"""


def query(
    profile: Path,
    start: date,
    end: date,
    *,
    ticker: str | None = None,
    market: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    _private(profile, directory=False)
    require(profile.stat().st_size < 16384, "price_profile_too_large")
    entries = json.loads(profile.read_text())
    require(isinstance(entries, dict) and bool(entries), "invalid_price_profile")
    require(entries.keys() <= SOURCES, "unknown_price_profile_source")
    require(start <= end and 1 <= limit <= 10000, "price_query_bounds")
    parts = []
    with closing(sqlite3.connect(":memory:", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for alias, filename in entries.items():
            path = Path(filename)
            require(
                path.is_absolute() and path == path.resolve(), "price_source_path_not_canonical"
            )
            _private(path, directory=False)
            db.execute(f"ATTACH DATABASE ? AS {alias}", (path.as_uri() + "?mode=ro",))
            parts.append(
                _public_daily()
                if alias == "public_daily"
                else _official()
                if alias == "krx_operational"
                else _external(alias)
            )
        db.execute("CREATE TEMP VIEW quote_observations AS " + " UNION ALL ".join(parts))
        # Keep same-date values separate when providers, price semantics or evidence differ.
        return [
            dict(row)
            for row in db.execute(
                """SELECT * FROM quote_observations WHERE trading_date BETWEEN ? AND ?
                   AND (? IS NULL OR ticker=?) AND (? IS NULL OR market=?)
                   ORDER BY trading_date DESC,market,ticker,source,observed_at,raw_sha256
                   LIMIT ?""",
                (start.isoformat(), end.isoformat(), ticker, ticker, market, market, limit),
            )
        ]
