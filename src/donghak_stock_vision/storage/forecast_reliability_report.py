"""Read-only paired directional, magnitude and calibration evidence."""

import math
import statistics as st
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models import forecast_reliability as policy
from donghak_stock_vision.models import predictive_research as validation
from donghak_stock_vision.models.failure_feedback import evidence, paired, readout
from donghak_stock_vision.models.stacking_calibration import calibration
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage.analysis import ReadOnlyAnalysisStore
from donghak_stock_vision.storage.autonomous_research import DB
from donghak_stock_vision.storage.forecast_reliability_fit import RETURNS
from donghak_stock_vision.storage.forecast_reliability_source import R111_HEADLINE
from donghak_stock_vision.storage.price_pattern_readout import _blocks
from donghak_stock_vision.storage.price_pattern_sources import _models


def _scores(rows: list[dict[str, Any]], name: str) -> dict[str, Any]:
    m = readout(rows, name)
    cm = m["confusion_matrix"]
    tp, tn, fp, fn = (cm[k] for k in ("tp", "tn", "fp", "fn"))
    divisor = math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    high = [r for r in rows if abs(r["scores"][name] - 0.5) >= 0.15]
    return m | dict(
        mcc=(tp * tn - fp * fn) / divisor if divisor else None,
        fnr=fn / (fn + tp) if fn + tp else None,
        high_confidence=dict(n=len(high), right=sum(r["correct"][name] for r in high)),
        calibration=calibration(rows, name),
    )


def _group(rows: list[dict[str, Any]], name: str) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        for value in r["regimes"]:
            groups[value].append(r)
        groups["motif_" + r["motif"]].append(r)
    return {
        k: dict(
            n=len(g),
            correct=sum(r["correct"][name] for r in g),
            rf=sum(r["correct"]["rf"] for r in g),
            anchors=evidence(g)["nonoverlapping_calendar_anchors"],
        )
        for k, g in groups.items()
    }


def _returns(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        m: policy.magnitude(rows, m)
        | dict(
            direct=sum(r["direct"][m] for r in rows),
            direct_metrics=policy.magnitude(d, m)
            if (d := [r for r in rows if r["direct"][m]])
            else None,
        )
        for m in RETURNS
    }


def _reliability(rows: list[dict[str, Any]]) -> dict[str, Any]:
    direct = [r for r in rows if r["direct"]["exponential"]]
    if not direct:
        return {}
    med = st.median(r["distance"] for r in direct)
    subsets = []
    for name, selected in (
        ("high_concern_distance", [r for r in direct if r["distance"] > med]),
        ("near_distance", [r for r in direct if r["distance"] <= med]),
        ("low_effective_support", [r for r in direct if r["effective"] < 8]),
        (
            "high_disagreement",
            [r for r in direct if r["disagreement"] is not None and r["disagreement"] >= 0.10],
        ),
        ("high_volatility", [r for r in direct if "high_volatility" in r["regimes"]]),
    ):
        if selected:
            subsets.append(
                dict(
                    name=name,
                    n=len(selected),
                    correct=sum(r["correct"]["exponential"] for r in selected),
                    rf=sum(r["correct"]["rf"] for r in selected),
                )
            )
    ranked = sorted(direct, key=lambda r: (-abs(r["scores"]["exponential"] - 0.5), r["sample_id"]))
    coverage = []
    for fraction in (0.25, 0.5, 0.75, 1.0):
        n = max(1, int(fraction * len(ranked)))
        a = ranked[:n]
        correct = sum(r["correct"]["exponential"] for r in a)
        coverage.append(
            dict(
                n=n,
                coverage=n / len(rows),
                accuracy=correct / n,
                risk=1 - correct / n,
                rf_correct=sum(r["correct"]["rf"] for r in a),
            )
        )
    return dict(distance_median=med, groups=subsets, coverage_risk=coverage)


def _panel(result: dict[str, Any], methods: tuple[str, ...]) -> dict[str, Any]:
    h = result["horizon"]
    folders = result["folds"]
    rows = [r for fl in folders for r in fl["direction"]]
    returns = [r for fl in folders for r in fl["full_returns"]]
    require(
        len({r["sample_id"] for r in rows}) == len(rows)
        and len({r["sample_id"] for r in returns}) == len(returns)
        and {r["sample_id"] for r in returns if r["label"] is not None}
        == {r["sample_id"] for r in rows}
        and all(set(r["scores"]) == set(methods) == set(r["direct"]) for r in rows)
        and all(
            0 <= p <= 1
            and r["correct"][m] == (int(p >= 0.5) == r["label"])
            and (r["direct"][m] or p == r["scores"]["rf"])
            for r in rows
            for m, p in r["scores"].items()
        )
        and all(
            set(r["returns"]) == set(RETURNS) == set(r["direct"])
            and all(
                iv["low"] <= iv["median"] <= iv["high"]
                and all(math.isfinite(iv[k]) for k in ("low", "median", "high", "mean"))
                for iv in r["returns"].values()
            )
            for r in returns
        ),
        "forecast_evaluation_population_or_prediction",
    )
    old = R111_HEADLINE[str(h)]
    outcomes = {}
    for m in methods:
        own = _scores(rows, m)
        direct = [r for r in rows if r["direct"][m]]
        common = [r for r in direct if r["direct"][old]]
        outcomes[m] = own | dict(
            direct=len(direct),
            fall_back=len(rows) - len(direct),
            matched_rf=paired(rows, "rf", m),
            matched_r111=paired(rows, old, m),
            r111_common=dict(
                n=len(common),
                correct=sum(r["correct"][m] for r in common),
                reference=sum(r["correct"][old] for r in common),
            ),
            groups=_group(rows, m),
        )
    overlaps = []
    for a, b in (
        ("single_equal", "equal"),
        ("equal", "exponential"),
        ("exponential", "same_trend"),
        ("single16", "multi16"),
        ("multi16", "multi24"),
    ):
        common = [r for r in rows if r["direct"][a] and r["direct"][b]]
        overlaps.append(
            dict(
                before=a,
                after=b,
                n=len(common),
                left_correct=sum(r["correct"][a] for r in common),
                right_correct=sum(r["correct"][b] for r in common),
            )
        )
    fold_summaries = []
    for f in folders:
        rs = f["direction"]
        dates = len({r["input_date"] for r in rs})
        calendar = evidence(rs)
        measured: dict[str, dict[str, Any]] = {
            m: dict(metrics=_scores(rs, m), trading_dates=dates, evidence=calendar) for m in methods
        }
        stats = {}
        for m, value in measured.items():
            stats[m] = value["metrics"] | dict(
                direct=sum(r["direct"][m] for r in rs),
                gate=validation.compare(rs, measured, "rf", m, h)["status"],
                blocks=_blocks(rs, m),
            )
        fold_summaries.append(
            {k: v for k, v in f.items() if k not in ("direction", "full_returns")}
            | dict(
                models=stats,
                magnitude=_returns(f["full_returns"]),
                direction_n=len(rs),
                return_n=len(f["full_returns"]),
                anchors=calendar["nonoverlapping_calendar_anchors"],
            )
        )
    all_analog = [r["returns"]["return_analog"] for r in returns if r["direct"]["return_analog"]]
    return dict(
        fold_summaries=fold_summaries,
        paired_ablations=overlaps,
        direction=outcomes,
        returns=_returns(returns),
        binary_return_diagnostic=_returns([r for r in returns if r["label"] is not None]),
        all_return_n=len(returns),
        neutral_n=len(returns) - len(rows),
        archive_returns=result["archive_returns"],
        archive_neutral=result["archive_neutral"],
        mean_unconditional_neutral=st.fmean(r["p_neutral"] for r in all_analog)
        if all_analog
        else None,
        empirical_neutral_on_analog=st.fmean(
            r["label"] is None for r in returns if r["direct"]["return_analog"]
        )
        if all_analog
        else None,
        reliability=_reliability(rows),
        parent_result=result["parent_result"],
        lineage=result["lineage"],
    )


def read(root: Path, plan: dict[str, Any], methods: tuple[str, ...]) -> dict[str, Any]:
    kinds = (
        "forecast_attempt",
        "forecast_audit",
        "forecast_inventory",
        "forecast_result",
        "forecast_diagnosis",
        "forecast_calibration",
        "oof_fit_started",
        "oof_checkpoint",
    )
    with closing(ReadOnlyAnalysisStore(root / DB)) as reader:
        reader.connection.execute("BEGIN")
        kinds_data = {k: dict(reader.all(k)) for k in kinds}
    starts = {v["identity"]: v for v in kinds_data["oof_fit_started"].values()}
    models = {v["identity"]: v for v in kinds_data["oof_checkpoint"].values()}
    require(
        len(starts) == len(kinds_data["oof_fit_started"])
        and len(models) == len(kinds_data["oof_checkpoint"])
        and models.keys() <= starts.keys()
        and len(starts) <= plan["total_fit_ceiling"]
        and all(
            models[k]["started_at"] == starts[k]["started_at"]
            and models[k]["horizon"] == starts[k]["horizon"]
            for k in models
        ),
        "forecast_fit_receipt_binding",
    )
    _models(root, list(models.values()))
    attempts = kinds_data["forecast_attempt"]
    audits = kinds_data["forecast_audit"]
    require(len(attempts) <= 1 and len(audits) <= 1, "forecast_attempt_cardinality")
    audit = next(iter(audits.values()), None)
    if audit:
        require(audit["attempt"] in attempts, "forecast_audit_binding")
    results = {}
    owned = set()
    for rid, x in kinds_data["forecast_result"].items():
        h = str(x["horizon"])
        require(
            h in ("1", "5")
            and h not in results
            and x["plan"] == plan["pin"]
            and all(x[k] is False for k in r3.FLAGS),
            "forecast_result_binding",
        )
        diag = kinds_data["forecast_diagnosis"][x["diagnosis"]]
        require(
            diag["horizon"] == x["horizon"] and diag["plan"] == plan["pin"],
            "forecast_diagnosis_binding",
        )
        for fold in x["folds"]:
            for name in ("single16", "multi16", "multi24", "ridge", "huber"):
                population = fold["direction"] if name not in RETURNS else fold["full_returns"]
                if not any(r["direct"][name] for r in population):
                    continue
                key = digest(
                    dict(plan=plan["pin"], horizon=int(h), fold=fold["fold"], candidate=name)
                )
                checkpoint = models[key]
                choice = checkpoint["config"]["candidate"]
                require(
                    (choice["name"] if isinstance(choice, dict) else choice) == name
                    and checkpoint["horizon"] == int(h)
                    and key not in owned,
                    "forecast_checkpoint_owner",
                )
                owned.add(key)
        results[h] = _panel(x, methods) | dict(result_id=rid, diagnosis=diag)
    complete = bool(
        set(results) == {"1", "5"}
        and models.keys() == starts.keys() == owned
        and audit
        and audit["returncode"] == 0
        and not audit["reason"]
        and audit["compute_reservation"]["release_confirmed"]
    )
    return dict(
        state="COMPLETE" if complete else "BLOCKED" if attempts else "REGISTERED",
        pin=plan["pin"],
        execution_code=plan["code"],
        study=results,
        audit=audit,
        inventory=next(iter(kinds_data["forecast_inventory"].values()), None),
        fits_started=len(starts),
        fits_completed=len(models),
        checkpoints=models,
        fit_seconds=sum(v["fit_seconds"] for v in models.values()),
        calibrators=kinds_data["forecast_calibration"],
        reused_checkpoints=0,
        gemma_requests=0,
        **r3.FLAGS,
    )
