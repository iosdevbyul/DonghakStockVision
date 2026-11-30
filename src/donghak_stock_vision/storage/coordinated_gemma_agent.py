"""Coordinator-backed compatibility agent retaining the legacy prompt and audit."""

import json
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.models.llm_provider import ModelConfig
from donghak_stock_vision.models.research_agent import (
    decode_gemma_proposal,
    validate_gemma_proposal,
)
from donghak_stock_vision.storage.analysis import AnalysisStore
from donghak_stock_vision.storage.autonomous_research import DB, clock
from donghak_stock_vision.storage.gemma_research import LIMITS, MODEL, prompt_view, proposal_schema
from donghak_stock_vision.storage.tris_local_ai_provider import TrisLocalAIProvider


class CoordinatedGemmaAgent:
    coordinated = True

    def __init__(self, root: Path, digest: str) -> None:
        self.root = root
        self.digest = digest
        self.unloaded = False
        self.inference_completed = False
        self.audit: dict[str, Any] = {}

    def propose(self, view: dict[str, Any]) -> str:
        request = prompt_view(view)
        prompt = (
            "Choose exactly one unexecuted allowed experiment. Output schema JSON only, "
            "in English. Keep each prose field below 120 characters. Copy the chosen id, "
            "family, featureSet and value exactly; seed=42. Parent may be a history id or null. "
            "expectedImprovement is a hypothesis, never a measured gain. Do not emit code or "
            "commands, alter gates or access data. Use memory to justify changing one setting "
            "and avoid high overfit gaps.\n" + json.dumps(request, separators=(",", ":"))
        )
        require(len(prompt.encode()) <= LIMITS["prompt_bytes"], "gemma_prompt_bound")
        value = dict(
            started_at=clock(),
            request=request,
            prompt=prompt,
            limits=LIMITS,
            model=MODEL,
            digest=self.digest,
            state="started",
        )
        with closing(AnalysisStore(self.root / DB)) as store:
            attempt = store.put("gemma_request", value)
        self.audit = dict(
            request_id=attempt,
            started_at=value["started_at"],
            model=MODEL,
            digest=self.digest,
            state="rejected",
            stage="health",
            reason=None,
            unloaded=False,
            maximum_rss_kb=None,
            maximum_cpu_percent=None,
            inference_calls=0,
        )
        provider = TrisLocalAIProvider(
            ModelConfig(
                key="legacy-gemma",
                provider_id="ollama",
                model_id=MODEL,
                revision=self.digest,
                display_name=MODEL,
                endpoint="http://127.0.0.1:11434",
                thinking_supported=True,
                structured_output=True,
                json_schema=True,
            )
        )
        began = time.monotonic()
        try:
            self.audit["stage"] = "inference"
            text = provider.generate(prompt, proposal_schema(view))
            require(len(text) <= 8192, "gemma_proposal_size")
            proposal = decode_gemma_proposal(text)
            selected = validate_gemma_proposal(proposal, view)
            self.audit.update(
                state="accepted", response_text=text, proposal=proposal, selected=selected
            )
            self.inference_completed = True
            return selected
        except Exception as error:
            self.audit.update(reason=str(error)[:200], error_class=type(error).__name__)
            raise ValueError("gemma_coordinator_proposal_rejected") from error
        finally:
            provider.close()
            self.audit.update(
                metadata=provider.metadata,
                inference_calls=provider.metadata.get("inference_calls", 0),
                inference_completed=self.inference_completed,
                finished_at=clock(),
                wall_seconds=time.monotonic() - began,
            )
            with closing(AnalysisStore(self.root / DB)) as store:
                store.put("gemma_proposal", self.audit)
