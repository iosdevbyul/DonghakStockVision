"""Offline contract tests for the shared inference adapter."""

from unittest.mock import Mock

import pytest
from tris_local_ai import CoordinatorUnavailable, InferenceResponse

from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.storage.tris_local_ai_provider import (
    REQUIRED_CAPABILITIES,
    TrisLocalAIProvider,
)

DIGEST = "b37049369adfe3d2b653af0ab301a062ca5cbe96ace6aa0d3f2559ee9b563fc2"


def provider() -> tuple[TrisLocalAIProvider, Mock]:
    client = Mock()
    client.status.return_value = dict(
        protocol_version=2, capabilities=list(REQUIRED_CAPABILITIES), execution_policy={}
    )
    config = ModelConfig(
        key="gemma",
        provider_id="ollama",
        model_id="gemma4:e2b",
        revision=DIGEST,
        display_name="Gemma",
        endpoint="http://127.0.0.1:11434",
        structured_output=True,
        json_schema=True,
        thinking_supported=True,
    )
    client.infer.return_value = InferenceResponse(
        model=config.model_id,
        content="{}",
        prompt_tokens=100,
        completion_tokens=10,
        done_reason="stop",
        request_id="test-request",
        queue_duration_ms=1000,
        inference_duration_ms=2000,
        model_digest=DIGEST,
        ollama_version="0.32.15",
    )
    return TrisLocalAIProvider(config, client), client


def test_preserves_request_and_does_not_claim_unload() -> None:
    adapter, client = provider()
    schema = {"type": "object"}
    assert adapter.generate("research", schema) == "{}"
    request = client.infer.call_args.args[0]
    assert request.format == schema
    assert request.expected_model_digest == DIGEST
    assert request.options == dict(temperature=0.2, seed=42, num_ctx=4096, num_predict=384)
    assert request.think is False
    assert request.execution_timeout_seconds == 240
    assert adapter.inference_completed and not adapter.unloaded
    assert adapter.metadata["queue_duration_ms"] == 1000
    assert adapter.metadata["inference_seconds"] == 2


def test_unknown_outcome_never_replayed() -> None:
    adapter, client = provider()
    client.infer.side_effect = CoordinatorUnavailable("unknown")
    with pytest.raises(ValueError, match="llm_coordinator_unavailable"):
        adapter.generate("research", {})
    assert client.infer.call_count == 1
    assert not adapter.inference_completed


def test_missing_lease_capability_blocks_dispatch() -> None:
    adapter, client = provider()
    client.status.return_value["capabilities"].remove("compute_reservation_lease")
    with pytest.raises(ValueError, match="llm_coordinator_contract_incompatible"):
        adapter.generate("research", {})
    client.infer.assert_not_called()
