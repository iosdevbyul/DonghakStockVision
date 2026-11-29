"""Coordinator-only inference boundary; no direct Ollama access or replay."""

from typing import Any

from tris_local_ai import (
    Configuration,
    CoordinatorUnavailable,
    ExecutionTimedOut,
    InferenceRequest,
    InvalidRequest,
    LocalAIError,
    Message,
    ModelIdentityRejected,
    ModelIdentityUnverified,
    QueueExpired,
    QueueFull,
)
from tris_local_ai.coordinator import CoordinatorClient

from donghak_stock_vision.models.llm_provider import ModelConfig

TRIS_LOCAL_AI_REVISION = "ed22d3c04a3acf31d0d87dc791ea3cc3962c72fe"
REQUIRED_CAPABILITIES = {
    "options",
    "think",
    "response_metadata",
    "external_compute_reservation",
    "compute_reservation_lease",
    "execution_policy",
    "model_identity",
    "execution_timeout",
    "resource_telemetry",
}


class TrisLocalAIProvider:
    """Preserve the research request while leaving execution control to the service."""

    coordinated = True

    def __init__(self, config: ModelConfig, client: CoordinatorClient | None = None) -> None:
        self.config = config
        self.client = (
            client
            if client is not None
            else CoordinatorClient(Configuration.load(), client="donghak-stock-vision")
        )
        self.metadata: dict[str, Any] = {}
        self.unloaded = False
        self.inference_completed = False

    def discover(self) -> dict[str, Any]:
        status = self.client.status()
        if status.get("protocol_version") != 2 or not REQUIRED_CAPABILITIES <= set(
            status.get("capabilities", [])
        ):
            raise ValueError("llm_coordinator_contract_incompatible")
        if status.get("halted") or status.get("journal_error"):
            raise ValueError("llm_coordinator_unavailable")
        return dict(
            configured=True,
            reachable=True,
            protocol_version=2,
            execution_policy=status.get("execution_policy"),
        )

    def generate(self, prompt: str, schema: dict[str, Any]) -> str:
        c = self.config
        self.inference_completed = False
        self.metadata = dict(
            provider_id=c.provider_id,
            model_id=c.model_id,
            revision=c.revision,
            coordinator_revision=TRIS_LOCAL_AI_REVISION,
            inference_calls=0,
            unloaded=False,
        )
        c.require_execution()
        try:
            self.metadata.update(self.discover())
            response = self.client.infer(
                InferenceRequest(
                    model=c.model_id,
                    messages=(Message("user", prompt),),
                    format=schema,
                    options=dict(
                        temperature=c.temperature,
                        seed=42,
                        num_ctx=c.context_window,
                        num_predict=c.max_output_tokens,
                    ),
                    think=c.thinking if c.thinking_supported is True else None,
                    expected_model_digest=c.revision,
                    require_model_identity=True,
                    execution_timeout_seconds=c.timeout,
                ),
                require_response_metadata=True,
            )
        except QueueFull as error:
            raise ValueError("llm_coordinator_queue_full") from error
        except QueueExpired as error:
            raise ValueError("llm_coordinator_queue_expired") from error
        except ModelIdentityRejected as error:
            raise ValueError("llm_coordinator_identity_rejected") from error
        except ModelIdentityUnverified as error:
            raise ValueError("llm_coordinator_identity_unverified") from error
        except ExecutionTimedOut as error:
            raise ValueError("llm_coordinator_execution_timeout") from error
        except InvalidRequest as error:
            raise ValueError("llm_coordinator_invalid_request") from error
        except (CoordinatorUnavailable, OSError) as error:
            raise ValueError("llm_coordinator_unavailable") from error
        except LocalAIError as error:
            raise ValueError("llm_coordinator_outcome_unknown") from error
        self.inference_completed = True
        headroom = (
            c.context_window - response.prompt_tokens
            if response.prompt_tokens is not None
            else None
        )
        self.metadata.update(
            inference_calls=1,
            request_id=response.request_id,
            model_digest=response.model_digest,
            ollama_version=response.ollama_version,
            done_reason=response.done_reason,
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            queue_duration_ms=response.queue_duration_ms,
            inference_duration_ms=response.inference_duration_ms,
            inference_seconds=(
                response.inference_duration_ms / 1000
                if response.inference_duration_ms is not None
                else None
            ),
            provider_timings_ns=response.provider_timings_ns,
            resource_telemetry=response.resource_telemetry,
            context_headroom_tokens=headroom,
            requested_output_tokens=c.max_output_tokens,
            inference_completed=True,
        )
        if (
            response.model != c.model_id
            or response.model_digest != c.revision
            or not response.ollama_version
        ):
            raise ValueError("llm_coordinator_identity_unverified")
        if response.done_reason != "stop":
            raise ValueError("llm_coordinator_incomplete_response")
        if headroom is None or headroom < c.max_output_tokens + 1:
            raise ValueError("llm_coordinator_context_headroom")
        return str(response.content)

    def close(self) -> None:
        # A completed request does not imply that the model was unloaded.
        pass
