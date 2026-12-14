import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.models import adaptive_research_policy as adviser
from donghak_stock_vision.models import continuous_research_policy as rules
from donghak_stock_vision.storage import continuous_research as study
from donghak_stock_vision.storage import continuous_research_memory as memory
from donghak_stock_vision.storage.experience_replay_journal import journal
from donghak_stock_vision.storage.krx_backfill import write_new


def test_failure_feedback_changes_choice_without_retrying_used_action() -> None:
    options = tuple(x for x in rules.CATALOG if x["id"] != "ticker_025")
    before, _ = rules.propose(options, None)
    strong = dict(
        metrics=dict(fixed={"fpr": 0.3}, distribution={"fpr": 0.35}),
        errors={"fixed_only": 9, "candidate_only": 6},
        anchors=27,
    )
    after, reason = rules.propose(options, strong)
    assert before["id"] != after["id"] == "false_up_025"
    assert reason == "observed_false_up_or_new_errors"
    smaller = strong | dict(
        metrics=dict(fixed={"fpr": 0.3}, distribution={"fpr": 0.29}),
        errors={"fixed_only": 2, "candidate_only": 4},
        anchors=8,
    )
    later, reason = rules.propose(options, smaller)
    assert later["id"] == "date_025"
    assert reason == "observed_sparse_nonoverlap"


def test_frozen_read_status_does_not_consume_a_fit(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    with journal(root, "fixture-run", write=True) as log:
        log.append("invocation_started", "0", dict(seconds=50))
        log.append("invocation_done", "0", dict(seconds=4, reason="OPERATOR_CHECKPOINT"))
        log.append("invocation_started", "1", dict(seconds=40))
        before = log.head
        result = study.status(log, dict(at="2026-01-01", source_pin="absent", unavailable=[]))
        assert result["state"] == "IN_PROGRESS"
        assert result["remaining_seconds"] == study.DESIGN["total_seconds"] - 44
        assert result["fits"] == 0 and log.head == before


def test_prospective_projection_is_pinned_and_reserved(tmp_path: Path) -> None:
    path = tmp_path.resolve() / "sample-publication.json"
    row: dict[str, Any] = dict(
        predictionId="forecast-id",
        sourceQuality="local_provider_capture",
        modelSha256="sha",
        inputTradingDate="2026-12-04",
        ticker="001620",
        horizon=1,
        actualLabel=None,
        predictedClass=1,
        outcomeSessions=["2026-12-08"],
        r12Evidence=dict(
            status="PENDING",
            forecastHash="seal",
            inputSourcePin="source",
            evaluationId=None,
            evaluatedAt=None,
            actualReceiptPin=None,
        ),
    )
    write_new(path, FrozenJSON.freeze(dict(predictions=[row], r12Source={})).payload_json)
    request = dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    result = memory.prospective(request)
    assert result["state"] == {"PENDING": 1}
    assert result["predictions"]["forecast-id"]["training_eligible"] is False
    path.write_text("{}")
    with pytest.raises(ValueError, match="r19_prospective_publication_pin"):
        memory.prospective(request)


def test_context_memory_blocks_a_renamed_repeat_but_preserves_new_dataset_and_features() -> None:
    old = adviser.ExperimentContext(
        "linear",
        {"c": 10.0, "solver": "lbfgs"},
        5,
        "v2",
        "legacy",
        ("dataset-1", "dataset-2"),
        ("001620", "002020"),
        ("2025-09-01", "2026-03-30"),
        "train-hash",
        "experienced",
        0.05,
        ("r1", "r2"),
        "evaluation",
        42,
    )
    memory = (adviser.CompletedExperiment("absolute-c10.0", old, "published-result", "failed"),)
    contexts = {
        "absolute-c10.0": old,
        "renamed": replace(old, tickers=tuple(reversed(old.tickers))),
        "new-dataset": replace(old, dataset_pins=("new-source",)),
        "new-feature": replace(old, feature_mask="ohlcv"),
    }
    catalog = tuple(dict(id=name) for name in contexts)
    allowed, audit = adviser.prefilter(catalog, contexts, memory)
    assert [x["id"] for x in allowed] == ["new-dataset", "new-feature"]
    assert [x["status"] for x in audit] == [
        "identical",
        "equivalent",
        "changed_context",
        "changed_context",
    ]
    same_id = (dict(id="absolute-c10.0"),)
    allowed_again, info = adviser.prefilter(
        same_id,
        {"absolute-c10.0": replace(old, dataset_pins=("new-source",), feature_mask="ohlcv")},
        memory,
    )
    assert allowed_again == same_id
    assert set(info[0]["changed"]) == {"dataset_pins", "feature_mask"}
    assert info[0]["prior_outcome"] == "failed"
    advice = [{"experience_id": "prior-evaluation"}]
    body, schema = adviser.prompt([], advice, 5, catalog=allowed, context_feedback=audit)
    assert "published-result" in body
    assert schema["properties"]["candidate"]["enum"] == ["new-dataset", "new-feature"]
    with pytest.raises(ValueError, match="candidate_not_available"):
        adviser.choose(
            json.dumps(
                dict(
                    candidate="renamed",
                    reason="compare_feature_sets",
                    hypothesis="higher_ap",
                    evidence="advice_1",
                )
            ),
            [],
            advice,
            catalog=allowed,
        )
