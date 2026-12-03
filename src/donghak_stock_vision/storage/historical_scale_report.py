"""Matched historical learning curves and generalization audit."""

import statistics as st
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models import forecast_reliability as forecast
from donghak_stock_vision.models import historical_scale as policy
from donghak_stock_vision.models import predictive_research as validation
from donghak_stock_vision.models.failure_feedback import evidence, paired
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage.analysis import ReadOnlyAnalysisStore
from donghak_stock_vision.storage.autonomous_research import DB
from donghak_stock_vision.storage.forecast_reliability_report import _scores
from donghak_stock_vision.storage.price_pattern_readout import _blocks
from donghak_stock_vision.storage.price_pattern_sources import _models


def _compare(rows: list[dict[str, Any]], a: str, b: str) -> dict[str, Any]:
    matched = [r for r in rows if r["direct"][a] and r["direct"][b]]
    if not matched:
        return dict(n=0, before=None, after=None, paired=None)
    return dict(
        n=len(matched),
        before=_scores(matched, a),
        after=_scores(matched, b),
        paired=paired(matched, a, b),
    )


def _strata(rows: list[dict[str, Any]], methods: tuple[str, ...]) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        labels = [
            f"ticker/{r['ticker']}",
            f"month/{r['input_date'][:7]}",
            *(f"regime/{x}" for x in r["regimes"]),
            f"motif/{r['motif']}",
        ]
        for k in labels:
            groups[k].append(r)
    return {
        key: dict(
            n=len(g),
            anchors=evidence(g)["nonoverlapping_calendar_anchors"],
            models={
                m: dict(
                    correct=sum(r["correct"][m] for r in g), direct=sum(r["direct"][m] for r in g)
                )
                for m in methods
            },
        )
        for key, g in groups.items()
    }


def _magnitude(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result = {}
    for name in policy.RETURN_METHODS:
        direct = [r for r in rows if r["direct"][name]]
        stat = forecast.magnitude(rows, name)
        result[name] = stat | dict(
            direct=len(direct), on_direct=forecast.magnitude(direct, name) if direct else None
        )
        if name in policy.ANALOGS and direct:
            estimates = [r["returns"][name] for r in direct]
            result[name]["neighbors"] = {
                k: st.median(a[k] for a in estimates)
                for k in ("effective", "n", "distance", "matched_tickers", "matched_dates")
            }
    return result


def _panel(result: dict[str, Any]) -> dict[str, Any]:
    folders = result["folds"]
    h = result["horizon"]
    direction = [r for f in folders for r in f["direction"]]
    returns = [r for f in folders for r in f["full_returns"]]
    require(
        len({r["sample_id"] for r in direction}) == len(direction)
        and len({r["sample_id"] for r in returns}) == len(returns)
        and {r["sample_id"] for r in returns if r["label"] is not None}
        == {r["sample_id"] for r in direction}
        and all(
            set(r["scores"]) == set(r["direct"]) == set(policy.DIRECTION_METHODS)
            and all(
                0 <= p <= 1
                and (r["direct"][m] or p == r["scores"]["rf"])
                and r["correct"][m] == (int(p >= 0.5) == r["label"])
                for m, p in r["scores"].items()
            )
            for r in direction
        )
        and all(
            set(r["returns"]) == set(r["direct"]) == set(policy.RETURN_METHODS) for r in returns
        ),
        "historical_scale_matched_population",
    )
    stats = {
        m: _scores(direction, m)
        | dict(
            direct=sum(r["direct"][m] for r in direction),
            rf_paired=paired(direction, "rf", m),
            r111_paired=paired(direction, "lr_relative_price" if h == 1 else "mixed20", m),
            r112_paired=paired(direction, "multi24" if h == 1 else "multi16", m),
        )
        for m in policy.DIRECTION_METHODS
    }
    held = [r for r in direction if r["is_heldout"]]
    folds = []
    for f in folders:
        rows = f["direction"]
        available = evidence(rows)
        summary: dict[str, dict[str, Any]] = {
            m: dict(
                metrics=_scores(rows, m),
                trading_dates=len({r["input_date"] for r in rows}),
                evidence=available,
            )
            for m in policy.DIRECTION_METHODS
        }
        folds.append(
            {k: v for k, v in f.items() if k not in ("direction", "full_returns")}
            | dict(
                anchors=available["nonoverlapping_calendar_anchors"],
                direction={
                    m: x["metrics"]
                    | dict(
                        direct=sum(r["direct"][m] for r in rows),
                        gate=validation.compare(rows, summary, "rf", m, h)["status"],
                        blocks=_blocks(rows, m),
                    )
                    for m, x in summary.items()
                },
                returns=_magnitude(f["full_returns"]),
            )
        )
    common_tests = {
        "size_24_to_32": ("original24", "expanded32"),
        "window_84_to_154": ("short84", "short154"),
        "window_154_to_full": ("short154", "expanded32"),
        "pooled": ("expanded32", "pooled"),
        "after_failure": ("expanded32", "balanced32"),
        "analog_same_to_16": ("analog_same", "analog16"),
        "analog_16_to_24": ("analog16", "analog24"),
        "analog_24_to_32": ("analog24", "analog32"),
        "individual": ("expanded32", "individual"),
    }
    return dict(
        direction=stats,
        folds=folds,
        returns=_magnitude(returns),
        neutral=len(returns) - len(direction),
        evaluation_tickers=len({r["ticker"] for r in direction}),
        paired={k: _compare(direction, a, b) for k, (a, b) in common_tests.items()},
        heldout=dict(
            tickers=len({r["ticker"] for r in held}),
            n=len(held),
            paired=_compare(held, "expanded32", "heldout"),
            seen_model=_scores(held, "expanded32"),
            out_of_ticker_model=_scores(held, "heldout"),
        ),
        strata=_strata(
            direction, ("rf", "original24", "expanded32", "pooled", "balanced32", "analog32")
        ),
        eligibility=result["eligibility"],
        parent_result=result["parent_result"],
    )


def read(root: Path, plan: dict[str, Any]) -> dict[str, Any]:
    kinds = (
        "historical_scale_attempt",
        "historical_scale_audit",
        "historical_scale_inventory",
        "historical_scale_result",
        "historical_scale_diagnosis",
        "oof_fit_started",
        "oof_checkpoint",
    )
    with closing(ReadOnlyAnalysisStore(root / DB)) as reader:
        reader.connection.execute("BEGIN")
        data = {k: dict(reader.all(k)) for k in kinds}
    attempts = data["historical_scale_attempt"]
    audit = next(iter(data["historical_scale_audit"].values()), None)
    inventory = next(iter(data["historical_scale_inventory"].values()), None)
    raw = data["historical_scale_result"]
    starts = {r["identity"]: r for r in data["oof_fit_started"].values()}
    models = {r["identity"]: r for r in data["oof_checkpoint"].values()}
    require(
        len(attempts) <= 1
        and len(data["historical_scale_audit"]) <= 1
        and (audit is None or audit["attempt"] in attempts)
        and len(data["historical_scale_inventory"]) <= 1
        and (inventory is None or inventory["plan"] == plan["pin"])
        and len(starts) == len(data["oof_fit_started"])
        and len(models) == len(data["oof_checkpoint"])
        and models.keys() <= starts.keys()
        and len(starts) <= plan["total_fit_ceiling"]
        and all(
            v["horizon"] == starts[k]["horizon"] and v["started_at"] == starts[k]["started_at"]
            for k, v in models.items()
        ),
        "historical_scale_ledger_binding",
    )
    _models(root, list(models.values()))
    results = {}
    owned = set()
    for rid, value in raw.items():
        h = value["horizon"]
        require(
            h in (1, 5)
            and str(h) not in results
            and value["plan"] == plan["pin"]
            and all(value[k] is False for k in r3.FLAGS),
            "historical_scale_result_binding",
        )
        diag = data["historical_scale_diagnosis"][value["diagnosis"]]
        require(
            diag["horizon"] == h and diag["plan"] == plan["pin"],
            "historical_scale_diagnosis_binding",
        )
        for fold in value["folds"]:
            for name in (*policy.CLASSIFIERS, *policy.REGRESSORS):
                rows = fold["full_returns"] if name in policy.REGRESSORS else fold["direction"]
                if name not in fold["fit_alias"] and any(r["direct"][name] for r in rows):
                    key = digest(
                        dict(plan=plan["pin"], horizon=h, fold=fold["fold"], candidate=name)
                    )
                    require(key in models and key not in owned, "historical_scale_checkpoint_owner")
                    owned.add(key)
            individual = {r["ticker"] for r in fold["direction"] if r["direct"]["individual"]}
            for t in individual:
                key = digest(
                    dict(
                        plan=plan["pin"], horizon=h, fold=fold["fold"], candidate=f"individual_{t}"
                    )
                )
                require(
                    key in models and key not in owned, "historical_scale_individual_checkpoint"
                )
                owned.add(key)
        results[str(h)] = _panel(value) | dict(result_id=rid, diagnosis=diag)
    complete = bool(
        set(results) == {"1", "5"}
        and starts.keys() == models.keys() == owned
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
        inventory=inventory,
        checkpoints=models,
        fit_starts=len(starts),
        fit_completions=len(models),
        fit_seconds=sum(v["fit_seconds"] for v in models.values()),
        gemma_requests=0,
        **r3.FLAGS,
    )
