"""Grade sealed candidates in a separate trust domain. Run as its own process after collection.

Inputs: the sealed public dataset and the grader-only bundle directory. The grader checks the
public seal first, applies each sealed patch to the frozen base tree, and runs every feasible
official case in a sandbox of its own. A missing or failed grading run is recorded as an
infrastructure failure with a null label. It is never recorded as an incorrect answer.
"""
import argparse
import json
from pathlib import Path
import time

from .inside.textpatch import PatchError, apply_patch
from .sandbox import detect, run_worker
from .store import digest, jsonl_read, jsonl_write, read_blob

TABLES = ("trials", "diagnostics", "branches")


def check_seal(folder):
    rows = {name: jsonl_read(folder, name + ".jsonl") for name in TABLES}
    sealed = jsonl_read(folder, "public_seal.jsonl")[0]
    if {name: digest(rows[name]) for name in TABLES} != {name: sealed[name] for name in TABLES}:
        raise ValueError("Public collection differs from the grading seal")
    supplementary = jsonl_read(folder, "supplementary.jsonl") if (Path(folder) / "supplementary.jsonl").is_file() else []
    if "supplementary" in sealed and digest(supplementary) != sealed["supplementary"]:
        raise ValueError("Supplementary controls differ from the grading seal")
    return rows, supplementary


def grade_candidate(folder, private, root, candidate_id, wall, backend, cache):
    """Return (correctness, evaluation_status, detail) for one sealed candidate."""
    key = (root["task"]["task_id"], candidate_id)
    if key in cache:
        return cache[key]
    blob = read_blob(folder, "candidates", candidate_id)
    try:
        files = apply_patch(root["files"], blob.get("patch"), editable={root["task"]["target_file"]})
    except PatchError:
        cache[key] = (False, "graded", {"note": "sealed patch does not apply to the frozen base"})
        return cache[key]
    task = {k: root["task"][k] for k in ("task_id", "issue", "target_file", "entry", "comparator")}
    request = {"role": "public_test", "task": task, "files": files, "cases": private["cases"],
               "per_case_seconds": private["per_case_seconds"]}
    reply, receipt = run_worker(request, wall_seconds=wall, backend=backend)
    if reply is None or len(reply["results"]) != len(private["cases"]):
        cache[key] = (None, "infrastructure_failure", {"note": receipt.get("failure") or "incomplete grading run"})
        return cache[key]
    counts = {}
    for result in reply["results"]:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    hidden = set(private["grader_only_case_ids"])
    detail = {"case_statuses": counts,
              "grader_only_failures": sum(r["status"] != "pass" and r["id"] in hidden for r in reply["results"]),
              "visible_failures": sum(r["status"] != "pass" and r["id"] not in hidden for r in reply["results"]),
              "grading_seconds": receipt["wall_seconds"]}
    cache[key] = (bool(reply["passed"]), "graded", detail)
    return cache[key]


def grade(folder, private_dir, per_case_seconds, wall=90):
    folder, private_dir = Path(folder), Path(private_dir)
    rows, supplementary = check_seal(folder)
    backend = detect()
    trials = {r["trial_id"]: r for r in rows["trials"]}
    cache, grades, extra = {}, [], []

    def one(trial, candidate_id, status):
        private = json.loads((private_dir / (trial["task_id"] + ".json")).read_bytes())
        private["per_case_seconds"] = per_case_seconds
        if status != "completed":
            return None, "not_applicable", {}, private
        root = read_blob(folder, "states", trial["root_state_hash"])
        return (*grade_candidate(folder, private, root, candidate_id, wall, backend, cache), private)

    for branch in rows["branches"]:
        trial = trials[branch["trial_id"]]
        answer, status, detail, private = one(trial, branch["candidate_id"], branch["execution_status"])
        grades.append({"experiment_id": trial["experiment_id"], "trial_id": trial["trial_id"],
                       "action": branch["action"], "candidate_id": branch["candidate_id"], "correctness": answer,
                       "evaluation_status": status, "evaluator_version": private["evaluator"],
                       "evaluation_contract": private["contract"], "detail": detail})
    for control in supplementary:
        trial = trials[control["trial_id"]]
        answer, status, detail, private = one(trial, control["candidate_id"], control["execution_status"])
        extra.append({"experiment_id": trial["experiment_id"], "trial_id": trial["trial_id"],
                      "control": control["control"], "candidate_id": control["candidate_id"],
                      "correctness": answer, "evaluation_status": status,
                      "evaluator_version": private["evaluator"], "evaluation_contract": private["contract"],
                      "detail": detail})
    jsonl_write(folder, "private/grades.jsonl", grades)
    if supplementary:
        jsonl_write(folder, "private/supplementary_grades.jsonl", extra)
    return len(grades), len(extra)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--private", type=Path, required=True)
    parser.add_argument("--per-case-seconds", type=float, required=True)
    options = parser.parse_args()
    wall, started = time.perf_counter(), time.process_time()
    count, extra = grade(options.data, options.private, options.per_case_seconds)
    print(json.dumps({"branch_count": count, "supplementary_count": extra,
                      "evaluator_wall_seconds": time.perf_counter() - wall,
                      "evaluator_cpu_seconds": time.process_time() - started}))
