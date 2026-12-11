"""Validate a sealed real-execution dataset (schema 1.1): joins, custody evidence and accounting.

Schema 1.1 keeps every field name and meaning of the paired contract 1.0 and adds provenance:
``manifest`` and ``events`` on trials, ``detail`` on diagnostics, branches and grades, and three
measured extensions on each cost record (candidate_evaluations, sandbox_launches,
hosted_inference). Anik's analysis reads these records unchanged.
"""
import json
from pathlib import Path
import re

from .collector import ACTIONS, COST_KEYS, repair_request
from .inside.textpatch import PatchError, apply_patch
from .store import digest, jsonl_read, read_blob, tree_digest

HASH = re.compile(r"[0-9a-f]{64}")
STATUSES = ("completed", "abstained", "invalid_output", "infrastructure_failure", "timeout", "budget_exhausted")
TOLERANCE = 1e-5


def require(condition, message):
    if not condition:
        raise ValueError(message)


def index_by(rows, *columns):
    out = {}
    for row in rows:
        key = tuple(row[c] for c in columns)
        require(key not in out, "Duplicate key " + str(key))
        out[key] = row
    return out


def check_cost(cost, cap, label):
    require(set(COST_KEYS) <= set(cost), label + ": cost record is missing contract fields")
    for key in ("units", "solver_units", "verification_units", "restoration_units", "repeated_units"):
        require(isinstance(cost[key], (int, float)) and cost[key] >= 0, label + ": negative or missing " + key)
    require(cost["units"] <= cap + TOLERANCE, label + ": reservation exceeded")
    parts = cost["solver_units"] + cost["verification_units"] + cost["restoration_units"]
    require(abs(cost["units"] - parts) <= TOLERANCE, label + ": solver, verification and restoration do not reconcile")
    require(cost["repeated_units"] + cost["restoration_units"] <= cost["units"] + TOLERANCE,
            label + ": repeated work and restoration are parts of the fee")
    require(cost["calls"] == 0 and cost["hosted_inference"] is False, label + ": hosted usage in a zero-spend run")


def validate(folder, allow_unsandboxed=False):
    folder = Path(folder)
    config = json.loads((folder / "run_config.json").read_text())["config"]
    rows = {name: jsonl_read(folder, name + ".jsonl") for name in ("trials", "diagnostics", "branches", "supplementary")}
    seal = jsonl_read(folder, "public_seal.jsonl")
    require(seal == [{name: digest(rows[name]) for name in rows}], "Public tables differ from the pre-grading seal")
    graded = (folder / "private/grades.jsonl").is_file()
    grades = index_by(jsonl_read(folder, "private/grades.jsonl"), "trial_id", "action") if graded else {}
    trials = index_by(rows["trials"], "trial_id")
    signals = index_by(rows["diagnostics"], "trial_id")
    actions = index_by(rows["branches"], "trial_id", "action")
    controls = index_by(rows["supplementary"], "trial_id")
    require(trials.keys() == signals.keys() == controls.keys(), "Diagnostic, control and trial keys differ")
    expected = {(key[0], action) for key in trials for action in ACTIONS}
    require(actions.keys() == expected, "Branch keys differ from the paired design")
    require(not graded or grades.keys() == expected, "Grade keys differ from the paired design")
    require(len({t["experiment_id"] for t in rows["trials"]}) == 1, "One experiment per dataset")
    for trial in rows["trials"]:
        tid, fees, cap = trial["trial_id"], trial["limits"], trial["budget"]["units"]
        label = tid
        require(trial["synthetic"] is False and trial["schema_version"] == "1.1", label + ": wrong schema marker")
        require(trial["execution_status"] in STATUSES, label + ": unknown status")
        for key in ("root_state_hash", "initial_state_hash", "initial_candidate_id"):
            require(HASH.fullmatch(trial[key]) is not None, label + ": malformed " + key)
        check_cost(trial["initial_cost"], fees["initial"], label + " initial")
        paid = trial["initial_cost"]["units"]
        require(paid <= cap + TOLERANCE, label + ": initial budget exceeded")
        root = read_blob(folder, "states", trial["root_state_hash"])
        state = read_blob(folder, "states", trial["initial_state_hash"])
        require(root["task"] == state["task"] and root["task"]["task_id"] == trial["task_id"], label + ": checkpoint origin")
        require(root["task"]["repository_id"] == trial["repository_id"]
                and root["task"]["repository_revision"] == trial["repository_revision"], label + ": repository provenance")
        require(tree_digest(root["files"]) == trial["manifest"]["base_tree_sha256"], label + ": base tree digest")
        require(state["base_files"] == root["files"] and state["workflow_cases"] == root["workflow_cases"],
                label + ": checkpoint does not carry the frozen base and visible cases")
        history = state["public_history"]
        order = ["primary", "fallback"] if trial["public_observations"]["workflow_escalated"] else ["primary"]
        require([h["solver"] for h in history] == order, label + ": workflow execution order")
        require(history[-1]["solver"] == trial["initial_origin"], label + ": producing route")
        require(state["final_candidate_id"] == trial["initial_candidate_id"], label + ": final candidate trace")
        require(bool(history[0]["passed"]) == trial["public_observations"]["workflow_test_passed"]
                and bool(history[-1]["passed"]) == trial["public_observations"]["final_public_test_passed"],
                label + ": public observation trace")
        candidate = read_blob(folder, "candidates", trial["initial_candidate_id"])
        if trial["execution_status"] == "completed":
            # A fresh reader restores the checkpoint bytes from the base and the sealed patch alone.
            require(apply_patch(root["files"], candidate["patch"], editable={root["task"]["target_file"]}) == state["files"],
                    label + ": sealed patch does not rebuild the checkpoint")
        threads = [e["thread_id"] for e in trial["events"]]
        require(len(set(threads)) == len(threads), label + ": worker threads are not distinct")
        stages = [e["stage"] for e in trial["events"]]
        require("diagnostic" not in stages or "blind" not in stages
                or stages.index("blind") < stages.index("diagnostic"), label + ": blind repair must precede the diagnostic")
        signal = signals[(tid,)]
        require(signal["experiment_id"] == trial["experiment_id"]
                and signal["initial_state_hash"] == trial["initial_state_hash"], label + ": diagnostic checkpoint")
        require(signal["reserved_units"] == fees["diagnostic"], label + ": diagnostic reservation")
        check_cost(signal["diagnostic_cost"], fees["diagnostic"], label + " diagnostic")
        fee = signal["diagnostic_cost"]["units"]
        require(paid + fee <= cap + TOLERANCE, label + ": diagnostic exceeds the path budget")
        require((signal["diagnostic_output"] is not None) == (signal["execution_status"] == "completed"),
                label + ": diagnostic output and status disagree")
        if signal["diagnostic_output"] is not None:
            output = signal["diagnostic_output"]
            require(isinstance(output["executable_failure"], bool)
                    and output["suggested_scope"] in ("keep", "repair", "restart", "abstain"), label + ": diagnostic fields")
            require(not output["executable_failure"] or signal["detail"].get("reproduced") is True,
                    label + ": a failure claim must be reproduced by the supervisor")
        for action in ACTIONS:
            record = actions[(tid, action)]
            label = tid + " " + action
            require(record["execution_status"] in STATUSES, label + ": unknown status")
            from_root = action in ("restart", "larger_initial")
            require(record["start_state_hash"] == (trial["root_state_hash"] if from_root else trial["initial_state_hash"])
                    and record["initial_state_hash"] == trial["initial_state_hash"], label + ": wrong branch start")
            require(record["reserved_units"] == fees[action], label + ": wrong reservation")
            check_cost(record["action_cost"], fees[action], label)
            sunk = (0 if action == "larger_initial" else paid) + (fee if action == "guided" else 0)
            require(sunk + record["action_cost"]["units"] <= cap + TOLERANCE, label + ": branch exceeds the path budget")
            if action == "guided" and signal["execution_status"] != "completed":
                require(record["action_cost"]["units"] == 0 and record["execution_status"] == signal["execution_status"],
                        label + ": unavailable guidance was used")
            elif sunk + fees[action] > cap + TOLERANCE:
                require(record["action_cost"]["units"] == 0 and record["execution_status"] == "budget_exhausted",
                        label + ": unaffordable action dispatched")
            require(action == "guided" or not record["diagnostic_supplied"], label + ": diagnostic leaked to another branch")
            receipt = record["worker_receipt"]
            if receipt is not None:
                require(allow_unsandboxed or str(receipt["sandbox"]).startswith("bubblewrap"), label + ": worker ran unsandboxed")
            if action in ("blind", "guided") and receipt is not None:
                supplied = signal["diagnostic_output"] if action == "guided" else None
                request = repair_request(config, state, record["repair_seed"], supplied)
                require(receipt["request_sha256"] == digest(request) and receipt["input_fields"] == sorted(request),
                        label + ": worker input differs from the allowed public view")
                require(("diagnostic" in receipt["input_fields"]) == (action == "guided"), label + ": feedback visibility")
                twin = actions[(tid, "guided" if action == "blind" else "blind")]
                for key in ("repair_seed", "repair_model", "tool_permissions", "reserved_units", "start_state_hash"):
                    require(record[key] == twin[key], label + ": mismatched repair protocols")
            if action == "deliver":
                require(record["candidate_id"] == trial["initial_candidate_id"], label + ": delivery changed the candidate")
            if action == "abstain":
                require(record["execution_status"] == "abstained" and record["candidate_id"] is None, label + ": invalid abstention")
            if record["execution_status"] == "completed":
                require(record["candidate_id"] is not None, label + ": completed without a candidate")
                blob = read_blob(folder, "candidates", record["candidate_id"])
                try:
                    apply_patch(root["files"], blob["patch"], editable={root["task"]["target_file"]})
                except (PatchError, KeyError):
                    raise ValueError(label + ": sealed candidate does not apply to the frozen base") from None
            if graded:
                grade = grades[(tid, action)]
                require(grade["candidate_id"] == record["candidate_id"], label + ": wrong graded candidate")
                require((record["execution_status"] == "completed") == (grade["evaluation_status"] != "not_applicable"),
                        label + ": evaluation eligibility")
                require((grade["correctness"] is not None) == (grade["evaluation_status"] == "graded"),
                        label + ": missing or polluted grade")
        control = controls[(tid,)]
        require(control["start_state_hash"] == trial["root_state_hash"], tid + ": control must start at the root")
    return {name: len(value) for name, value in rows.items()} | {"grades": len(grades)}
