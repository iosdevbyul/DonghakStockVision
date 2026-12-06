"""Summarize R15 on paired rows and preserve failed trials and eligibility counts."""

from collections import Counter, defaultdict
from typing import Any

from donghak_stock_vision.models import adaptive_experience as policy
from donghak_stock_vision.storage.experience_replay_journal import Journal


def panel(log: Journal, h: int, index: int, before: str = "9999-12-31") -> list[dict[str, Any]]:
    forecasts = log.get("forecast")
    return [
        r
        for key, r in log.get("experience").items()
        if r["horizon"] == h and r["available_day"] < before and forecasts[key]["round"] == index
    ]


def round_key(h: int, index: int) -> str:
    return f"{h}:{index}"


def spent(log: Journal) -> float:
    done = log.get("invocation_done")
    return sum(
        float(done.get(key, row)["seconds"]) for key, row in log.get("invocation_started").items()
    )


def comparison(rows: list[dict[str, Any]], roles: list[str]) -> dict[str, Any]:
    paired = policy.binary(rows, *roles)
    evidence = policy.evidence(paired)
    result = {name: policy.compact(paired, name) for name in roles}
    retained_days = set(evidence["calendar_dates"])
    disjoint = [r for r in paired if r["input_day"] in retained_days]
    return dict(
        rows=len(paired),
        anchors=len(retained_days),
        adequate=evidence["status"],
        models=result,
        disjoint_models={name: policy.compact(disjoint, name) for name in roles},
    )


def _groups(rows: list[dict[str, Any]], roles: list[str]) -> dict[str, Any]:
    groups: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in policy.binary(rows, *roles):
        for group in (row["ticker"], *row["regimes"]):
            groups[group].append(row)
    return {
        name: {role: policy.compact(values, role) for role in roles}
        for name, values in groups.items()
    }


def study_yield(log: Journal, h: int, arm: str) -> dict[str, Any]:
    evaluated = []
    attempts: set[str] = set()
    repeats = 0
    for index in (1, 2):
        epoch = log.get("round").get(round_key(h, index))
        if epoch is None or arm not in epoch["attempted_roles"]:
            continue
        choice = epoch["attempted_roles"][arm]
        repeats += int(choice in attempts)
        attempts.add(choice)
        rows = policy.binary(panel(log, h, index), arm, "rf", *policy.POLICIES)
        if not rows:
            continue
        trial, baseline = policy.compact(rows, arm), policy.compact(rows, "rf")
        evaluated.append(
            dict(
                round=index,
                choice=choice,
                fit_key=epoch["roles"][arm],
                performance=trial,
                clears_metric_gate=policy.passes(trial, baseline),
                evidence=policy.evidence(rows)["status"],
            )
        )
    qualified = [
        r
        for r in evaluated
        if r["clears_metric_gate"] and r["evidence"] == "READY_FOR_EXISTING_EVALUATOR"
    ]
    return dict(
        slots=len(attempts) + repeats,
        repeat_configs=repeats,
        first_qualified_slot=qualified[0]["round"] if qualified else None,
        best_observed=max(
            evaluated, key=lambda r: r["performance"]["pr_auc_ap"] or 0, default=None
        ),
        candidates=evaluated,
    )


def adjudicated_selections(log: Journal) -> list[dict[str, Any]]:
    results = []
    for key, selection in log.get("selection").items():
        h, i = (int(n) for n in key.split(":"))
        paired = policy.binary(panel(log, h, i), "experience", "rf")
        hypothesis = selection.get("rationale", {}).get("hypothesis")
        client, rf = (policy.compact(paired, role) for role in ("experience", "rf"))
        checks = {
            "higher_ap": ("pr_auc_ap", True),
            "higher_ba": ("balanced_accuracy", True),
            "lower_brier": ("brier_score", False),
            "fewer_false_positives": ("fpr", False),
        }
        supported = None
        if hypothesis in checks:
            field, higher = checks[hypothesis]
            if client[field] is not None and rf[field] is not None:
                supported = client[field] > rf[field] if higher else client[field] < rf[field]
                if hypothesis == "fewer_false_positives":
                    supported = supported and client["recall"] >= rf["recall"]
        results.append(
            selection
            | dict(
                paired_rows=len(paired),
                hypothesis_supported=supported,
                clears_metric_gate=policy.passes(client, rf),
            )
        )
    return results


def report(log: Journal, plan: dict[str, Any]) -> dict[str, Any]:
    horizons = {}
    for h in (1, 5):
        forecasts = [r for r in log.get("forecast").values() if r["horizon"] == h]
        all_outcomes = [r for r in log.get("experience").values() if r["horizon"] == h]
        windows = []
        adaptive = []
        for i in range(3):
            epoch = log.get("round").get(round_key(h, i))
            if epoch is None:
                continue
            rows = panel(log, h, i)
            baselines = ["rf", "r14_lr", "prior", "always_up", "always_down"]
            roles = list(epoch["roles"])
            common = baselines + roles
            if i == 0:
                regulatory = (
                    [
                        "combined-natural",
                        "combined-c001",
                        "combined-c01",
                        "combined-no-class-weight",
                    ]
                    if h == 5
                    else []
                )
                dataset = [
                    "prior-only",
                    "experience-only",
                    "combined-natural",
                    "combined-30pct",
                    "combined-fp-cost",
                ]
            else:
                regulatory, dataset = [], []
                adaptive.extend(rows)
            windows.append(
                dict(
                    round=i,
                    dates=plan["inventory"]["windows"][str(h)][i],
                    actual_forecasts=sum(f["round"] == i for f in forecasts),
                    outcomes=dict(Counter(r["status"] for r in rows)),
                    composition=comparison(rows, baselines + dataset) if dataset else None,
                    regularization=comparison(rows, baselines + regulatory) if regulatory else None,
                    paired=comparison(rows, common),
                    separate={
                        role: policy.compact(policy.binary(rows, role), role) for role in common
                    },
                    stratified=_groups(rows, common),
                    champion_comparisons={
                        arm: comparison(rows, ["rf", arm, f"{arm}_champion"])
                        for arm in policy.POLICIES
                        if arm in roles
                    },
                    choices=epoch["attempted_roles"],
                    models=epoch["roles"],
                    selection=epoch["reason"],
                    distributions=epoch["distributions"],
                )
            )
        paired_roles = [
            "rf",
            "r14_lr",
            "prior",
            "always_up",
            "always_down",
            "control",
            "experience",
        ]
        horizons[str(h)] = dict(
            forecasts=len(forecasts),
            evaluated=dict(Counter(r["status"] for r in all_outcomes)),
            pending=len(forecasts) - len(all_outcomes),
            windows=windows,
            policies=comparison(adaptive, paired_roles),
            policy_strata=_groups(adaptive, paired_roles),
            policy_yield={arm: study_yield(log, h, arm) for arm in policy.POLICIES},
        )
    return dict(
        plan=log.plan,
        head=log.head,
        inventory=plan["inventory"],
        budget=plan["budget"],
        pass_gate=plan["gate"],
        seconds=spent(log),
        complete="final" in log.get("complete"),
        horizons=horizons,
        fits=[
            {k: v for k, v in row.items() if k != "experience_ids"}
            | {
                "retained_experiences": len(row["experience_ids"]),
                "fit_key": key,
                "outcome": log.get("fit").get(key),
                "failed": log.get("fit_failed").get(key),
            }
            for key, row in log.get("fit_started").items()
        ],
        gemma_attempts=len(log.get("gemma_started")),
        gemma_completed=sum(
            r["metadata"].get("inference_calls", 0) for r in log.get("gemma").values()
        ),
        selections=adjudicated_selections(log),
        champions=list(log.get("champion").values()),
        pit_qualified=False,
        independent_validation=False,
    )
