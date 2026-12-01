"""Shared R10 research contracts and read-only source binding."""

import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import Sample
from donghak_stock_vision.features.relative_strength import RELATIVE_NAMES
from donghak_stock_vision.features.research import FEATURES_V2
from donghak_stock_vision.models.experiment import Candidate
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import stacking_calibration as r9
from donghak_stock_vision.storage.autonomous_research import DB, private_root
from donghak_stock_vision.storage.failure_feedback_source import source_owner
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new
from donghak_stock_vision.storage.research_studies import _file_sha256

VERSION = "r10_relative_signal_v1"
SPECIALIST_VERSION = "r10_regime_specialist_v1"
ARMS = ("absolute", "relative_only", "combined")
CANDIDATE = Candidate("r10_fixed_linear", "linear", 1.0, {"solver": "lbfgs", "class_weight": None})
FIT_CEILING = 21
WORKER_SECONDS = 240


def source(request: dict[str, Any]) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    fields(request, "version r8_root r8_pins r9_root r9_pins")
    require(request["version"] == VERSION, "r10_request_version")
    r8_request = dict(
        version="r9_stacking_calibration_request_v1",
        r8_root=request["r8_root"],
        r8_pins=request["r8_pins"],
    )
    old, frozen = r9._frozen(r8_request)
    prior = r9.report(Path(request["r9_root"]), read_pin(Path(request["r9_pins"]) / "plan.pin"))
    require(
        prior["plan"]["request"] == r8_request
        and prior["plan"]["prior_plan_id"] == frozen["plan_id"]
        and len(prior["results"]) == 1
        and len(prior["models"]) == 4
        and all(prior[k] is False for k in r3.FLAGS),
        "r10_prior_binding",
    )
    _, origin = oof._source(frozen["plan"]["request"])
    require([source_owner(s) for s in origin["sources"]] == origin["sources"], "r10_source_owner")
    return old, frozen, origin


def register(request: dict[str, Any], root: Path, pins: Path) -> str:
    specialist = request.get("version") == SPECIALIST_VERSION
    if specialist:
        fields(request, "version r8_root r8_pins r9_root r9_pins signal_root signal_pins")
        previous, _ = prior(request)
        old, frozen, _ = source(previous["request"])
        require(
            Path(request["signal_root"]).parent == old.parent,
            "r10_specialist_source_scope",
        )
    else:
        old, frozen, _ = source(request)
    require(
        root.parent == old.parent
        and all(p.is_absolute() and p.resolve() == p and not p.exists() for p in (root, pins))
        and not root.is_relative_to(pins)
        and not pins.is_relative_to(root),
        "r10_output_scope",
    )
    plan = dict(
        version=SPECIALIST_VERSION if specialist else VERSION,
        request=request,
        r8_plan=frozen["plan_id"],
        source_sha256={str(p): _file_sha256(p) for p in (old / DB, Path(request["r9_root"]) / DB)},
        code=provenance(),
        arms=list(ARMS),
        candidate=CANDIDATE.to_dict(),
        total_fit_ceiling=FIT_CEILING,
        worker_seconds=WORKER_SECONDS,
        evidence_kind="retrospective_development_only",
        **r3.FLAGS,
    )
    if specialist:
        signal_db = Path(request["signal_root"]) / DB
        plan["source_sha256"][str(signal_db)] = _file_sha256(signal_db)
        plan["signal_plan"] = read_pin(Path(request["signal_pins"]) / "plan.pin")
    root.mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    pins.mkdir(mode=0o700)
    fd = os.open(root / DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    pin = oof._put(root, "r10_plan", plan)
    write_new(pins / "plan.pin", pin)
    return pin


def plan_for(root: Path, pin: str) -> dict[str, Any]:
    private_root(root)
    plan = oof._get(root, "r10_plan", pin)
    require(
        plan["version"] in (VERSION, SPECIALIST_VERSION)
        and plan["arms"] == list(ARMS)
        and plan["candidate"] == CANDIDATE.to_dict()
        and plan["total_fit_ceiling"] == FIT_CEILING
        and plan["worker_seconds"] == WORKER_SECONDS
        and all(plan[k] is False for k in r3.FLAGS),
        "r10_plan_binding",
    )
    return plan


def project(rows: list[Sample], arm: str) -> tuple[list[Sample], list[str]]:
    require(arm in ARMS, "r10_arm")
    if arm == "absolute":
        return [replace(s, values=s.values[: len(FEATURES_V2)]) for s in rows], list(FEATURES_V2)
    if arm == "relative_only":
        return [replace(s, values=s.values[len(FEATURES_V2) :]) for s in rows], list(RELATIVE_NAMES)
    return rows, list(FEATURES_V2 + RELATIVE_NAMES)


def prior(request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    root = Path(request["signal_root"])
    pin = read_pin(Path(request["signal_pins"]) / "plan.pin")
    plan = plan_for(root, pin)
    require(
        plan["version"] == VERSION
        and plan["request"]
        == ({k: request[k] for k in plan["request"]} | {"version": VERSION}),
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
