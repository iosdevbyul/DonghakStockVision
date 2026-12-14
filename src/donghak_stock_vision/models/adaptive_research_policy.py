"""Finite R11 candidate selection with closed, traceable research citations."""

import json
from dataclasses import dataclass
from typing import Any

from donghak_stock_vision.backtest.validation import require
from donghak_stock_vision.data.learning import digest

CATALOG = tuple(
    dict(id=f"{mask}-c{value}", mask=mask, value=value, specialist=False)
    for mask in ("absolute", "relative_only", "combined")
    for value in (0.1, 1.0, 10.0)
) + tuple(
    dict(id=f"specialist-c{value}", mask="relative_only", value=value, specialist=True)
    for value in (0.1, 1.0, 10.0)
)
REASONS = {
    "compare_feature_sets": "Isolate the effect of the input features on direction ranking.",
    "compare_regularization": "Test regularization effects on ranking and probability quality.",
    "test_regime_specialization": "Test regime-specific models while retaining the RF fallback.",
    "respond_to_bias": "Test whether the candidate reduces the earlier one-sided errors.",
    "test_fold_stability": "Test whether improvement persists across chronological folds.",
}
HYPOTHESES = {
    "higher_ap": "Improve average precision relative to RF.",
    "higher_ba": "Improve balanced accuracy relative to RF.",
    "lower_brier": "Reduce probability error relative to RF.",
    "stable_folds": "Avoid AP or balanced-accuracy regression in every fold.",
    "fewer_false_positives": "Reduce false positives while retaining upward recall.",
}


@dataclass(frozen=True)
class ExperimentContext:
    family: str
    parameters: dict[str, Any]
    horizon: int
    feature_version: str
    feature_mask: str
    dataset_pins: tuple[str, ...]
    tickers: tuple[str, ...]
    training_window: tuple[str, str]
    training_sample_pin: str
    experience_policy: str
    experience_mass: float
    experience_ids: tuple[str, ...]
    evaluation_pin: str
    seed: int

    @property
    def intervention(self) -> str:
        return digest(
            [
                self.family,
                self.parameters,
                self.horizon,
                self.experience_policy,
                self.experience_mass,
            ]
        )

    @property
    def fingerprint(self) -> str:
        return digest(
            [
                self.family,
                self.parameters,
                self.horizon,
                self.feature_version,
                self.feature_mask,
                sorted(self.dataset_pins),
                sorted(self.tickers),
                self.training_window,
                self.training_sample_pin,
                self.experience_policy,
                self.experience_mass,
                self.experience_ids,
                self.evaluation_pin,
                self.seed,
            ]
        )


@dataclass(frozen=True)
class CompletedExperiment:
    candidate: str
    context: ExperimentContext
    evidence_id: str
    outcome: str


def prefilter(
    catalog: tuple[dict[str, Any], ...],
    contexts: dict[str, ExperimentContext],
    memory: tuple[CompletedExperiment, ...],
) -> tuple[tuple[dict[str, Any], ...], list[dict[str, Any]]]:
    """Use actual fit and evaluation identity while preserving genuinely changed contexts."""
    require(
        len(catalog) == len(contexts) == len({a["id"] for a in catalog})
        and all(a["id"] in contexts for a in catalog),
        "research_context_catalog_alignment",
    )
    indexed: dict[str, list[CompletedExperiment]] = {}
    for row in memory:
        indexed.setdefault(row.context.fingerprint, []).append(row)
    eligible = []
    decisions = []
    for candidate in catalog:
        name = candidate["id"]
        ctx = contexts[name]
        matches = indexed.get(ctx.fingerprint, [])
        prior = next((r for r in matches if r.candidate == name), matches[0] if matches else None)
        reason: dict[str, Any]
        related = [
            r for r in memory if r.candidate == name or r.context.intervention == ctx.intervention
        ]
        if prior:
            status = "identical" if prior.candidate == name else "equivalent"
            reason = dict(evidence_id=prior.evidence_id, prior_outcome=prior.outcome)
        else:
            status = "changed_context" if related else "new_hypothesis"
            reason = {}
            if related:
                other = related[-1]
                changed = [
                    key
                    for key in (
                        "family",
                        "parameters",
                        "horizon",
                        "feature_version",
                        "feature_mask",
                        "training_window",
                        "training_sample_pin",
                        "experience_policy",
                        "experience_mass",
                        "experience_ids",
                        "evaluation_pin",
                        "seed",
                    )
                    if getattr(other.context, key) != getattr(ctx, key)
                ]
                for key in ("dataset_pins", "tickers"):
                    if set(getattr(other.context, key)) != set(getattr(ctx, key)):
                        changed.append(key)
                reason = dict(
                    evidence_id=other.evidence_id,
                    prior_outcome=other.outcome,
                    changed=changed,
                )
            eligible.append(candidate)
        decisions.append(dict(candidate=name, context=ctx.fingerprint, status=status, **reason))
    return tuple(eligible), decisions


def options(
    history: list[dict[str, Any]], catalog: tuple[dict[str, Any], ...] = CATALOG
) -> list[dict[str, Any]]:
    used = {row["candidate"]["id"] for row in history if row.get("candidate") is not None}
    return [dict(candidate) for candidate in catalog if candidate["id"] not in used]


def citations(history: list[dict[str, Any]], advice: list[dict[str, Any]]) -> dict[str, str]:
    evidence = {
        f"prior_{i + 1}": row["experiment_id"]
        for i, row in enumerate(history)
        if row.get("experiment_id") is not None
    }
    evidence.update({f"advice_{i + 1}": row["experience_id"] for i, row in enumerate(advice)})
    return evidence or {"catalog": "catalog_only"}


def prompt(
    history: list[dict[str, Any]],
    advice: list[dict[str, Any]],
    horizon: int,
    *,
    catalog: tuple[dict[str, Any], ...] = CATALOG,
    context_feedback: list[dict[str, Any]] | None = None,
) -> tuple[str, dict[str, Any]]:
    candidates = options(history, catalog)
    require(bool(candidates), "r11_catalog_exhausted")
    refs = citations(history, advice)
    enums = dict(
        candidate=[c["id"] for c in candidates],
        reason=list(REASONS),
        hypothesis=list(HYPOTHESES),
        evidence=list(refs),
    )
    schema = dict(
        type="object",
        properties={k: dict(type="string", enum=v) for k, v in enums.items()},
        required=list(enums),
        additionalProperties=False,
    )
    body = json.dumps(
        dict(
            task="Select one untested candidate and cite one supplied evidence key. Return JSON.",
            horizon=horizon,
            candidates=candidates,
            measured_feedback=[dict(ref=f"prior_{i + 1}", **r) for i, r in enumerate(history)],
            advisory=[dict(ref=f"advice_{i + 1}", **r) for i, r in enumerate(advice)],
            reason_codes=REASONS,
            hypotheses=HYPOTHESES,
            evidence_keys=list(refs),
            **({"experiment_memory": context_feedback} if context_feedback is not None else {}),
            scope="Historical development. Ranking, stability and error cost matter.",
        ),
        separators=(",", ":"),
        allow_nan=False,
    )
    require(len(body.encode()) <= 10000, "r11_prompt_bound")
    return body, schema


def choose(
    raw: str,
    history: list[dict[str, Any]],
    advice: list[dict[str, Any]],
    *,
    catalog: tuple[dict[str, Any], ...] = CATALOG,
) -> tuple[dict[str, Any], dict[str, str]]:
    require(len(raw.encode()) <= 2048, "r11_response_bound")
    value = json.loads(raw)
    refs = citations(history, advice)
    require(
        isinstance(value, dict)
        and set(value) == {"candidate", "reason", "hypothesis", "evidence"}
        and all(isinstance(v, str) for v in value.values())
        and value["reason"] in REASONS
        and value["hypothesis"] in HYPOTHESES
        and value["evidence"] in refs,
        "r11_invalid_proposal",
    )
    candidate = next((c for c in options(history, catalog) if c["id"] == value["candidate"]), None)
    require(candidate is not None, "r11_candidate_not_available")
    assert candidate is not None
    return candidate, dict(
        evidence_id=refs[value["evidence"]],
        evidence_key=value["evidence"],
        reason=value["reason"],
        hypothesis=value["hypothesis"],
    )
