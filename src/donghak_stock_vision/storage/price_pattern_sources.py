"""Read-only joins to sealed RF, R10 and R11 prediction evidence."""

from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import Sample, digest, timestamp
from donghak_stock_vision.models import oof_research as design
from donghak_stock_vision.storage import adaptive_research_evaluation as r11_evaluation
from donghak_stock_vision.storage import adaptive_research_fitting as r11_fitting
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.autonomous_research import DB, private_root
from donghak_stock_vision.storage.krx_backfill import read_pin
from donghak_stock_vision.storage.research_studies import _file_sha256

FOUNDATION = "be548e89e0af6d68e899e960b508a639df8ce44a"
REFERENCES = {
    1: ("relative_only-c0.1", "relative_only-c0.1"),
    5: ("relative_only-c1.0", "specialist-c10.0"),
}


def prior(root: Path, pin_file: Path, h: int) -> dict[str, Any]:
    private_root(root)
    plan = oof._get(root, "r11_plan", read_pin(pin_file))
    require(
        plan["execution_version"] == "r11_audited_slots_v1"
        and plan["horizon"] == h
        and all(plan[k] is False for k in r3.FLAGS),
        "price_pattern_r11_scope",
    )
    return plan


def _models(root: Path, models: list[dict[str, Any]]) -> None:
    for m in models:
        path = root / m["checkpoint"]
        require(
            path.parent == root / "models"
            and path.resolve() == path
            and _file_sha256(path) == m["model_id"],
            "price_pattern_source_checkpoint",
        )


def retained(root: Path, h: int) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    choices = oof._records(root, "r11_attempt")
    values = {v["attempt"]: (key, v) for key, v in oof._records(root, "r11_result").items()}
    audits = {v["attempt"]: v for v in oof._records(root, "r11_audit").values()}
    checkpoints = {v["identity"]: v for v in oof._records(root, "oof_checkpoint").values()}
    forecasts, references = {}, {}
    for name, candidate in zip(("r11_relative", "r11_best"), REFERENCES[h], strict=True):
        chosen = [
            (key, req)
            for key, req in choices.items()
            if req["arm"] == "control" and req["candidate"]["id"] == candidate
        ]
        require(len(chosen) == 1, "price_pattern_r11_candidate")
        attempt, req = chosen[0]
        result_id, result = values[attempt]
        audit = audits[attempt]
        require(
            result["candidate"] == req["candidate"]
            and result["step"] == req["step"]
            and result["arm"] == "control"
            and audit["returncode"] == 0
            and not audit["reason"]
            and audit["compute_reservation"]["release_confirmed"]
            and all(result[k] is False for k in r3.FLAGS),
            "price_pattern_r11_receipt",
        )
        models = [checkpoints[m["identity"]] for fold in result["folds"] for m in fold["models"]]
        require(
            all(m["horizon"] == h for m in models)
            and [m["model_id"] for m in models]
            == [m["model_id"] for fold in result["folds"] for m in fold["models"]],
            "price_pattern_r11_checkpoint",
        )
        _models(root, models)
        forecasts[name] = result["folds"]
        references[name] = dict(
            attempt=attempt, result_id=result_id, models=[m["model_id"] for m in models]
        )
    return forecasts, references


def align(
    old: Path,
    frozen: dict[str, Any],
    h: int,
    root: Path,
    signal_root: Path,
) -> tuple[
    list[str],
    list[tuple[dict[str, Any], list[Sample], list[Sample], list[dict[str, Any]]]],
    dict[str, Any],
]:
    data, panels = r9._oof_panels(old, frozen, h)
    samples = list(map(Sample.from_dict, data["train"]))
    facts = {x["sample_id"]: x for x in data["observations"]}
    require(len(facts) == len(data["observations"]), "price_pattern_duplicate_facts")
    folds = design.folds(data["sessions"], samples, h)
    require([sp for sp, _, _ in folds] == frozen["plan"]["folds"][str(h)], "price_pattern_fold_pin")
    retained_scores, references = retained(root, h)
    signals = [
        (k, v) for k, v in oof._records(signal_root, "r10_result").items() if v["horizon"] == h
    ]
    require(len(signals) == 1, "price_pattern_r10_candidate")
    signal_id, signal = signals[0]
    models = [f["models"]["absolute"] for f in signal["folds"]]
    _models(signal_root, models)
    references["r10_existing"] = dict(
        result_id=signal_id,
        models=[m["model_id"] for m in models],
        training_populations=[m["training_population"] for m in models],
    )
    references["rf"] = dict(
        plan=frozen["plan_id"],
        models=sorted(
            {
                v["rows"][0]["model_id"]
                for v in frozen["fold_scores"].values()
                if v.get("role") == "rf"
                and any(
                    v.get("fold_id") == digest(dict(plan_id=frozen["plan_id"], fold=s))
                    for s, _, _ in folds
                )
            }
        ),
    )
    output = []
    for i, (spec, train, valid) in enumerate(folds):
        vectors, observations = panels[i]
        entries = r11_fitting._paired_prices(r9._scored(vectors, observations, {}), valid, facts)
        for name, previous in retained_scores.items():
            saved = previous[i]["rows"]
            require(previous[i]["role"] == str(i), "price_pattern_r11_fold")
            for a, b in zip(entries, saved, strict=True):
                require(
                    all(a[k] == b[k] for k in r11_evaluation.FACTS)
                    and a["scores"]["rf"] == b["scores"]["rf"],
                    "price_pattern_r11_population",
                )
                a["scores"][name] = b["scores"]["model"]
                a.setdefault("direct", {})[name] = b["route"] != "rf_fallback"
        absolute = signal["folds"][i]
        require(
            absolute["role"] == str(i) and models[i]["horizon"] == h,
            "price_pattern_r10_fold_binding",
        )
        for a, b in zip(entries, absolute["rows"], strict=True):
            require(
                all(a[k] == b[k] for k in r11_evaluation.FACTS),
                "price_pattern_r10_population",
            )
            a["scores"]["r10_existing"] = b["scores"]["absolute"]
            a["direct"]["r10_existing"] = True
        output.append((spec, train, valid, entries))
    return data["sessions"], output, references


def confirm_inputs(
    rows: list[Sample], eligible: dict[tuple[str, str], tuple[str, str]], recorded_at: str
) -> None:
    at = timestamp(recorded_at)
    require(
        all(
            (entry := eligible.get((s.ticker, s.trading_date.isoformat()))) is not None
            and entry[0] == s.input_hash
            and timestamp(entry[1]) <= at
            and s.label_available_at is not None
            and s.label_available_at <= at
            for s in rows
        ),
        "price_pattern_input_or_label_unavailable",
    )


def hashes(root: Path, previous: dict[str, Any]) -> dict[str, str]:
    pinned: dict[str, str] = previous["source_sha256"]
    return pinned | {str(root / DB): _file_sha256(root / DB)}
