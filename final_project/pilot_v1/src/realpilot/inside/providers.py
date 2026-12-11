"""Zero-inference workers: bounded mutation search, repair and an executable diagnostic.

Every worker receives one public JSON request and returns one JSON reply. None of them can see
grading cases, the reference program, another branch or the network. The blind and guided repair
calls run this same code with the same seed and caps. The only difference between them is the
optional ``diagnostic`` field of the request.

Provider identity: ``mechanical-mutation-search/1``. No language model is involved.
"""
import math
import random

from .mutate import enumerate_mutants
from .textpatch import make_patch
from .tools import Evaluator

PROVIDER = "mechanical-mutation-search/1"
DIAGNOSTIC = "permitted-cases-with-ochiai-localization/1"


def _evaluator(request, workdir):
    task = request["task"]
    return Evaluator(workdir, task["target_file"], task["entry"], task["comparator"],
                     request["per_case_seconds"])


def _reply(request, base_files, source, evaluator, **extra):
    target = request["task"]["target_file"]
    new_files = dict(base_files)
    new_files[target] = source
    reply = {"provider": PROVIDER, "patch": make_patch(base_files, new_files), "usage": evaluator.usage()}
    reply.update(extra)
    return reply


def search(evaluator, candidates, cases, budget):
    """Evaluate candidates in order until one passes every case or the budget is spent.

    Returns (candidate, found, visible cases passed before the first failure).
    """
    best = (-1, None)
    for candidate in candidates:
        if evaluator.evaluations >= budget:
            break
        good, score = evaluator.passes(candidate["source"], cases)
        if good:
            return candidate, True, score
        if score > best[0]:
            best = (score, candidate)
    return best[1], False, best[0]


def solve(request, workdir):
    """Search single-edit mutants of the base program against the workflow's public cases."""
    task, files = request["task"], request["files"]
    base = files[task["target_file"]]
    evaluator = _evaluator(request, workdir)
    cases, budget = request["cases"], int(request["budget_evaluations"])
    good, base_score = evaluator.passes(base, cases)
    if good:
        return _reply(request, files, base, evaluator, found_plausible=True, edit=None,
                      note="unmodified program already passes the visible cases")
    unchanged = {"source": base, "operator": None, "line": None, "replacement": None, "original": None}
    seen, chosen, found, best = {base}, unchanged, False, (base_score, unchanged)
    limit = evaluator.evaluations
    for stage in request["stages"]:
        # A stage is an operator set with its share of the budget. Later stages add broader edits.
        pool = enumerate_mutants(base, stage["operator_set"])
        random.Random(int(request["seed"]) + int(stage["seed_offset"])).shuffle(pool)
        fresh = [m for m in pool if m["source"] not in seen]
        seen.update(m["source"] for m in fresh)
        limit = min(budget, limit + int(stage["evaluations"]))
        candidate, found, score = search(evaluator, fresh, cases, limit)
        if found:
            chosen = candidate
            break
        if candidate is not None and score > best[0]:
            best = (score, candidate)
    if not found:
        # Deliver the edit that passes the most visible cases, or the unmodified program.
        chosen = best[1]
    edit = None if chosen["operator"] is None else {k: chosen[k] for k in ("operator", "line", "original", "replacement")}
    return _reply(request, files, chosen["source"], evaluator, found_plausible=found, edit=edit,
                  note=None if found else "budget spent without a candidate that passes the visible cases")


def repair(request, workdir):
    """Matched bounded repair from the saved final candidate.

    Without a failing case in view there is nothing to search for, so the candidate is returned
    unchanged. Otherwise the worker searches single edits of the candidate and, with equal
    priority, single edits of the base program (revert and retry). A diagnostic adds its
    reproducers to the acceptance cases and moves edits on its suspicious lines to the front.
    """
    task = request["task"]
    target = task["target_file"]
    base_files, checkpoint = request["base_files"], request["checkpoint_files"]
    base, candidate = base_files[target], checkpoint[target]
    evaluator = _evaluator(request, workdir)
    cases = list(request["cases"])
    focus = set()
    diagnostic = request.get("diagnostic")
    if diagnostic and diagnostic.get("executable_failure"):
        known = {c["id"] for c in cases}
        cases += [c for c in diagnostic.get("reproduction_cases", []) if c["id"] not in known]
        focus = {int(line) for line, _ in diagnostic.get("suspicious_lines", [])}
    budget = int(request["budget_evaluations"])
    good, _ = evaluator.passes(candidate, cases)
    if good:
        return _reply(request, base_files, candidate, evaluator, changed=False, edit=None,
                      note="no failing case in view; candidate returned unchanged")
    rng = random.Random(int(request["seed"]))
    near = enumerate_mutants(candidate, request["operator_set"])
    rng.shuffle(near)
    far = [] if base == candidate else enumerate_mutants(base, request["operator_set"])
    rng.shuffle(far)
    if base != candidate:
        far.insert(0, {"source": base, "operator": "revert", "line": None, "replacement": None, "original": None})
    pool, seen = [], {candidate}
    for index in range(max(len(near), len(far))):
        for group in (near, far):
            if index < len(group) and group[index]["source"] not in seen:
                seen.add(group[index]["source"])
                pool.append(group[index])
    if focus:
        pool = [m for m in pool if m["line"] in focus] + [m for m in pool if m["line"] not in focus]
    chosen, found, _ = search(evaluator, pool, cases, budget)
    if not found:
        return _reply(request, base_files, candidate, evaluator, changed=False, edit=None,
                      note="budget spent without a repair; candidate returned unchanged")
    edit = {k: chosen[k] for k in ("operator", "line", "original", "replacement")}
    return _reply(request, base_files, chosen["source"], evaluator, changed=True, edit=edit, note=None)


def diagnose(request, workdir):
    """Run the final candidate on the permitted cases with line tracing and localize a failure."""
    task = request["task"]
    target = task["target_file"]
    candidate = request["checkpoint_files"][target]
    evaluator = _evaluator(request, workdir)
    permitted, observed = request["permitted_cases"], request["observed_cases"]
    cases = permitted + [c for c in observed if c["id"] not in {p["id"] for p in permitted}]
    results = evaluator.run(candidate, cases, fail_fast=False, trace=True)
    by_id = {c["id"]: c for c in cases}
    reported = {r["id"] for r in results}
    failing = [r for r in results if r["status"] != "pass"]
    passing = [r for r in results if r["status"] == "pass"]
    usage = evaluator.usage()
    if not results or (len(reported) < len(cases) and not failing):
        output = {"executable_failure": False, "category": "inconclusive", "violated_requirement": None,
                  "source_location": None, "suspicious_lines": [], "reproduction": None, "reproduction_cases": [],
                  "suggested_scope": "keep", "status": "inconclusive",
                  "uncertainty": "the candidate could not be executed on the permitted cases",
                  "cases_run": len(results), "cases_failed": 0}
        return {"provider": DIAGNOSTIC, "usage": usage, "output": output, "status": "completed"}
    if not failing:
        output = {"executable_failure": False, "category": "permitted_cases_passed", "violated_requirement": None,
                  "source_location": None, "suspicious_lines": [], "reproduction": None, "reproduction_cases": [],
                  "suggested_scope": "keep", "status": "conclusive",
                  "uncertainty": "a pass on %d permitted cases is not a correctness certificate" % len(results),
                  "cases_run": len(results), "cases_failed": 0}
        return {"provider": DIAGNOSTIC, "usage": usage, "output": output, "status": "completed"}
    scores = {}
    total_failing = len(failing)
    for line in sorted({l for r in results for l in r.get("lines", [])}):
        hit_fail = sum(line in r.get("lines", []) for r in failing)
        hit_pass = sum(line in r.get("lines", []) for r in passing)
        if hit_fail:
            scores[line] = hit_fail / math.sqrt(total_failing * (hit_fail + hit_pass))
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:int(request.get("top_lines", 3))]
    first = failing[0]
    case = by_id[first["id"]]
    category = {"fail": "value_mismatch", "timeout": "timeout", "crash": "crash"}.get(
        first["status"], "exception:" + str(first["observed"]))
    output = {
        "executable_failure": True, "category": category,
        "violated_requirement": "%s%s must return %s" % (task["entry"], _arguments(case["input"]), repr(case["expected"])[:200]),
        "source_location": "%s:%d" % (target, ranked[0][0]) if ranked else None,
        "suspicious_lines": [[line, round(score, 6)] for line, score in ranked],
        "reproduction": {"test_id": first["id"], "input": case["input"], "expected": case["expected"],
                         "observed": first["observed"], "status": first["status"]},
        "reproduction_cases": [by_id[r["id"]] for r in failing],
        "suggested_scope": "repair", "status": "conclusive",
        "uncertainty": None if ranked else "no executed line could be attributed to the failure",
        "cases_run": len(results), "cases_failed": len(failing),
    }
    return {"provider": DIAGNOSTIC, "usage": usage, "output": output, "status": "completed"}


def _arguments(values):
    return "(" + ", ".join(repr(v)[:80] for v in values) + ")"


def public_test(request, workdir):
    """Trusted public-test adapter: run a tree on allowlisted cases and report every result."""
    task = request["task"]
    evaluator = _evaluator(request, workdir)
    results = evaluator.run(request["files"][task["target_file"]], request["cases"], fail_fast=False)
    complete = len(results) == len(request["cases"])
    return {"provider": "public-test-adapter/1", "usage": evaluator.usage(), "results": results,
            "passed": complete and all(r["status"] == "pass" for r in results)}
