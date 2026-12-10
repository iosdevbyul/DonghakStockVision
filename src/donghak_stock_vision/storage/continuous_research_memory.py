"""Privacy-bounded references to original research and approved inventory."""

import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.storage.adaptive_experience_source import pinned_document
from donghak_stock_vision.storage.analysis import ReadOnlyAnalysisStore
from donghak_stock_vision.storage.krx_backfill import read_pin
from donghak_stock_vision.storage.memory_research_evidence import file_sha
from donghak_stock_vision.storage.real_market_training import _quiescent

# These readers expose artifact identities and counts. No fold, price or label payload is queried.
KIND = {
    "R2": ("failure_feedback_plan", "failure_feedback"),
    "R3": ("predictive_research_plan", "predictive_research_result", "predictive_research_trial"),
    "R4": ("autonomous_strategy_plan", "autonomous_strategy_result"),
    "R6": ("supervised_plan", "supervised_completed", "supervised_checkpoint"),
    "R8": ("oof_plan", "oof_result", "oof_checkpoint"),
    "R9": ("r9_plan", "r9_result", "r9_diagnosis"),
    "R10": ("r10_plan", "r10_result"),
    "R11": ("r11_plan", "r11_result", "r11_fit_binding"),
}


def index(references: dict[str, Any]) -> dict[str, Any]:
    require(set(references) <= {*KIND, "R1", "R5"}, "r19_memory_source_type")
    result: dict[str, Any] = {}
    for stage, ref in references.items():
        fields(ref, "path pin")
        path, pin = Path(ref["path"]), read_pin(Path(ref["pin"]))
        if stage in ("R1", "R5"):
            artifact = pinned_document(path, pin, 32 * 1024**2)
            result[stage] = dict(
                identity=pin,
                kind="pinned_audit_report",
                sections=sorted(artifact),
                exposure="historical_audit" if stage == "R1" else "prospective_reference",
            )
            continue
        require(path.name == "experiments.sqlite3", "r19_memory_database")
        before = file_sha(path)
        _quiescent(path, before)
        kinds = KIND[stage]
        with closing(ReadOnlyAnalysisStore(path)) as store:
            record = store.get(kinds[0], pin)
            require(digest(record) == pin, "r19_older_plan_pin")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            rows = db.execute(
                "SELECT kind,id FROM analysis_artifacts WHERE kind IN ("
                + ",".join("?" for _ in kinds)
                + ") ORDER BY kind,id LIMIT 201",
                kinds,
            ).fetchall()
        require(len(rows) <= 200, "r19_older_index_budget")
        _quiescent(path, before)
        result[stage] = dict(
            identity=pin,
            database_sha=before,
            references=rows,
            counts=dict(Counter(k for k, _ in rows)),
            exposure="metadata_only",
        )
    return result


def inventory(ref: dict[str, Any], owner: dict[str, Any]) -> dict[str, Any]:
    fields(ref, "path pin")
    pin = read_pin(Path(ref["pin"]))
    doc = pinned_document(Path(ref["path"]), pin, 512 * 1024)
    require(
        doc["version"] == "multi_stock_inventory_v1"
        and doc["protected_payloads_read"] is False
        and doc["selection_uses_training_only"] is True,
        "r19_inventory_contract",
    )
    used = {t for tickers in owner["tickers"].values() for t in tickers}
    matched = [r for r in doc["inventory"].values() if r["metadata_eligible"]]
    unapproved = sorted(
        (r for r in matched if r["ticker"] not in used),
        key=lambda r: digest(r["ticker"]),
    )
    # Stable sampling of an approval proposal. No candidate prices are requested.
    return dict(
        inventory_pin=pin,
        full=doc["full_metadata"],
        metadata_eligible=len(matched),
        additional_metadata_candidates=len(unapproved),
        train=owner["inventory"]["training"],
        selection=owner["inventory"]["selection"],
        evaluation=owner["inventory"]["evaluation"],
        new_approved_unexposed=0,
        proposed_scope=dict(
            tickers=sorted(r["ticker"] for r in unapproved[:12]),
            context="2025-07-01—2025-08-29",
            evaluation="2025-09-01—2026-06-18",
            positive_history="prior inventory metadata only",
            required=[
                "source-owner cohort authorization",
                "receipt and calendar PIN replay",
                "corporate action and OHLCV coverage",
                "global exposure cross-check",
            ],
        ),
        protected=["Protected Q3", "Final Test", "unapproved 2024 confirmation", "R13 prices"],
        biases=doc["biases"],
    )


def prospective(ref: dict[str, Any]) -> dict[str, Any]:
    """Retain the authorized R12 projection as reserved prospective evidence."""
    from donghak_stock_vision.backtest.data import FrozenJSON

    fields(ref, "path sha256")
    path = Path(ref["path"])
    require(
        path.is_absolute()
        and path.resolve() == path
        and path.name.endswith("-publication.json")
        and path.is_file()
        and path.stat().st_mode & 0o077 == 0
        and not path.is_symlink()
        and 0 < path.stat().st_size < 4 * 1024**2
        and file_sha(path) == ref["sha256"],
        "r19_prospective_publication_pin",
    )
    body = path.read_bytes()
    import hashlib

    require(hashlib.sha256(body).hexdigest() == ref["sha256"], "r19_publication_changed")
    publication = FrozenJSON(body.decode()).to_dict()
    result = {}
    for r in publication["predictions"]:
        status = r["r12Evidence"]
        key = r["predictionId"]
        require(
            key not in result
            and r["sourceQuality"] == "local_provider_capture"
            and status["status"]
            in ("PENDING", "MATURED", "EVALUATED", "DATA_UNAVAILABLE", "INELIGIBLE"),
            "r19_actual_forecast_owner",
        )
        result[key] = dict(
            forecast_hash=status["forecastHash"],
            model_sha=r["modelSha256"],
            source_pin=status["inputSourcePin"],
            day=r["inputTradingDate"],
            horizon=r["horizon"],
            ticker=r["ticker"],
            outcome_day=r["outcomeSessions"][-1],
            state=status["status"],
            evaluation_id=status["evaluationId"],
            evaluated_at=status["evaluatedAt"],
            actual_receipt=status["actualReceiptPin"],
            actual_label=r["actualLabel"],
            predicted=r["predictedClass"],
            training_eligible=False,
        )
    return dict(
        pin=ref["sha256"],
        role="reserved_independent_prospective",
        state=dict(Counter(x["state"] for x in result.values())),
        source=publication["r12Source"],
        predictions=result,
    )
