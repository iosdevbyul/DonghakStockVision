"""Bounded historical walk-forward study using the existing local compute worker."""

import os
from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.validation import fields, require
from donghak_stock_vision.data.learning import Sample, digest, timestamp
from donghak_stock_vision.data.snapshot import snapshot_bars
from donghak_stock_vision.features.price_patterns import PRICE_NAMES, WINDOWS, windows
from donghak_stock_vision.features.relative_strength import build_peer_features
from donghak_stock_vision.models import price_pattern_research as policy
from donghak_stock_vision.models import research_v2
from donghak_stock_vision.models.evaluation_evidence import MINIMUM_ANCHORS
from donghak_stock_vision.models.service import provenance
from donghak_stock_vision.storage import oof_research as oof
from donghak_stock_vision.storage import predictive_research as r3
from donghak_stock_vision.storage import price_pattern_fit as fitting
from donghak_stock_vision.storage import price_pattern_sources as sources
from donghak_stock_vision.storage import regime_research_sources as r10
from donghak_stock_vision.storage.autonomous_research import DB, clock, private_root
from donghak_stock_vision.storage.failure_feedback_source import _snapshot
from donghak_stock_vision.storage.krx_backfill import write_new
from donghak_stock_vision.storage.research_resources import lock
from donghak_stock_vision.storage.research_studies import _file_sha256

VERSION = "r11_1_price_pattern_research_v1"
WORKER_SECONDS = 240
HORIZONS = (1, 5)
FIT_CEILING = 45


def register(request: dict[str, Any], root: Path, pins: Path) -> str:
    fields(request, "version r11_roots r11_pins")
    require(request["version"] == VERSION, "price_pattern_request_version")
    for name in ("r11_roots", "r11_pins"):
        fields(request[name], "1 5")
    roots = {h: Path(request["r11_roots"][str(h)]) for h in HORIZONS}
    priors = {h: sources.prior(r, Path(request["r11_pins"][str(h)]), h) for h, r in roots.items()}
    first = priors[1]
    require(
        all(v["source_request"] == first["source_request"] for v in priors.values())
        and all(v["source_sha256"] == first["source_sha256"] for v in priors.values())
        and all(v["advisory"]["r8_plan"] == first["advisory"]["r8_plan"] for v in priors.values())
        and all(r.parent == root.parent for r in roots.values())
        and all(p.is_absolute() and p.resolve() == p and not p.exists() for p in (root, pins))
        and not root.is_relative_to(pins)
        and not pins.is_relative_to(root),
        "price_pattern_output_and_source_binding",
    )
    signal, _ = r10.prior(first["source_request"])
    _, frozen, origin = r10.source(signal["request"])
    require(frozen["plan_id"] == first["advisory"]["r8_plan"], "price_pattern_r8_plan_binding")
    plan = dict(
        version=VERSION,
        code=provenance(),
        request=request,
        registered_at=clock(),
        baseline=sources.FOUNDATION,
        r8_plan=frozen["plan_id"],
        source_request=first["source_request"],
        scope="reused_retrospective_r8_folds",
        source_sha256=sources.hashes(roots[1], first) | sources.hashes(roots[5], priors[5]),
        train_source=origin["sources"][0],
        catalog={
            name: policy.candidate(name).to_dict() for name in (*policy.LEARNED, *policy.ADAPTIVE)
        },
        windows=list(WINDOWS),
        features=list(PRICE_NAMES),
        searches=list(policy.SEARCHES),
        k=policy.K,
        minimum_neighbors=policy.MIN_NEIGHBORS,
        threshold=0.5,
        adaptation_rule="ridge_if_far_minus_near_error_ge_0.04_and_each_at_least_100_else_class_balanced",
        total_fit_ceiling=FIT_CEILING,
        worker_seconds=WORKER_SECONDS,
        **r3.FLAGS,
    )
    root.mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    pins.mkdir(mode=0o700)
    fd = os.open(root / DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    pin = oof._put(root, "price_pattern_plan", plan)
    write_new(pins / "plan.pin", pin)
    return pin


def _checked_sources(root: Path, pin: str) -> dict[str, Any]:
    private_root(root)
    plan = oof._get(root, "price_pattern_plan", pin)
    require(
        plan["version"] == VERSION
        and plan["worker_seconds"] == WORKER_SECONDS
        and plan["total_fit_ceiling"] == FIT_CEILING
        and all(plan[k] is False for k in r3.FLAGS)
        and all(_file_sha256(Path(p)) == v for p, v in plan["source_sha256"].items()),
        "price_pattern_plan_or_source_changed",
    )
    return plan


def checked(root: Path, pin: str) -> dict[str, Any]:
    plan = _checked_sources(root, pin)
    require(plan["code"] == provenance(), "price_pattern_execution_code_changed")
    return plan


def _verify_archive(source: Path, plan: dict[str, Any]) -> None:
    package = source / "donghak_stock_vision"
    require(
        source.is_absolute()
        and source.resolve() == source
        and package.is_dir()
        and package.resolve() == package,
        "price_pattern_execution_archive_path",
    )
    files = sorted(package.rglob("*.py"))
    require(
        bool(files)
        and all(p.resolve() == p for p in files)
        and digest({str(p.relative_to(package)): p.read_text() for p in files})
        == plan["code"]["implementation_hash"],
        "price_pattern_execution_archive_hash",
    )


def _case(
    cases: list[dict[str, Any]],
    train: list[Sample],
    valid: list[Sample],
    window: fitting.Windows,
    analogs: dict[str, list[dict[str, Any] | None]],
    peers: fitting.Peers,
) -> None:
    prior = sum(s.label == 1 for s in train) / len(train)
    for i, (case, s) in enumerate(zip(cases, valid, strict=True)):
        key = fitting.row_key(s)
        v = window.get(key, {})
        short = v.get(5)
        long = v.get(20)
        drift = short[1][-1] if short else None
        medium = long[0] if long else None
        motif = "unavailable"
        if medium is not None and drift is not None:
            change = medium[0]
            motif = (
                "rise_pullback"
                if change > 0.035 and drift < 0
                else "rise_continuation"
                if change > 0.035
                else "fall_rebound"
                if change < -0.035 and drift > 0
                else "fall_continuation"
                if change < -0.035
                else "sideways"
            )
        mapping = case["scores"]
        mapping["prior"] = prior
        case["direct"]["prior"] = True
        for name in ("momentum", "reversion"):
            case["direct"][name] = drift is not None
            mapping[name] = (
                mapping["rf"]
                if drift is None
                else prior
                if drift == 0
                else 0.55
                if (drift > 0) == (name == "momentum")
                else 0.45
            )
        case.update(
            motif=motif,
            windows=sorted(v),
            relative_available=key in peers,
            analogs={name: values[i] for name, values in analogs.items()},
        )
    for name, values in analogs.items():
        fitting.add_scores(cases, name, [v["probability"] if v else None for v in values])


def _horizon(
    root: Path,
    plan: dict[str, Any],
    pin: str,
    attempt: str,
    h: int,
    old: Path,
    frozen: dict[str, Any],
    windows: fitting.Windows,
    peers: fitting.Peers,
    available: dict[tuple[str, str], tuple[str, str]],
    excluded_source_rows: dict[str, int],
) -> None:
    origin = Path(plan["request"]["r11_roots"][str(h)])
    signal = Path(plan["source_request"]["signal_root"])
    sessions, aligned, references = sources.align(old, frozen, h, origin, signal)
    # Labels stay in a separate read-only map from query features.
    raw = oof._get(old, "oof_input", frozen["plan"]["inputs"][str(h)])
    outcomes = {x["sample_id"]: x["actual_return"] for x in raw["observations"]}
    folds = []
    apply_data = []
    for spec, train, valid, cases in aligned:
        i = spec["fold"]
        sources.confirm_inputs(train + valid, available, plan["registered_at"])
        require(
            all(
                s.label_end and s.label_end.isoformat() < spec["training_end_exclusive"]
                for s in train
            ),
            "price_pattern_embargo_binding",
        )
        train_pattern, valid_pattern, libraries = fitting.analogs(
            train, valid, windows, peers, outcomes, timestamp(plan["registered_at"])
        )
        train_x = [v for v in fitting.feature_rows(train, windows, peers, train_pattern) if v]
        valid_x = fitting.feature_rows(valid, windows, peers, valid_pattern["path20"])
        usable = [v for v in valid_x if v]
        mask = [v is not None for v in valid_x]
        _case(cases, train, valid, windows, valid_pattern, peers)
        fits, permutation = [], {}
        for name in policy.LEARNED:
            scores, receipt, perm = fitting.fit(root, plan, attempt, h, i, name, train_x, usable)
            it = iter(scores or [])
            fitting.add_scores(
                cases, name, [next(it) if yes and scores is not None else None for yes in mask]
            )
            if receipt:
                fits.append(receipt)
            permutation.update(perm)
        apply_data.append((train_x, usable, mask))
        folds.append(
            dict(
                spec=spec,
                shared_training=len(train_x),
                shared_evaluation=len(usable),
                training_start=min(s.trading_date.isoformat() for s in train),
                training_end=max(s.trading_date.isoformat() for s in train),
                r8_training_drops=spec["purged_training_rows"],
                initial_fits=fits,
                permutation=permutation,
                correlation=fitting.correlation(train_x),
                libraries=libraries,
                rows=cases,
            )
        )
    all_rows = [r for f in folds for r in f["rows"]]
    diagnosis = fitting.relative_failure(all_rows)
    name = diagnosis["candidate"]
    require(
        name in policy.ADAPTIVE and diagnosis["rule"] == plan["adaptation_rule"],
        "price_pattern_adaptation",
    )
    evidence_id = oof._put(
        root,
        "price_pattern_diagnosis",
        dict(
            attempt=attempt,
            horizon=h,
            **diagnosis,
            initial_fits=[r["identity"] for f in folds for r in f["initial_fits"]],
            exposures=[f["spec"]["validation_population"] for f in folds],
        ),
    )
    for f, (train_x, usable, mask) in zip(folds, apply_data, strict=True):
        scores, receipt, _ = fitting.fit(
            root, plan, attempt, h, f["spec"]["fold"], name, train_x, usable
        )
        it = iter(scores or [])
        fitting.add_scores(
            f["rows"],
            "followup",
            [next(it) if yes and scores is not None else None for yes in mask],
        )
        f["followup_fit"] = receipt
        methods = tuple(f["rows"][0]["scores"])
        f["rows"] = r3._scored(
            f["rows"],
            {k: [r["scores"][k] for r in f["rows"]] for k in methods},
            plan["threshold"],
        )
    require(any(f["followup_fit"] for f in folds), "price_pattern_missing_followup_fit")
    oof._put(
        root,
        "price_pattern_result",
        dict(
            plan=pin,
            attempt=attempt,
            horizon=h,
            references=references,
            folds=folds,
            diagnosis=evidence_id,
            permitted_sessions=len(sessions),
            h20_max_anchors=len(sessions) // 21,
            excluded_source_rows=excluded_source_rows,
            archive_labeled=len(raw["train"]),
            **r3.FLAGS,
        ),
    )


def worker(root: Path, pin: str, attempt: str) -> None:
    plan = checked(root, pin)
    req = oof._get(root, "price_pattern_attempt", attempt)
    require(
        req["plan"] == pin and not oof._records(root, "price_pattern_result"),
        "price_pattern_attempt",
    )
    signal, _ = r10.prior(plan["source_request"])
    old, frozen, origin = r10.source(signal["request"])
    require(
        frozen["plan_id"] == plan["r8_plan"] and origin["sources"][0] == plan["train_source"],
        "price_pattern_training_scope",
    )
    snapshot, sessions = _snapshot(plan["train_source"], "train", origin["training_tickers"]["16"])
    require(
        len(sessions) // 21 < MINIMUM_ANCHORS and "20" not in frozen["plan"]["folds"],
        "price_pattern_h20_replan_required",
    )
    cache = research_v2.prepare_features(snapshot)
    peers = build_peer_features(cache)
    valid = {
        (ticker, item["date"]): (item["input_hash"], item["available_at"])
        for ticker, rows in cache.items()
        for item in rows
        if "values" in item
    }
    at = timestamp(plan["registered_at"])
    price_windows = {
        (ticker, day): entry
        for ticker in snapshot["rows"]
        for day, entry in windows(snapshot_bars(snapshot, ticker), snapshot, at).items()
    }
    for h in HORIZONS:
        _, _, excluded = research_v2.build(snapshot, h, feature_cache=cache)
        _horizon(root, plan, pin, attempt, h, old, frozen, price_windows, peers, valid, excluded)
    checked(root, pin)


def run(root: Path, pin: str) -> dict[str, Any]:
    from donghak_stock_vision.storage.autonomous_runner import launch

    checked(root, pin)
    with lock(root, ".runner.lock"), lock(root.parent, ".autonomous-heavy-work.lock") as fd:
        with lock(root, ".worker.lock"):
            pass
        require(
            not oof._records(root, "price_pattern_attempt"), "price_pattern_no_duplicate_attempt"
        )
        attempt = oof._put(root, "price_pattern_attempt", dict(plan=pin, started_at=clock()))
        try:
            audit = launch(
                root,
                pin,
                attempt,
                price_pattern_research=True,
                reservation_fd=fd,
                timeout_seconds=WORKER_SECONDS,
            )
        except Exception as error:
            reason = str(error)
            audit = dict(
                returncode=None,
                reason=reason if reason.isidentifier() else type(error).__name__,
                compute_reservation=dict(release_confirmed=False),
            )
        oof._put(root, "price_pattern_audit", audit | dict(attempt=attempt, at=clock()))
    return report(root, pin)


def report(root: Path, pin: str, *, execution_source: Path | None = None) -> dict[str, Any]:
    from donghak_stock_vision.storage.price_pattern_readout import read

    plan = _checked_sources(root, pin)
    reporting_code = provenance()
    if execution_source is None:
        require(plan["code"] == reporting_code, "price_pattern_execution_code_changed")
    else:
        _verify_archive(execution_source, plan)
    return read(root, plan, pin) | dict(execution_code=plan["code"], reporting_code=reporting_code)
