"""Seal the R15 evaluation calendar, prior bank, and independent head receipt."""

import os
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.models import adaptive_experience as policy
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage.adaptive_experience_source import (
    VERSION,
    inspect,
    pinned_document,
)
from donghak_stock_vision.storage.experience_replay import clock, dates
from donghak_stock_vision.storage.experience_replay_journal import GENESIS, Journal
from donghak_stock_vision.storage.krx_backfill import read_pin, write_new

PLAN = "adaptive-plan.json"
BANK = "prior-bank.json"
MAX_DOCUMENT = 32 * 1024**2


def windows(replay: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    days = replay["days"]
    result: dict[str, list[dict[str, Any]]] = {}
    for h, boundaries in policy.ROUND_DAYS.items():
        require(set(boundaries) <= set(days), "r15_preregistered_decision_not_a_session")
        result[h] = []
        for r, start in enumerate(boundaries):
            nxt = boundaries[r + 1] if r + 1 < len(boundaries) else None
            anchors = [
                days[i]
                for i in replay["anchors"]
                if days[i] >= start and (nxt is None or dates(days, i, int(h))[2] < nxt)
            ]
            require(bool(anchors), "r15_empty_evaluation_window")
            result[h].append(dict(start=start, first=anchors[0], last=anchors[-1], anchors=anchors))
    return result


def inventory(bank: dict[str, Any], replay: dict[str, Any], replay_pin: str) -> dict[str, Any]:
    return dict(
        replay_pin=replay_pin,
        source_pin=bank["source_pin"],
        calendar_pin=bank["calendar_pin"],
        dataset_id=bank["dataset_id"],
        historical_train_tickers=bank["tickers"],
        replay_evaluation_tickers=bank["evaluation_tickers"],
        panels={
            h: {k: v for k, v in p.items() if k != "rows"} | {"retained": len(p["rows"])}
            for h, p in bank["panels"].items()
        },
        windows=windows(replay),
    )


def stage(request: dict[str, Any], root: Path, pin: Path) -> dict[str, Any]:
    require(
        root.is_absolute()
        and root.resolve() == root
        and not root.exists()
        and pin.is_absolute()
        and pin.resolve() == pin
        and not pin.exists()
        and not pin.is_relative_to(root)
        and pin.parent.is_dir()
        and pin.parent.stat().st_mode & 0o077 == 0
        and not head_path(pin).exists(),
        "r15_new_private_output",
    )
    bank, replay, replay_pin = inspect(request)
    known = inventory(bank, replay, replay_pin)
    original = FrozenJSON.freeze(bank)
    plan = FrozenJSON.freeze(
        dict(
            version=VERSION,
            request=request,
            inventory=known,
            budget=policy.BUDGET,
            gate=policy.GATE,
            catalog=policy.STAGES,
            bank_pin=original.identifier,
            registered_at=clock(),
            environment=provenance()["versions"],
            source_mode="exposed_historical_observed",
            pit_qualified=False,
            independent_validation=False,
        )
    )
    root.mkdir(mode=0o700)
    write_new(root / BANK, original.payload_json)
    write_new(root / PLAN, plan.payload_json)
    write_new(pin, plan.identifier)
    write_new(head_path(pin), GENESIS)
    return known | dict(plan=plan.identifier, bank_pin=original.identifier)


def load(root: Path, pin: Path) -> tuple[dict[str, Any], str]:
    require(
        root.is_absolute()
        and root.resolve() == root
        and root.is_dir()
        and root.stat().st_mode & 0o077 == 0
        and not pin.is_relative_to(root),
        "r15_private_run_required",
    )
    identifier = read_pin(pin)
    value = pinned_document(root / PLAN, identifier, 512 * 1024)
    require(
        value["version"] == VERSION
        and (value["catalog"], value["gate"], value["budget"])
        == (policy.STAGES, policy.GATE, policy.BUDGET)
        and value["environment"] == provenance()["versions"],
        "r15_plan_runtime_contract",
    )
    return value, identifier


def head_path(pin: Path) -> Path:
    return pin.with_suffix(".head.pin")


def verify_receipt(pin: Path, journal: Journal) -> None:
    head = read_pin(head_path(pin))
    require(
        head == GENESIS
        or any(row["seal"] == head for kinds in journal.records.values() for row in kinds.values()),
        "r15_journal_rollback_or_replacement",
    )


def publish_receipt(pin: Path, journal: Journal) -> None:
    path = head_path(pin)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    write_new(temp, journal.head)
    os.replace(temp, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
