"""FastAPI transport for immutable research snapshots."""

import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware

from donghak_stock_vision.api.historical_portfolio_routes import portfolio_router
from donghak_stock_vision.api.historical_portfolios import PortfolioPublicationReader
from donghak_stock_vision.api.models import (
    BaselineBacktestSnapshot,
    CoverageSummary,
    EvidenceDetail,
    EvidenceLayerId,
    EvidenceLayerSummary,
    HealthPayload,
    ModelDetail,
    ModelDirection,
    ModelSummary,
    ProjectStatus,
    StockDetail,
    StockSummary,
)
from donghak_stock_vision.api.ohlcv import (
    OhlcvMarketReader,
    OhlcvSeries,
    OperationalCatalog,
    OperationalSnapshotSummary,
    PinnedOperationalReader,
)
from donghak_stock_vision.api.operations import (
    AlertsPayload,
    FreshnessPayload,
    OperationsReader,
    RunsPayload,
)
from donghak_stock_vision.api.screener import ScreenerSnapshot, published_screener
from donghak_stock_vision.api.security_metadata import (
    MetadataEnvelope,
    SecurityMetadataDetail,
    SecurityMetadataReader,
)
from donghak_stock_vision.api.service import ResearchAPIReader
from donghak_stock_vision.api.stock_analysis import (
    AnalysisPublicationReader,
    PublishedStockAnalysis,
)
from donghak_stock_vision.direction_shadow_routes import DirectionPublication
from donghak_stock_vision.direction_shadow_routes import router as direction_router
from donghak_stock_vision.storage.daily_research_public_models import (
    DailyResearchReaderError,
    DailyResearchSeries,
)
from donghak_stock_vision.storage.daily_research_reader import DailyResearchReader
from donghak_stock_vision.storage.krx_operations_diagnostics import summarize
from donghak_stock_vision.storage.research_lab_publication import (
    ResearchLabError,
    ResearchLabPublication,
)
from donghak_stock_vision.storage.research_studies import PinnedStudyReader, StudyReadError

if TYPE_CHECKING:
    from donghak_stock_vision.ai_model_routes import Principal
    from donghak_stock_vision.storage.ai_model_management import ModelManagement


def create_app(
    reader: ResearchAPIReader | None = None,
    ohlcv_reader: OhlcvMarketReader | None = None,
    operational_reader: PinnedOperationalReader | None = None,
    *,
    ai_management: "ModelManagement | None" = None,
    ai_authorize: "Callable[[str],Principal|None] | None" = None,
    analysis_reader: AnalysisPublicationReader | None = None,
    daily_research_reader: DailyResearchReader | None = None,
    operations_reader: OperationsReader | None = None,
    krx_diagnostics_reports: (
        Callable[[], tuple[Mapping[str, Any], Mapping[str, Any]]] | None
    ) = None,
    krx_diagnostics_guard: Callable[..., None] | None = None,
    daily_research_report: Callable[[], Mapping[str, Any]] | None = None,
    security_metadata_reader: SecurityMetadataReader | None = None,
    portfolio_reader: PortfolioPublicationReader | None = None,
    study_reader: PinnedStudyReader | None = None,
    direction_reader: DirectionPublication | None = None,
    direction_authorize: "Callable[[str],Principal|None] | None" = None,
    lab_reader: ResearchLabPublication | None = None,
    lab_authorize: "Callable[[str],Principal|None] | None" = None,
    supplemental_routes: APIRouter | None = None,
    allowed_origins: Sequence[str] = (
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ),
) -> FastAPI:
    if security_metadata_reader is not None:
        security_metadata_reader.validate_research_reader(reader)
    app = FastAPI(
        title="DonghakStockVision Research API",
        version="1.0.0",
        description="Read-only transport for reviewed research snapshots.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT"] if ai_management is not None else ["GET"],
        allow_headers=["Accept", "Content-Type", "Authorization"]
        if (
            ai_management is not None
            or direction_reader is not None
            or lab_authorize is not None
            or supplemental_routes is not None
        )
        else ["Accept", "Content-Type"],
    )

    if (ai_management is None) != (ai_authorize is None):
        raise ValueError("ai_authenticated_management_pair_required")
    if ai_management is not None and ai_authorize is not None:
        from donghak_stock_vision.ai_model_routes import model_router

        app.include_router(model_router(ai_management, ai_authorize))

    if (direction_reader is None) != (direction_authorize is None):
        raise ValueError("direction_authenticated_read_pair_required")
    if direction_reader is not None and direction_authorize is not None:
        app.include_router(direction_router(direction_reader, direction_authorize))

    if supplemental_routes is not None:
        app.include_router(supplemental_routes)

    visibility = lab_reader.visibility if lab_reader is not None else None
    if (visibility is None) != (lab_authorize is None):
        raise ValueError("research_lab_authenticated_read_pair_required")
    if visibility is not None and lab_authorize is not None:
        from donghak_stock_vision.research_lab_routes import router as lab_router

        app.include_router(lab_router(visibility, lab_authorize))

    def require_reader() -> ResearchAPIReader:
        if reader is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="research snapshot reader is not configured",
            )
        return reader

    @app.get("/api/v1/health", response_model=HealthPayload)
    def health() -> HealthPayload:
        return HealthPayload(status="ok", service="DonghakStockVision", mode="read_only")

    @app.get("/api/v1/project/status", response_model=ProjectStatus)
    def project_status(
        source: Annotated[ResearchAPIReader, Depends(require_reader)],
    ) -> ProjectStatus:
        return source.project_status()

    @app.get("/api/v1/research/coverage", response_model=CoverageSummary)
    def coverage(
        source: Annotated[ResearchAPIReader, Depends(require_reader)],
    ) -> CoverageSummary:
        return source.coverage_summary()

    @app.get("/api/v1/models", response_model=list[ModelSummary])
    def models(
        source: Annotated[ResearchAPIReader, Depends(require_reader)],
    ) -> tuple[ModelSummary, ...]:
        return source.model_summaries()

    @app.get("/api/v1/models/{direction}", response_model=ModelDetail)
    def model_detail(
        direction: ModelDirection,
        source: Annotated[ResearchAPIReader, Depends(require_reader)],
    ) -> ModelDetail:
        model = source.model_detail(direction)
        if model is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="model not found")
        return model

    @app.get("/api/v1/evidence", response_model=list[EvidenceLayerSummary])
    def evidence(
        source: Annotated[ResearchAPIReader, Depends(require_reader)],
    ) -> tuple[EvidenceLayerSummary, ...]:
        return source.evidence_layers()

    @app.get("/api/v1/evidence/{layer}", response_model=EvidenceDetail)
    def evidence_detail(
        layer: EvidenceLayerId,
        source: Annotated[ResearchAPIReader, Depends(require_reader)],
    ) -> EvidenceDetail:
        item = source.evidence_detail(layer)
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="evidence layer not found",
            )
        return item

    @app.get("/api/v1/backtests/baseline", response_model=BaselineBacktestSnapshot)
    def baseline(
        source: Annotated[ResearchAPIReader, Depends(require_reader)],
    ) -> BaselineBacktestSnapshot:
        return source.baseline_backtest()

    @app.get("/api/v1/stocks", response_model=list[StockSummary])
    def stocks(
        source: Annotated[ResearchAPIReader, Depends(require_reader)],
    ) -> tuple[StockSummary, ...]:
        return source.stocks()

    def require_metadata() -> SecurityMetadataReader:
        if security_metadata_reader is None:
            raise HTTPException(status_code=503, detail="security metadata is not configured")
        return security_metadata_reader

    @app.get("/api/v1/security-metadata", response_model=MetadataEnvelope)
    def security_metadata(
        source: Annotated[SecurityMetadataReader, Depends(require_metadata)],
    ) -> MetadataEnvelope:
        return source.envelope

    @app.get("/api/v1/security-metadata/{ticker}", response_model=SecurityMetadataDetail)
    def security_metadata_detail(
        ticker: Annotated[str, Path(pattern=r"^[0-9A-Z]{6}$")],
        source: Annotated[SecurityMetadataReader, Depends(require_metadata)],
    ) -> SecurityMetadataDetail:
        item = source.detail(ticker)
        if item is None:
            raise HTTPException(status_code=404, detail="security metadata not found")
        return item

    @app.get("/api/v1/analysis/screener", response_model=ScreenerSnapshot)
    def screener() -> ScreenerSnapshot:
        if analysis_reader is None:
            raise HTTPException(
                status_code=503,
                detail="reviewed analysis publication not configured",
            )
        return published_screener(analysis_reader, reader)

    @app.get("/api/v1/stocks/{ticker}/ohlcv", response_model=OhlcvSeries)
    def ohlcv(ticker: Annotated[str, Path(pattern=r"^[0-9A-Z]{6}$")]) -> OhlcvSeries:
        if ohlcv_reader is None:
            raise HTTPException(status_code=503, detail="verified market reader is not configured")
        series = ohlcv_reader.series(ticker)
        if series is None:
            raise HTTPException(status_code=404, detail="stock bars not found")
        return series

    @app.get("/api/v1/operational/summary", response_model=OperationalSnapshotSummary)
    def operational_summary() -> OperationalSnapshotSummary:
        if operational_reader is None:
            raise HTTPException(
                status_code=503, detail="pinned operational snapshot not configured"
            )
        return operational_reader.summary()

    @app.get("/api/v1/operational/stocks", response_model=OperationalCatalog)
    def operational_stocks(
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> OperationalCatalog:
        if operational_reader is None:
            raise HTTPException(
                status_code=503, detail="pinned operational snapshot not configured"
            )
        return operational_reader.catalog(offset, limit)

    @app.get("/api/v1/operational/stocks/{ticker}/ohlcv", response_model=OhlcvSeries)
    def operational_ohlcv(ticker: Annotated[str, Path(pattern=r"^[0-9A-Z]{6}$")]) -> OhlcvSeries:
        if operational_reader is None:
            raise HTTPException(
                status_code=503, detail="pinned operational snapshot not configured"
            )
        series = operational_reader.series(ticker)
        if series is None:
            raise HTTPException(status_code=404, detail="operational stock bars not found")
        return series

    @app.get("/api/v1/stocks/{ticker}/research-analysis", response_model=DailyResearchSeries)
    def stock_research_analysis(
        ticker: Annotated[str, Path(pattern=r"^[0-9A-Z]{6}$")],
        trading_date: Annotated[date | None, Query(alias="tradingDate")] = None,
        start: Annotated[date | None, Query(alias="fromDate")] = None,
        end: Annotated[date | None, Query(alias="toDate")] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ) -> DailyResearchSeries:
        if daily_research_reader is None:
            raise HTTPException(status_code=503, detail="daily research snapshot not configured")
        try:
            return daily_research_reader.series(
                ticker,
                trading_date=trading_date,
                start=start,
                end=end,
                limit=limit,
                offset=offset,
            )
        except DailyResearchReaderError as error:
            raise HTTPException(status_code=400, detail=str(error)) from None

    @app.get("/api/v1/stocks/{ticker}/analysis", response_model=PublishedStockAnalysis)
    def stock_analysis(
        ticker: Annotated[str, Path(pattern=r"^[0-9A-Z]{6}$")],
    ) -> PublishedStockAnalysis:
        if analysis_reader is None:
            raise HTTPException(
                status_code=503,
                detail="reviewed analysis publication not configured",
            )
        return analysis_reader.series(ticker)

    @app.get("/api/v1/stocks/{ticker}", response_model=StockDetail)
    def stock_detail(
        ticker: Annotated[str, Path(pattern=r"^[0-9A-Z]{6}$")],
        source: Annotated[ResearchAPIReader, Depends(require_reader)],
    ) -> StockDetail:
        stock = source.stock_detail(ticker)
        if stock is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="stock not found")
        return stock

    operations = operations_reader or OperationsReader(research=reader, market=ohlcv_reader)

    @app.get(
        "/api/v1/operations/krx-scheduler/diagnostics",
        dependencies=[Depends(krx_diagnostics_guard)] if krx_diagnostics_guard else [],
    )
    def krx_scheduler_diagnostics() -> dict[str, Any]:
        """Expose only explicitly supplied read-only scheduler diagnostic reports."""
        if krx_diagnostics_reports is None:
            raise HTTPException(status_code=503, detail="KRX diagnostics not configured")
        try:
            backlog_report, preflight_report = krx_diagnostics_reports()
            return summarize(
                backlog_report,
                preflight_report,
                daily_research_report() if daily_research_report is not None else None,
            )
        except (ValueError, OSError, KeyError, TypeError):
            raise HTTPException(status_code=503, detail="KRX diagnostics unavailable") from None

    @app.get("/api/v1/operations/runs", response_model=RunsPayload)
    def operation_runs(
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> RunsPayload:
        return operations.runs(offset, limit)

    @app.get("/api/v1/operations/freshness", response_model=FreshnessPayload)
    def operation_freshness() -> FreshnessPayload:
        return operations.freshness()

    @app.get("/api/v1/operations/alerts", response_model=AlertsPayload)
    def operation_alerts(
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> AlertsPayload:
        return operations.alerts(offset, limit)

    def require_study_reader(request: Request) -> PinnedStudyReader:
        if study_reader is None:
            raise HTTPException(503, detail={"code": "study_snapshot_not_configured"})
        origin = request.headers.get("origin")
        try:
            origin_host = urlsplit(origin).hostname if origin is not None else None
        except ValueError:
            raise HTTPException(403, detail={"code": "local_research_access_required"}) from None
        if (
            request.client is None
            or request.client.host not in {"127.0.0.1", "::1"}
            or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or (origin is not None and origin_host not in {"localhost", "127.0.0.1", "::1"})
        ):
            raise HTTPException(403, detail={"code": "local_research_access_required"})
        if len(request.scope.get("path", "")) + len(request.scope.get("query_string", b"")) > 4096:
            raise HTTPException(413, detail={"code": "oversized_request"})
        return study_reader

    StudySource = Annotated[PinnedStudyReader, Depends(require_study_reader)]

    def study_lookup(callback: Callable[..., dict[str, Any] | None], *args: Any) -> dict[str, Any]:
        try:
            result = callback(*args)
            if result is None:
                raise HTTPException(404, detail={"code": "experiment_not_found"})
            return result
        except StudyReadError as error:
            if str(error) in {"study_not_found", "invalid_study_id"}:
                raise HTTPException(404, detail={"code": "study_not_found"}) from None
            raise HTTPException(503, detail={"code": "study_evidence_unavailable"}) from None

    @app.get("/api/v1/research/studies")
    def research_studies(source: StudySource) -> dict[str, Any]:
        return study_lookup(source.collection)

    @app.get("/api/v1/research/studies/{study_id}/experiments")
    def research_experiments(
        study_id: str,
        source: StudySource,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", study_id):
            raise HTTPException(404, detail={"code": "study_not_found"})
        return study_lookup(source.experiments, study_id, offset, limit)

    @app.get("/api/v1/research/studies/{study_id}/experiments/{experiment_id}")
    def research_experiment(
        study_id: str, experiment_id: str, source: StudySource
    ) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", study_id):
            raise HTTPException(404, detail={"code": "study_not_found"})
        if not re.fullmatch(r"[a-f0-9]{64}", experiment_id):
            raise HTTPException(404, detail={"code": "experiment_not_found"})
        return study_lookup(source.experiment, study_id, experiment_id)

    def require_lab_reader(request: Request) -> ResearchLabPublication:
        if lab_reader is None:
            raise HTTPException(503, detail={"code": "research_lab_unavailable"})
        origin = request.headers.get("origin")
        try:
            origin_host = urlsplit(origin).hostname if origin is not None else None
        except ValueError:
            raise HTTPException(403, detail={"code": "local_research_access_required"}) from None
        if (
            request.client is None
            or request.client.host not in {"127.0.0.1", "::1"}
            or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or (origin is not None and origin_host not in {"localhost", "127.0.0.1", "::1"})
        ):
            raise HTTPException(403, detail={"code": "local_research_access_required"})
        if len(request.scope.get("path", "")) + len(request.scope.get("query_string", b"")) > 4096:
            raise HTTPException(413, detail={"code": "oversized_request"})
        return lab_reader

    LabSource = Annotated[ResearchLabPublication, Depends(require_lab_reader)]

    def lab_lookup(callback: Callable[..., dict[str, Any] | None], *args: Any) -> dict[str, Any]:
        try:
            result = callback(*args)
            if result is None:
                raise HTTPException(404, detail={"code": "research_lab_item_not_found"})
            return result
        except ResearchLabError:
            raise HTTPException(503, detail={"code": "research_lab_evidence_unavailable"}) from None

    @app.get("/api/v1/research/lab/studies")
    def lab_studies(
        source: LabSource,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        return lab_lookup(source.catalog, offset, limit)

    @app.get("/api/v1/research/lab/studies/{study_id}")
    def lab_study(study_id: str, source: LabSource) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", study_id):
            raise HTTPException(404, detail={"code": "research_lab_item_not_found"})
        return lab_lookup(source.study, study_id)

    @app.get("/api/v1/research/lab/studies/{study_id}/experiments")
    def lab_experiments(
        study_id: str,
        source: LabSource,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", study_id):
            raise HTTPException(404, detail={"code": "research_lab_item_not_found"})
        return lab_lookup(source.experiment_catalog, study_id, offset, limit)

    @app.get("/api/v1/research/lab/studies/{study_id}/experiments/{experiment_id}")
    def lab_experiment(study_id: str, experiment_id: str, source: LabSource) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", study_id) or not re.fullmatch(
            r"[a-f0-9]{64}", experiment_id
        ):
            raise HTTPException(404, detail={"code": "research_lab_item_not_found"})
        return lab_lookup(source.experiment, study_id, experiment_id)

    @app.get("/api/v1/research/lab/studies/{study_id}/memory")
    def lab_memory(study_id: str, source: LabSource) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", study_id):
            raise HTTPException(404, detail={"code": "research_lab_item_not_found"})
        return lab_lookup(source.memory, study_id)

    @app.get("/api/v1/research/lab/reports")
    def lab_reports(
        source: LabSource,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        return lab_lookup(source.report_catalog, offset, limit)

    @app.get("/api/v1/research/lab/reports/{report_id}")
    def lab_report(report_id: str, source: LabSource) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{64}", report_id):
            raise HTTPException(404, detail={"code": "research_lab_item_not_found"})
        return lab_lookup(source.report, report_id)

    @app.get("/api/v1/research/lab/comparisons")
    def lab_comparisons(source: LabSource) -> dict[str, Any]:
        return lab_lookup(source.comparisons)

    app.include_router(portfolio_router(portfolio_reader))
    return app
