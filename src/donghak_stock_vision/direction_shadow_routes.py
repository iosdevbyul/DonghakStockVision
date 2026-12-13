"""Approved sanitized publication; authenticated clients never open a journal."""

import hashlib
import json
import re
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi import Path as PathParam
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, model_validator

from donghak_stock_vision.ai_model_routes import Principal

Id = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Mode = Literal["research_forward_candidate", "historical_replay"]
Quality = Literal["local_provider_capture", "offline_fixture"]
Horizon = Literal[1, 5, 20]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Matrix(Strict):
    tn: int
    fp: int
    fn: int
    tp: int


class Metrics(Strict):
    n: int
    positive: int
    negative: int
    accuracy: float | None
    balanced_accuracy: float | None
    precision: float | None
    recall: float | None
    f1: float | None
    roc_auc: float | None
    pr_auc_ap: float | None
    brier_score: float | None
    confusion_matrix: Matrix


class RetainedEvidence(Strict):
    baseTradingDate: str
    outcomeTradingDate: str
    baseClose: Annotated[int, Field(gt=0)] | None
    targetClose: Annotated[int, Field(gt=0)] | None
    actualReturn: float | None
    correct: bool | None
    momentumScore: Annotated[float, Field(ge=0, le=1)]
    outcomeReason: (
        Literal[
            "incomplete_sources_or_time_guard",
            "neutral_cost_band",
            "verified_original_outcome",
            "nontrading_outcome_session",
        ]
        | None
    )
    independentlyQualified: Literal[False]


ForecastStatus = Literal["PENDING", "MATURED", "EVALUATED", "DATA_UNAVAILABLE", "INELIGIBLE"]
Probability = Annotated[float, Field(ge=0, le=1)]


class ForecastBaselines(Strict):
    training_prior: Probability
    momentum: Probability
    mean_reversion: Probability


class OutcomeArrival(Strict):
    matureAt: str
    firstCompleteObservedAt: str
    resultPriceObservedAt: str
    priceProviders: Annotated[list[str], Field(min_length=1, max_length=6)]
    arrivedAfterMaturity: bool
    realizedReturn: float | None


class R12Evidence(Strict):
    regimes: Annotated[
        list[
            Literal[
                "up_trend",
                "down_trend",
                "sideways",
                "high_volatility",
                "low_volatility",
                "normal_volatility",
                "volume_surge",
                "normal_volume",
            ]
        ],
        Field(min_length=3, max_length=3),
    ]
    forecastHash: Id
    featureDigest: Id
    inputSourcePin: Id
    trainingSourcePin: Id
    dataAvailableAt: str
    latestObservedClose: Annotated[int, Field(gt=0)]
    entryReferenceDate: str
    entryCutoff: str
    targetDate: str
    status: ForecastStatus
    actualReceiptPin: Id | None
    evaluatedAt: str | None
    evaluationId: Id | None
    probabilitySemantics: Literal["uncalibrated_up_score_conditioned_on_non_neutral_outcome"]
    downProbability: Probability
    neutralProbability: None
    expectedReturn: None
    expectedPrice: None
    returnInterval: None
    returnPredictionError: None
    absoluteError: None
    neutralOutcome: bool | None
    baselineVersion: Literal["r12_baselines_v1"]
    squaredProbabilityError: Probability | None
    baselineScores: ForecastBaselines
    outcomeArrival: OutcomeArrival | None = None


def outcome_arrival_counts(evidence: list[R12Evidence]) -> dict[str, int]:
    complete = [e.outcomeArrival for e in evidence if e.outcomeArrival is not None]
    return dict(
        withVerifiedArrival=len(complete),
        arrivedAfterMaturity=sum(a.arrivedAfterMaturity for a in complete),
        awaitingVerifiedResult=sum(e.status == "DATA_UNAVAILABLE" for e in evidence),
    )


class Prediction(Strict):
    predictionId: Id
    inputCohort: Annotated[int, Field(ge=0, le=1000)]
    modelId: Id
    modelSha256: Id
    predictionType: Literal["future_close_direction", "conditional_reversal_event"]
    horizon: Horizon
    ticker: Annotated[str, Field(pattern=r"^\d{6}$")]
    inputTradingDate: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    targetTradingDate: Annotated[
        str,
        Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="First outcome session."),
    ]
    outcomeSessions: list[str]
    createdAt: str
    featureVersion: Literal["causal_daily_closed_observed_periods_v2", "ohlcv_value_v1"]
    labelContract: Literal[
        "future_delayed_direction_v3", "reversal_barrier_v1", "delayed_reversal_barrier_v2"
    ]
    evaluationPolicyId: Id
    score: Annotated[float, Field(ge=0, le=1)]
    baselineScore: Annotated[float, Field(ge=0, le=1)]
    calibratedProbability: None
    conditioningDirection: Literal["up", "down"] | None
    predictedClass: Literal[0, 1]
    threshold: Annotated[float, Field(ge=0.5, le=0.5)]
    state: Literal["pending", "evaluated", "unavailable"]
    actualLabel: Literal[0, 1] | None
    mode: Mode
    sourceQuality: Quality
    r5Evidence: RetainedEvidence | None = None
    r12Evidence: R12Evidence | None = None

    @model_validator(mode="after")
    def binding(self) -> "Prediction":
        if (
            len(self.outcomeSessions) != self.horizon
            or self.outcomeSessions != sorted(set(self.outcomeSessions))
            or self.targetTradingDate != self.outcomeSessions[0]
            or (self.state == "evaluated") != (self.actualLabel is not None)
            or self.predictedClass != int(self.score >= self.threshold)
        ):
            raise ValueError("direction_public_prediction_binding")
        if self.predictionType == "conditional_reversal_event":
            if (
                self.horizon != 5
                or self.conditioningDirection not in ("up", "down")
                or self.featureVersion != "ohlcv_value_v1"
                or self.labelContract == "future_delayed_direction_v3"
            ):
                raise ValueError("legacy_contract_projection")
        elif (
            self.conditioningDirection is not None
            or self.labelContract != "future_delayed_direction_v3"
            or self.featureVersion != "causal_daily_closed_observed_periods_v2"
        ):
            raise ValueError("direction_contract_projection")
        if "r5Evidence" in self.model_fields_set:
            self._bind_retained()
        if "r12Evidence" in self.model_fields_set:
            self._bind_r12()
        date.fromisoformat(self.inputTradingDate)
        for d in self.outcomeSessions:
            date.fromisoformat(d)
        if datetime.fromisoformat(self.createdAt).utcoffset() is None:
            raise ValueError("direction_public_clock")
        return self

    def _bind_retained(self) -> None:
        from donghak_stock_vision.models.research_v2 import direction_label

        extra = self.r5Evidence
        if (
            extra is None
            or self.predictionType != "future_close_direction"
            or not self.inputTradingDate < extra.baseTradingDate < self.outcomeSessions[0]
            or extra.outcomeTradingDate != self.outcomeSessions[-1]
        ):
            raise ValueError("direction_r5_prediction_binding")
        date.fromisoformat(extra.baseTradingDate)
        if self.state == "pending":
            if any(
                v is not None
                for v in (extra.baseClose, extra.targetClose, extra.actualReturn, extra.correct)
            ) or extra.outcomeReason not in (None, "incomplete_sources_or_time_guard"):
                raise ValueError("direction_r5_pending_binding")
            return
        if (
            extra.outcomeReason == "nontrading_outcome_session"
            and self.r12Evidence is not None
            and self.state == "unavailable"
            and all(
                v is None
                for v in (extra.baseClose, extra.targetClose, extra.actualReturn, extra.correct)
            )
        ):
            return
        base, target = extra.baseClose, extra.targetClose
        if base is None or target is None or extra.actualReturn != (target - base) / base:
            raise ValueError("direction_r5_price_binding")
        label = direction_label(base, target)
        if (
            self.actualLabel != label
            or extra.correct != (self.predictedClass == label if label is not None else None)
            or extra.outcomeReason
            != ("neutral_cost_band" if label is None else "verified_original_outcome")
        ):
            raise ValueError("direction_r5_result_binding")

    def _bind_r12(self) -> None:
        from donghak_stock_vision.data.direction_shadow import entry_deadline
        from donghak_stock_vision.data.learning import timestamp
        from donghak_stock_vision.models.direction_evaluation import r12_evaluation_policy_id

        r, actual = self.r12Evidence, self.r5Evidence
        if r is None or actual is None or self.horizon not in (1, 5):
            raise ValueError("direction_r12_projection")
        if (
            self.mode != "research_forward_candidate"
            or self.evaluationPolicyId != r12_evaluation_policy_id(self.horizon)
            or r.entryReferenceDate != actual.baseTradingDate
            or r.entryCutoff != entry_deadline(r.entryReferenceDate).isoformat()
            or r.targetDate != actual.outcomeTradingDate
            or not timestamp(r.dataAvailableAt)
            <= timestamp(self.createdAt)
            < timestamp(r.entryCutoff)
            or r.downProbability != 1 - self.score
            or r.baselineScores.training_prior != self.baselineScore
            or r.baselineScores.momentum != actual.momentumScore
            or r.baselineScores.mean_reversion != 1 - actual.momentumScore
            or r.squaredProbabilityError
            != ((self.score - self.actualLabel) ** 2 if self.actualLabel is not None else None)
            or (
                (r.status == "EVALUATED")
                != (self.state == "evaluated" or actual.outcomeReason == "neutral_cost_band")
            )
            or (self.state == "unavailable" and r.status not in ("EVALUATED", "INELIGIBLE"))
            or r.neutralOutcome
            != (actual.outcomeReason == "neutral_cost_band" if r.status == "EVALUATED" else None)
        ):
            raise ValueError("direction_r12_forecast_binding")
        terminal = self.state != "pending"
        if any(
            (v is not None) != terminal for v in (r.actualReceiptPin, r.evaluatedAt, r.evaluationId)
        ) or (
            r.evaluatedAt is not None and not timestamp(self.createdAt) < timestamp(r.evaluatedAt)
        ):
            raise ValueError("direction_r12_evaluation_binding")

        if arrival := r.outcomeArrival:
            if (
                r.evaluatedAt is None
                or not timestamp(self.createdAt)
                < timestamp(arrival.matureAt)
                <= timestamp(r.evaluatedAt)
                or not timestamp(arrival.resultPriceObservedAt)
                <= timestamp(arrival.firstCompleteObservedAt)
                <= timestamp(r.evaluatedAt)
                or arrival.arrivedAfterMaturity
                != (timestamp(arrival.firstCompleteObservedAt) > timestamp(arrival.matureAt))
                or arrival.realizedReturn != actual.actualReturn
            ):
                raise ValueError("direction_r12_outcome_arrival_binding")


class R12Prediction(Prediction):
    outcomeTradingDate: Annotated[
        str,
        Field(
            pattern=r"^\d{4}-\d{2}-\d{2}$", description="Final outcome session used for evaluation."
        ),
    ]
    upProbability: Probability
    modelVersion: Id
    predictedDirection: Literal["up", "down"]

    @model_validator(mode="after")
    def outcome_binding(self) -> "R12Prediction":
        if (
            self.r12Evidence is None
            or self.outcomeTradingDate != self.outcomeSessions[-1]
            or self.outcomeTradingDate != self.r12Evidence.targetDate
        ):
            raise ValueError("direction_r12_final_outcome_date")
        return self


class R12PredictionPage(Strict):
    schemaVersion: Literal["prospective_direction_read_v1"]
    items: list[R12Prediction]
    total: int
    offset: int
    limit: int
    nextOffset: int | None


class Relative(Strict):
    balanced_accuracy: float | None
    pr_auc_ap: float | None
    brier_score: float | None


class RetainedBaselines(Strict):
    training_majority: Metrics
    momentum: Metrics


class Model(Strict):
    featureVersion: Literal["causal_daily_closed_observed_periods_v2", "ohlcv_value_v1"]
    modelId: Id
    modelSha256: Id
    predictionType: Literal["future_close_direction", "conditional_reversal_event"]
    horizon: Horizon
    mode: Mode
    sourceQuality: Quality
    labelContract: Literal[
        "future_delayed_direction_v3", "reversal_barrier_v1", "delayed_reversal_barrier_v2"
    ]
    evaluationPolicyId: Id
    total: int
    pending: int
    evaluated: int
    duplicateEvaluationRows: int
    excluded: int
    metrics: Metrics
    baselineMetrics: Metrics
    baselineRelative: Relative
    independentAnchors: int
    missingAnchors: int
    missingPositive: int
    missingNegative: int
    qualifiedAnchors: Literal[0]
    blockers: list[
        Literal[
            "insufficient_calendar_anchors",
            "insufficient_positive_class",
            "insufficient_negative_class",
            "no_verified_prospective_outcomes",
            "historical_replay_excluded",
            "offline_fixture_excluded",
            "independent_chronology_unverified",
            "pit_unqualified",
        ]
    ]
    latestEvaluationDate: str | None
    evidenceStatus: Literal["INSUFFICIENT_EVIDENCE", "READY_FOR_EXISTING_EVALUATOR"]
    performanceApproved: Literal[False]
    pitQualified: Literal[False]
    independentPredictivePower: Literal[False]
    r5Baselines: RetainedBaselines | None = None


class Comparison(Strict):
    firstModel: Id
    secondModel: Id
    predictionType: Literal["future_close_direction", "conditional_reversal_event"]
    horizon: Horizon
    comparable: bool
    reason: Literal[
        "same_verified_population_diagnostic_only", "contract_source_or_population_mismatch"
    ]
    performanceApproved: Literal[False]


class R12SourceStatus(Strict):
    checkedAt: str
    sourceTradeDate: str | None
    lastReceiptAt: str | None
    sourceArchivePin: Id
    readiness: Literal["READY", "BLOCKED"]
    blockers: list[str]
    eligibleTickers: list[Annotated[str, Field(pattern=r"^\d{6}$")]]


class Publication(Strict):
    version: Literal["prospective_direction_publication_v1"]
    models: list[Model]
    predictions: list[Prediction]
    comparisons: list[Comparison]
    r12Source: R12SourceStatus | None = None
    pitQualified: Literal[False]
    performanceApproved: Literal[False]
    executionAuthorized: Literal[False]


class DirectionPublication:
    def __init__(
        self,
        path: Path,
        expected_sha256: str,
        *,
        r12_root: Path | None = None,
        challenger_path: Path | None = None,
        challenger_sha: str | None = None,
        challenger_root: Path | None = None,
        challenger_registration: str | None = None,
    ) -> None:
        self.path = path
        self.expected = expected_sha256
        self.r12_root = r12_root
        if (challenger_path is None) != (challenger_sha is None):
            raise ValueError("r17_publication_pin_required")
        if (challenger_root is None) != (challenger_registration is None) or (
            challenger_root is not None and challenger_path is not None
        ):
            raise ValueError("r17_publication_requires_one_pinned_source")
        self.challenger_path, self.challenger_sha = challenger_path, challenger_sha
        self.challenger_root = challenger_root
        self.challenger_registration = challenger_registration
        if challenger_path is not None or challenger_root is not None:
            self.read_challenger()
        self.read()
        if r12_root is not None:
            self.read_r12()

    def read_challenger(self) -> dict[str, Any]:
        try:
            path, expected = self.challenger_path, self.challenger_sha
            root = self.challenger_root
            if root is not None:
                from donghak_stock_vision.backtest.validation import fields, sha, utc
                from donghak_stock_vision.data.direction_shadow import R12_PUBLICATION_POINTER

                pointer = root / R12_PUBLICATION_POINTER
                if (
                    not root.is_absolute()
                    or root.resolve() != root
                    or root.stat().st_mode & 0o077
                    or pointer.is_symlink()
                    or pointer.stat().st_nlink != 1
                    or pointer.stat().st_mode & 0o077
                    or not 0 < pointer.stat().st_size <= 4096
                ):
                    raise ValueError("r17_publication_pointer_bound")
                latest = fields(json.loads(pointer.read_text()), "file sha256 checked_at")
                utc(latest["checked_at"])
                if not re.fullmatch(r"[a-f0-9]{64}-publication\.json", latest["file"]):
                    raise ValueError("r17_publication_filename")
                path, expected = root / latest["file"], sha(latest["sha256"])
            if path is None:
                raise ValueError("r17_publication_not_configured")
            if (
                not path.is_absolute()
                or path.resolve() != path
                or path.stat().st_nlink != 1
                or path.stat().st_mode & 0o077
                or not 0 < path.stat().st_size <= 4 * 1024**2
            ):
                raise ValueError("r17_publication_bound")
            body = path.read_bytes()
            if hashlib.sha256(body).hexdigest() != expected:
                raise ValueError("r17_publication_pin")
            value: dict[str, Any] = json.loads(body)
            predictions = value["predictions"]
            if (
                value["version"] != "r17_h1_prospective_challenger_v1"
                or value["prediction_scope"] != "actual_future_research_challenger"
                or value["performance_approved"] is not False
                or (root is not None and value["registration_id"] != self.challenger_registration)
                or not isinstance(predictions, list)
                or len({p["prediction_id"] for p in predictions}) != len(predictions)
                or (value["readiness"] is not None and value["readiness"]["isolated_preview"])
            ):
                raise ValueError("r17_publication_contract")
            return value
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise ValueError("r17_publication_unavailable") from error

    def read(self) -> Publication:
        return self._read(self.path, self.expected)

    def read_r12(self) -> Publication:
        if self.r12_root is None:
            return self.read()
        from donghak_stock_vision.backtest.data import FrozenJSON
        from donghak_stock_vision.backtest.validation import fields, require, sha
        from donghak_stock_vision.data.direction_shadow import R12_PUBLICATION_POINTER
        from donghak_stock_vision.data.learning import timestamp

        try:
            root = self.r12_root
            pointer = root / R12_PUBLICATION_POINTER
            require(
                root.is_absolute()
                and root.resolve() == root
                and root.is_dir()
                and root.stat().st_mode & 0o077 == 0
                and not pointer.is_symlink()
                and pointer.is_file()
                and pointer.stat().st_nlink == 1
                and pointer.stat().st_mode & 0o077 == 0
                and 0 < pointer.stat().st_size <= 4096,
                "direction_r12_publication_pointer_bound",
            )
            d = fields(FrozenJSON(pointer.read_text()).to_dict(), "file sha256 checked_at")
            require(
                isinstance(d["file"], str)
                and re.fullmatch(r"[0-9]{4}-[0-9]{2}/[a-f0-9]{64}-publication\.json", d["file"])
                is not None,
                "direction_r12_publication_path",
            )
            publication = self._read(root / d["file"], sha(d["sha256"]))
            require(
                publication.r12Source is not None
                and timestamp(publication.r12Source.checkedAt) == timestamp(d["checked_at"])
                and all(
                    p.r12Evidence is not None and p.sourceQuality == "local_provider_capture"
                    for p in publication.predictions
                ),
                "direction_r12_publication_binding",
            )
            return publication
        except (ValueError, OSError, TypeError) as error:
            raise ValueError("direction_publication_unavailable") from error

    @staticmethod
    def _read(path: Path, expected: str) -> Publication:
        try:
            if (
                not path.is_absolute()
                or path.resolve() != path
                or path.is_symlink()
                or path.stat().st_nlink != 1
                or path.stat().st_mode & 0o077
                or not 0 < path.stat().st_size <= 10 * 1024**2
            ):
                raise ValueError("direction_publication_bound")
            body = path.read_bytes()
            if hashlib.sha256(body).hexdigest() != expected:
                raise ValueError("direction_publication_pin")
            value = Publication.model_validate_json(body)
            if (
                len(value.predictions) > 1000
                or len(value.models) > 60
                or len({p.predictionId for p in value.predictions}) != len(value.predictions)
            ):
                raise ValueError("direction_publication_count")
            from donghak_stock_vision.models.direction_evaluation import summarize

            keys = (
                "modelId",
                "modelSha256",
                "horizon",
                "mode",
                "sourceQuality",
                "labelContract",
                "evaluationPolicyId",
                "predictionType",
                "featureVersion",
            )
            rebuilt = summarize(
                [p.model_dump(exclude_unset=True) for p in value.predictions],
                [{k: m.model_dump()[k] for k in keys} for m in value.models],
            )
            if value.r12Source:
                rebuilt["r12Source"] = value.r12Source.model_dump()
            if rebuilt != value.model_dump(exclude_unset=True):
                raise ValueError("direction_publication_reconstruction")
            return value
        except (ValueError, OSError, TypeError) as error:
            raise ValueError("direction_publication_unavailable") from error


def research_read_guard(authorize: Callable[[str], Principal | None]) -> Callable[..., None]:
    bearer = HTTPBearer(auto_error=False)

    def guard(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> None:
        principal = authorize(credentials.credentials) if credentials else None
        if principal is None:
            raise HTTPException(401, detail={"code": "research_authentication_required"})
        if "research:read" not in principal.scopes:
            raise HTTPException(403, detail={"code": "research_read_scope_required"})
        try:
            origin = urlsplit(request.headers.get("origin", "")).hostname
        except ValueError:
            origin = "INVALID"
        if (
            request.client is None
            or request.client.host not in ("127.0.0.1", "::1")
            or request.url.hostname not in ("localhost", "127.0.0.1", "::1")
            or (
                request.headers.get("origin") is not None
                and origin not in ("localhost", "127.0.0.1", "::1")
            )
        ):
            raise HTTPException(403, detail={"code": "local_research_access_required"})
        if len(request.scope.get("path", "")) + len(request.scope.get("query_string", b"")) > 4096:
            raise HTTPException(413, detail={"code": "oversized_request"})

    return guard


def router(reader: DirectionPublication, authorize: Callable[[str], Principal | None]) -> APIRouter:
    routes = APIRouter(prefix="/api/v1/research/predictions")
    guard = research_read_guard(authorize)

    def read(*, r12: bool = False) -> Publication:
        try:
            return reader.read_r12() if r12 else reader.read()
        except ValueError:
            raise HTTPException(503, detail={"code": "direction_evidence_unavailable"}) from None

    def page(items: list[Any], offset: int, limit: int) -> dict[str, Any]:
        return dict(
            schemaVersion="prospective_direction_read_v1",
            items=items[offset : offset + limit],
            total=len(items),
            offset=offset,
            limit=limit,
            nextOffset=offset + limit if offset + limit < len(items) else None,
        )

    @routes.get("", dependencies=[Depends(guard)])
    def predictions(
        modelId: Annotated[str | None, Query(pattern=r"^[a-f0-9]{64}$")] = None,
        horizon: Annotated[int | None, Query(ge=1, le=20)] = None,
        ticker: Annotated[str | None, Query(pattern=r"^\d{6}$")] = None,
        state: Literal["pending", "evaluated", "unavailable"] | None = None,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        if horizon is not None and horizon not in (1, 5, 20):
            raise HTTPException(422, detail={"code": "direction_horizon_unsupported"})
        rows = [
            p.model_dump(exclude_unset=True)
            for p in read().predictions
            if (modelId is None or p.modelId == modelId)
            and (horizon is None or p.horizon == horizon)
            and (ticker is None or p.ticker == ticker)
            and (state is None or p.state == state)
        ]
        return page(rows, offset, limit)

    @routes.get("/models", dependencies=[Depends(guard)])
    def models(
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        return page([m.model_dump(exclude_unset=True) for m in read().models], offset, limit)

    @routes.get("/comparisons", dependencies=[Depends(guard)])
    def comparisons(
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        return page([m.model_dump() for m in read().comparisons], offset, limit)

    def challenger() -> dict[str, Any]:
        if reader.challenger_path is None and reader.challenger_root is None:
            raise HTTPException(404, detail={"code": "r17_publication_not_configured"})
        try:
            return reader.read_challenger()
        except ValueError:
            raise HTTPException(503, detail={"code": "r17_publication_unavailable"}) from None

    @routes.get("/r17", dependencies=[Depends(guard)])
    def challenger_predictions(
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        evidence = challenger()
        rows = evidence.pop("predictions")
        return evidence | dict(
            total=len(rows), offset=offset, limit=limit, predictions=rows[offset : offset + limit]
        )

    @routes.get("/r17/{prediction_id}", dependencies=[Depends(guard)])
    def challenger_prediction(
        prediction_id: Annotated[str, PathParam(pattern=r"^[a-f0-9]{64}$")],
    ) -> dict[str, Any]:
        for row in challenger()["predictions"]:
            if row["prediction_id"] == prediction_id:
                return dict(row)
        raise HTTPException(404, detail={"code": "r17_prediction_not_found"})

    def r12_rows(publication: Publication | None = None) -> list[dict[str, Any]]:
        return [
            p.model_dump(exclude_unset=True)
            | dict(
                outcomeTradingDate=p.outcomeSessions[-1],
                upProbability=p.score,
                modelVersion=p.modelSha256,
                predictedDirection="up" if p.predictedClass else "down",
            )
            for p in reversed((publication or read(r12=True)).predictions)
            if p.r12Evidence is not None and p.sourceQuality == "local_provider_capture"
        ]

    @routes.get(
        "/r12",
        dependencies=[Depends(guard)],
        response_model=R12PredictionPage,
        response_model_exclude_unset=True,
    )
    def forecasts(
        modelId: Annotated[str | None, Query(pattern=r"^[a-f0-9]{64}$")] = None,
        ticker: Annotated[str | None, Query(pattern=r"^\d{6}$")] = None,
        horizon: Annotated[int | None, Query(ge=1, le=5)] = None,
        status: ForecastStatus | None = None,
        referenceFrom: date | None = None,
        referenceThrough: date | None = None,
        latest: bool = False,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        if horizon is not None and horizon not in (1, 5):
            raise HTTPException(422, detail={"code": "direction_horizon_unsupported"})
        if referenceFrom and referenceThrough and referenceFrom > referenceThrough:
            raise HTTPException(422, detail={"code": "direction_reference_range"})
        selected: dict[str | tuple[str, str, int], dict[str, Any]] = {}
        for p in r12_rows():
            if (
                (modelId is not None and p["modelId"] != modelId)
                or (ticker is not None and p["ticker"] != ticker)
                or (horizon is not None and p["horizon"] != horizon)
                or (status is not None and p["r12Evidence"]["status"] != status)
                or (referenceFrom is not None and p["inputTradingDate"] < referenceFrom.isoformat())
                or (
                    referenceThrough is not None
                    and p["inputTradingDate"] > referenceThrough.isoformat()
                )
            ):
                continue
            key = (p["ticker"], p["modelId"], p["horizon"]) if latest else p["predictionId"]
            selected.setdefault(key, p)
        return page(list(selected.values()), offset, limit)

    @routes.get("/r12/performance", dependencies=[Depends(guard)])
    def forecast_performance(
        modelId: Annotated[str | None, Query(pattern=r"^[a-f0-9]{64}$")] = None,
        ticker: Annotated[str | None, Query(pattern=r"^\d{6}$")] = None,
        horizon: Annotated[int | None, Query(ge=1, le=5)] = None,
        groupBy: Literal[
            "ticker", "referenceDate", "targetDate", "confidence", "trend", "volatility"
        ]
        | None = None,
        referenceFrom: date | None = None,
        referenceThrough: date | None = None,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        from donghak_stock_vision.models.direction_forecast import performance

        if horizon is not None and horizon not in (1, 5):
            raise HTTPException(422, detail={"code": "direction_horizon_unsupported"})
        if referenceFrom and referenceThrough and referenceFrom > referenceThrough:
            raise HTTPException(422, detail={"code": "direction_reference_range"})
        groups: dict[tuple[str, int, str | None], list[dict[str, Any]]] = {}
        for row in r12_rows():
            if (
                (modelId is not None and row["modelId"] != modelId)
                or (ticker is not None and row["ticker"] != ticker)
                or (horizon is not None and row["horizon"] != horizon)
                or (referenceFrom and row["inputTradingDate"] < referenceFrom.isoformat())
                or (referenceThrough and row["inputTradingDate"] > referenceThrough.isoformat())
            ):
                continue
            dimensions = dict(
                ticker=row["ticker"],
                referenceDate=row["inputTradingDate"],
                targetDate=row["r12Evidence"]["targetDate"],
                trend=row["r12Evidence"]["regimes"][0],
                volatility=row["r12Evidence"]["regimes"][1],
                confidence="at_least_0_75"
                if max(row["score"], 1 - row["score"]) >= 0.75
                else "below_0_75",
            )
            key = row["modelId"], row["horizon"], dimensions.get(groupBy) if groupBy else None
            groups.setdefault(key, []).append(row)
        result = [
            dict(modelId=m, horizon=h, group=g) | performance(rows)
            for (m, h, g), rows in groups.items()
        ]
        return page(result, offset, limit) | dict(
            population=performance([]) if not result else None
        )

    @routes.get("/r12/experiences", dependencies=[Depends(guard)])
    def forecast_experiences(
        correct: bool | None = None,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        from donghak_stock_vision.models.direction_forecast import outcome_experience

        rows = [experience for p in r12_rows() if (experience := outcome_experience(p)) is not None]
        return page([r for r in rows if correct is None or r["correct"] is correct], offset, limit)

    @routes.get("/r12/status", dependencies=[Depends(guard)])
    def forecast_status() -> dict[str, Any]:
        publication = read(r12=True)
        rows = r12_rows(publication)
        states = [r["r12Evidence"]["status"] for r in rows]
        return dict(
            state="AVAILABLE" if rows else "NO_FORECASTS",
            latestVerifiedForecastTradeDate=max(
                (r["inputTradingDate"] for r in rows), default=None
            ),
            latestForecastAt=max((r["createdAt"] for r in rows), default=None),
            latestEvaluationAt=max(
                (r["r12Evidence"]["evaluatedAt"] for r in rows if r["r12Evidence"]["evaluatedAt"]),
                default=None,
            ),
            counts=dict(
                total=len(rows),
                **{
                    state: states.count(state)
                    for state in (
                        "PENDING",
                        "MATURED",
                        "EVALUATED",
                        "DATA_UNAVAILABLE",
                        "INELIGIBLE",
                    )
                },
            ),
            outcomeArrivalCounts=outcome_arrival_counts(
                [p.r12Evidence for p in publication.predictions if p.r12Evidence is not None]
            ),
            sourceStatus=publication.r12Source,
            pitQualified=False,
        )

    @routes.get(
        "/r12/{prediction_id}",
        dependencies=[Depends(guard)],
        response_model=R12Prediction,
        response_model_exclude_unset=True,
    )
    def forecast_evaluation(prediction_id: str) -> dict[str, Any]:
        row = next((r for r in r12_rows() if r["predictionId"] == prediction_id), None)
        if row is None:
            raise HTTPException(404, detail={"code": "direction_forecast_not_found"})
        return row

    return routes
