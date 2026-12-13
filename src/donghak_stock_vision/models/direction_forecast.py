"""R12 views and research exports over verified Direction Shadow events."""

from datetime import date, datetime
from math import sqrt
from typing import Any

from donghak_stock_vision.data.direction_shadow import entry_deadline
from donghak_stock_vision.data.learning import Sample, digest, timestamp
from donghak_stock_vision.models.diagnostics import metrics
from donghak_stock_vision.models.evaluation_evidence import calendar_evidence
from donghak_stock_vision.models.linear import sigmoid
from donghak_stock_vision.models.stock_generalization import regime

BASELINES = ("training_prior", "momentum", "mean_reversion")


def maturity_status(forecast: dict[str, Any], outcome: dict[str, Any] | None, now: datetime) -> str:
    if outcome and outcome["future"]:
        return "INELIGIBLE" if outcome["reason"] == "nontrading_outcome_session" else "EVALUATED"
    return "PENDING" if now < timestamp(forecast["outcome_not_before"]) else "DATA_UNAVAILABLE"


def public_evidence(
    forecast: dict[str, Any],
    seal: dict[str, Any],
    outcome_event: dict[str, Any] | None,
    status: str,
) -> dict[str, Any]:
    outcome = outcome_event["payload"] if outcome_event else {}
    bars = forecast["input_source"]["bars"]
    future = outcome.get("future")
    momentum = sigmoid(forecast["features"][2] / forecast["features"][4])
    observed_regimes = regime(
        Sample(
            forecast["ticker"],
            date.fromisoformat(forecast["input_trading_date"]),
            timestamp(forecast["generated_at"]),
            tuple(forecast["features"]),
            "up",
            None,
            None,
            None,
            None,
            "pending",
            forecast["feature_hash"],
        )
    )
    result = dict(
        regimes=list(observed_regimes),
        forecastHash=digest(seal),
        featureDigest=forecast["feature_hash"],
        inputSourcePin=forecast["input_source_pin"],
        trainingSourcePin=forecast["model"]["lineage"]["source_pin"],
        dataAvailableAt=max(timestamp(b["collected_at"]) for b in bars).isoformat(),
        latestObservedClose=bars[-1]["close"],
        entryReferenceDate=forecast["base_session"],
        entryCutoff=entry_deadline(forecast["base_session"]).isoformat(),
        targetDate=forecast["outcome_sessions"][-1],
        status=status,
        actualReceiptPin=outcome.get("future_pin"),
        evaluatedAt=outcome["checked_at"] if future else None,
        evaluationId=outcome_event["event_id"] if future and outcome_event else None,
        probabilitySemantics="uncalibrated_up_score_conditioned_on_non_neutral_outcome",
        downProbability=1 - forecast["score"],
        neutralProbability=None,
        expectedReturn=None,
        expectedPrice=None,
        returnInterval=None,
        returnPredictionError=None,
        absoluteError=None,
        neutralOutcome=outcome.get("reason") == "neutral_cost_band"
        if status == "EVALUATED"
        else None,
        baselineVersion="r12_baselines_v1",
        squaredProbabilityError=(forecast["score"] - outcome["actual_label"]) ** 2
        if outcome.get("actual_label") is not None
        else None,
        baselineScores=dict(
            training_prior=forecast["baseline_score"],
            momentum=momentum,
            mean_reversion=1 - momentum,
        ),
    )

    if future:
        entry_bar, *_, final_bar = future["bars"]
        mature_at = timestamp(forecast["outcome_not_before"])
        first_complete = max(timestamp(bar["collected_at"]) for bar in future["bars"])
        result["outcomeArrival"] = dict(
            matureAt=mature_at.isoformat(),
            firstCompleteObservedAt=first_complete.isoformat(),
            resultPriceObservedAt=timestamp(final_bar["collected_at"]).isoformat(),
            priceProviders=sorted({bar["provider"] for bar in future["bars"]}),
            arrivedAfterMaturity=first_complete > mature_at,
            realizedReturn=(final_bar["close"] - entry_bar["close"]) / entry_bar["close"]
            if status == "EVALUATED"
            else None,
        )
    return result


def outcome_experience(row: dict[str, Any]) -> dict[str, Any] | None:
    evidence = row.get("r12Evidence")
    if not evidence or evidence["status"] != "EVALUATED" or not evidence["evaluationId"]:
        return None
    actual = row["r5Evidence"]
    actual_label = row["actualLabel"]
    predicted = row["predictedClass"]
    error = None
    if actual["correct"] is False:
        error = "false_positive" if predicted else "false_negative"
    return dict(
        experienceId=digest(
            dict(prediction=row["predictionId"], evaluation=evidence["evaluationId"])
        ),
        predictionId=row["predictionId"],
        evaluationId=evidence["evaluationId"],
        modelId=row["modelId"],
        modelVersion=row["modelSha256"],
        ticker=row["ticker"],
        horizon=row["horizon"],
        referenceDate=row["inputTradingDate"],
        targetDate=evidence["targetDate"],
        labelContract=row["labelContract"],
        availableAt=evidence["evaluatedAt"],
        featureDigest=evidence["featureDigest"],
        actualDirection="neutral" if actual_label is None else "up" if actual_label else "down",
        actualReturn=actual["actualReturn"],
        regimes=evidence["regimes"],
        predictedDirection="up" if predicted else "down",
        upProbability=row["score"],
        correct=actual["correct"],
        squaredProbabilityError=evidence["squaredProbabilityError"],
        confidence=max(row["score"], 1 - row["score"]),
        errorType=error,
        independentValidationQualified=False,
    )


def performance(rows: list[dict[str, Any]]) -> dict[str, Any]:
    # Every comparator uses the same labeled rows as its ML forecast.
    binary = [r for r in rows if r["actualLabel"] is not None]
    labels = [r["actualLabel"] for r in binary]
    scores = {"model": [r["score"] for r in binary]} | {
        name: [r["r12Evidence"]["baselineScores"][name] for r in binary] for name in BASELINES
    }
    results = {}
    for name, values in scores.items():
        measured = metrics(labels, values)
        c = measured["confusion_matrix"]
        tp, tn, fp, fn = (c[key] for key in ("tp", "tn", "fp", "fn"))
        denominator = sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
        results[name] = measured | dict(
            correct=tp + tn,
            incorrect=fp + fn,
            recall_up=tp / (tp + fn) if tp + fn else None,
            recall_down=tn / (tn + fp) if tn + fp else None,
            fpr=fp / (fp + tn) if fp + tn else None,
            mcc=(tp * tn - fp * fn) / denominator if denominator else None,
        )
    states = [r["r12Evidence"]["status"] for r in rows]
    evidence = calendar_evidence(
        [
            dict(
                ticker=r["ticker"],
                day=r["inputTradingDate"],
                end=r["r12Evidence"]["targetDate"],
                label=r["actualLabel"],
            )
            for r in binary
        ]
    )
    return dict(
        total=len(rows),
        pending=states.count("PENDING"),
        matured=states.count("MATURED"),
        maturedOrEvaluated=states.count("MATURED") + states.count("EVALUATED"),
        evaluated=states.count("EVALUATED"),
        dataUnavailable=states.count("DATA_UNAVAILABLE"),
        ineligible=states.count("INELIGIBLE"),
        neutral=states.count("EVALUATED") - len(binary),
        binaryEligible=len(binary),
        metrics=results,
        localNonoverlappingAnchors=evidence["nonoverlapping_calendar_anchors"],
        interpretation="local_research_diagnostic",
        independentlyQualified=False,
        returnMetrics=None,
    )
