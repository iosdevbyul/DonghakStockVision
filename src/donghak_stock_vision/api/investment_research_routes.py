"""Authenticated read-only view of a pinned investment research publication."""

from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from donghak_stock_vision.ai_model_routes import Principal
from donghak_stock_vision.data.investment_research import PUBLICATION_MAX_BYTES, PUBLICATION_VERSION
from donghak_stock_vision.direction_shadow_routes import DirectionPublication, research_read_guard
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document

PATH = "/api/v1/research/investment/intelligence"


def read_publication(path: Path, pin: str) -> dict[str, Any]:
    document = pinned_document(path, pin, PUBLICATION_MAX_BYTES)
    if (
        set(document) != {"version", "historicalResearch", "executionAuthorized"}
        or document["version"] != PUBLICATION_VERSION
        or document["executionAuthorized"] is not False
        or not isinstance(document["historicalResearch"], dict)
        or document["historicalResearch"].get("state") != "COMPLETE"
        or document["historicalResearch"].get("prospective_training_eligible") is not False
    ):
        raise ValueError("investment_publication_contract")
    return document


def _direction(reader: DirectionPublication) -> dict[str, Any]:
    try:
        r12 = reader.read_r12()
        forecasts = [p for p in r12.predictions if p.r12Evidence is not None]
        r12_summary = dict(
            state="AVAILABLE",
            total=len(forecasts),
            counts=dict(Counter(p.r12Evidence.status for p in forecasts if p.r12Evidence)),
            models=[m.model_dump(mode="json") for m in r12.models],
            sourceStatus=r12.r12Source,
        )
    except (ValueError, OSError):
        r12_summary = dict(state="UNAVAILABLE")
    try:
        challenger = reader.read_challenger()
        r17_summary = {
            k: challenger.get(k)
            for k in (
                "registration_id",
                "readiness",
                "independent_validation",
                "summary",
                "scheduled",
            )
        }
        r17_summary.update(state="AVAILABLE", total=len(challenger["predictions"]))
    except (ValueError, OSError):
        r17_summary = dict(state="UNAVAILABLE")
    return dict(r12=r12_summary, r17=r17_summary)


def router(
    publication: Callable[[], dict[str, Any]],
    direction: DirectionPublication,
    authorize: Callable[[str], Principal | None],
    diagnostics: Callable[[], Mapping[str, Any]] | None,
) -> APIRouter:
    routes = APIRouter()

    @routes.get(PATH, dependencies=[Depends(research_read_guard(authorize))])
    def read() -> dict[str, Any]:
        try:
            study = publication()
        except (ValueError, OSError):
            raise HTTPException(
                503, detail={"code": "investment_publication_unavailable"}
            ) from None
        market: Mapping[str, Any] = dict(state="NOT_CONFIGURED")
        if diagnostics is not None:
            try:
                d = diagnostics()
                market = {
                    k: d[k]
                    for k in (
                        "lastPersistedTradingDate",
                        "storedObservations",
                        "missingTradingDates",
                        "status",
                        "schedulerEnabled",
                        "lastSuccessfulCollectionAt",
                        "consecutiveUnvalidatedCaptures",
                    )
                    if k in d
                } | dict(state="AVAILABLE")
            except (KeyError, TypeError, ValueError, OSError, HTTPException):
                market = dict(state="UNAVAILABLE")
        return study | dict(operationalEvidence=_direction(direction), marketData=market)

    return routes
