"""CLI entry point for the read-only research API."""

import argparse
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="dsv-api")
    result.add_argument(
        "--snapshot",
        type=Path,
        help="validated research API snapshot JSON; defaults to DSV_API_SNAPSHOT_PATH",
    )
    result.add_argument(
        "--market-db", type=Path, help="optional immutable market database for OHLCV"
    )
    result.add_argument("--market-db-sha256", help="approved market database SHA-256")
    result.add_argument(
        "--operational-snapshot", type=Path, help="offline operational .snapshot.sqlite3 copy"
    )
    result.add_argument("--operational-snapshot-sha256", help="approved offline copy SHA-256")
    result.add_argument(
        "--operational-only",
        action="store_true",
        help="serve pinned operational routes without a research snapshot",
    )
    result.add_argument("--security-metadata", type=Path, help="optional display metadata envelope")
    result.add_argument(
        "--security-metadata-fingerprint", help="expected metadata artifact fingerprint"
    )
    result.add_argument("--metadata-evidence-root", type=Path, default=Path("."))
    result.add_argument(
        "--analysis-publication", type=Path, help="reviewed per-security analysis JSON"
    )
    result.add_argument(
        "--daily-research-snapshot",
        type=Path,
        help="quiescent daily AnalysisStore snapshot; read-only research view",
    )
    result.add_argument(
        "--daily-research-snapshot-sha256", help="independently retained snapshot SHA"
    )
    result.add_argument(
        "--operations-root", type=Path, help="optional read-only DART evidence root"
    )
    result.add_argument(
        "--dart-acquisition-freshness-seconds",
        type=int,
        help="optional acquisition-age policy, not publication freshness",
    )
    result.add_argument("--portfolio-publications", type=Path, help="private publication root")
    result.add_argument("--portfolio-index-sha256", help="operator-approved publication index SHA")
    result.add_argument("--study-snapshot", type=Path, help="approved private study SQLite copy")
    result.add_argument("--study-snapshot-sha256", help="approved study copy digest")
    result.add_argument("--study-id", help="content-addressed immutable study plan ID")
    result.add_argument(
        "--research-lab-root", type=Path, help="approved six-study publication directory"
    )
    result.add_argument("--research-lab-index-sha256", help="independently approved index SHA-256")
    result.add_argument(
        "--research-lab-read-token-env", help="approved R7 reader token environment variable"
    )
    result.add_argument("--investment-publication", type=Path)
    result.add_argument("--investment-publication-sha256")
    result.add_argument("--continuous-operations-publication", type=Path)
    result.add_argument("--continuous-operations-publication-sha256")
    result.add_argument("--direction-publication", type=Path)
    result.add_argument("--direction-publication-sha256")
    result.add_argument(
        "--r12-publication-root", type=Path, help="private R12 journal publication directory"
    )
    result.add_argument("--direction-read-token-env")
    result.add_argument("--challenger-publication", type=Path)
    result.add_argument("--challenger-publication-sha256")
    result.add_argument("--challenger-publication-root", type=Path)
    result.add_argument("--challenger-registration-id")
    result.add_argument("--krx-diagnostics-config", type=Path)
    result.add_argument("--krx-diagnostics-config-pin")
    result.add_argument("--supplemental-market-root", type=Path)
    result.add_argument("--supplemental-krx-root", type=Path)
    result.add_argument("--supplemental-read-token-env")
    result.add_argument("--provider-migration-publication", type=Path)
    result.add_argument("--provider-migration-publication-sha256")
    result.add_argument("--direction-only", action="store_true")
    result.add_argument("--ai-management-root", type=Path)
    result.add_argument("--ai-model-config", type=Path)
    result.add_argument("--ai-model-config-sha256")
    result.add_argument("--ai-management-only", action="store_true")
    result.add_argument("--host", default="127.0.0.1")
    result.add_argument("--port", type=int, default=8000)
    return result


def main(argv: list[str] | None = None) -> None:
    load_dotenv()
    args = parser().parse_args(argv)
    supplemental_routes = None
    migration_reader: Callable[[], dict[str, Any]] | None = None
    if bool(args.provider_migration_publication) != bool(
        args.provider_migration_publication_sha256
    ):
        parser().error("provider migration publication and SHA are required together")
    if any(
        (
            args.supplemental_market_root,
            args.supplemental_krx_root,
            args.supplemental_read_token_env,
            args.provider_migration_publication,
        )
    ):
        if (
            not args.supplemental_market_root
            or not args.supplemental_read_token_env
            or args.host not in ("127.0.0.1", "::1")
        ):
            parser().error(
                "supplemental market data requires a private root, token env and loopback"
            )
        from donghak_stock_vision.ai_model_routes import Principal, ScopedBearerAuthority
        from donghak_stock_vision.api.supplemental_market_routes import (
            read_migration_publication,
        )
        from donghak_stock_vision.api.supplemental_market_routes import (
            router as supplemental_router,
        )

        try:
            supplemental_authorize = ScopedBearerAuthority(
                [
                    (
                        os.environ.get(args.supplemental_read_token_env, ""),
                        Principal("market-reader", frozenset({"research:read"})),
                    )
                ],
            )
            migration = None
            if args.provider_migration_publication is not None:
                migration = (
                    args.provider_migration_publication,
                    args.provider_migration_publication_sha256,
                )
                from functools import partial

                migration_reader = partial(read_migration_publication, *migration)
                migration_reader()
            supplemental_routes = supplemental_router(
                args.supplemental_market_root,
                supplemental_authorize,
                args.supplemental_krx_root,
                migration,
            )
        except (OSError, ValueError):
            raise SystemExit("supplemental approved credential unavailable") from None

    direction_reader = None
    direction_authorize = None
    if any(
        (
            args.direction_publication,
            args.direction_publication_sha256,
            args.direction_read_token_env,
            args.r12_publication_root,
            args.challenger_publication,
            args.challenger_publication_sha256,
            args.challenger_publication_root,
            args.challenger_registration_id,
            args.direction_only,
        )
    ):
        if not all(
            (
                args.direction_publication,
                args.direction_publication_sha256,
                args.direction_read_token_env,
            )
        ) or args.host not in ("127.0.0.1", "::1"):
            parser().error(
                "direction evidence requires pinned publication, approved token env and loopback"
            )
        from donghak_stock_vision.ai_model_routes import Principal, ScopedBearerAuthority
        from donghak_stock_vision.direction_shadow_routes import DirectionPublication

        try:
            direction_reader = DirectionPublication(
                args.direction_publication,
                args.direction_publication_sha256,
                r12_root=args.r12_publication_root,
                challenger_path=args.challenger_publication,
                challenger_sha=args.challenger_publication_sha256,
                challenger_root=args.challenger_publication_root,
                challenger_registration=args.challenger_registration_id,
            )
            direction_authorize = ScopedBearerAuthority(
                [
                    (
                        os.environ.get(args.direction_read_token_env, ""),
                        Principal("research-reader", frozenset({"research:read"})),
                    )
                ]
            )
        except (ValueError, OSError):
            raise SystemExit("direction publication or approved credential unavailable") from None
    investment_publication = None
    if args.investment_publication is not None or args.investment_publication_sha256 is not None:
        if not all(
            (args.investment_publication, args.investment_publication_sha256, direction_authorize)
        ):
            parser().error(
                "investment evidence requires a pinned publication and direction read access"
            )
        from functools import partial

        from donghak_stock_vision.api.investment_research_routes import read_publication

        investment_publication = partial(
            read_publication, args.investment_publication, args.investment_publication_sha256
        )
        try:
            investment_publication()
        except (ValueError, OSError):
            raise SystemExit("investment research publication unavailable") from None
    operations_publication = None
    if (
        args.continuous_operations_publication is not None
        or args.continuous_operations_publication_sha256 is not None
    ):
        if not all(
            (
                args.continuous_operations_publication,
                args.continuous_operations_publication_sha256,
                investment_publication,
            )
        ):
            parser().error(
                "continuous operations requires both pins and authenticated investment API"
            )
        from functools import partial

        from donghak_stock_vision.api.investment_research_routes import read_operations_publication

        operations_publication = partial(
            read_operations_publication,
            args.continuous_operations_publication,
            args.continuous_operations_publication_sha256,
        )
        try:
            operations_publication()
        except (OSError, ValueError):
            raise SystemExit("continuous operations publication unavailable") from None
    krx_diagnostics_reports = None
    krx_diagnostics_guard = None
    if args.krx_diagnostics_config is not None or args.krx_diagnostics_config_pin is not None:
        if not all(
            (args.krx_diagnostics_config, args.krx_diagnostics_config_pin, direction_authorize)
        ):
            parser().error(
                "KRX diagnostics require pinned scheduler configuration and local read token"
            )
        from donghak_stock_vision.direction_shadow_routes import research_read_guard
        from donghak_stock_vision.storage.krx_backlog import backlog
        from donghak_stock_vision.storage.krx_readiness import preflight
        from donghak_stock_vision.storage.krx_scheduler import load_config

        config = load_config(args.krx_diagnostics_config, args.krx_diagnostics_config_pin)
        assert direction_authorize is not None
        krx_diagnostics_guard = research_read_guard(direction_authorize)

        def scheduler_reports() -> tuple[dict[str, Any], dict[str, Any]]:
            at = datetime.now(UTC)
            return (
                backlog(config, at, capture_history=True).to_dict(),
                preflight(config, at, args.krx_diagnostics_config).to_dict(),
            )

        krx_diagnostics_reports = scheduler_reports
    snapshot_path = args.snapshot
    if snapshot_path is None and not args.direction_only:
        configured = os.getenv("DSV_API_SNAPSHOT_PATH", "").strip()
        snapshot_path = Path(configured) if configured else None
    if args.direction_only and any(
        (
            snapshot_path,
            args.operational_only,
            args.ai_management_only,
            args.study_snapshot,
            args.research_lab_root,
        )
    ):
        parser().error("direction-only forbids other research sources")
    if args.operational_only and any(
        (
            args.study_snapshot,
            args.study_snapshot_sha256,
            args.study_id,
            args.research_lab_root,
            args.research_lab_index_sha256,
        )
    ):
        parser().error("operational-only forbids study snapshots")
    if args.operational_only and any(
        (
            args.ai_management_root,
            args.ai_model_config,
            args.ai_model_config_sha256,
            args.ai_management_only,
        )
    ):
        parser().error("operational-only forbids model management")
    if args.ai_management_only and (snapshot_path is not None or args.research_lab_root):
        parser().error("AI-management-only forbids research snapshots and publications")
    if args.operational_only:
        if snapshot_path is not None:
            parser().error("--operational-only cannot use a research snapshot")
        if not args.operational_snapshot or not args.operational_snapshot_sha256:
            parser().error("--operational-only requires a pinned operational snapshot")
        if any(
            (
                args.market_db,
                args.market_db_sha256,
                args.analysis_publication,
                args.daily_research_snapshot,
                args.daily_research_snapshot_sha256,
                args.security_metadata,
                args.security_metadata_fingerprint,
                args.portfolio_publications,
                args.portfolio_index_sha256,
                args.operations_root,
                args.dart_acquisition_freshness_seconds,
            )
        ):
            parser().error("--operational-only forbids research and publication inputs")
    elif (
        snapshot_path is None
        and not args.ai_management_only
        and not args.direction_only
        and not args.study_snapshot
        and not args.research_lab_root
        and supplemental_routes is None
    ):
        parser().error("a research snapshot or approved research lab index is required")

    try:
        import uvicorn

        from donghak_stock_vision.api.app import create_app
        from donghak_stock_vision.api.snapshot import SnapshotReader
    except ImportError as error:
        raise SystemExit(
            "API dependencies are not installed; install donghak-stock-vision[api]"
        ) from error

    if bool(args.market_db) != bool(args.market_db_sha256):
        parser().error("--market-db and --market-db-sha256 must be specified together")
    if bool(args.operational_snapshot) != bool(args.operational_snapshot_sha256):
        parser().error(
            "--operational-snapshot and --operational-snapshot-sha256 must be supplied together"
        )
    if bool(args.security_metadata) != bool(args.security_metadata_fingerprint):
        parser().error(
            "--security-metadata and --security-metadata-fingerprint must be specified together"
        )
    if bool(args.daily_research_snapshot) != bool(args.daily_research_snapshot_sha256):
        parser().error(
            "--daily-research-snapshot and --daily-research-snapshot-sha256 are required together"
        )
    daily_research_reader = None
    if args.daily_research_snapshot:
        if args.host not in {"127.0.0.1", "::1"}:
            parser().error("daily research snapshots require a loopback bind")
        from donghak_stock_vision.api.daily_research import (
            DailyResearchReader,
            DailyResearchReaderError,
        )

        try:
            daily_research_reader = DailyResearchReader(
                args.daily_research_snapshot,
                expected_sha256=args.daily_research_snapshot_sha256,
            )
        except DailyResearchReaderError:
            raise SystemExit("daily research snapshot unavailable or invalid") from None
    if any((args.study_snapshot, args.study_snapshot_sha256, args.study_id)) and not all(
        (args.study_snapshot, args.study_snapshot_sha256, args.study_id)
    ):
        parser().error("study snapshot, SHA-256 and study ID must be supplied together")
    study_reader = None
    if args.study_snapshot is not None:
        if args.host not in {"127.0.0.1", "::1"}:
            parser().error("study evidence requires a loopback bind")
        from donghak_stock_vision.storage.research_studies import PinnedStudyReader, StudyReadError

        try:
            study_reader = PinnedStudyReader(
                args.study_snapshot, args.study_snapshot_sha256, args.study_id
            )
        except (StudyReadError, OSError):
            raise SystemExit("study snapshot unavailable or not approved") from None
    if bool(args.research_lab_root) != bool(args.research_lab_index_sha256):
        parser().error("research lab root and independently approved SHA are required together")
    lab_reader = None
    lab_authorize = None
    if args.research_lab_read_token_env and not args.research_lab_root:
        parser().error("research lab credential requires a publication")
    if args.research_lab_root is not None:
        if args.host not in {"127.0.0.1", "::1"}:
            parser().error("research lab requires a loopback bind")
        from donghak_stock_vision.storage.research_lab_publication import (
            ResearchLabError,
            ResearchLabPublication,
        )
        from donghak_stock_vision.storage.research_studies import StudyReadError

        try:
            lab_reader = ResearchLabPublication(
                args.research_lab_root, args.research_lab_index_sha256
            )
        except (ResearchLabError, StudyReadError, OSError, KeyError, ValueError, TypeError):
            raise SystemExit("research lab publication unavailable or invalid") from None
        if lab_reader.visibility is not None:
            if not args.research_lab_read_token_env:
                parser().error(
                    "R7 research lab requires an approved read token environment variable"
                )
            from donghak_stock_vision.ai_model_routes import Principal, ScopedBearerAuthority

            try:
                lab_authorize = ScopedBearerAuthority(
                    [
                        (
                            os.environ.get(args.research_lab_read_token_env, ""),
                            Principal("research-reader", frozenset({"research:read"})),
                        )
                    ]
                )
            except ValueError:
                raise SystemExit("research lab approved credential unavailable") from None
        elif args.research_lab_read_token_env:
            parser().error("the research lab credential requires an R7 publication")
    portfolio_reader = None
    if bool(args.portfolio_publications) != bool(args.portfolio_index_sha256):
        parser().error(
            "--portfolio-publications and --portfolio-index-sha256 are required together"
        )
    if args.portfolio_publications:
        if args.host not in {"127.0.0.1", "::1"}:
            parser().error("portfolio publications require a loopback bind")
        from donghak_stock_vision.api.historical_portfolios import (
            PortfolioPublicationReader,
            PublicationError,
        )

        try:
            portfolio_reader = PortfolioPublicationReader(
                args.portfolio_publications, args.portfolio_index_sha256
            )
        except PublicationError as error:
            raise SystemExit(
                f"portfolio publication startup blocked: {error.code}; "
                "review the offline publication output and run dsv-portfolio-publication diagnose"
            ) from None
    ohlcv_reader = None
    if args.market_db:
        from donghak_stock_vision.api.ohlcv import OhlcvMarketReader

        ohlcv_reader = OhlcvMarketReader(args.market_db, expected_sha256=args.market_db_sha256)
    operational_reader = None
    if args.operational_snapshot:
        if args.host not in {"127.0.0.1", "::1"}:
            parser().error("operational snapshots require loopback bind")
        from donghak_stock_vision.api.ohlcv import PinnedOperationalReader

        operational_reader = PinnedOperationalReader(
            args.operational_snapshot, expected_sha256=args.operational_snapshot_sha256
        )
    analysis_reader = None
    if args.analysis_publication:
        from donghak_stock_vision.api.stock_analysis import AnalysisPublicationReader

        analysis_reader = AnalysisPublicationReader.from_path(args.analysis_publication)
    from donghak_stock_vision.api.snapshot import SnapshotValidationError

    if snapshot_path is None:
        reader = None
    else:
        try:
            reader = SnapshotReader.from_path(snapshot_path)
        except SnapshotValidationError:
            raise SystemExit(
                "research snapshot unavailable or invalid; supply a validated --snapshot"
            ) from None
    metadata_reader = None
    if args.security_metadata:
        from donghak_stock_vision.api.security_metadata import SecurityMetadataReader
        from donghak_stock_vision.api.snapshot import ResearchAPISnapshot

        metadata_reader = SecurityMetadataReader.from_path(
            args.security_metadata,
            expected_fingerprint=args.security_metadata_fingerprint,
            root=args.metadata_evidence_root,
            research=ResearchAPISnapshot.model_validate_json(
                snapshot_path.read_text(encoding="utf-8")
            ),
        )
    from donghak_stock_vision.api.operations import OperationsReader

    ai_management = None
    ai_authorize = None
    if any(
        (
            args.ai_management_root,
            args.ai_model_config,
            args.ai_model_config_sha256,
            args.ai_management_only,
        )
    ):
        if not all((args.ai_management_root, args.ai_model_config, args.ai_model_config_sha256)):
            parser().error("AI management requires root and pinned private server configuration")
        from donghak_stock_vision.ai_model_routes import Principal, ScopedBearerAuthority
        from donghak_stock_vision.storage.ai_management_config import load_management

        ai_management, entries = load_management(
            args.ai_management_root, args.ai_model_config, args.ai_model_config_sha256
        )
        ai_authorize = ScopedBearerAuthority(
            [(e["secret"], Principal(e["subject"], frozenset(e["scopes"]))) for e in entries]
        )
    if investment_publication is not None:
        from donghak_stock_vision.api.investment_research_routes import router as investment_router
        from donghak_stock_vision.storage.krx_operations_diagnostics import summarize

        assert direction_reader is not None and direction_authorize is not None
        diagnostics_reports = krx_diagnostics_reports

        def investment_diagnostics() -> dict[str, Any]:
            assert diagnostics_reports is not None
            backlog, preflight = diagnostics_reports()
            return summarize(backlog, preflight)

        investment_routes = investment_router(
            investment_publication,
            direction_reader,
            direction_authorize,
            investment_diagnostics if diagnostics_reports is not None else None,
            operations_publication,
            migration_reader,
        )
        if supplemental_routes is None:
            supplemental_routes = investment_routes
        else:
            from fastapi import APIRouter

            included = APIRouter()
            included.include_router(supplemental_routes)
            included.include_router(investment_routes)
            supplemental_routes = included
    app = create_app(
        reader,
        ai_management=ai_management,
        ai_authorize=ai_authorize,
        portfolio_reader=portfolio_reader,
        study_reader=study_reader,
        direction_reader=direction_reader,
        direction_authorize=direction_authorize,
        krx_diagnostics_reports=krx_diagnostics_reports,
        krx_diagnostics_guard=krx_diagnostics_guard,
        supplemental_routes=supplemental_routes,
        lab_reader=lab_reader,
        lab_authorize=lab_authorize,
        ohlcv_reader=ohlcv_reader,
        operational_reader=operational_reader,
        analysis_reader=analysis_reader,
        daily_research_reader=daily_research_reader,
        security_metadata_reader=metadata_reader,
        operations_reader=OperationsReader(
            args.operations_root,
            reader,
            acquisition_threshold_seconds=args.dart_acquisition_freshness_seconds,
            market=ohlcv_reader,
        ),
    )
    if (
        direction_reader is not None
        or supplemental_routes is not None
        or portfolio_reader is not None
        or study_reader is not None
        or lab_reader is not None
        or daily_research_reader is not None
        or ai_management is not None
    ):
        uvicorn.run(app, host=args.host, port=args.port, proxy_headers=False)
    else:
        uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
