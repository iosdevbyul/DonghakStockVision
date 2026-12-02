"""R11 bounded real fitting on the retained R8/R10 chronological populations."""

from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.relative_strength import augment, build_peer_features
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.models import predictive_research as metrics
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.models.adaptive_research_policy import CATALOG
from donghak_stock_vision.models.experiment import Candidate, predict_candidate
from donghak_stock_vision.models.regime_ensemble import REGIMES
from donghak_stock_vision.models.stock_generalization import regime
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import regime_research_sources as sources
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.failure_feedback_source import _snapshot
from donghak_stock_vision.storage.regime_specialist_research import population


def fit_panel(
    root: Path,
    plan: dict[str, Any],
    attempt: str,
    role: str,
    train: list[Sample],
    valid: list[Sample],
    base: list[dict[str, Any]],
    choice: dict[str, Any],
) -> dict[str, Any]:
    require(choice in CATALOG, "r11_catalog_binding")
    require(
        bool(train)
        and bool(valid)
        and all(
            s.label_end is not None and s.label_end < min(v.trading_date for v in valid)
            for s in train
        )
        and len(valid) == len(base)
        and all(
            s.ticker == r["ticker"]
            and s.label == r["label"]
            and s.trading_date.isoformat() == r["input_date"]
            for s, r in zip(valid, base, strict=True)
        ),
        "r11_population_binding",
    )
    candidate = Candidate(
        "r11_linear", "linear", choice["value"], {"solver": "lbfgs", "class_weight": None}
    )
    scores = [r["scores"]["rf"] for r in base]
    covered = 0
    checkpoints = []
    for name in REGIMES if choice["specialist"] else ("all",):
        training = [s for s in train if name == "all" or name in regime(s)]
        indices = [i for i, s in enumerate(valid) if name == "all" or name in regime(s)]
        if not indices or not metrics.meets_population(population(training)):
            continue
        projected, names = sources.project(training, choice["mask"])
        evaluation, _ = sources.project([valid[i] for i in indices], choice["mask"])
        config = dict(candidate=candidate.to_dict(), features=names)
        identity = digest(dict(attempt=attempt, role=role, regime=name))
        model, checkpoint = oof._fit(
            root, plan, identity, plan["horizon"], config, projected, meta=True
        )
        checkpoints.append(checkpoint["model_id"])
        for i, score in zip(indices, predict_candidate(candidate, model, evaluation), strict=True):
            scores[i] = score
        covered += len(indices)
    rows = r3._scored(
        base, {"model": scores, "rf": [r["scores"]["rf"] for r in base]}, 0.5
    )
    return dict(
        role=role,
        rows=rows,
        metrics=metrics.summary(rows, "model"),
        baseline=metrics.summary(rows, "rf"),
        covered=covered,
        models=checkpoints,
    )


def study(
    root: Path, plan: dict[str, Any], attempt: str, choice: dict[str, Any]
) -> dict[str, Any]:
    signal_plan, _ = sources.prior(plan["source_request"])
    old, frozen, origin = sources.source(signal_plan["request"])
    h = plan["horizon"]
    train_snapshot, _ = _snapshot(origin["sources"][0], "train", origin["training_tickers"]["16"])
    peers = build_peer_features(research_v2.prepare_features(train_snapshot))
    data, panels = r9._oof_panels(old, frozen, h)
    original = [Sample.from_dict(s) for s in data["train"]]
    folds = design.folds(data["sessions"], original, h)
    require([spec for spec, _, _ in folds] == frozen["plan"]["folds"][str(h)], "r11_fold_pin")
    results = []
    for i, (_, train, valid) in enumerate(folds):
        vectors, facts = panels[i]
        results.append(
            fit_panel(
                root,
                plan,
                attempt,
                str(i),
                augment(train, peers),
                augment(valid, peers),
                r9._scored(vectors, facts, {}),
                choice,
            )
        )
    return dict(candidate=choice, folds=results, **r3.FLAGS)
