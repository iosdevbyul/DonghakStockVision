"""Matched forecast readout and read-only audit of the R11.1 study."""

import math
import statistics
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.features.price_patterns import WINDOWS
from donghak_stock_vision.models import predictive_research as validation
from donghak_stock_vision.models import price_pattern_research as policy
from donghak_stock_vision.models.failure_feedback import evidence, paired, readout
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage.analysis import ReadOnlyAnalysisStore
from donghak_stock_vision.storage.autonomous_research import DB
from donghak_stock_vision.storage.research_studies import _file_sha256

RETAINED_OOF = ("rf", "second", "equal_weight")
METHODS = (
    *policy.REFERENCE,
    "second",
    "equal_weight",
    *policy.SEARCHES,
    *policy.LEARNED,
    "followup",
)


def returns(values: list[float]) -> dict[str, Any]:
    if not values:
        return dict(n=0, mean=None, median=None, p10=None, p90=None, up=None)
    ordered = sorted(values)
    return dict(
        n=len(values),
        mean=statistics.fmean(values),
        median=statistics.median(values),
        p10=ordered[(len(values) - 1) // 10],
        p90=ordered[(len(values) - 1) * 9 // 10],
        up=sum(v > 0 for v in values) / len(values),
    )


def measure(rows: list[dict[str, Any]], method: str) -> dict[str, Any]:
    model = readout(rows, method)
    rf = readout(rows, "rf")
    high_confidence = [r for r in rows if abs(r["scores"][method] - 0.5) >= 0.15]
    bins = []
    for i, item in enumerate(model["score_bins"]):
        group = [r for r in rows if min(9, int(10 * r["scores"][method])) == i]
        bins.append(
            item
            | dict(
                mean_probability=statistics.fmean(r["scores"][method] for r in group)
                if group
                else None,
                actual_returns=returns([r["actual_return"] for r in group]),
            )
        )
    mistakes = [r for r in rows if not r["correct"][method]]
    return dict(
        metrics=model,
        rf_on_population=rf,
        net_correct=model["correct"] - rf["correct"],
        paired=paired(rows, "rf", method),
        returns_up=returns([r["actual_return"] for r in rows if r["predictions"][method] == 1]),
        returns_down=returns([r["actual_return"] for r in rows if r["predictions"][method] == 0]),
        probability_bins=bins,
        high_confidence=dict(
            n=len(high_confidence),
            correct=sum(r["correct"][method] for r in high_confidence),
        ),
        failures=dict(
            false_up=sum(r["predictions"][method] == 1 for r in mistakes),
            false_down=sum(r["predictions"][method] == 0 for r in mistakes),
            moves_ge_2pct=sum(abs(r["actual_return"]) >= 0.02 for r in mistakes),
            reversal=sum(r["motif"] in ("rise_pullback", "fall_rebound") for r in mistakes),
            high_volatility=sum("high_volatility" in r["regimes"] for r in mistakes),
            relative_disagreement=sum(
                r["predictions"][method] != r["predictions"]["r11_relative"] for r in mistakes
            ),
            high_confidence=sum(not r["correct"][method] for r in high_confidence),
            nearest_examples=[
                {
                    k: r[k]
                    for k in (
                        "sample_id",
                        "ticker",
                        "input_date",
                        "reference_price",
                        "actual_price",
                        "actual_return",
                        "label",
                        "motif",
                    )
                }
                | dict(probability=r["scores"][method])
                for r in sorted(mistakes, key=lambda r: -abs(r["scores"][method] - 0.5))[:3]
            ],
        ),
    )


def _breakdown(rows: list[dict[str, Any]], method: str) -> dict[str, Any]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        for k, v in (
            ("ticker", r["ticker"]),
            ("month", r["input_date"][:7]),
            *(("regime", name) for name in r["regimes"]),
        ):
            groups[k, v].append(r)
    output: dict[str, dict[str, Any]] = defaultdict(dict)
    for (k, v), values in groups.items():
        eligible = evidence(values)
        a, b = (readout(values, name) for name in ("rf", method))
        output[k][v] = dict(
            n=len(values),
            correct=b["correct"],
            rf_correct=a["correct"],
            ba=b["balanced_accuracy"],
            ap=b["pr_auc_ap"],
            up_recall=b["recall"],
            down_recall=b["down_recall"],
            fpr=b["fpr"],
            nonoverlap_anchors=eligible["nonoverlapping_calendar_anchors"],
            sufficient=validation.meets_population(
                dict(trading_dates=len({r["input_date"] for r in values}), evidence=eligible)
            ),
        )
    return dict(output)


def _blocks(rows: list[dict[str, Any]], method: str) -> list[dict[str, Any]]:
    dates = sorted({r["input_date"] for r in rows})
    blocks = []
    for i in range(0, len(dates), 20):
        first, last = dates[i], dates[min(i + 19, len(dates) - 1)]
        cohort = [r for r in rows if first <= r["input_date"] <= r["target_date"] <= last]
        blocks.append(
            dict(
                first=first,
                last=last,
                n=len(cohort),
                correct_add=sum(r["correct"][method] - r["correct"]["rf"] for r in cohort),
            )
        )
    return blocks


def _motifs(rows: list[dict[str, Any]]) -> dict[str, Any]:
    groups = defaultdict(list)
    for row in rows:
        groups[row["motif"]].append(row)
    return {
        key: returns([r["actual_return"] for r in values])
        | dict(
            tickers=len({r["ticker"] for r in values}),
            months=len({r["input_date"][:7] for r in values}),
            per_ticker={
                name: returns([r["actual_return"] for r in values if r["ticker"] == name])
                for name in sorted({r["ticker"] for r in values})
            },
            per_month={
                name: returns([r["actual_return"] for r in values if r["input_date"][:7] == name])
                for name in sorted({r["input_date"][:7] for r in values})
            },
        )
        for key, values in groups.items()
    }


def _neighbors(rows: list[dict[str, Any]], name: str) -> dict[str, Any]:
    usable = [r for r in rows if r["analogs"][name]]
    entries = [r["analogs"][name] for r in usable]
    confident_up = [r for r in usable if r["analogs"][name]["probability"] >= 0.65]
    confident_down = [r for r in usable if r["analogs"][name]["probability"] <= 0.35]
    support = [entry["n"] for entry in entries]
    dispersion = [e["p90"] - e["p10"] for e in entries]
    groups = {}
    for key, group in (
        ("partial_k", [r for r in usable if r["analogs"][name]["n"] < policy.K]),
        ("full_k", [r for r in usable if r["analogs"][name]["n"] == policy.K]),
    ):
        groups[key] = dict(
            n=len(group),
            correct=sum(r["correct"][name] for r in group),
            correct_rf=sum(r["correct"]["rf"] for r in group),
        )
    return dict(
        coverage=len(usable),
        missing=len(rows) - len(usable),
        distinct_matches=len({j for e in entries for j in e["ids"]}),
        support_median=statistics.median(support) if support else None,
        distance_median=statistics.median(e["distance"] for e in entries) if entries else None,
        conditional_up=returns([r["actual_return"] for r in confident_up]),
        conditional_down=returns([r["actual_return"] for r in confident_down]),
        neighbor_mean_return=statistics.fmean(e["mean"] for e in entries) if entries else None,
        neighbor_median_return=statistics.median(e["median"] for e in entries) if entries else None,
        neighbor_p10_median=statistics.median(e["p10"] for e in entries) if entries else None,
        neighbor_p90_median=statistics.median(e["p90"] for e in entries) if entries else None,
        neighbor_interdecile_median=statistics.median(dispersion) if dispersion else None,
        support_groups=groups,
    )


def _combine(result: dict[str, Any]) -> dict[str, Any]:
    h = result["horizon"]
    folds = result["folds"]
    rows = [r for f in folds for r in f["rows"]]
    require(len({r["sample_id"] for r in rows}) == len(rows), "price_pattern_repeated_evaluation")
    require(
        all(
            set(r["scores"]) == set(METHODS)
            and set(r["direct"]) == set(METHODS) - set(RETAINED_OOF)
            and r["scores"]["equal_weight"] == (r["scores"]["rf"] + r["scores"]["second"]) / 2
            and r["predictions"] == {k: int(v >= 0.5) for k, v in r["scores"].items()}
            and r["correct"] == {k: int(v >= 0.5) == r["label"] for k, v in r["scores"].items()}
            and all(0 <= p <= 1 and math.isfinite(p) for p in r["scores"].values())
            and all(
                r["direct"][k] or v == r["scores"]["rf"]
                for k, v in r["scores"].items()
                if k not in RETAINED_OOF
            )
            for r in rows
        ),
        "price_pattern_score_or_fallback_binding",
    )
    metrics = {}
    for method in METHODS:
        m = measure(rows, method)
        direct = [r for r in rows if method in RETAINED_OOF or r["direct"][method]]
        m.update(
            applied=len(direct),
            fallback=len(rows) - len(direct),
            direct=measure(direct, method),
            by_group=_breakdown(rows, method),
        )
        metrics[method] = m
    panels = []
    for f in folds:
        rs = f["rows"]
        calendar = evidence(rs)
        for_fold = {k: measure(rs, k) for k in METHODS}
        gates = {
            k: validation.compare(
                rs,
                {
                    j: dict(
                        metrics=for_fold[j]["metrics"],
                        evidence=calendar,
                        trading_dates=len({r["input_date"] for r in rs}),
                    )
                    for j in ("rf", k)
                },
                "rf",
                k,
                h,
            )["status"]
            for k in METHODS
            if k not in RETAINED_OOF
        }
        panels.append(
            {k: v for k, v in f.items() if k != "rows"}
            | dict(
                metrics=for_fold,
                gates=gates,
                applied={
                    k: sum(r["direct"].get(k, k in RETAINED_OOF) for r in rs) for k in METHODS
                },
                blocks={k: _blocks(rs, k) for k in METHODS},
                motifs=_motifs(rs),
                calendar_anchors=calendar["nonoverlapping_calendar_anchors"],
            )
        )
    return dict(
        n=len(rows),
        archive_labeled=result["archive_labeled"],
        excluded_source_rows=result["excluded_source_rows"],
        tickers=len({r["ticker"] for r in rows}),
        first=min(r["input_date"] for r in rows),
        last=max(r["input_date"] for r in rows),
        motifs=_motifs(rows),
        models=metrics,
        windows={str(w): sum(w in r["windows"] for r in rows) for w in WINDOWS},
        relative_coverage=sum(r["relative_available"] for r in rows),
        analogs={k: _neighbors(rows, k) for k in policy.SEARCHES},
        folds=panels,
        references=result["references"],
    )


def read(root: Path, plan: dict[str, Any], pin: str) -> dict[str, Any]:
    kinds = (
        "price_pattern_attempt",
        "price_pattern_audit",
        "price_pattern_result",
        "price_pattern_diagnosis",
        "price_pattern_fit",
        "oof_fit_started",
        "oof_checkpoint",
    )
    with closing(ReadOnlyAnalysisStore(root / DB)) as store:
        store.connection.execute("BEGIN")
        records = {kind: dict(store.all(kind)) for kind in kinds}
    attempts, audits = (records[f"price_pattern_{name}"] for name in ("attempt", "audit"))
    results = {
        str(x["horizon"]): x | dict(result_id=k) for k, x in records["price_pattern_result"].items()
    }
    starts = {v["identity"]: v for v in records["oof_fit_started"].values()}
    checkpoints = {v["identity"]: v for v in records["oof_checkpoint"].values()}
    receipts = {v["identity"]: v for v in records["price_pattern_fit"].values()}
    require(
        len(attempts) <= 1
        and len(audits) <= 1
        and len(results) == len(records["price_pattern_result"])
        and set(results) <= {"1", "5"}
        and len(starts) == len(records["oof_fit_started"])
        and len(checkpoints) == len(records["oof_checkpoint"])
        and len(receipts) == len(records["price_pattern_fit"])
        and receipts.keys() <= checkpoints.keys() <= starts.keys()
        and len(starts) <= plan["total_fit_ceiling"],
        "price_pattern_audit_cardinality",
    )
    for key, m in checkpoints.items():
        path = root / m["checkpoint"]
        require(
            path.parent == root / "models"
            and path.resolve() == path
            and _file_sha256(path) == m["model_id"]
            and m["started_at"] == starts[key]["started_at"]
            and m["horizon"] == starts[key]["horizon"],
            "price_pattern_checkpoint_integrity",
        )
    models = {}
    counted = set()
    for h, x in results.items():
        require(
            x["plan"] == pin and x["attempt"] in attempts and all(x[k] is False for k in r3.FLAGS),
            "price_pattern_result_owner",
        )
        for f in x["folds"]:
            for receipt in [*f["initial_fits"], f["followup_fit"]]:
                if receipt is None:
                    continue
                key = receipt["identity"]
                require(
                    key not in counted
                    and receipt == receipts.get(key)
                    and key
                    == digest(
                        dict(
                            attempt=x["attempt"],
                            horizon=int(h),
                            fold=f["spec"]["fold"],
                            candidate=receipt["candidate"],
                        )
                    )
                    and receipt["checkpoint"] == checkpoints[key]["model_id"]
                    and receipt["training_population"] == checkpoints[key]["training_population"]
                    and checkpoints[key]["config"]["candidate"]
                    == plan["catalog"][receipt["candidate"]],
                    "price_pattern_fit_owner",
                )
                counted.add(key)
        combined = _combine(x)
        diagnosis = records["price_pattern_diagnosis"][x["diagnosis"]]
        require(
            diagnosis["horizon"] == int(h) and diagnosis["attempt"] == x["attempt"],
            "price_pattern_diagnosis_owner",
        )
        models[h] = combined | dict(diagnosis=diagnosis, result_id=x["result_id"])
    audit = next(iter(audits.values()), None)
    if audit:
        require(audit["attempt"] in attempts, "price_pattern_audit_owner")
    complete = bool(
        set(results) == {"1", "5"}
        and counted == starts.keys() == receipts.keys()
        and audit
        and audit["returncode"] == 0
        and not audit["reason"]
        and audit["compute_reservation"]["release_confirmed"]
    )
    maximum = next((x["h20_max_anchors"] for x in results.values()), None)
    return dict(
        state="COMPLETE" if complete else "BLOCKED" if attempts else "REGISTERED",
        pin=pin,
        evaluation=models,
        audit=audit,
        fit_starts=len(starts),
        fit_completions=len(checkpoints),
        fit_seconds=sum(m["fit_seconds"] for m in checkpoints.values()),
        reused=0,
        family_counts=dict(
            Counter(m["config"]["candidate"]["family"] for m in checkpoints.values())
        ),
        h20=dict(
            state="BLOCKED",
            reason="no_sealed_h20_oof_or_sufficient_anchors",
            upper_bound_nonoverlap=maximum,
        ),
        models=checkpoints,
        gemma_requests=0,
        **r3.FLAGS,
    )
