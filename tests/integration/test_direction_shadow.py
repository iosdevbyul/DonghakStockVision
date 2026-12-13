"""Synthetic rehearsals with original receipt, model, checkpoint and journal owners."""

import calendar
import copy
import hashlib
import json
import random
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest
from tests.integration.test_autonomous_research import offline as offline
from tests.integration.test_gemma_research import healthy
from tests.integration.test_real_market_dataset import request_data as request_data
from tests.integration.test_shadow_prediction import evaluation_request as evaluation_request
from tests.integration.test_shadow_prediction import (
    shadow_fixture as shadow_fixture,
)

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.official_evidence import KIND_URL, normalize_month
from donghak_stock_vision.data.direction_shadow import R12, R12_REQUEST, entry_deadline
from donghak_stock_vision.data.learning import digest
from donghak_stock_vision.data.schema import SEOUL
from donghak_stock_vision.models.direction_evaluation import summarize
from donghak_stock_vision.providers.base import RawPage
from donghak_stock_vision.storage import direction_shadow as owner
from donghak_stock_vision.storage.analysis import ReadOnlyAnalysisStore
from donghak_stock_vision.storage.autonomous_research import DB, prepare, terminals, worker
from donghak_stock_vision.storage.forward_signal_journal import GENESIS
from donghak_stock_vision.storage.krx_backfill import write_new
from donghak_stock_vision.storage.operational_market import DB as OP_DB
from donghak_stock_vision.storage.operational_market import OperationalMarketStore, StorageLimits


def _css(y: int, m: int, n: int) -> str:
    return "sat" if date(y, m, n).weekday() == 5 else "sun" if date(y, m, n).weekday() == 6 else ""


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def direction_source(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> tuple[dict[str, Any], datetime, datetime]:
    original: dict[str, Any] = request.getfixturevalue("request_data")
    root = tmp_path_factory.mktemp("direction-models")
    study = root / "study"
    pins = root / "study-pins"
    req = {k: copy.deepcopy(original[k]) for k in ("research", "protocol", "tickers", "cutoff")}
    req.update(
        version="autonomous_direction_source_v2",
        dataset_version="offline-direction",
        horizons=[1, 5, 20],
    )
    planpin = prepare(req, study, pins).to_dict()["plan_id"]
    # Three existing workers fit one candidate for each horizon. No success mocks.
    from tests.integration.test_autonomous_research import attempt

    for _ in range(3):
        worker(study, planpin, attempt(study, planpin))
    with closing(ReadOnlyAnalysisStore(study / DB)) as store:
        done = terminals(store)
    assert len(done) == 3 and {r["config"]["goal"]["horizon"] for r in done.values()} == {1, 5, 20}
    reg_request = dict(
        version="direction_shadow_registration_request_v3",
        models=[
            dict(root=str(study), plan_pin_file=str(pins / "plan.pin"), experiment_id=k)
            for k in done
        ],
        tickers=["000001", "000002"],
        source_kind="offline_fixture",
    )
    start = date.today() + timedelta(days=40)
    start = start.replace(day=1)
    dates: list[date] = []
    day = start
    while len(dates) < 90:
        if day.weekday() < 5:
            dates.append(day)
        day += timedelta(days=1)
    at = datetime.combine(dates[65] + timedelta(days=1), time(19), SEOUL).astimezone(UTC)
    mature = datetime.combine(dates[87] + timedelta(days=1), time(19), SEOUL).astimezone(UTC)
    reg = owner.register(reg_request, at=at - timedelta(hours=1))
    write_new(root / "registration.json", reg.payload_json)
    write_new(root / "registration.pin", reg.identifier)
    op = root / "operational"
    OperationalMarketStore.initialize(op, StorageLimits(min_free_bytes=0))
    evidence = []
    prices = {"000001": 10000, "000002": 15000}
    rng = random.Random(246)
    with closing(OperationalMarketStore(op, writable=True)) as store:
        for i, day in enumerate(dates):
            rows = []
            for t in prices:
                old = prices[t]
                price = max(500, round(old * (1 + rng.gauss(0, 0.014))))
                prices[t] = price
                rows.append(
                    dict(
                        ISU_CD=t,
                        BAS_DD=day.strftime("%Y%m%d"),
                        MKT_NM="KOSPI",
                        TDD_OPNPRC=str(old),
                        TDD_HGPRC=str(max(old, price) + 10),
                        TDD_LWPRC=str(min(old, price) - 10),
                        TDD_CLSPRC=str(price),
                        ACC_TRDVOL=str(10000 + i * 17),
                        ACC_TRDVAL=str((10000 + i * 17) * price),
                    )
                )
            page = RawPage(
                json.dumps({"OutBlock_1": rows}).encode(),
                datetime.combine(day + timedelta(days=1), time(8), SEOUL),
                day,
            )
            b = store.ingest("direction-" + str(i), "KOSPI", page, source_kind="synthetic_fixture")
            evidence.append(
                dict(
                    kind="offline_fixture_batch",
                    batch_id="direction-" + str(i),
                    batch_pin=b.identifier,
                )
            )
    calendars = []
    for year, month in sorted({(d.year, d.month) for d in dates}):
        body = (
            '<table id="calBig">'
            + "".join(
                f'<tr><td class="{_css(year, month, n)}">{n}</td></tr>'
                for n in range(1, calendar.monthrange(year, month)[1] + 1)
            )
            + "</table>"
        ).encode()
        meta = dict(
            url=KIND_URL,
            status=200,
            raw_sha256=hashlib.sha256(body).hexdigest(),
            params=dict(
                method="searchTraidingCalendar",
                ldMktTpCd="1",
                selYear=str(year),
                selMonth=str(month),
            ),
        )
        raw = root / f"{year}-{month}.html"
        raw.write_bytes(body)
        info = root / f"{year}-{month}.json"
        info.write_text(json.dumps(meta))
        calendars.append(
            dict(
                raw=str(raw),
                source=str(info),
                normalized_pin=normalize_month(body, meta).identifier,
            )
        )
    d = dict(
        version="direction_shadow_request_v3",
        registration=str(root / "registration.json"),
        registration_pin_file=str(root / "registration.pin"),
        research=original["research"],
        protocol=original["protocol"],
        operational=dict(root=str(op), pin=sha(op / OP_DB), evidence=evidence),
        context_window=dict(
            start=dates[0].isoformat(), end=(dates[0] - timedelta(days=1)).isoformat()
        ),
        input_trading_date=dates[65].isoformat(),
        calendars=calendars,
        mode="research_forward_candidate",
    )
    return d, at, mature


def paths(root: Path) -> tuple[Path, Path, Path]:
    root.mkdir(mode=0o700, exist_ok=True)
    return root / "journal.sqlite3", root / "intents", root / "pins"


def test_all_horizons_pending_resolve_replay_and_source_integrity(
    direction_source: tuple[dict[str, Any], datetime, datetime],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    d, at, mature = direction_source
    journal, intents, pins = paths(tmp_path)
    monkeypatch.setattr(owner, "probe", healthy)
    protected = [
        Path(d["research"]["database"]),
        Path(d["operational"]["root"]) / OP_DB,
        Path(d["registration"]),
    ]
    before = [sha(p) for p in protected]
    first = owner.record(d, journal, GENESIS, intents, pins, at=at)
    head = first["head_pin"]
    assert first["new_predictions"] == 6
    again = owner.record(d, journal, head, intents, pins, at=at)
    assert again["new_predictions"] == 0 and again["duplicates"] == 6 and again["head_pin"] == head
    pending = owner.resolve(d, journal, head, intents, pins, at=at)
    head = pending["head_pin"]
    assert pending["pending"] == 6 and not pending["evaluated_this_run"]
    summary = owner.report(d, journal, head)
    assert {m["horizon"] for m in summary["models"]} == {1, 5, 20}
    assert all(m["independentAnchors"] == 0 for m in summary["models"])
    done = owner.resolve(d, journal, head, intents, pins, at=mature)
    head = done["head_pin"]
    assert done["evaluated_this_run"] > 0
    repeat = owner.resolve(d, journal, head, intents, pins, at=mature)
    assert repeat["head_pin"] == head and repeat["evaluated_this_run"] == 0
    result = owner.report(d, journal, head)
    assert all(m["independentAnchors"] == 0 for m in result["models"])  # fixture never qualified.
    assert sum(m["evaluated"] + m["excluded"] for m in result["models"]) == 6
    assert [sha(p) for p in protected] == before
    altered = copy.deepcopy(d)
    altered["input_trading_date"] = "2024-07-01"
    with pytest.raises(ValueError):
        owner.record(altered, journal, head, intents, pins, at=at)
    with pytest.raises(ValueError):
        owner.record(d, journal, "f" * 64, intents, pins, at=at)


def test_deadline_missing_session_model_pin_and_cross_contract(
    direction_source: tuple[dict[str, Any], datetime, datetime],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    d, at, mature = direction_source
    journal, intents, pins = paths(tmp_path)
    monkeypatch.setattr(owner, "probe", healthy)
    with pytest.raises(ValueError, match="deadline"):
        owner.record(d, journal, GENESIS, intents, pins, at=mature)
    with monkeypatch.context() as clock:
        times = iter((at, mature))
        clock.setattr(owner, "_at", lambda _: next(times))
        with pytest.raises(ValueError, match="deadline"):
            owner.record(d, journal, GENESIS, intents, pins)
    assert not journal.exists() and not intents.exists()
    altered = copy.deepcopy(d)
    altered["registration_pin_file"] = str(tmp_path / "wrong.pin")
    write_new(Path(altered["registration_pin_file"]), "f" * 64)
    with pytest.raises(ValueError, match="registration_pin"):
        owner.record(altered, journal, GENESIS, intents, pins, at=at)
    altered = copy.deepcopy(d)
    altered["calendars"] = d["calendars"][:1]
    with pytest.raises(ValueError):
        owner.record(altered, journal, GENESIS, intents, pins, at=at)
    # Original fixture raw bytes remain untouched; damage only an isolated copy.
    import shutil

    copyroot = tmp_path / "damaged"
    shutil.copytree(d["operational"]["root"], copyroot)
    with sqlite3.connect(copyroot / OP_DB) as c:
        c.execute("DROP TRIGGER raw_pages_immutable_update")
        c.execute("UPDATE raw_pages SET body=x'00' WHERE id=1")
        c.commit()
    altered = copy.deepcopy(d)
    altered["operational"]["root"] = str(copyroot)
    altered["operational"]["pin"] = sha(copyroot / OP_DB)
    with pytest.raises(ValueError):
        owner.record(altered, journal, GENESIS, intents, pins, at=at)


def test_committed_interruption_recovery_and_invalid_source_do_not_rewrite(
    direction_source: tuple[dict[str, Any], datetime, datetime],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from donghak_stock_vision.storage import shadow_prediction as original_owner

    d, at, _ = direction_source
    journal, intents, pins = paths(tmp_path)
    monkeypatch.setattr(owner, "probe", healthy)
    from donghak_stock_vision.storage.forward_signal_journal import append_shadow_event

    append = append_shadow_event

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        append(*args, **kwargs)
        raise OSError("simulated_after_commit")

    monkeypatch.setattr(original_owner, "append_shadow_event", interrupted)
    with pytest.raises(OSError, match="after_commit"):
        owner.record(d, journal, GENESIS, intents, pins, at=at)
    monkeypatch.setattr(original_owner, "append_shadow_event", append)
    intent = next(intents.glob("*.json"))
    pin = pins / (intent.stem + ".pin")
    before = journal.read_bytes()
    recovered = owner.recover(d, journal, GENESIS, intent, pin)
    assert recovered["recovered"] and journal.read_bytes() == before
    result = owner.record(
        d, journal, recovered["head_pin"], intents, pins, at=at + timedelta(seconds=1)
    )
    assert result["new_predictions"] == 5 and result["duplicates"] == 1
    assert len(owner.report(d, journal, result["head_pin"])["predictions"]) == 6
    damaged = copy.deepcopy(d)
    damaged["operational"]["pin"] = "f" * 64
    before = journal.read_bytes()
    with pytest.raises(ValueError):
        owner.resolve(damaged, journal, result["head_pin"], intents, pins, at=at)
    assert journal.read_bytes() == before


def test_matching_population_comparison_and_duplicate_anchors() -> None:
    from donghak_stock_vision.data.direction_shadow import contract
    from donghak_stock_vision.data.learning import digest

    model = digest("model1")
    other = digest("model2")
    identity = dict(
        modelId=model,
        predictionType="future_close_direction",
        featureVersion="causal_daily_closed_observed_periods_v2",
        modelSha256=digest("artifact"),
        horizon=20,
        mode="research_forward_candidate",
        sourceQuality="local_provider_capture",
        labelContract=contract(20)["version"],
        evaluationPolicyId=digest(contract(20)["evaluation"]),
    )
    rows = [
        dict(
            **identity,
            predictionId=digest([model, t]),
            ticker=t,
            inputTradingDate="2026-01-01",
            targetTradingDate="2026-01-05",
            outcomeSessions=[
                (date(2026, 1, 5) + timedelta(days=n)).isoformat()
                for n in range(26)
                if (date(2026, 1, 5) + timedelta(days=n)).weekday() < 5
            ],
            inputCohort=i,
            actualLabel=i % 2,
            state="evaluated",
            score=0.6,
            baselineScore=0.5,
            createdAt="2026-01-01T00:00:00+00:00",
        )
        for i, t in enumerate(("000001", "000002"))
    ]
    # Pure bookkeeping rows need no event schema. Production validates exact H calendars first.
    second = [
        r
        | dict(
            modelId=other, modelSha256=digest("other"), predictionId=digest([other, r["ticker"]])
        )
        for r in rows
    ]
    report = summarize(
        rows + second, [identity, identity | dict(modelId=other, modelSha256=digest("other"))]
    )
    assert all(m["independentAnchors"] == 1 for m in report["models"])
    assert report["comparisons"][0]["comparable"]
    assert report["comparisons"][0]["predictionType"] == "future_close_direction"
    second[0]["actualLabel"] = 1 - second[0]["actualLabel"]
    assert not summarize(
        rows + second, [identity, identity | dict(modelId=other, modelSha256=digest("other"))]
    )["comparisons"][0]["comparable"]


def test_authenticated_api_snapshot_no_paths_and_tampered_metrics(
    direction_source: tuple[dict[str, Any], datetime, datetime],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from donghak_stock_vision.ai_model_routes import Principal, ScopedBearerAuthority
    from donghak_stock_vision.api.app import create_app
    from donghak_stock_vision.direction_shadow_routes import DirectionPublication

    d, at, _ = direction_source
    journal, intents, pins = paths(tmp_path)
    monkeypatch.setattr(owner, "probe", healthy)
    result = owner.record(d, journal, GENESIS, intents, pins, at=at)
    view = owner.report(d, journal, result["head_pin"])
    path = tmp_path / "publication.json"
    write_new(path, json.dumps(view))
    reader = DirectionPublication(path, sha(path))
    authority = ScopedBearerAuthority(
        [("offline-fixture-secret-123456789", Principal("test", frozenset({"research:read"})))]
    )
    with pytest.raises(ValueError, match="authenticated_read_pair"):
        create_app(direction_reader=reader)
    from donghak_stock_vision import api_cli

    captured: dict[str, Any] = {}

    def serve(application: Any, **kwargs: Any) -> None:
        captured.update(kwargs)

    monkeypatch.setenv("DIRECTION_FIXTURE_READ_TOKEN", "offline-fixture-secret-123456789")
    monkeypatch.setenv("DSV_API_SNAPSHOT_PATH", "/private/must-not-open-research-snapshot")
    monkeypatch.setattr(api_cli, "load_dotenv", lambda: None)
    monkeypatch.setattr("uvicorn.run", serve)
    api_cli.main(
        [
            "--direction-only",
            "--direction-publication",
            str(path),
            "--direction-publication-sha256",
            sha(path),
            "--direction-read-token-env",
            "DIRECTION_FIXTURE_READ_TOKEN",
        ]
    )
    assert captured["proxy_headers"] is False
    app = create_app(direction_reader=reader, direction_authorize=authority)
    with TestClient(app, client=("127.0.0.1", 1234), base_url="http://127.0.0.1") as client:
        route = "/api/v1/research/predictions"
        assert client.get(route).status_code == 401
        headers = {"Authorization": "Bearer offline-fixture-secret-123456789"}
        response = client.get(route + "?horizon=20&limit=1", headers=headers)
        assert (
            response.status_code == 200
            and response.json()["total"] == 2
            and len(response.json()["items"]) == 1
        )
        assert (
            "/private/" not in response.text
            and "input_source" not in response.text
            and "checkpoint" not in response.text
        )
        assert client.get(route + "/models", headers=headers).status_code == 200
        assert (
            client.get(route, headers=headers | {"Origin": "https://invalid.example"}).status_code
            == 403
        )
        assert client.get(route + "?horizon=2", headers=headers).status_code == 422
        assert client.get(route, headers=headers | {"Origin": "null"}).status_code == 403
        assert client.post(route, headers=headers, json={}).status_code == 405
        changed = copy.deepcopy(view)
        changed["models"][0]["metrics"]["accuracy"] = 0.99
        path.write_text(json.dumps(changed))
        path.chmod(0o600)
        assert client.get(route, headers=headers).status_code == 503
        with pytest.raises(ValueError):
            DirectionPublication(path, sha(path))
    secret = copy.deepcopy(view)
    secret["predictions"][0]["checkpoint"] = "/private/secret"
    path.write_text(json.dumps(secret))
    path.chmod(0o600)
    with pytest.raises(ValueError):
        DirectionPublication(path, sha(path))


def test_shared_label_primitive_preserves_exact_neutral_band() -> None:
    from donghak_stock_vision.models.research_v2 import direction_label

    assert direction_label(10000, 10020) is None
    assert direction_label(10000, 9980) is None
    assert direction_label(10000, 10021) == 1
    assert direction_label(10000, 9979) == 0


def test_reregistration_and_rehashed_model_substitution_fail_closed(
    direction_source: tuple[dict[str, Any], datetime, datetime],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    d, at, _ = direction_source
    journal, intents, pins = paths(tmp_path)
    monkeypatch.setattr(owner, "probe", healthy)
    first = owner.record(d, journal, GENESIS, intents, pins, at=at)
    reg = owner.registration(Path(d["registration"]), Path(d["registration_pin_file"])).to_dict()
    reg["registered_at"] = (at - timedelta(minutes=10)).isoformat()
    path = tmp_path / "other-registration.json"
    pin = tmp_path / "other-registration.pin"
    value = FrozenJSON.freeze(reg)
    write_new(path, value.payload_json)
    write_new(pin, value.identifier)
    changed = d | dict(registration=str(path), registration_pin_file=str(pin))
    before = journal.read_bytes()
    with pytest.raises(ValueError, match="separate_contract"):
        owner.record(changed, journal, first["head_pin"], intents, pins, at=at)
    reg["models"]["1"]["config"]["goal"]["horizon"] = 20
    path = tmp_path / "forged-model.json"
    pin = tmp_path / "forged-model.pin"
    value = FrozenJSON.freeze(reg)
    write_new(path, value.payload_json)
    write_new(pin, value.identifier)
    with pytest.raises(ValueError, match="model_changed"):
        owner.registration(path, pin)
    assert journal.read_bytes() == before
    # Protected destinations are rejected before any append, even for direct calls.
    with pytest.raises(ValueError, match="protected_output"):
        owner.record(
            d, Path(d["operational"]["root"]) / "forbidden.sqlite3", GENESIS, intents, pins, at=at
        )


def test_legacy_projection_preserves_event_semantics_and_private_evidence(
    shadow_fixture: tuple[dict[str, Any], datetime, datetime], tmp_path: Path
) -> None:
    from donghak_stock_vision.direction_shadow_routes import DirectionPublication
    from donghak_stock_vision.storage import shadow_prediction as legacy

    d, at, _ = shadow_fixture
    journal, intents, pins = paths(tmp_path / "legacy")
    result = legacy.record(d, journal, GENESIS, intents, pins, clock=lambda: at).to_dict()
    request = tmp_path / "request.json"
    request_pin = tmp_path / "request.pin"
    head = tmp_path / "head.pin"
    write_new(request, json.dumps(d))
    write_new(request_pin, digest(d))
    write_new(head, result["head_pin"])
    before = journal.read_bytes()
    view = owner.publish_streams(
        dict(
            version="direction_shadow_collection_v1",
            streams=[
                dict(
                    kind="legacy_v1_v2",
                    request=str(request),
                    request_pin_file=str(request_pin),
                    journal=str(journal),
                    head_pin_file=str(head),
                )
            ],
        )
    )
    assert len(view["predictions"]) == 5
    assert all(
        p["predictionType"] == "conditional_reversal_event"
        and p["conditioningDirection"] in ("up", "down")
        and p["labelContract"] == "reversal_barrier_v1"
        for p in view["predictions"]
    )
    path = tmp_path / "public.json"
    write_new(path, json.dumps(view))
    reader = DirectionPublication(path, sha(path))
    assert len(reader.read().predictions) == 5 and journal.read_bytes() == before
    assert "/private/" not in json.dumps(view) and "input_source_pin" not in json.dumps(view)


def test_r5_retained_legacy_reference_verifies_original_bindings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from donghak_stock_vision.storage import predictive_research as r3
    from donghak_stock_vision.storage.analysis import AnalysisStore
    from donghak_stock_vision.storage.failure_feedback_source import RANGES

    root = tmp_path / "r3"
    root.mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    cfg = r3._candidate_configuration(5, 16, r3.RF, "v2_legacy")
    plan = dict(
        registered_at="2000-01-01T00:00:00+00:00",
        windows=RANGES,
        sources=[
            dict(
                original_final_test=dict(start="2024-07-01", end="2025-06-30"),
                source_pin=digest("origin"),
                dataset_id=digest("dataset"),
            )
        ],
        code=dict(versions={}),
    )
    monkeypatch.setattr(r3, "_plan", lambda *args: plan)
    plan_id, training = digest(plan), digest("training")
    eid = digest(dict(plan_id=plan_id, config=cfg, train=training))
    checkpoint = root / "models" / f"{eid}.checkpoint"
    checkpoint.write_bytes(b"model")
    trial = dict(
        config=cfg,
        experiment_id=eid,
        training_counts=dict(rows=1000, positive=400, negative=600, tickers=16),
        training_population=training,
        state="completed",
        checkpoint=str(checkpoint.relative_to(root)),
        model_id=sha(checkpoint),
        cache_source=digest("R2 original"),
    )
    with closing(AnalysisStore(root / DB)) as s:
        s.put("predictive_research_trial", trial)
        shortlist = s.put(
            "predictive_research_shortlist",
            dict(
                frozen_at=datetime.now(UTC).isoformat(),
                plan_id=plan_id,
                selection={"5": dict(trials=dict(legacy_control=trial))},
            ),
        )
        result = s.put("predictive_research_result", dict(plan_id=plan_id, shortlist_id=shortlist))
    pin_file = tmp_path / "plan.pin"
    write_new(pin_file, plan_id)
    ref = dict(
        root=str(root),
        plan_pin_file=str(pin_file),
        experiment_id=eid,
        result_id=result,
        database_sha256=sha(root / DB),
    )
    model = owner.model_reference(ref, datetime.now(UTC), load_checkpoint=False)
    assert model["baseline"] == 0.4
    assert model["lineage"]["training_population"] == training
    assert model["lineage"]["cache_source"] == trial["cache_source"]
    assert model["sha256"] == trial["model_id"]
    with pytest.raises(ValueError, match="legacy_required"):
        owner.model_reference(ref | dict(experiment_id=digest("challenger")), datetime.now(UTC))
    checkpoint.write_bytes(b"changed")
    with pytest.raises(ValueError, match="pin_mismatch"):
        owner.model_reference(ref, datetime.now(UTC), load_checkpoint=False)


def test_r5_prices_and_paired_baselines_reconstruct_in_publication(tmp_path: Path) -> None:
    from donghak_stock_vision.data.direction_shadow import contract
    from donghak_stock_vision.direction_shadow_routes import DirectionPublication
    from donghak_stock_vision.models.direction_evaluation import publication

    model = dict(experiment_id=digest("legacy"), sha256=digest("checkpoint"), lineage={})
    registry = dict(models={"1": model}, source_kind="local_provider_capture")
    prediction = dict(
        prediction_id=digest("forecast"),
        input_source_pin=digest("source"),
        model=model,
        horizon=1,
        ticker="000001",
        input_trading_date="2026-11-25",
        generated_at="2026-11-26T10:00:00+00:00",
        base_session="2026-11-26",
        outcome_sessions=["2026-11-27"],
        contract=contract(1),
        feature_version="causal_daily_closed_observed_periods_v2",
        features=[0.0, 0.0, -0.1, 0.0, 0.1],
        score=0.8,
        baseline_score=0.4,
        predicted_class=1,
        mode="research_forward_candidate",
        source_kind="local_provider_capture",
    )
    realized = dict(
        prediction_id=prediction["prediction_id"],
        state="evaluated",
        actual_label=1,
        future=dict(bars=[dict(close=1000), dict(close=1100)]),
        correct=True,
        reason="verified_original_outcome",
    )
    release = publication(
        registry,
        [dict(kind="prediction", payload=prediction), dict(kind="outcome", payload=realized)],
    )
    path = tmp_path / "release.json"
    write_new(path, json.dumps(release))
    snap = DirectionPublication(path, sha(path)).read()
    assert snap.model_dump(exclude_unset=True) == release
    evidence = snap.predictions[0].r5Evidence
    assert evidence is not None and evidence.actualReturn == 0.1 and evidence.correct is True
    baselines = snap.models[0].r5Baselines
    assert baselines is not None and baselines.training_majority.accuracy == 0
    assert baselines.momentum.accuracy == 0
    assert snap.models[0].qualifiedAnchors == 0
    release["predictions"][0]["r5Evidence"]["targetClose"] = 900
    path.write_text(json.dumps(release))
    with pytest.raises(ValueError, match="publication_unavailable"):
        DirectionPublication(path, sha(path))


def test_r12_sealed_h1_h5_maturity_and_read_views(
    direction_source: tuple[dict[str, Any], datetime, datetime],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from donghak_stock_vision.direction_shadow_routes import DirectionPublication, R12Prediction
    from donghak_stock_vision.models.direction_evaluation import publication
    from donghak_stock_vision.models.direction_forecast import outcome_experience, performance
    from donghak_stock_vision.storage.shadow_handoff import _r12_rolling_outcomes

    d, _, _ = direction_source
    previous = owner.registration(
        Path(d["registration"]), Path(d["registration_pin_file"])
    ).to_dict()
    original_reference = owner.model_reference

    def fixture_reference(*args: Any, **kwargs: Any) -> dict[str, Any]:
        model = original_reference(*args, **kwargs)
        return model | dict(
            lineage=dict(
                exposed_through="2026-10-01", source_pin=digest("fixture"), descriptive_only=False
            )
        )

    monkeypatch.setattr(owner, "model_reference", fixture_reference)
    monkeypatch.setattr(owner, "probe", healthy)
    h1_entry, h1_sessions, _ = owner._schedule(d, 1)
    _, h5_sessions, _ = owner._schedule(d, 5)
    anchor = date.fromisoformat(d["input_trading_date"])
    now = datetime.combine(anchor + timedelta(days=1), time(8, 15), SEOUL)
    h1_ready = datetime.combine(
        date.fromisoformat(h1_sessions[-1]) + timedelta(days=1), time(10), SEOUL
    )
    h5_ready = datetime.combine(
        date.fromisoformat(h5_sessions[-1]) + timedelta(days=1), time(10), SEOUL
    )
    registration = owner.register(
        dict(
            version=R12_REQUEST,
            models=[previous["models"][h]["reference"] for h in ("1", "5")],
            tickers=previous["tickers"],
            source_kind="offline_fixture",
        ),
        at=now - timedelta(hours=1),
    )
    write_new(tmp_path / "r12.json", registration.payload_json)
    write_new(tmp_path / "r12.pin", registration.identifier)
    d = d | dict(
        registration=str(tmp_path / "r12.json"), registration_pin_file=str(tmp_path / "r12.pin")
    )
    root = tmp_path / "output"
    root.mkdir(mode=0o700)
    shard = root / anchor.strftime("%G-%V")
    _, intents, pins = paths(shard)
    journal = shard / "forecasts.sqlite3"
    request = FrozenJSON.freeze(d)
    request_path, request_pin = root / "request.json", root / "request.pin"
    write_new(request_path, request.payload_json)
    write_new(request_pin, request.identifier)
    deadline = entry_deadline(h1_entry)
    with pytest.raises(ValueError, match="entry_cutoff_passed"):
        owner.record(d, journal, GENESIS, intents, pins, at=deadline)
    with pytest.raises(ValueError, match="replay_forbidden"):
        owner.record(d | dict(mode="historical_replay"), journal, GENESIS, intents, pins, at=now)
    assert not journal.exists()
    with pytest.raises(ValueError, match="ticker_scope"):
        owner.record(d, journal, GENESIS, intents, pins, at=now, tickers=("999999",))
    recorded = owner.record(d, journal, GENESIS, intents, pins, at=now, tickers=("000001",))
    assert recorded["new_predictions"] == 2
    recorded = owner.record(d, journal, recorded["head_pin"], intents, pins, at=now)
    assert recorded["new_predictions"] == recorded["duplicates"] == 2
    head = recorded["head_pin"]
    assert owner.record(d, journal, head, intents, pins, at=deadline)["duplicates"] == 4
    pending = owner.report(d, journal, head, at=now)["predictions"]
    assert {row["r12Evidence"]["status"] for row in pending} == {"PENDING"}
    assert all(row["r5Evidence"]["baseClose"] is None for row in pending)
    assert all("outcomeArrival" not in row["r12Evidence"] for row in pending)
    assert performance(pending)["metrics"]["model"]["accuracy"] is None

    before_receipt = h1_ready - timedelta(hours=3)
    counts = owner.maturity(d, journal, head, at=before_receipt)["counts"]
    assert counts["DATA_UNAVAILABLE"] == counts["PENDING"] == 2
    counts = owner.maturity(d, journal, head, at=h1_ready)["counts"]
    assert counts["MATURED"] == counts["PENDING"] == 2
    outcomes, streams = _r12_rolling_outcomes(d, root, request_path, request_pin, at=h1_ready)
    h1 = outcomes[0]
    assert h1["pending"] == 2
    assert streams[0]["head_pin_file"] == str(pins / f"head-{h1['head_pin']}.pin")
    outcomes, streams = _r12_rolling_outcomes(d, root, request_path, request_pin, at=h5_ready)
    h5 = outcomes[0]
    assert h5["pending"] == 0
    all_done = owner.publish_streams(
        dict(version="direction_shadow_collection_v1", streams=streams), at=h5_ready
    )["predictions"]
    for earlier, later in zip(pending, all_done, strict=True):
        assert earlier["r12Evidence"]["forecastHash"] == later["r12Evidence"]["forecastHash"]
        assert earlier["score"] == later["score"]
        assert later["r12Evidence"]["status"] == "EVALUATED"
        assert later["r12Evidence"]["targetDate"] == later["outcomeSessions"][-1]
        projected = R12Prediction.model_validate(
            later
            | dict(
                outcomeTradingDate=later["outcomeSessions"][-1],
                upProbability=later["score"],
                modelVersion=later["modelSha256"],
                predictedDirection="up" if later["predictedClass"] else "down",
            )
        )
        assert projected.targetTradingDate == later["outcomeSessions"][0]
        assert projected.outcomeTradingDate == later["outcomeSessions"][-1]
        assert (projected.targetTradingDate == projected.outcomeTradingDate) == (
            later["horizon"] == 1
        )
        assert later["r5Evidence"]["baseClose"] > 0
        assert projected.r12Evidence is not None
        arrival = projected.r12Evidence.outcomeArrival
        assert arrival is not None
        assert arrival.arrivedAfterMaturity
        assert datetime.fromisoformat(arrival.matureAt) < datetime.fromisoformat(
            arrival.firstCompleteObservedAt
        )
        assert datetime.fromisoformat(arrival.resultPriceObservedAt) <= datetime.fromisoformat(
            arrival.firstCompleteObservedAt
        )
        assert arrival.realizedReturn == later["r5Evidence"]["actualReturn"]
        assert arrival.priceProviders
        experience = outcome_experience(later)
        assert experience is not None
        assert experience["correct"] == later["r5Evidence"]["correct"]
        assert experience["availableAt"] == later["r12Evidence"]["evaluatedAt"]
    assert (
        owner.resolve(d, journal, h5["head_pin"], intents, pins, at=h5_ready)["head_pin"]
        == h5["head_pin"]
    )

    pin, events = owner.verify(d, journal, h5["head_pin"])
    released = publication(pin.to_dict(), events, now=h5_ready)
    artifact = FrozenJSON.freeze(released)
    write_new(tmp_path / "publication.json", artifact.payload_json)
    assert (
        len(
            DirectionPublication(tmp_path / "publication.json", sha(tmp_path / "publication.json"))
            .read()
            .predictions
        )
        == 4
    )

    # Explicitly model an earlier system clock at the export boundary.
    export = owner.experiences(
        d,
        journal,
        h5["head_pin"],
        as_of=now - timedelta(days=365),
        model_id=previous["models"]["1"]["experiment_id"],
        horizon=1,
    )
    assert export["status"] == "BLOCKED"
    assert export["eligible_training_rows"] == export["experience_rows"] == []


def test_r12_paired_metrics_and_neutral_experience() -> None:
    from donghak_stock_vision.models.direction_forecast import outcome_experience, performance

    rows = []
    for index, (label, correct, status) in enumerate(
        [
            (1, True, "EVALUATED"),
            (0, False, "EVALUATED"),
            (None, None, "EVALUATED"),
            (None, None, "PENDING"),
        ]
    ):
        rows.append(
            dict(
                predictionId=digest(index),
                modelId=digest("model"),
                modelSha256=digest("sha"),
                ticker=f"{index + 1:06}",
                horizon=1,
                inputTradingDate="2026-11-23",
                labelContract="future_delayed_direction_v3",
                actualLabel=label,
                predictedClass=1,
                score=0.8,
                r5Evidence=dict(correct=correct, actualReturn=0.002 if label is None else 0.03),
                r12Evidence=dict(
                    status=status,
                    targetDate="2026-11-25",
                    evaluationId=digest(["eval", index]) if status == "EVALUATED" else None,
                    evaluatedAt="2026-11-26T08:00:00+09:00",
                    featureDigest=digest("features"),
                    regimes=["sideways", "low_volatility", "normal_volume"],
                    baselineScores=dict(training_prior=0.4, momentum=0.8, mean_reversion=0.2),
                    squaredProbabilityError=None if label is None else (0.8 - label) ** 2,
                ),
            )
        )
    report = performance(rows)
    assert (report["total"], report["evaluated"], report["neutral"], report["binaryEligible"]) == (
        4,
        3,
        1,
        2,
    )
    assert report["localNonoverlappingAnchors"] == 1
    assert report["metrics"]["model"]["correct"] == report["metrics"]["model"]["incorrect"] == 1
    assert report["metrics"]["model"]["accuracy"] == 0.5
    assert report["metrics"]["model"]["fpr"] == 1
    assert set(report["metrics"]) == {"model", "training_prior", "momentum", "mean_reversion"}
    assert all(value["n"] == 2 for value in report["metrics"].values())
    assert [e["actualDirection"] for row in rows if (e := outcome_experience(row))] == [
        "up",
        "down",
        "neutral",
    ]


def test_r12_experience_collection_rejects_duplicate_forecasts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registration = FrozenJSON.freeze(dict(version=R12))
    stream_items: list[dict[str, str]] = []
    streams = dict(version="direction_shadow_collection_v1", streams=stream_items)
    for key in ("older", "newer"):
        request = tmp_path / f"{key}.json"
        pin = tmp_path / f"{key}.pin"
        head = tmp_path / f"{key}-head.pin"
        body = FrozenJSON.freeze(dict(operational=dict(root="/archive")))
        write_new(request, body.payload_json)
        write_new(pin, body.identifier)
        write_new(head, digest(key))
        stream_items.append(
            dict(
                kind="direction_v3",
                request=str(request),
                request_pin_file=str(pin),
                journal=str(tmp_path / f"{key}.sqlite3"),
                head_pin_file=str(head),
            )
        )

    def verified(
        _request: dict[str, Any], path: Path, head: str
    ) -> tuple[FrozenJSON, list[dict[str, Any]]]:
        return registration, [dict(event_id=head, recorded_at=1 if path.stem == "older" else 2)]

    monkeypatch.setattr(owner, "verify", verified)
    reg, entries, heads = owner._experience_entries(streams, None, None)
    assert reg == registration
    assert [entry["event_id"] for entry in entries] == heads == [digest("older"), digest("newer")]
    monkeypatch.setattr(owner, "verify", lambda *_: (registration, [entries[0]]))
    with pytest.raises(ValueError, match="duplicate_experience_event"):
        owner._experience_entries(streams, None, None)


def test_r12_api_reads_new_publication_without_restarting(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from donghak_stock_vision.ai_model_routes import Principal, ScopedBearerAuthority
    from donghak_stock_vision.api.app import create_app
    from donghak_stock_vision.direction_shadow_routes import DirectionPublication
    from donghak_stock_vision.storage.shadow_handoff import publish_r12_head

    root = tmp_path / "journal"
    shard = root / "2026-49"
    shard.mkdir(parents=True, mode=0o700)
    root.chmod(0o700)
    legacy = tmp_path / "legacy.json"
    release = summarize([], [])
    write_new(legacy, FrozenJSON.freeze(release).payload_json)

    def release_r12(day: str) -> tuple[Path, str]:
        checked = f"{day}T13:00:00+00:00"
        version = FrozenJSON.freeze(
            release
            | dict(
                r12Source=dict(
                    checkedAt=checked,
                    sourceTradeDate=day,
                    lastReceiptAt=checked,
                    sourceArchivePin=digest(day),
                    readiness="BLOCKED",
                    blockers=[],
                    eligibleTickers=[],
                )
            )
        )
        path = shard / f"{version.identifier}-publication.json"
        write_new(path, version.payload_json)
        publish_r12_head(root, path, sha(path), checked)
        return path, checked

    previous, stamp = release_r12("2026-12-03")
    reader = DirectionPublication(legacy, sha(legacy), r12_root=root)
    secret = "offline-r12-reader-test-12345678"
    authority = ScopedBearerAuthority([(secret, Principal("reader", frozenset({"research:read"})))])
    app = create_app(direction_reader=reader, direction_authorize=authority)
    route = "/api/v1/research/predictions/r12/status"
    auth = {"Authorization": "Bearer " + secret}
    with TestClient(app, client=("127.0.0.1", 1234), base_url="http://127.0.0.1") as client:
        assert (
            client.get(route, headers=auth).json()["sourceStatus"]["sourceTradeDate"]
            == "2026-12-03"
        )
        updated, _ = release_r12("2026-12-04")
        publish_r12_head(root, previous, sha(previous), stamp)
        assert (
            client.get(route, headers=auth).json()["sourceStatus"]["sourceTradeDate"]
            == "2026-12-04"
        )
        assert reader.read().r12Source is None
        updated.write_bytes(b"corrupted")
        assert client.get(route, headers=auth).status_code == 503
        assert client.get("/api/v1/research/predictions", headers=auth).status_code == 200
