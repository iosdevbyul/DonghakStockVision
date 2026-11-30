"""R10 specialists: reuse verified global scores, train only on eligible past regimes."""

from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.features.relative_strength import augment, build_peer_features
from donghak_stock_vision.models import autonomous_strategy as stability
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.models import predictive_research as metrics
from donghak_stock_vision.models import regime_specialists as router
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.models.experiment import predict_candidate
from donghak_stock_vision.models.regime_ensemble import REGIMES, require_disjoint
from donghak_stock_vision.models.stock_generalization import regime
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import regime_signal_research as signals
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.failure_feedback_source import _snapshot
from donghak_stock_vision.storage.krx_backfill import read_pin
from donghak_stock_vision.storage.research_studies import _file_sha256

VERSION = "r10_regime_specialist_v1"


def prior(request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    root = Path(request["signal_root"])
    pin = read_pin(Path(request["signal_pins"]) / "plan.pin")
    plan = signals.plan_for(root, pin)
    require(
        plan["version"] == signals.VERSION
        and plan["request"]
        == ({k: request[k] for k in plan["request"]} | {"version": signals.VERSION}),
        "r10_specialist_prior_plan",
    )
    models = oof._records(root, "oof_checkpoint")
    results = oof._records(root, "r10_result")
    require(
        len(models) == 21
        and len(results) == 2
        and {r["horizon"] for r in results.values()} == {1, 5}
        and all(all(r[k] is False for k in r3.FLAGS) for r in results.values()),
        "r10_specialist_prior_complete",
    )
    for m in models.values():
        path = root / m["checkpoint"]
        require(
            path.parent == root / "models" and _file_sha256(path) == m["model_id"],
            "r10_specialist_checkpoint",
        )
    return plan, results


def population(rows: list[Sample]) -> dict[str, Any]:
    facts = [
        dict(
            ticker=s.ticker,
            input_date=s.trading_date.isoformat(),
            target_date=s.label_end.isoformat() if s.label_end else "",
            label=s.label,
            regimes=list(regime(s)),
        )
        for s in rows
    ]
    from donghak_stock_vision.models.failure_feedback import evidence

    return dict(evidence=evidence(facts), trading_dates=len({s.trading_date for s in rows}))


def panel(
    root: Path,
    plan: dict[str, Any],
    pin: str,
    h: int,
    role: str,
    train: list[Sample],
    valid: list[Sample],
    retained: list[dict[str, Any]],
    base: list[dict[str, Any]],
) -> dict[str, Any]:
    require(
        bool(valid)
        and bool(train)
        and all(
            s.label_end is not None and s.label_end < min(v.trading_date for v in valid)
            for s in train
        )
        and len(valid) == len(retained) == len(base),
        "r10_specialist_temporal_scope",
    )
    for s, a, b in zip(valid, retained, base, strict=True):
        require(
            a["sample_id"] == b["sample_id"]
            and s.ticker == a["ticker"] == b["ticker"]
            and s.label == a["label"] == b["label"]
            and s.trading_date.isoformat() == a["input_date"] == b["input_date"]
            and list(regime(s)) == a["regimes"] == b["regimes"],
            "r10_specialist_population",
        )
    details: dict[str, Any] = {}
    specialized: dict[int, float] = {}
    for name in REGIMES:
        subset = [s for s in train if name in regime(s)]
        evidence = population(subset)
        indices = [i for i, s in enumerate(valid) if name in regime(s)]
        enough = metrics.meets_population(evidence)
        details[name] = dict(population=evidence, training_rows=len(subset), fitted=False)
        if not enough or not indices:
            continue
        training, names = signals.project(subset, "relative_only")
        evaluation, _ = signals.project([valid[i] for i in indices], "relative_only")
        config = dict(candidate=signals.CANDIDATE.to_dict(), features=names)
        identity = digest(dict(plan=pin, horizon=h, role=role, regime=name))
        model, checkpoint = oof._fit(root, plan, identity, h, config, training, meta=True)
        values = predict_candidate(signals.CANDIDATE, model, evaluation)
        specialized.update(zip(indices, values, strict=True))
        details[name].update(fitted=True, checkpoint=checkpoint)
    rows = []
    for i, (a, b) in enumerate(zip(retained, base, strict=True)):
        scores = {k: b["scores"][k] for k in ("rf", "second", "equal_weight")}
        scores.update({k: a["scores"][k] for k in signals.ARMS})
        value = specialized.get(i, scores["rf"])
        scores.update(specialist=value, specialist_blend=(value + scores["rf"]) / 2)
        rows.append(a | dict(scores=scores, specialist_available=i in specialized))
    return dict(role=role, specialists=details, rows=rows)


def evaluate(value: dict[str, Any], history: list[list[dict[str, Any]]], h: int) -> dict[str, Any]:
    rows = value["rows"]
    for earlier in history:
        require_disjoint(earlier, rows)
    selection = router.select(history, h)
    routed = router.route(rows, selection["choices"])
    names = tuple(routed[0]["scores"])
    summaries = {name: metrics.summary(routed, name) for name in names}
    tickers = sorted({r["ticker"] for r in routed})
    dates = sorted({r["input_date"] for r in routed})
    mid = len(dates) // 2
    blocks = ((dates[0], dates[mid - 1]), (dates[mid], max(r["target_date"] for r in routed)))
    trials = {}
    for name in ("rf", "adaptive"):
        view = [r | {"scores": {"model": r["scores"][name]}} for r in routed]
        trials[name] = dict(
            summary=summaries[name],
            blocks=stability.partitions(view, [tickers[::2], tickers[1::2]], time_blocks=blocks),
        )
    return value | dict(
        rows=routed,
        selection=selection,
        summaries=summaries,
        comparison=metrics.compare(routed, summaries, "rf", "adaptive", h),
        stability=stability.stable(trials["adaptive"], trials["rf"], h),
        routed_rows=sum(r["selected_arm"] != "rf" for r in routed),
        specialist_rows=sum(r["specialist_available"] for r in routed),
    )


def study(root: Path, plan: dict[str, Any], pin: str, h: int) -> None:
    request = plan["request"]
    signal_plan, results = prior(request)
    old, frozen, origin = signals.source(signal_plan["request"])
    require(
        frozen["plan_id"] == plan["r8_plan"]
        and read_pin(Path(request["signal_pins"]) / "plan.pin") == plan["signal_plan"]
        and all(_file_sha256(Path(p)) == sha for p, sha in plan["source_sha256"].items()),
        "r10_specialist_source_binding",
    )
    retained = next(r for r in results.values() if r["horizon"] == h)
    train_snapshot, _ = _snapshot(origin["sources"][0], "train", origin["training_tickers"]["16"])
    dev_snapshot, _ = _snapshot(origin["sources"][1], "calibration", origin["development_tickers"])
    train_peer = build_peer_features(research_v2.prepare_features(train_snapshot))
    dev_peer = build_peer_features(research_v2.prepare_features(dev_snapshot))
    data, panels = r9._oof_panels(old, frozen, h)
    original = [Sample.from_dict(s) for s in data["train"]]
    folds = design.folds(data["sessions"], original, h)
    require(
        [spec for spec, _, _ in folds] == frozen["plan"]["folds"][str(h)], "r10_specialist_fold_pin"
    )
    history: list[list[dict[str, Any]]] = []
    completed = []
    for index, (_, train, valid) in enumerate(folds):
        vectors, facts = panels[index]
        base = r9._scored(vectors, facts, {})
        value = panel(
            root,
            plan,
            pin,
            h,
            str(index),
            augment(train, train_peer),
            augment(valid, train_peer),
            retained["folds"][index]["rows"],
            base,
        )
        completed.append(evaluate(value, history, h))
        history.append(value["rows"])
    dev, base = r9._prev_data(frozen)[h]
    value = panel(
        root,
        plan,
        pin,
        h,
        "development",
        augment(original, train_peer),
        augment(dev, dev_peer),
        retained["development"]["rows"],
        base,
    )
    development = evaluate(value, history, h)
    require(
        all(_file_sha256(Path(p)) == sha for p, sha in plan["source_sha256"].items()),
        "r10_specialist_source_changed",
    )
    oof._put(
        root,
        "r10_result",
        dict(horizon=h, folds=completed, development=development, **r3.FLAGS),
    )
