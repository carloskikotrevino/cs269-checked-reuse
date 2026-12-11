"""Evaluator-custody intake for the QuixBugs Python programs (MIT, github.com/jkoppel/QuixBugs).

Run only on the custodian side. It reads the full checkout, including the reference programs and
every official case, and writes two separate bundles per task:

public   issue text, buggy base tree, the workflow's visible cases (one reproducer of the reported
         defect first) and the diagnostic's permitted cases. This is everything any worker may
         ever receive.
private  every feasible official case, for the grader only.

Feasibility is decided with the reference program before any solver runs: a case is kept when the
reference passes it within a fixed fraction of the per-case limit. The case split is a seeded
permutation fixed by the task ID, so it cannot depend on solver outcomes.
"""
import ast
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess

from .sandbox import run_worker
from .store import bytes_of, digest, text_sha256, tree_digest

REPOSITORY = "jkoppel/QuixBugs"
URL = "https://github.com/jkoppel/QuixBugs"
LICENSE = "MIT"
FAMILY = "quixbugs/python-single-function"
GRAPH_BASED = ("breadth_first_search", "depth_first_search", "detect_cycle", "minimum_spanning_tree",
               "reverse_linked_list", "shortest_path_length", "shortest_path_lengths", "shortest_paths",
               "topological_ordering")
APPROXIMATE = {"sqrt": "approx_abs_last_argument"}


def revision(checkout):
    return subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def with_newline(text):
    return text if text.endswith("\n") else text + "\n"


def load_cases(checkout, name):
    cases = []
    for index, line in enumerate((Path(checkout) / "json_testcases" / (name + ".json")).read_text().splitlines()):
        if not line.strip():
            continue
        arguments, expected = json.loads(line)
        if not isinstance(arguments, list):
            arguments = [arguments]
        cases.append({"id": "%s-case%02d" % (name, index), "input": arguments, "expected": expected})
    return cases


def issue_text(name, target, source):
    strings = [n.value.value for n in ast.parse(source).body
               if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)]
    spec = strings[-1].strip() if strings else "(no specification text in the module)"
    return ("`%s` in `%s` gives a wrong result, raises or does not terminate on some inputs that satisfy its "
            "documented precondition. Fix the function so that it meets the specification below. Edit only "
            "that file.\n\nSpecification from the module docstring:\n\n%s\n" % (name, target, spec))


def _run(source, name, cases, comparator, config, backend):
    target = "python_programs/%s.py" % name
    request = {"role": "public_test", "task": {"task_id": "custody", "issue": "", "target_file": target,
                                               "entry": name, "comparator": comparator},
               "files": {target: source}, "cases": cases, "per_case_seconds": config["per_case_seconds"]}
    reply, receipt = run_worker(request, wall_seconds=config["wall_seconds"]["grade"], backend=backend)
    return (reply or {}).get("results"), receipt


def split_cases(task_id, cases, failing_ids, config):
    """Seeded permutation, then workflow / diagnostic / grader-only shares. Fixed before any solve.

    A bug report normally carries one reproducer, so the first case in the permutation that the
    base program fails is moved to the front of the workflow's visible cases. This uses the base
    program's own behaviour only. It never uses a solver outcome.
    """
    order = list(cases)
    random.Random(int(sha256(("%s|split|%s" % (config["selection_seed"], task_id)).encode()).hexdigest(), 16)).shuffle(order)
    reproducer = next(c for c in order if c["id"] in failing_ids)
    order = [reproducer] + [c for c in order if c is not reproducer]
    rule = config["split"]
    visible = max(1, int(len(order) * rule["workflow_fraction"]))
    permitted = max(1, int(len(order) * rule["diagnostic_fraction"]))
    return order[:visible], order[visible:visible + permitted], order[visible + permitted:]


def intake(checkout, config, public_dir, private_dir, backend):
    """Screen every program, write bundles and return the public projection rows and a ledger."""
    checkout, public_dir, private_dir = Path(checkout), Path(public_dir), Path(private_dir)
    public_dir.mkdir(parents=True, exist_ok=True)
    private_dir.mkdir(parents=True, exist_ok=True)
    commit = revision(checkout)
    rows, ledger = [], []
    programs = sorted(p.stem for p in (checkout / "python_programs").glob("*.py")
                      if not p.stem.endswith("_test") and p.stem != "node")
    for name in programs:
        task_id = "quixbugs__" + name
        row = {"task_id": task_id, "repository_id": REPOSITORY, "base_commit": commit, "image_digest": None,
               "environment_sha256": config["environment_sha256"], "issue_sha256": None,
               "public_tests_sha256": None, "eligible": False, "reason": ""}
        if name in GRAPH_BASED or not (checkout / "json_testcases" / (name + ".json")).is_file():
            row["reason"] = "no JSON case file: graph-based program with a hand-written test module"
            rows.append(row)
            continue
        target = "python_programs/%s.py" % name
        buggy = with_newline((checkout / target).read_text(encoding="utf-8"))
        reference = with_newline((checkout / "correct_python_programs" / (name + ".py")).read_text(encoding="utf-8"))
        comparator = APPROXIMATE.get(name, "normalized_equality")
        cases = load_cases(checkout, name)
        seen, unique = set(), []
        for case in cases:
            key = digest([case["input"], case["expected"]])
            if key not in seen:
                seen.add(key)
                unique.append(case)
        results, _ = _run(reference, name, unique, comparator, config, backend)
        by_id = {r["id"]: r for r in results or []}
        ceiling = config["per_case_seconds"] * config["reference_time_fraction"]
        feasible, excluded = [], []
        for case in unique:
            outcome = by_id.get(case["id"])
            if outcome and outcome["status"] == "pass" and outcome["seconds"] <= ceiling:
                feasible.append(case)
            else:
                why = "reference did not report" if not outcome else (
                    "reference too slow for the per-case limit" if outcome["status"] in ("pass", "timeout")
                    else "reference outcome under this contract: " + outcome["status"])
                excluded.append({"id": case["id"], "reason": why})
        issue = issue_text(name, target, buggy)
        files = {target: buggy, "ISSUE.md": issue}
        row["issue_sha256"] = text_sha256(issue)
        if len(feasible) < config["split"]["minimum_cases"]:
            row["reason"] = "fewer than %d feasible official cases" % config["split"]["minimum_cases"]
            rows.append(row)
            ledger.append({"task_id": task_id, "excluded_cases": excluded})
            continue
        base_results, _ = _run(buggy, name, feasible, comparator, config, backend)
        if base_results is None or all(r["status"] == "pass" for r in base_results) and len(base_results) == len(feasible):
            row["reason"] = "base program passes every feasible official case" if base_results else "base run failed"
            rows.append(row)
            ledger.append({"task_id": task_id, "excluded_cases": excluded})
            continue
        failing = {r["id"] for r in base_results if r["status"] != "pass"}
        visible, permitted, hidden = split_cases(task_id, feasible, failing, config)
        task = {"task_id": task_id, "repository_id": REPOSITORY, "repository_revision": commit,
                "problem_family": FAMILY, "issue": issue, "target_file": target, "entry": name,
                "comparator": comparator}
        bundle = {"task": task, "files": files, "workflow_cases": visible, "diagnostic_cases": permitted,
                  "base_tree_sha256": tree_digest(files), "issue_sha256": row["issue_sha256"],
                  "public_tests_sha256": digest([visible, permitted]),
                  "upstream": {"url": URL, "commit": commit, "license": LICENSE, "path": target},
                  "assignment": "unassigned"}
        row.update(eligible=True, public_tests_sha256=bundle["public_tests_sha256"])
        (public_dir / (task_id + ".json")).write_bytes(bytes_of(bundle))
        private = {"task_id": task_id, "evaluator": "quixbugs-official-json-cases/1@" + commit,
                   "contract": "all-feasible-official-cases-pass/1", "comparator": comparator,
                   "cases": feasible, "grader_only_case_ids": [c["id"] for c in hidden],
                   "reference_sha256": text_sha256(reference), "excluded_cases": excluded}
        (private_dir / (task_id + ".json")).write_bytes(bytes_of(private))
        rows.append(row)
        ledger.append({"task_id": task_id, "official_cases": len(cases), "feasible_cases": len(feasible),
                       "workflow_cases": len(visible), "diagnostic_cases": len(permitted),
                       "grader_only_cases": len(hidden), "excluded_cases": excluded})
    return rows, ledger


def select(rows, exclusions, seed, maximum, minimum_repositories):
    """Same seeded rank and repository round-robin as scripts/freeze_pilot.py."""
    accepted, excluded = {}, []
    for row in rows:
        reason = "" if row["eligible"] else row["reason"]
        if row["task_id"] in exclusions.get("task_ids", []) or row["repository_id"] in exclusions.get("repository_ids", []):
            reason = "reserved or exposed"
        if reason:
            excluded.append({"task_id": row["task_id"], "reason": reason})
        else:
            accepted[row["task_id"]] = row
    order = sorted(accepted, key=lambda k: sha256(("%s|%s" % (seed, k)).encode()).hexdigest())
    queues = {}
    for task_id in order:
        queues.setdefault(accepted[task_id]["repository_id"], []).append(task_id)
    if len(queues) < minimum_repositories or len(order) < maximum:
        raise ValueError("Not enough eligible tasks or repositories for the frozen plan")
    selected = []
    while len(selected) < maximum:
        for queue in queues.values():
            if queue and len(selected) < maximum:
                selected.append(queue.pop(0))
    reserve = [t for t in order if t not in selected]
    return selected, reserve, excluded
