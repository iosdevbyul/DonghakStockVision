"""R11 fitting on bound R8 chronological rows and R10 feature contracts."""

from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest, timestamp
from donghak_stock_vision.data.schema import SEOUL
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
from donghak_stock_vision.storage.autonomous_research import clock
from donghak_stock_vision.storage.failure_feedback_source import _snapshot
from donghak_stock_vision.storage.regime_specialist_research import population


def fit_identity(attempt: str, fold: str, regime_name: str) -> str:
    return digest(dict(attempt=attempt, role=fold, regime=regime_name))


def _prior_key(fit: dict[str, Any]) -> str:
    config = fit["config"]
    return digest(
        dict(
            horizon=fit["horizon"],
            candidate={k: v for k, v in config["candidate"].items() if k != "name"},
            features=config["features"],
            population=fit["training_population"],
        )
    )


def fit_panel(
    root: Path,
    plan: dict[str, Any],
    attempt: str,
    role: str,
    train: list[Sample],
    valid: list[Sample],
    base: list[dict[str, Any]],
    choice: dict[str, Any],
    prior: dict[str, list[str]],
) -> dict[str, Any]:
    require(choice in CATALOG, "r11_catalog_binding")
    require(bool(train) and bool(valid) and len(valid) == len(base), "r11_population_size")
    cutoff = min(v.trading_date for v in valid)
    require(
        all(s.label_end is not None and s.label_end < cutoff for s in train)
        and len({r["sample_id"] for r in base}) == len(base)
        and all(
            s.ticker == r["ticker"]
            and s.label == r["label"]
            and s.trading_date.isoformat() == r["input_date"]
            and list(regime(s)) == r["regimes"]
            for s, r in zip(valid, base, strict=True)
        ),
        "r11_population_binding",
    )
    candidate = Candidate(
        "r11_linear", "linear", choice["value"], {"solver": "lbfgs", "class_weight": None}
    )
    scores = [r["scores"]["rf"] for r in base]
    routes: dict[int, str] = {}
    completed = []
    for name in REGIMES if choice["specialist"] else ("all",):
        training = [s for s in train if name == "all" or name in regime(s)]
        indices = [i for i, s in enumerate(valid) if name == "all" or name in regime(s)]
        if not indices or not metrics.meets_population(population(training)):
            continue
        require(not set(indices) & routes.keys(), "r11_specialist_overlap")
        projected, names = sources.project(training, choice["mask"])
        heldout, labels = sources.project([valid[i] for i in indices], choice["mask"])
        require(
            names == labels and all(len(s.values) == len(names) for s in projected + heldout),
            "r11_feature_schema",
        )
        config = dict(candidate=candidate.to_dict(), features=names)
        identity = fit_identity(attempt, role, name)
        binding = dict(
            identity=identity,
            attempt=attempt,
            fold=role,
            regime=name,
            horizon=plan["horizon"],
            config=config,
            training_population=design.population(projected),
            validation_population=design.population(heldout),
            applied=len(indices),
        )
        binding["r10_exact_setting_ids"] = prior.get(_prior_key(binding), [])
        old_binding = oof._one(root, "r11_fit_binding", identity)
        require(old_binding is None or old_binding == binding, "r11_fit_binding_changed")
        oof._put(root, "r11_fit_binding", binding)
        existing = oof._one(root, "oof_checkpoint", identity) is not None
        model, checkpoint = oof._fit(
            root, plan, identity, plan["horizon"], config, projected, meta=True
        )
        require(
            model["features"] == names
            and model["n_train"] == len(projected)
            and model["C"] == choice["value"]
            and checkpoint["identity"] == identity,
            "r11_model_setting_binding",
        )
        completed.append(dict(identity=identity, model_id=checkpoint["model_id"], reused=existing))
        for i, score in zip(indices, predict_candidate(candidate, model, heldout), strict=True):
            scores[i] = score
            routes[i] = name
    labeled = [row | {"route": routes.get(i, "rf_fallback")} for i, row in enumerate(base)]
    rows = r3._scored(labeled, {"model": scores, "rf": [r["scores"]["rf"] for r in base]}, 0.5)
    return dict(
        role=role,
        rows=rows,
        metrics=metrics.summary(rows, "model"),
        baseline=metrics.summary(rows, "rf"),
        covered=len(routes),
        models=completed,
    )


def _paired_prices(
    rows: list[dict[str, Any]],
    samples: list[Sample],
    observations: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    output = []
    for row, sample in zip(rows, samples, strict=True):
        key = design.key(sample)
        facts = observations[key]
        require(
            row["sample_id"] == key
            and all(
                row[k] == facts[k]
                for k in ("sample_id", "ticker", "input_date", "target_date", "label", "regimes")
            )
            and facts["reference_date"] == sample.anchor_at.astimezone(SEOUL).date().isoformat()
            and research_v2.direction_label(facts["reference_price"], facts["actual_price"])
            == sample.label
            and facts["actual_return"] == facts["actual_price"] / facts["reference_price"] - 1,
            "r11_retained_price_label_binding",
        )
        output.append(facts | {"scores": row["scores"]})
    return output


def study(root: Path, plan: dict[str, Any], attempt: str, choice: dict[str, Any]) -> dict[str, Any]:
    signal_plan, _ = sources.prior(plan["source_request"])
    old, frozen, origin = sources.source(signal_plan["request"])
    h = plan["horizon"]
    require(frozen["plan_id"] == plan["advisory"]["r8_plan"], "r11_r8_plan_binding")
    train_snapshot, _ = _snapshot(origin["sources"][0], "train", origin["training_tickers"]["16"])
    cache = research_v2.prepare_features(train_snapshot)
    peers = build_peer_features(cache)
    at = timestamp(clock())
    usable = {
        (ticker, row["date"]): row["input_hash"]
        for ticker, entries in cache.items()
        for row in entries
        if "values" in row and timestamp(row["available_at"]) <= at
    }
    require(
        len(usable) == sum("values" in r for v in cache.values() for r in v),
        "r11_peer_availability",
    )
    data, panels = r9._oof_panels(old, frozen, h)
    original = [Sample.from_dict(s) for s in data["train"]]
    require(
        all(usable.get((s.ticker, s.trading_date.isoformat())) == s.input_hash for s in original),
        "r11_causal_input_binding",
    )
    observations = {o["sample_id"]: o for o in data["observations"]}
    require(len(observations) == len(data["observations"]), "r11_duplicate_source_sample")
    folds = design.folds(data["sessions"], original, h)
    require([spec for spec, _, _ in folds] == frozen["plan"]["folds"][str(h)], "r11_fold_pin")
    prior: dict[str, list[str]] = {}
    for location in (plan["source_request"]["signal_root"], plan["request"]["specialist_root"]):
        for v in oof._records(Path(location), "oof_checkpoint").values():
            if v["horizon"] == h:
                prior.setdefault(_prior_key(v), []).append(v["identity"])
    results = []
    for i, (_, train, valid) in enumerate(folds):
        vectors, facts = panels[i]
        matched = _paired_prices(r9._scored(vectors, facts, {}), valid, observations)
        results.append(
            fit_panel(
                root,
                plan,
                attempt,
                str(i),
                augment(train, peers),
                augment(valid, peers),
                matched,
                choice,
                prior,
            )
        )
    return dict(candidate=choice, folds=results, **r3.FLAGS)
