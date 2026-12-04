"""Authenticated, local access to existing supplemental market evidence."""

import sqlite3
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from donghak_stock_vision.ai_model_routes import Principal
from donghak_stock_vision.direction_shadow_routes import research_read_guard
from donghak_stock_vision.providers.supplemental import PROVIDERS, SOURCE
from donghak_stock_vision.storage.supplemental_market import (
    DB,
    bars,
    collection_status,
    compare,
    coverage,
)


def read[Result](root: Path, operation: Callable[[], Result]) -> Result:
    try:
        if not (root / DB).is_file():
            raise FileNotFoundError
        return operation()
    except (OSError, sqlite3.Error):
        raise HTTPException(503, detail="supplemental_market_unavailable") from None
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from None


def router(
    root: Path, authorize: Callable[[str], Principal | None], krx_root: Path | None = None
) -> APIRouter:
    routes = APIRouter(
        prefix="/api/v1/market-data", dependencies=[Depends(research_read_guard(authorize))]
    )

    @routes.get("/providers")
    def providers() -> dict[str, Any]:
        return PROVIDERS

    @routes.get("/quotes")
    def quotes(
        ticker: Annotated[str | None, Query(pattern=r"^[0-9]{6}$")] = None,
    ) -> dict[str, Any]:
        return read(root, lambda: bars(root, ticker=ticker, latest=True))

    @routes.get("/bars")
    def observations(
        ticker: Annotated[str | None, Query(pattern=r"^[0-9]{6}$")] = None,
        source: str = SOURCE,
        interval: str = "1d",
        start: date | None = None,
        end: date | None = None,
        as_of: datetime | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ) -> dict[str, Any]:
        return read(
            root,
            lambda: bars(
                root,
                ticker=ticker,
                source=source,
                interval=interval,
                start=start,
                end=end,
                as_of=as_of,
                limit=limit,
                offset=offset,
            ),
        )

    @routes.get("/coverage")
    def ranges() -> list[dict[str, Any]]:
        return read(root, lambda: coverage(root))

    @routes.get("/collection/status")
    def status() -> dict[str, Any]:
        return read(root, lambda: collection_status(root))

    @routes.get("/quality")
    def quality(
        ticker: Annotated[str, Query(pattern=r"^[0-9]{6}$")], start: date, end: date
    ) -> dict[str, Any]:
        if krx_root is None:
            raise HTTPException(503, detail="official_krx_comparison_unavailable")
        return read(root, lambda: compare(root, krx_root, ticker=ticker, start=start, end=end))

    return routes
