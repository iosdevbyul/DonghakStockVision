"""Authenticated read-only view of a pinned investment research publication."""

from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse

from donghak_stock_vision.ai_model_routes import Principal
from donghak_stock_vision.api.investment_metrics import exposition
from donghak_stock_vision.data.investment_research import PUBLICATION_MAX_BYTES, PUBLICATION_VERSION
from donghak_stock_vision.direction_shadow_routes import (
    DirectionPublication,
    outcome_arrival_counts,
    research_read_guard,
)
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


def read_operations_publication(path: Path, pin: str) -> dict[str, Any]:
    value = pinned_document(path, pin, 256 * 1024)
    if (
        set(value) != {"version", "evidence_as_of", "research", "execution_authorized"}
        or value["version"] != "r24_supervised_followup_v1"
        or value["execution_authorized"] is not False
        or not isinstance(value["research"], dict)
        or value["research"].get("prospective_training_eligible") is not False
    ):
        raise ValueError("operations_publication_contract")
    return value


def _direction(reader: DirectionPublication) -> dict[str, Any]:
    try:
        r12 = reader.read_r12()
        forecasts = [p.r12Evidence for p in r12.predictions if p.r12Evidence is not None]
        r12_summary = dict(
            state="AVAILABLE",
            total=len(forecasts),
            counts=dict(Counter(p.status for p in forecasts)),
            outcomeArrivalCounts=outcome_arrival_counts(forecasts),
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
                "counts",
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
    operations: Callable[[], dict[str, Any]] | None = None,
    migration: Callable[[], dict[str, Any]] | None = None,
) -> APIRouter:
    routes = APIRouter()

    def market_data() -> Mapping[str, Any]:
        if diagnostics is None:
            return dict(state="NOT_CONFIGURED")
        try:
            return diagnostics()
        except (KeyError, TypeError, ValueError, OSError, HTTPException):
            return dict(state="UNAVAILABLE")

    def research_state() -> dict[str, Any] | None:
        if operations is None:
            return None
        try:
            return operations()
        except (KeyError, TypeError, ValueError, OSError):
            raise HTTPException(
                503, detail={"code": "operations_publication_unavailable"}
            ) from None

    @routes.get(PATH, dependencies=[Depends(research_read_guard(authorize))])
    def read() -> dict[str, Any]:
        try:
            study = publication()
        except (ValueError, OSError):
            raise HTTPException(
                503, detail={"code": "investment_publication_unavailable"}
            ) from None
        market = market_data()
        detail = {
            k: market[k]
            for k in (
                "lastPersistedTradingDate",
                "storedObservations",
                "missingTradingDates",
                "status",
                "schedulerEnabled",
                "lastSuccessfulCollectionAt",
                "consecutiveUnvalidatedCaptures",
                "lastCaptureAttempt",
                "providerContract",
            )
            if k in market
        }
        detail["state"] = market.get("state", "AVAILABLE")
        current = research_state()
        return (
            study
            | dict(operationalEvidence=_direction(direction), marketData=detail)
            | (dict(continuousResearch=current) if current is not None else {})
        )

    def file_comparison() -> dict[str, Any] | None:
        if migration is None:
            return None
        try:
            comparison = migration().get("file_comparison")
            return comparison if isinstance(comparison, dict) else None
        except (ValueError, OSError):
            return None

    @routes.get(
        "/api/v1/research/investment/metrics",
        dependencies=[Depends(research_read_guard(authorize))],
    )
    def metrics() -> PlainTextResponse:
        market = dict(market_data())
        current = research_state()
        return PlainTextResponse(
            exposition(
                market,
                _direction(direction),
                current["research"] if current else None,
                file_comparison(),
            ),
            media_type="text/plain; version=0.0.4",
        )

    return routes
