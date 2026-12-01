"""Read-only advisory experience, distinct from selectable experiment memory."""

from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import regime_research_contract as signals
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.autonomous_research import DB
from donghak_stock_vision.storage.krx_backfill import read_pin
from donghak_stock_vision.storage.research_studies import _file_sha256


def delta(panel: dict[str, Any], left: str, right: str) -> dict[str, Any]:
    a, b = (panel["summaries"][name]["metrics"] for name in (left, right))
    require(a["n"] == b["n"], "experience_population_mismatch")
    return {
        "n": a["n"],
        "correct_delta": b["correct"] - a["correct"],
        "ba_delta": round(b["balanced_accuracy"] - a["balanced_accuracy"], 6),
        "ap_delta": round(b["pr_auc_ap"] - a["pr_auc_ap"], 6),
        "auc_delta": round(b["roc_auc"] - a["roc_auc"], 6),
        "brier_delta": round(b["brier_score"] - a["brier_score"], 6),
    }


def restore(root: Path, pin_file: Path, horizon: int) -> dict[str, Any]:
    require(horizon in (1, 5), "experience_horizon")
    pin = read_pin(pin_file)
    plan = signals.plan_for(root, pin)
    require(plan["version"] == signals.SPECIALIST_VERSION, "experience_specialist_plan")
    request = plan["request"]
    signal_root = Path(request["signal_root"])
    r9_root = Path(request["r9_root"])
    signal_pin = read_pin(Path(request["signal_pins"]) / "plan.pin")
    calibration_pin = read_pin(Path(request["r9_pins"]) / "plan.pin")
    require(signal_pin == plan["signal_plan"], "experience_signal_pin")
    before = _file_sha256(root / DB)
    require(
        all(_file_sha256(Path(p)) == sha for p, sha in plan["source_sha256"].items()),
        "experience_source_changed",
    )
    signal_plan = signals.plan_for(signal_root, signal_pin)
    calibration = r9.report(r9_root, calibration_pin)
    old, frozen, _ = signals.source(signal_plan["request"])
    require(
        str(old) == request["r8_root"]
        and frozen["plan_id"] == plan["r8_plan"]
        and signal_plan["r8_plan"] == plan["r8_plan"],
        "experience_r8_binding",
    )
    results = oof._records(root, "r10_result")
    prior_results = oof._records(signal_root, "r10_result")
    require(
        len(results) == len(prior_results) == 2
        and len(oof._records(signal_root, "oof_checkpoint")) == 21,
        "experience_incomplete",
    )
    for owner in (root, signal_root):
        for model in oof._records(owner, "oof_checkpoint").values():
            path = owner / model["checkpoint"]
            require(
                path.parent == owner / "models" and _file_sha256(path) == model["model_id"],
                "experience_checkpoint_changed",
            )
        audits = oof._records(owner, "r10_audit")
        require(
            len(audits) == 2
            and all(
                a["returncode"] == 0
                and not a["reason"]
                and a["compute_reservation"]["release_confirmed"]
                for a in audits.values()
            ),
            "experience_incomplete_audit",
        )
    for collection in (results, prior_results):
        require(
            {r["horizon"] for r in collection.values()} == {1, 5}
            and all(all(r[k] is False for k in r3.FLAGS) for r in collection.values()),
            "experience_safety_flags",
        )
    result = next(r for r in results.values() if r["horizon"] == horizon)
    previous = next(r for r in prior_results.values() if r["horizon"] == horizon)
    panels = result["folds"] + [result["development"]]
    old_panels = previous["folds"] + [previous["development"]]
    relative = []
    specialist = []
    for panel, old_panel in zip(panels, old_panels, strict=True):
        require(
            panel["role"] == old_panel["role"]
            and [r["sample_id"] for r in panel["rows"]]
            == [r["sample_id"] for r in old_panel["rows"]],
            "experience_panel_binding",
        )
        relative.append(dict(role=panel["role"], **delta(old_panel, "absolute", "relative_only")))
        specialist.append(
            dict(
                role=panel["role"],
                **delta(panel, "rf", "specialist_blend"),
                routed=panel["routed_rows"],
                gate=panel["stability"]["passed"],
            )
        )
    diagnostics = next(iter(calibration["diagnostics"].values()))[str(horizon)]
    lessons = [
        dict(
            topic="distribution_shift",
            oof_up_rate=diagnostics["priors"]["oof"]["up_rate"],
            development_up_rate=diagnostics["priors"]["development"]["up_rate"],
            recommendation="Investigate temporal stability before probability adjustment.",
        ),
        dict(
            topic="relative_features",
            panels=relative,
            recommendation=(
                "Test relative features separately; do not assume added features improve."
            ),
        ),
        dict(
            topic="specialist_blend",
            panels=specialist,
            recommendation="Preserve RF fallback; require independent chronological evidence.",
        ),
    ]
    require(
        _file_sha256(root / DB) == before
        and all(_file_sha256(Path(p)) == sha for p, sha in plan["source_sha256"].items()),
        "experience_source_changed",
    )
    payload = dict(
        version="regime_advisory_experience_v1",
        horizon=horizon,
        specialist_plan=pin,
        signal_plan=signal_pin,
        calibration_plan=calibration_pin,
        database_sha256=before,
        r8_plan=plan["r8_plan"],
        lessons=lessons,
        evidence_kind="retrospective_cross_study_advice_not_candidate_evidence",
        **r3.FLAGS,
    )
    return payload | {"experience_id": digest(payload)}


def compact(value: dict[str, Any]) -> list[dict[str, Any]]:
    """Bound prompt cost, retain measured deltas and distinguish advisory scope."""
    output = []
    for lesson in value["lessons"]:
        item = {"topic": lesson["topic"], "advice": lesson["recommendation"]}
        if "panels" in lesson:
            item["auc_deltas"] = [p["auc_delta"] for p in lesson["panels"]]
            item["ba_deltas"] = [p["ba_delta"] for p in lesson["panels"]]
        else:
            item["up_rates"] = [
                round(lesson["oof_up_rate"], 4),
                round(lesson["development_up_rate"], 4),
            ]
        output.append(item)
    return output
