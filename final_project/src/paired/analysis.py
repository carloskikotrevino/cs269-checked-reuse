"""Offline replay, scoped scoring, matched contrasts and evidence for the pilot gates."""

from collections import Counter, defaultdict
from itertools import combinations
import csv
import json
from pathlib import Path
import random
from statistics import mean

from .strategies import POLICIES, choose

RESOURCES = (
    "units",
    "calls",
    "mock_solver_runs",
    "input_tokens",
    "output_tokens",
    "computed_usd",
    "test_seconds",
    "cpu_seconds",
    "wall_seconds",
    "restoration_seconds",
    "restoration_units",
    "solver_units",
    "verification_units",
    "repeated_units",
)
ACTIONS = ("deliver", "blind", "guided", "restart", "abstain", "larger_initial")
HARMS = (
    "wrong",
    "abstained",
    "invalid_output",
    "infrastructure_failure",
    "timeout",
    "budget_exhausted",
    "ungraded_delivery",
)
GROUP = ("repository_id", "task_id")
IDENTITY = (
    "experiment_id",
    "trial_id",
    "repository_id",
    "task_id",
    "problem_family",
    "seed",
)


def table(path, keys):
    records = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            key = tuple(row[k] for k in keys)
            if key in records:
                raise ValueError(f"Duplicate primary key {key} in {path.name}")
            records[key] = row
    return records


def summarize_cost(costs):
    """Null means unavailable. Do not manufacture measured tokens or provider charges."""
    result = {}
    for name in RESOURCES:
        values = [c.get(name) for c in costs]
        result[name] = None if any(v is None for v in values) else sum(values)
    return result


def task_mean(rows, key):
    groups = defaultdict(list)
    for row in rows:
        if row[key] is None:
            return None
        groups[tuple(row[k] for k in GROUP)].append(row[key])
    return mean(mean(values) for values in groups.values()) if groups else None


def count_rate(good, n):
    return good / n if n else None


def plan(trials, diagnostics):
    paths = {}
    for (trial_id,), row in sorted(trials.items()):
        for policy in POLICIES:
            paths[trial_id, policy] = choose(
                policy, row, lambda t=trial_id: diagnostics[t,]
            )
    return paths


def score(paths, trials, branches, grades, reward, loss):
    records = []
    for (trial_id, policy), decision in paths.items():
        trial = trials[trial_id,]
        phases = dict(decision.costs)
        correctness = None
        status = decision.status
        grade_status = "not_applicable"
        if decision.stopped_at is None:
            key = (trial_id, decision.action)
            branch = branches[key]
            status = branch["execution_status"]
            grade = grades[key]
            grade_status = grade["evaluation_status"]
            if status == "completed":
                correctness = grade["correctness"]
                if (grade_status == "graded") != isinstance(correctness, bool):
                    raise ValueError(f"Inconsistent grade for {key}")
            fee = branch["action_cost"]
            if not 0 <= fee["units"] <= trial["limits"][decision.action]:
                raise ValueError(f"Action fee exceeds reservation for {key}")
            phases["action"] = fee
        cost = summarize_cost(list(phases.values()))
        if cost["units"] > trial["budget"]["units"]:
            raise ValueError(f"Overbudget realized path {trial_id}, {policy}")
        if status == "completed":
            outcome = (
                "ungraded_delivery"
                if correctness is None
                else ("correct" if correctness else "wrong")
            )
        else:
            outcome = status
        lower = (
            reward
            if outcome == "correct"
            else -loss
            if outcome in {"wrong", "ungraded_delivery"}
            else 0
        )
        upper = (
            reward
            if outcome in {"correct", "ungraded_delivery"}
            else -loss
            if outcome == "wrong"
            else 0
        )
        row = {k: trial[k] for k in IDENTITY}
        row.update(
            policy=policy,
            action=decision.action,
            acquired=decision.acquired_diagnostic,
            stopped_at=decision.stopped_at,
            outcome=outcome,
            execution_status=status,
            evaluation_status=grade_status,
            initial_origin=trial["initial_origin"],
            budget_units=trial["budget"]["units"],
            **cost,
        )
        for phase in ("initial", "diagnostic", "action"):
            row[phase + "_units"] = phases.get(phase, {}).get("units", 0)
        row.update(
            utility_lower=lower - cost["units"],
            utility_upper=upper - cost["units"],
            utility=None if lower != upper else lower - cost["units"],
            correct_delivery=int(outcome == "correct"),
            wrong_delivery=int(outcome == "wrong"),
            covered=int(status == "completed"),
            corrected_answer=correctness,
        )
        records.append(row)
    return records


def performance(rows):
    by_policy = defaultdict(list)
    for row in rows:
        by_policy[row["policy"]].append(row)
    results = []
    for policy, rr in by_policy.items():
        counts = Counter(r["outcome"] for r in rr)
        known = counts["correct"] + counts["wrong"]
        coverage = sum(r["covered"] for r in rr)
        fail = sum(
            counts[o]
            for o in (
                "invalid_output",
                "infrastructure_failure",
                "timeout",
                "budget_exhausted",
            )
        )
        entry = dict(
            policy=policy,
            trials=len(rr),
            tasks=len({(r["repository_id"], r["task_id"]) for r in rr}),
            repositories=len({r["repository_id"] for r in rr}),
            correct=counts["correct"],
            **{k: counts[k] for k in HARMS},
            covered=coverage,
            operational_nonreturns=fail,
            accuracy_among_graded_deliveries=count_rate(counts["correct"], known),
            task_weighted_coverage=task_mean(rr, "covered"),
            task_weighted_correct_rate_lower=task_mean(rr, "correct_delivery"),
            task_weighted_wrong_rate_lower=task_mean(rr, "wrong_delivery"),
            task_weighted_mean_units=task_mean(rr, "units"),
            task_weighted_mean_utility=task_mean(rr, "utility"),
            task_weighted_utility_lower=task_mean(rr, "utility_lower"),
            task_weighted_utility_upper=task_mean(rr, "utility_upper"),
        )
        entry["task_weighted_correct_rate_upper"] = task_mean(
            [
                dict(
                    r, optimistic=int(r["outcome"] in {"correct", "ungraded_delivery"})
                )
                for r in rr
            ],
            "optimistic",
        )
        entry["task_weighted_wrong_rate_upper"] = task_mean(
            [
                dict(r, optimistic=int(r["outcome"] in {"wrong", "ungraded_delivery"}))
                for r in rr
            ],
            "optimistic",
        )
        for resource in RESOURCES[1:]:
            entry["task_weighted_mean_" + resource] = task_mean(rr, resource)
        results.append(entry)
    return results


def conditional(trials, diagnostics, branches, grades):
    groups = defaultdict(list)
    for (tid,), trial in trials.items():
        diagnostic = diagnostics[tid,]
        sign = diagnostic["diagnostic_output"]
        signal = (
            "unavailable"
            if sign is None
            else ("failure" if sign["executable_failure"] else "no_failure")
        )
        for action in ("blind", "guided", "restart", "larger_initial"):
            initial = grades[tid, "deliver"]["correctness"]
            final = grades[tid, action]["correctness"]
            status = branches[tid, action]["execution_status"]
            # Conditioning on initial correctness is an evaluation-only retrospective diagnostic.
            row = (initial, final, status, trial["repository_id"], trial["task_id"])
            for scope, value in (
                ("all", "all"),
                ("signal", signal),
                ("initial_origin", trial["initial_origin"]),
                ("origin_and_signal", trial["initial_origin"] + "/" + signal),
            ):
                groups[scope, value, action].append(row)
    summaries = []
    for (scope, value, action), rr in sorted(groups.items()):
        at_risk = [r for r in rr if r[0] is False]
        fixed = sum(r[1] is True for r in at_risk)
        unknown = sum(r[1] is None and r[2] == "completed" for r in at_risk)
        initial_right = [r for r in rr if r[0] is True]
        regressed = sum(r[1] is False for r in initial_right)
        graded = sum(isinstance(r[1], bool) for r in rr)
        summaries.append(
            dict(
                group=scope,
                value=value,
                action=action,
                trials=len(rr),
                distinct_tasks=len({r[3:] for r in rr}),
                distinct_repositories=len({r[3] for r in rr}),
                graded=graded,
                correct=sum(r[1] is True for r in rr),
                pooled_success_among_graded=count_rate(
                    sum(r[1] is True for r in rr), graded
                ),
                initial_wrong=len(at_risk),
                successful_recoveries=fixed,
                unknown_recovery_grades=unknown,
                recovery_rate_lower=count_rate(fixed, len(at_risk)),
                recovery_rate_upper=count_rate(fixed + unknown, len(at_risk)),
                initial_correct=len(initial_right),
                correct_to_wrong=regressed,
                observed_regression_rate=count_rate(regressed, len(initial_right)),
                operational_failures=sum(
                    r[2] not in {"completed", "abstained"} for r in rr
                ),
            )
        )
    return summaries


def interval_by_repository(diffs, seed, replicates):
    """Resample entire repositories, retaining all their tasks/trials and pairing."""
    if replicates < 1 or any(r["delta"] is None for r in diffs):
        return None, None
    tasks = defaultdict(list)
    for r in diffs:
        tasks[r["repository_id"], r["task_id"]].append(r["delta"])
    repos = defaultdict(list)
    for (repo, _), values in tasks.items():
        repos[repo].append(mean(values))
    ids = sorted(repos)
    if len(ids) < 2:
        return None, None
    rng = random.Random(seed)
    reps = []
    for _ in range(replicates):
        sample = rng.choices(ids, k=len(ids))
        vals = [x for i in sample for x in repos[i]]
        reps.append(mean(vals))
    reps.sort()

    def quantile(q):
        x = q * (len(reps) - 1)
        i = int(x)
        return reps[i] + (reps[min(i + 1, len(reps) - 1)] - reps[i]) * (x - i)

    return quantile(0.025), quantile(0.975)


def contrast(left, right, seed, replicates):
    b = {r["trial_id"]: r for r in right}
    diffs = []
    for a in left:
        paired = b[a["trial_id"]]
        change = (a["action"], a["stopped_at"]) != (
            paired["action"],
            paired["stopped_at"],
        )
        # Same delivered branch and grade share a single missing potential outcome.
        same = (
            not a["stopped_at"]
            and not paired["stopped_at"]
            and a["action"] == paired["action"]
        )
        if same:
            lo = hi = paired["units"] - a["units"]
        else:
            lo = a["utility_lower"] - paired["utility_upper"]
            hi = a["utility_upper"] - paired["utility_lower"]
        diffs.append(
            dict(
                repository_id=a["repository_id"],
                task_id=a["task_id"],
                delta=lo if lo == hi else None,
                lower=lo,
                upper=hi,
                changed=int(change),
                cost=a["units"] - paired["units"],
            )
        )
    ci = interval_by_repository(diffs, seed, replicates)
    changed = [r for r in diffs if r["changed"]]
    return dict(
        challenger=left[0]["policy"],
        comparator=right[0]["policy"],
        paired_trials=len(diffs),
        tasks=len({(r["repository_id"], r["task_id"]) for r in diffs}),
        repositories=len({r["repository_id"] for r in diffs}),
        changed_actions=len(changed),
        task_weighted_changed_rate=task_mean(diffs, "changed"),
        delta_units=task_mean(diffs, "cost"),
        paired_delta_utility=task_mean(diffs, "delta"),
        paired_lower=task_mean(diffs, "lower"),
        paired_upper=task_mean(diffs, "upper"),
        delta_utility_changed_trials=task_mean(changed, "delta"),
        changed_better=sum(r["lower"] > 0 for r in changed),
        changed_worse=sum(r["upper"] < 0 for r in changed),
        changed_tied=sum(r["lower"] == r["upper"] == 0 for r in changed),
        changed_inconclusive=sum(
            r["delta"] is None and r["lower"] <= 0 <= r["upper"] for r in changed
        ),
        repo_bootstrap_low=ci[0],
        repo_bootstrap_high=ci[1],
    )


def frontiers(summary):
    """Certify Pareto status when possible, retaining unidentified delivery grades."""

    def dominates(cost_i, rate_i, cost_j, rate_j):
        return (
            cost_i <= cost_j
            and rate_i >= rate_j
            and (cost_i < cost_j or rate_i > rate_j)
        )

    results = []
    for p in summary:
        cost = p["task_weighted_mean_units"]
        low = p["task_weighted_correct_rate_lower"]
        high = p["task_weighted_correct_rate_upper"]
        others = [other for other in summary if other["policy"] != p["policy"]]
        certain = [
            q["policy"]
            for q in others
            if dominates(
                q["task_weighted_mean_units"],
                q["task_weighted_correct_rate_lower"],
                cost,
                high,
            )
        ]
        possible = [
            q["policy"]
            for q in others
            if dominates(
                q["task_weighted_mean_units"],
                q["task_weighted_correct_rate_upper"],
                cost,
                low,
            )
        ]
        status = "dominated" if certain else "unresolved" if possible else "efficient"
        results.append(
            dict(
                policy=p["policy"],
                pareto_status=status,
                mean_units=cost,
                correct_rate_low=low,
                correct_rate_high=high,
                certain_dominators="|".join(certain),
            )
        )
    return results


def paired_branches(trials, diagnostics, branches, grades, reward, loss):
    """Feedback effect for the matched repair methods, descriptive on the collected branches."""
    cells = defaultdict(list)
    for (tid,), trial in trials.items():
        signal = diagnostics[tid,]["diagnostic_output"]
        if signal is None:
            continue
        blind = grades[tid, "blind"]["correctness"]
        guided = grades[tid, "guided"]["correctness"]
        b = branches[tid, "blind"]
        g = branches[tid, "guided"]

        def paired_value(correct, status):
            return (
                int(correct)
                if isinstance(correct, bool)
                else None
                if status == "completed"
                else 0
            )

        base = paired_value(blind, b["execution_status"])
        with_feedback = paired_value(guided, g["execution_status"])
        both_affordable = (
            trial["initial_cost"]["units"]
            + diagnostics[tid,]["diagnostic_cost"]["units"]
            + max(trial["limits"]["blind"], trial["limits"]["guided"])
            <= trial["budget"]["units"]
        )
        if not both_affordable:
            continue

        def terminal_payoff(grade, status):
            if grade is True:
                return reward
            if grade is False:
                return -loss
            return None if status == "completed" else 0

        blind_pay = terminal_payoff(blind, b["execution_status"])
        guided_pay = terminal_payoff(guided, g["execution_status"])
        extra = g["action_cost"]["units"] - b["action_cost"]["units"]
        net = (
            None
            if blind_pay is None or guided_pay is None
            else guided_pay - blind_pay - extra
        )
        record = dict(
            task_id=trial["task_id"],
            repository_id=trial["repository_id"],
            paired_correct_delta=None
            if base is None or with_feedback is None
            else with_feedback - base,
            blind_only=(blind is True and guided is False),
            guided_only=(blind is False and guided is True),
            both_gradeable=isinstance(blind, bool) and isinstance(guided, bool),
            extra_repair_units=extra,
            net_after_common_diagnostic=net,
            net_with_diagnostic_purchase=None
            if net is None
            else net - diagnostics[tid,]["diagnostic_cost"]["units"],
        )
        for k in ["all", "failure" if signal["executable_failure"] else "no_failure"]:
            cells[k].append(record)
    return [
        dict(
            signal=k,
            trials=len(rs),
            matched_graded_pairs=sum(r["both_gradeable"] for r in rs),
            blind_right_guided_wrong=sum(r["blind_only"] for r in rs),
            blind_wrong_guided_right=sum(r["guided_only"] for r in rs),
            task_weighted_guided_minus_blind_correct=task_mean(
                rs, "paired_correct_delta"
            ),
            task_weighted_guided_minus_blind_repair_units=task_mean(
                rs, "extra_repair_units"
            ),
            net_if_both_inspect=task_mean(rs, "net_after_common_diagnostic"),
            net_vs_unchecked_blind=task_mean(rs, "net_with_diagnostic_purchase"),
        )
        for k, rs in sorted(cells.items())
    ]


def branch_complementarity(trials, branches, grades):
    """Joint successes under the recorded branch protocol; retain all nonreturn categories."""
    results = []
    for first, second in combinations(("blind", "guided", "restart"), 2):
        for stratum in ("all", "initial_wrong"):
            counts = Counter()
            roots = set()
            for (tid,), trial in trials.items():
                if (
                    stratum == "initial_wrong"
                    and grades[tid, "deliver"]["correctness"] is not False
                ):
                    continue
                roots.add((trial["repository_id"], trial["task_id"]))

                def outcome(action):
                    grade = grades[tid, action]["correctness"]
                    if grade is True:
                        return "correct"
                    if grade is False:
                        return "wrong"
                    status = branches[tid, action]["execution_status"]
                    return "ungraded_delivery" if status == "completed" else status

                counts[outcome(first), outcome(second)] += 1
            for (left, right), n in sorted(counts.items()):
                results.append(
                    dict(
                        first_arm=first,
                        second_arm=second,
                        stratum=stratum,
                        first_outcome=left,
                        second_outcome=right,
                        draws_in_cell=n,
                        all_draws_in_stratum=sum(counts.values()),
                        all_tasks_in_stratum=len(roots),
                    )
                )
    return results


def write_csv(path, rows):
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def run(data, out, reward=100, loss=100, seed=269, replicates=1000):
    if reward < 0 or loss < 0 or replicates < 0:
        raise ValueError("Reward, loss and resample count must be nonnegative")
    data = Path(data)
    out = Path(out)
    if out.resolve() == data.resolve() or out.resolve().is_relative_to(data.resolve()):
        raise ValueError("Write reports outside the frozen dataset")
    trials = table(data / "trials.jsonl", ("trial_id",))
    if not trials:
        raise ValueError("No trials")
    diagnostics = table(data / "diagnostics.jsonl", ("trial_id",))
    frozen = plan(trials, diagnostics)
    # The bundled schema and checkpoint binding validator targets the synthetic adapter.
    # Validate its seals after all deployment decisions have been made.
    if all(r.get("synthetic") for r in trials.values()):
        from .records import validate

        validate(data)
    branches = table(data / "branches.jsonl", ("trial_id", "action"))
    grades = table(data / "private/grades.jsonl", ("trial_id", "action"))
    expected = {(key[0], a) for key in trials for a in ACTIONS}
    if (
        set(trials) != set(diagnostics)
        or set(branches) != expected
        or set(grades) != expected
    ):
        raise ValueError("Trial, action, diagnostic and grade keys do not align")
    if len({r["experiment_id"] for r in trials.values()}) != 1:
        raise ValueError("Analyze one declared experiment per invocation")
    rows = score(frozen, trials, branches, grades, reward, loss)
    summary = performance(rows)
    policies = {p: [r for r in rows if r["policy"] == p] for p in POLICIES}
    pairs = [(a, b) for b, a in combinations(POLICIES, 2)]
    contrasts = [contrast(policies[a], policies[b], seed, replicates) for a, b in pairs]
    collecting = [r["initial_cost"] for r in trials.values()]
    collecting += [r["diagnostic_cost"] for r in diagnostics.values()]
    collecting += [r["action_cost"] for r in branches.values()]
    base = {
        "synthetic": all(r.get("synthetic", False) for r in trials.values()),
        "observed_collection_fork_seconds": sum(
            b.get("fork_seconds", 0) for b in branches.values()
        ),
        "experiment_id": next(iter(trials.values()))["experiment_id"],
        "reward": reward,
        "error_penalty": loss,
        "units_to_utility": 1,
        "nonreturn_terminal_payoff": 0,
        "cluster_bootstrap_seed": seed,
        "cluster_bootstrap_repetitions": replicates,
        "unique_tasks": len(
            {(r["repository_id"], r["task_id"]) for r in trials.values()}
        ),
        "unique_repositories": len({r["repository_id"] for r in trials.values()}),
        "unique_trials": len(trials),
        "policy_evaluations": len(rows),
        "all_collected_solver_and_diagnostic_cost": summarize_cost(collecting),
        "cost_scope": "Count each initial, diagnostic and terminal receipt once. Evaluator/infrastructure overhead is outside these records.",
    }
    metadata = data / "collection_metadata.json"
    if metadata.is_file():
        base["collection_metadata"] = json.loads(metadata.read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "policy_trials.csv", rows)
    write_csv(out / "policy_summary.csv", summary)
    write_csv(out / "paired_contrasts.csv", contrasts)
    write_csv(out / "frontier.csv", frontiers(summary))
    write_csv(
        out / "conditional_recovery.csv",
        conditional(trials, diagnostics, branches, grades),
    )
    write_csv(
        out / "branch_complementarity.csv",
        branch_complementarity(trials, branches, grades),
    )
    write_csv(
        out / "feedback.csv",
        paired_branches(trials, diagnostics, branches, grades, reward, loss),
    )
    (out / "run.json").write_text(
        json.dumps(base, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return base
