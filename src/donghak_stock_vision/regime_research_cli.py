"""R10 pilot on retained R8/R9 evidence, without training or operational writes."""

import argparse
import json
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.models import autonomous_strategy as stability
from donghak_stock_vision.models import predictive_research as metrics
from donghak_stock_vision.models import regime_ensemble as routing
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.autonomous_research import DB
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_studies import _file_sha256


def evaluate(rows: list[dict[str, Any]], weights: dict[str, float], horizon: int) -> dict[str, Any]:
    # Keep only the fixed-threshold base scores: no R9 threshold arm or fitted stack.
    panel = routing.scored(
        [
            r | {"scores": {k: r["scores"][k] for k in ("rf", "second", "equal_weight")}}
            for r in rows
        ],
        weights,
    )
    names = ("rf", "second", "equal_weight", "adaptive")
    measured = {name: metrics.summary(panel, name) for name in names}
    groups = sorted({r["ticker"] for r in panel})
    dates = sorted({r["input_date"] for r in panel})
    mid = len(dates) // 2
    blocks = ((dates[0], dates[mid - 1]), (dates[mid], max(r["target_date"] for r in panel)))
    trials = {}
    for name in names:
        view = [r | {"scores": {"model": r["scores"][name]}} for r in panel]
        trials[name] = dict(
            summary=measured[name],
            blocks=stability.partitions(view, [groups[::2], groups[1::2]], time_blocks=blocks),
        )
    return dict(
        population=digest([r["sample_id"] for r in panel]),
        summaries=measured,
        comparison=metrics.compare(panel, measured, "rf", "adaptive", horizon),
        stability=stability.stable(trials["adaptive"], trials["rf"], horizon),
        routed_rows=sum(weights.get(routing.trend(r), 1.0) != 1.0 for r in panel),
        rows=panel,
    )


def study(
    r8_root: Path, r8_pins: Path, r9_root: Path, r9_pins: Path, output: Path
) -> dict[str, Any]:
    request = dict(
        version="r9_stacking_calibration_request_v1",
        r8_root=str(r8_root),
        r8_pins=str(r8_pins),
    )
    require(
        output.is_absolute()
        and output.resolve() == output
        and output.parent == r8_root.parent
        and not output.exists(),
        "r10_output_scope",
    )
    source_hash = {str(p): _file_sha256(p) for p in (r8_root / DB, r9_root / DB)}
    root, frozen = r9._frozen(request)
    prior_pin = read_pin(r9_pins / "plan.pin")
    prior = r9.report(r9_root, prior_pin)
    require(
        prior["plan"]["request"] == request
        and prior["plan"]["prior_plan_id"] == frozen["plan_id"]
        and len(prior["results"]) == 1
        and len(prior["models"]) == 4
        and all(prior[k] is False for k in r3.FLAGS),
        "r10_r9_evidence_binding",
    )
    retained = r9._prev_data(frozen)
    report: dict[str, Any] = dict(
        version="r10_regime_routing_pilot_v1",
        r8_plan=frozen["plan_id"],
        r9_plan=prior_pin,
        source_hashes=source_hash,
        evidence_kind="previously_exposed_retrospective_diagnostic",
        horizons={},
        **r3.FLAGS,
    )
    for horizon in (1, 5):
        _, folds = r9._oof_panels(root, frozen, horizon)
        panels = [r9._scored(samples, facts, {}) for samples, facts in folds]
        earlier = [row for part in panels[:-1] for row in part]
        later = panels[-1]
        development = retained[horizon][1]
        routing.require_disjoint(earlier, later)
        routing.require_disjoint(later, development)
        selection = routing.select(earlier, horizon)
        report["horizons"][str(horizon)] = dict(
            selection_population=digest([r["sample_id"] for r in earlier]),
            selection=selection,
            chronological=evaluate(later, selection["weights"], horizon),
            development=evaluate(development, selection["weights"], horizon),
            verdict="RESEARCH_ONLY",
        )
    require(
        all(_file_sha256(Path(p)) == sha for p, sha in source_hash.items()),
        "r10_source_changed",
    )
    output.mkdir(mode=0o700)
    write_new(output / "report.json", json.dumps(report, sort_keys=True, allow_nan=False))
    write_new(output / "report.pin", digest(report))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("r8-root", "r8-pins", "r9-root", "r9-pins", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    result = study(args.r8_root, args.r8_pins, args.r9_root, args.r9_pins, args.output)
    for h, horizon in result["horizons"].items():
        print("H" + h, json.dumps(horizon["selection"]["weights"]))
        for scope in ("chronological", "development"):
            panel = horizon[scope]
            for name, summary in panel["summaries"].items():
                m = summary["metrics"]
                print(
                    scope,
                    name,
                    m["correct"],
                    m["n"],
                    m["balanced_accuracy"],
                    m["pr_auc_ap"],
                    m["brier_score"],
                )
            print("routed", panel["routed_rows"], "gate", panel["stability"]["passed"])


if __name__ == "__main__":
    main()
