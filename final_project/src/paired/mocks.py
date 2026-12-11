"""Deterministic authored doubles. They run a small rule language, never arbitrary patches."""
from time import perf_counter
from .model import Task, digest, evaluate_rules, sign

MAG = {"positive": "identity", "negative": "negate", "zero": "zero"}
DOUBLE_MAG = {"positive": "double", "negative": "negative_double", "zero": "zero"}


def task_for(index):
    scaled = bool(index % 2)
    family = "double_magnitude" if scaled else "magnitude"
    issue = "Return twice the absolute value of any integer." if scaled else "Return the absolute value of any integer."
    # The public issue and permitted examples belong to the runtime. The separate evaluator
    # chooses its own inputs. No evaluator output is available to the solver.
    probe = (0, -3, 0, -3)[index % 4]
    return Task(f"toy-{index:02d}", f"toy-repo-{index // 3}", family, issue,
                digest(["synthetic repo", index]), 2, 4 if scaled else 2,
                probe, abs(probe) * (2 if scaled else 1))


def intended(task):
    return dict(DOUBLE_MAG if task.problem_family=="double_magnitude" else MAG)


def propose_initial(task, profile, draw, fallback=False):
    rules = intended(task)
    mode = (profile + draw) % 8
    if not fallback and mode in (2, 3, 5):
        rules["positive"] = "zero"  # the original cascade spends for an escalation
    if mode in (0, 2, 4):
        rules["negative"] = "identity"
    if mode in (1, 3, 4):
        rules["zero"] = "one"
    # Both solvers can violate a public case. The final workflow still delivers its last candidate.
    if fallback and mode == 5:
        rules["positive"] = "zero"
    return rules


def run_public(task, rules):
    started=perf_counter()
    observed = evaluate_rules(rules, task.public_input)
    return (observed == task.public_expected, observed, perf_counter()-started)


def diagnostic(task, rules):
    started=perf_counter()
    actual = evaluate_rules(rules, task.diagnostic_input)
    elapsed=perf_counter()-started
    failure = actual != task.diagnostic_expected
    return {
        "executable_failure": failure,
        "category": "value_mismatch" if failure else "public_case_passed",
        "violated_requirement": task.issue if failure else None,
        "source_location": "rules.json#" + sign(task.diagnostic_input),
        "reproduction": {"operator": "evaluate_rules", "input": task.diagnostic_input,
                         "expected": task.diagnostic_expected, "observed": actual},
        "suggested_scope": "repair" if failure else "keep",
    }, elapsed


def repair(task, rules, common_seed, diagnostic_output=None):
    # Same model code and random seed on both calls. Only the optional diagnostic differs.
    updated = dict(rules)
    if diagnostic_output and diagnostic_output["executable_failure"]:
        location = sign(diagnostic_output["reproduction"]["input"])
        updated[location] = intended(task)[location]
    else:
        position = ("positive","zero","negative")[common_seed % 3]
        updated[position] = intended(task)[position]
        if common_seed % 7 == 0:
            updated["zero"] = "one"  # authored regression after unnecessary intervention
    return updated


def from_root(task, seed, larger=False):
    rules = intended(task)
    if seed % (9 if larger else 5) == 0:
        rules["negative" if larger else "zero"] = "identity" if larger else "one"
    return rules
