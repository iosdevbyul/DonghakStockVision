"""Bind the fixed R16 checkpoint and earlier, already authorized fold owners."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.features import predictive_signals as signal
from donghak_stock_vision.models.adaptive_experience import GATE
from donghak_stock_vision.models.experiment import Candidate
from donghak_stock_vision.storage import adaptive_experience_plan as custody
from donghak_stock_vision.storage import signal_discovery_source as previous
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.analysis import ReadOnlyAnalysisStore
from donghak_stock_vision.storage.experience_replay import clock
from donghak_stock_vision.storage.experience_replay_journal import GENESIS, Journal, journal
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.real_market_training import _quiescent
from donghak_stock_vision.storage.research_checkpoint import verified_estimator

VERSION = "r17_signal_confirmation_v1"
PLAN = "confirmation.json"
DESIGN: dict[str, Any] = {
    "start": "2023-09-15",
    "through": "2023-12-28",
    "context": "2023-07-03",
    "horizons": [1, 5],
    "neutral_bps": 20,
    "threshold": 0.5,
    "min_anchors": 20,
    "min_class": 10,
    "gate": GATE,
    "seeds": [7, 73, 2026],
    "experience_weights": [0.05, 0.20],
    "bootstrap_seed": 1731,
    "bootstrap_repetitions": 399,
    "fit_limit": 12,
    "max_seconds": 240,
    "total_seconds": 480,
}


def fixed(log: Journal, plan: dict[str, Any], root: Path, h: int) -> dict[str, Any]:
    key = f"h{h}-new_only"
    trial = log.get("fit_started")[key]
    result = log.get("fit")[key]
    require(
        trial["horizon"] == h
        and trial["mask"] == "new_only"
        and trial["source_pin"] == plan["source_pin"]
        and trial["feature_names"] == list(signal.NAMES)
        and trial["feature_version"] == signal.VERSION
        and not trial["experience_ids"],
        "r17_fixed_r16_recipe",
    )
    checkpoint = root / f"{key}.pkl"
    model = verified_estimator(
        checkpoint,
        result["model_sha"],
        "random_forest",
        plan["versions"],
        feature_names=signal.NAMES,
    )
    candidate = Candidate(**trial["candidate"])
    require(
        candidate.family == "random_forest"
        and len(model.estimators_) == (candidate.parameters or {}).get("n_estimators")
        and all(getattr(model, p) == v for p, v in (candidate.parameters or {}).items())
        and model.max_depth == candidate.value
        and model.random_state == 42
        and model.class_weight == "balanced",
        "r17_fixed_r16_model_parameters",
    )
    return dict(
        model_id=result["model_id"],
        sha=result["model_sha"],
        checkpoint=str(checkpoint),
        experiment=key,
        candidate=candidate.to_dict(),
        seed=42,
        source_pin=plan["source_pin"],
        training_sample_sha=trial["sample_sha"],
        training_rows=trial["training_rows"],
        training_bank_pin=log.get("training_cache")["ready"]["pin"],
        dataset_pins=plan["owner_pins"],
        training_tickers=trial["training_tickers"],
        training_window=["2022-01-03", "2023-06-30"],
        exposed_through=plan["evaluation_end"],
        features=list(signal.NAMES),
        feature_version=signal.VERSION,
        mask="new_only",
        peer_minimum=signal.MIN_PEERS,
        peer_lookback=20,
        context_maximum=63,
        warmup_minimum=35,
        historical_training_peers=plan["tickers"]["training"],
        historical_evaluation_peers=plan["tickers"]["evaluation"],
        threshold=0.5,
        neutral_bps=20,
        horizon=h,
        versions=plan["versions"],
    )


@contextmanager
def origin(request: dict[str, Any]) -> Iterator[tuple[dict[str, Any], Journal, Path]]:
    root = Path(request["r16_root"])
    pin_file = Path(request["r16_plan_pin"])
    plan, pin = previous.load(root, pin_file)
    with journal(root, pin) as log:
        custody.verify_receipt(pin_file, log)
        require(
            log.head == request["r16_head"] and "evaluation" in log.get("phase"), "r17_r16_head"
        )
        yield plan, log, root


def owner(reference: dict[str, Any]) -> dict[str, Any]:
    import json

    fields(reference, "root pins database_sha")
    root, pins = Path(reference["root"]), Path(reference["pins"])
    path = root / "experiments.sqlite3"
    _quiescent(path, reference["database_sha"])
    binding = {
        name: read_pin(pins / f"{name}.pin") for name in ("plan", "source", "snapshot", "dataset")
    }
    with closing(ReadOnlyAnalysisStore(path)) as store:
        plan = store.get("autonomous_plan", binding["plan"])
        r = store.connection.execute(
            """SELECT json_extract(payload,'$.generalization'),json_extract(payload,'$.folds'),
            json_extract(payload,'$.split'),json_extract(payload,'$.protected_final_test_read')
            FROM analysis_artifacts WHERE kind='autonomous_dataset' AND id=?""",
            (binding["dataset"],),
        ).fetchone()
        require(r is not None, "r17_fold_owner_missing")
        universe, folds, split = map(json.loads, r[:3])
        require(
            plan["version"] == "autonomous_plan_v5"
            and plan["dataset_id"] == binding["dataset"]
            and plan["snapshot_id"] == binding["snapshot"]
            and plan["source_pin"] == binding["source"]
            and digest(universe) == plan["generalization_pin"]
            and not universe["heldout_metrics_used_for_selection"]
            and r[3] == 0
            and folds[-1]["evaluation"] == dict(start=DESIGN["start"], end=DESIGN["through"])
            and split["training"]["start"] <= DESIGN["context"] <= DESIGN["start"]
            and DESIGN["through"] <= split["training"]["end"] < split["final_test"]["start"],
            "r17_existing_fold_scope",
        )
    return reference | dict(
        **binding, tickers=universe["heldout_tickers"], cohort=universe["cohort"]
    )


def prepare(request: dict[str, Any], root: Path, pin: Path) -> dict[str, Any]:
    fields(request, "version r16_root r16_plan_pin r16_head fold_owners")
    require(
        request["version"] == VERSION
        and root.is_absolute()
        and root.resolve() == root
        and not root.exists()
        and pin.is_absolute()
        and pin.resolve() == pin
        and not pin.exists()
        and not pin.is_relative_to(root)
        and pin.parent.is_dir()
        and pin.parent.stat().st_mode & 0o077 == 0
        and not custody.head_path(pin).exists(),
        "r17_new_private_study",
    )
    with origin(request) as (prior, log, parent):
        models = {str(h): fixed(log, prior, parent, h) for h in (1, 5)}
        owners = [owner(x) for x in request["fold_owners"]]
        tickers = sorted(t for x in owners for t in x["tickers"])
        require(
            len(owners) == 2
            and len(set(tickers)) == len(tickers) == 10
            and not set(tickers) & {t for ts in prior["tickers"].values() for t in ts},
            "r17_new_fold_ticker_scope",
        )
        plan = FrozenJSON.freeze(
            dict(
                version=VERSION,
                request=request,
                design=DESIGN,
                checked_at=clock(),
                models=models,
                baseline=prior["model_refs"],
                owners=owners,
                tickers=tickers,
                days=[
                    d
                    for d in prior["days"]["selection"]
                    if DESIGN["context"] <= d <= DESIGN["through"]
                ],
                exposure="previously_exposed_older_owner_cross_validation",
                r16_exposure="same_development_rows_reproduction",
                protected_q3_read=False,
                protected_final_test_read=False,
                independent_validation=False,
            )
        )
    root.mkdir(mode=0o700)
    write_new(root / PLAN, plan.payload_json)
    write_new(pin, plan.identifier)
    write_new(custody.head_path(pin), GENESIS)
    return plan.to_dict() | dict(plan_pin=plan.identifier)


def checked(root: Path, pin: Path) -> tuple[dict[str, Any], str]:
    require(
        root.is_absolute()
        and root.resolve() == root
        and root.is_dir()
        and root.stat().st_mode & 0o077 == 0
        and not pin.is_relative_to(root),
        "r17_private_study",
    )
    identifier = read_pin(pin)
    plan = pinned_document(root / PLAN, identifier, 512 * 1024)
    require(plan["version"] == VERSION and plan["design"] == DESIGN, "r17_plan_contract")
    return plan, identifier


def historical_rows(plan: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Project only the sealed cohort and time window. Never open reserved confirmation."""
    import json

    result = {}
    for o in plan["owners"]:
        path = Path(o["root"]) / "experiments.sqlite3"
        results: dict[str, list[dict[str, Any]]] = {t: [] for t in o["tickers"]}
        placeholders = ",".join("?" for _ in results)
        _quiescent(path, o["database_sha"])
        with closing(ReadOnlyAnalysisStore(path)) as store:
            for t, bar in store.connection.execute(
                f"""SELECT t.key,b.value FROM analysis_artifacts a,json_each(a.payload,'$.rows') t,
                json_each(t.value) b WHERE a.kind='autonomous_snapshot' AND a.id=?
                AND t.key IN ({placeholders})
                AND json_extract(b.value,'$.trading_date') BETWEEN ? AND ?
                ORDER BY t.key, CAST(b.key AS INTEGER) LIMIT 1501""",
                (o["snapshot"], *results, plan["days"][0], plan["days"][-1]),
            ):
                value = json.loads(bar)
                require(
                    value["ticker"] == t
                    and value["market"] == "KOSPI"
                    and value["provider"] == "krx"
                    and value["adjustment"] == "unadjusted"
                    and value["trading_date"] in plan["days"],
                    "r17_cross_fold_price",
                )
                results[t].append(value)
        _quiescent(path, o["database_sha"])
        result.update(results)
    require(
        set(result) == set(plan["tickers"]) and sum(map(len, result.values())) <= 1250,
        "r17_cross_fold_bound",
    )
    return result
