"""Authenticated, local access to existing supplemental market evidence."""

import sqlite3
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from donghak_stock_vision.ai_model_routes import Principal
from donghak_stock_vision.data.krx_service_contract import LEGACY_LAST_SERVICE_DAY
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.direction_shadow_routes import research_read_guard
from donghak_stock_vision.providers.supplemental import PROVIDERS, SOURCE
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.provider_migration import PUBLICATION, STATUS_LIMIT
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


def read_migration_publication(path: Path, pin: str) -> dict[str, Any]:
    value = pinned_document(path, pin, STATUS_LIMIT)
    candidates = value.get("candidates")
    if (
        value.get("version") != PUBLICATION
        or value.get("primary_provider") != "krx"
        or not isinstance(candidates, dict)
        or not isinstance(candidates.get("kis"), dict)
        or value.get("operational_transition_authorized") is not False
        or value.get("reserved_prospective_training_eligible") is not False
    ):
        raise ValueError("provider_migration_publication_contract")
    return value


def router(
    root: Path,
    authorize: Callable[[str], Principal | None],
    krx_root: Path | None = None,
    migration: tuple[Path, str] | None = None,
) -> APIRouter:
    routes = APIRouter(
        prefix="/api/v1/market-data", dependencies=[Depends(research_read_guard(authorize))]
    )

    @routes.get("/providers")
    def providers() -> dict[str, Any]:
        return PROVIDERS

    @routes.get("/migration")
    def provider_transition() -> dict[str, Any]:
        now = datetime.now(UTC)
        exists = now.astimezone(SEOUL).date() <= LEGACY_LAST_SERVICE_DAY
        configured = dict(
            checkedAt=now.isoformat(),
            configuredPrimaryProvider="krx",
            eligibleLegacyEndpoint="krx" if exists else None,
            providerServiceState="WITHIN_SERVICE_WINDOW" if exists else "SERVICE_ENDED",
            candidateActivated=False,
        )
        if migration is None:
            return configured | {"verification": None}
        try:
            verification = read_migration_publication(*migration)
            candidate = verification["candidates"]["kis"]
            expiry = candidate.get("approval_expires_at")
            if expiry is not None:
                expires = datetime.fromisoformat(expiry)
                if expires.utcoffset() is None:
                    raise ValueError("candidate_approval_expiry_timezone")
                configured["candidateAuthorization"] = "EXPIRED" if expires <= now else "ACTIVE"
            return configured | {"verification": verification}
        except (OSError, TypeError, ValueError):
            raise HTTPException(503, detail="provider_migration_publication_unavailable") from None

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
