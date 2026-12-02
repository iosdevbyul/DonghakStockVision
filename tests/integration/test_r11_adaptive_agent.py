"""R11 resume, evidence and actual fitter integration with synthetic test samples."""

import json
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest

import donghak_stock_vision.models.adaptive_research_policy as policy
import donghak_stock_vision.models.oof_research as design
import donghak_stock_vision.storage.adaptive_research_fitting as fitting
import donghak_stock_vision.storage.adaptive_research_study as study
import donghak_stock_vision.storage.oof_research as oof
from donghak_stock_vision.data.learning import Sample, digest
from donghak_stock_vision.models.stock_generalization import regime

PIN = digest("r11-fixture")
CANDIDATE = next(c for c in policy.CATALOG if c["id"] == "specialist-c0.1")


def proposal(**kwargs: str) -> str:
    return json.dumps(
        dict(
            candidate=CANDIDATE["id"],
            reason="test_regime_specialization",
            hypothesis="higher_ap",
            evidence="advice_1",
        )
        | kwargs
    )


def test_structured_choice_uses_real_evidence_and_preserves_control_isolation() -> None:
    restored = digest("restored advisory")
    plan = {
        "advisory": {
            "experience_id": restored,
            "lessons": [
                dict(
                    topic="relative_features",
                    recommendation="Compare relative features alone.",
                    panels=[dict(auc_delta=0.02, ba_delta=-0.01)],
                )
            ],
        }
    }
    advice = study._advice(plan, "experience")
    own_history = [dict(candidate=policy.CATALOG[0], experiment_id="real-experiment-id")]
    control_prompt, control_schema = policy.prompt(own_history, study._advice(plan, "control"), 1)
    exp_prompt, exp_schema = policy.prompt(own_history, advice, 1)
    assert json.loads(control_prompt)["advisory"] == []
    assert restored not in control_prompt and restored in exp_prompt
    a = control_schema["properties"]
    b = exp_schema["properties"]
    assert set(a["candidate"]["enum"]) == set(b["candidate"]["enum"])
    assert a["evidence"]["enum"] == ["prior_1"]
    assert b["evidence"]["enum"] == ["prior_1", "advice_1"]
    choice, evidence = policy.choose(proposal(), own_history, advice)
    assert choice == CANDIDATE and evidence["evidence_id"] == restored
    with pytest.raises(ValueError, match="r11_invalid_proposal"):
        policy.choose(proposal(evidence="invented"), own_history, advice)
    with pytest.raises(ValueError, match="r11_invalid_proposal"):
        policy.choose(proposal(), own_history, [])
    with pytest.raises(ValueError, match="r11_invalid_proposal"):
        policy.choose(proposal(invented_ap="0.95"), own_history, advice)
    with pytest.raises(ValueError, match="r11_candidate_not_available"):
        policy.choose(proposal(candidate=str(policy.CATALOG[0]["id"])), own_history, advice)


def test_resume_never_repeats_inference_or_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arm, step = "control", 0
    slot = digest(dict(plan=PIN, arm=arm, step=step))
    scope = dict(plan=PIN, slot=slot, arm=arm, step=step)
    start = oof._put(tmp_path, "r11_inference_started", scope)
    calls = []

    def launch(root: Path, pin: str, attempt: str, **kwargs: Any) -> dict[str, Any]:
        calls.append(attempt)
        return dict(
            returncode=1,
            reason="worker_timeout",
            wall_seconds=0.5,
            compute_reservation=dict(release_confirmed=True),
        )

    monkeypatch.setattr("donghak_stock_vision.storage.autonomous_runner.launch", launch)
    monkeypatch.setattr(
        study, "TrisLocalAIProvider", lambda _: pytest.fail("Inference must not be retried")
    )
    assert study._execute_slot(tmp_path, PIN, {}, arm, step, 3) == "r11_interrupted_inference"
    receipt = oof._put(
        tmp_path,
        "r11_inference",
        scope | dict(started=start, state="accepted", candidate=CANDIDATE),
    )
    assert study._execute_slot(tmp_path, PIN, {}, arm, step, 3) is None
    assert study._execute_slot(tmp_path, PIN, {}, arm, step, 3) is None
    assert len(calls) == 1
    assert oof._get(tmp_path, "r11_attempt", calls[0])["inference"] == receipt

    other = dict(plan=PIN, slot=digest(dict(plan=PIN, arm=arm, step=1)), arm=arm, step=1)
    other_receipt = oof._put(
        tmp_path, "r11_inference", other | dict(state="accepted", candidate=policy.CATALOG[0])
    )
    interrupted = oof._put(
        tmp_path, "r11_attempt", other | dict(inference=other_receipt, candidate=policy.CATALOG[0])
    )
    oof._put(tmp_path, "r11_worker_started", dict(plan=PIN, attempt=interrupted))
    assert study._execute_slot(tmp_path, PIN, {}, arm, 1, 3) == "r11_interrupted_worker"
    assert len(calls) == 1


def samples(start: date, count: int, *, missing_regime: bool = False) -> list[Sample]:
    result = []
    for i in range(count):
        day = start + timedelta(days=3 * i)
        end = day + timedelta(days=1)
        label = i % 2
        values = [0.0] * 59
        values[9] = 0.05 if missing_regime and i % 3 == 0 else 0.0
        values[46] = 0.02 * (i % 5) + label
        at = datetime.combine(day, time(), UTC)
        result.append(
            Sample(
                "000001",
                day,
                at,
                tuple(values),
                "up" if label else "down",
                label,
                day,
                end,
                at + timedelta(days=2),
                "confirmed",
                digest(i),
                (end,),
            )
        )
    return result


def test_real_fit_binding_reuse_and_regime_fallback(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir(mode=0o700)
    oof._put(tmp_path, "r11_plan", {"horizon": 1})
    train = samples(date(2020, 1, 1), 220)
    valid = samples(date(2022, 1, 1), 30, missing_regime=True)
    base = [
        dict(
            sample_id=design.key(s),
            ticker=s.ticker,
            label=s.label,
            input_date=s.trading_date.isoformat(),
            target_date=s.label_end.isoformat() if s.label_end else "",
            regimes=list(regime(s)),
            scores={"rf": 0.37},
        )
        for s in valid
    ]
    args = (tmp_path, {"horizon": 1, "total_fit_ceiling": 1}, "attempt", "0", train, valid, base)
    fitted = fitting.fit_panel(*args, CANDIDATE, {})
    assert fitted["covered"] == 20
    assert len(fitted["models"]) == 1
    member = fitted["models"][0]
    assert member["identity"] == fitting.fit_identity("attempt", "0", "sideways")
    assert member["reused"] is False
    assert all(
        row["scores"]["model"] == 0.37 for row in fitted["rows"] if row["route"] == "rf_fallback"
    )
    checkpoint = oof._one(tmp_path, "oof_checkpoint", member["identity"])
    assert checkpoint is not None
    assert len(checkpoint["config"]["features"]) == 13
    assert checkpoint["config"]["candidate"]["value"] == 0.1
    repeat = fitting.fit_panel(*args, CANDIDATE, {})
    assert repeat["models"] == [member | {"reused": True}]
    assert repeat["rows"] == fitted["rows"]
    assert len(oof._records(tmp_path, "oof_fit_started")) == 1
