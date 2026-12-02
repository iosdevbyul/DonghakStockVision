"""Finite R11 candidate selection and measured feedback."""

from typing import Any

from donghak_stock_vision.backtest.validation import require

CATALOG = tuple(
    dict(id=f"{mask}-c{value}", mask=mask, value=value, specialist=False)
    for mask in ("absolute", "relative_only", "combined")
    for value in (0.1, 1.0, 10.0)
) + tuple(
    dict(id=f"specialist-c{value}", mask="relative_only", value=value, specialist=True)
    for value in (0.1, 1.0, 10.0)
)


def options(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    used = {row["candidate"]["id"] for row in history}
    return [dict(candidate) for candidate in CATALOG if candidate["id"] not in used]


def prompt(
    history: list[dict[str, Any]], advice: list[dict[str, Any]], horizon: int
) -> tuple[str, dict[str, Any]]:
    import json

    candidates = options(history)
    require(bool(candidates), "r11_catalog_exhausted")
    schema = {
        "type": "object",
        "properties": {
            "candidate": {"type": "string", "enum": [c["id"] for c in candidates]},
            "reason": {"type": "string", "minLength": 1, "maxLength": 240},
        },
        "required": ["candidate", "reason"],
        "additionalProperties": False,
    }
    payload = dict(
        task="Choose an untested candidate to improve chronological AP and balanced accuracy.",
        horizon=horizon,
        candidates=candidates,
        measured_feedback=[
            dict(candidate=row["candidate"]["id"], metrics=row["metrics"]) for row in history
        ],
        advisory=advice,
        scope="Historical development only; advisory is not independent evidence.",
    )
    body = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    require(len(body.encode()) <= 10000, "r11_prompt_bound")
    return body, schema


def choose(raw: str, history: list[dict[str, Any]]) -> tuple[dict[str, Any], str]:
    import json

    require(len(raw.encode()) <= 2048, "r11_response_bound")
    value = json.loads(raw)
    require(
        isinstance(value, dict)
        and set(value) == {"candidate", "reason"}
        and isinstance(value["candidate"], str)
        and isinstance(value["reason"], str)
        and 0 < len(value["reason"].strip()) <= 240,
        "r11_invalid_proposal",
    )
    candidate = next((c for c in options(history) if c["id"] == value["candidate"]), None)
    require(candidate is not None, "r11_candidate_not_available")
    assert candidate is not None
    return candidate, value["reason"]
