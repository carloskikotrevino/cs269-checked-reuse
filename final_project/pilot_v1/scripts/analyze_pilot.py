"""Validate a sealed and graded real-execution run, then score it with Anik's frozen analysis.

Outputs in --out (outside the dataset):
  the eight files written by src/paired/analysis.py (policy replay, contrasts, feedback, frontier)
  trial_grid.csv            one row per trial: route, signals, grade and fee of every branch
  frontloaded_control.csv   supplementary control that sees the diagnostic's cases from the start
  resources.csv             measured work per stage: evaluations, units, CPU and wall seconds
  summary.json              the numbers quoted in the engineering report
  case_reports/<task>.md    one hand-checkable report per task
"""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean
import sys

PILOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PILOT / "src"))
from realpilot.records import validate  # noqa: E402
from realpilot.store import jsonl_read, read_blob  # noqa: E402
from paired.analysis import run as paired_run  # noqa: E402

BRANCHES = ("deliver", "blind", "guided", "restart", "larger_initial")


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def task_mean(rows, key):
    groups = {}
    for row in rows:
        groups.setdefault(row["task_id"], []).append(row[key])
    return mean(mean(v) for v in groups.values())


def edit_text(edit):
    if not edit:
        return "no edit"
    return "%s at line %s: `%s` -> `%s`" % (edit["operator"], edit["line"], edit["original"], edit["replacement"])


def main(data, out, reward, loss):
    counts = validate(data)
    base = paired_run(data, out, reward, loss)
    trials = jsonl_read(data, "trials.jsonl")
    signals = {r["trial_id"]: r for r in jsonl_read(data, "diagnostics.jsonl")}
    branches = {(r["trial_id"], r["action"]): r for r in jsonl_read(data, "branches.jsonl")}
    grades = {(r["trial_id"], r["action"]): r for r in jsonl_read(data, "private/grades.jsonl")}
    controls = {r["trial_id"]: r for r in jsonl_read(data, "supplementary.jsonl")}
    control_grades = {r["trial_id"]: r for r in jsonl_read(data, "private/supplementary_grades.jsonl")}
    with (out / "policy_trials.csv").open(encoding="utf-8") as stream:
        policy = {(r["trial_id"], r["policy"]): r for r in csv.DictReader(stream)}
    grid, front, resources = [], [], []
    for trial in trials:
        tid = trial["trial_id"]
        output = signals[tid]["diagnostic_output"] or {}
        row = {"trial_id": tid, "task_id": trial["task_id"], "draw": trial["draw"], "seed": trial["seed"],
               "initial_origin": trial["initial_origin"],
               "final_public_test_passed": trial["public_observations"]["final_public_test_passed"],
               "initial_units": trial["initial_cost"]["units"],
               "diagnostic_failure": output.get("executable_failure"), "diagnostic_category": output.get("category"),
               "diagnostic_units": signals[tid]["diagnostic_cost"]["units"]}
        for action in BRANCHES:
            row[action + "_status"] = branches[tid, action]["execution_status"]
            row[action + "_correct"] = grades[tid, action]["correctness"]
            row[action + "_units"] = branches[tid, action]["action_cost"]["units"]
        row["guided_changed_candidate"] = branches[tid, "guided"]["candidate_id"] != trial["initial_candidate_id"]
        row["blind_changed_candidate"] = branches[tid, "blind"]["candidate_id"] != trial["initial_candidate_id"]
        grid.append(row)
        control, grade = controls[tid], control_grades[tid]
        pay = reward if grade["correctness"] is True else -loss if grade["correctness"] is False else 0
        front.append({"trial_id": tid, "task_id": trial["task_id"], "control_correct": grade["correctness"],
                      "control_units": control["cost"]["units"], "control_utility": pay - control["cost"]["units"],
                      "deliver_correct": grades[tid, "deliver"]["correctness"],
                      "solve_test_escalate_utility": float(policy[tid, "solve_test_escalate"]["utility"]),
                      "informed_guided_correct": policy[tid, "informed_guided"]["outcome"] == "correct",
                      "informed_guided_units": float(policy[tid, "informed_guided"]["units"]),
                      "informed_guided_utility": float(policy[tid, "informed_guided"]["utility"])})
        stages = [("initial", trial["initial_cost"]), ("diagnostic", signals[tid]["diagnostic_cost"])]
        stages += [(a, branches[tid, a]["action_cost"]) for a in ("blind", "guided", "restart", "larger_initial")]
        stages.append(("frontloaded_control", control["cost"]))
        for stage, cost in stages:
            resources.append({"trial_id": tid, "task_id": trial["task_id"], "stage": stage, "units": cost["units"],
                              "candidate_evaluations": cost["candidate_evaluations"],
                              "sandbox_launches": cost["sandbox_launches"], "cpu_seconds": round(cost["cpu_seconds"], 4),
                              "wall_seconds": round(cost["wall_seconds"], 4), "test_seconds": round(cost["test_seconds"], 4),
                              "restoration_seconds": round(cost["restoration_seconds"], 6)})
    write_csv(out / "trial_grid.csv", grid)
    write_csv(out / "frontloaded_control.csv", front)
    write_csv(out / "resources.csv", resources)
    wrong = [g for g in grid if g["deliver_correct"] is False]
    by_stage = {}
    for r in resources:
        entry = by_stage.setdefault(r["stage"], {"units": 0.0, "candidate_evaluations": 0, "sandbox_launches": 0,
                                               "cpu_seconds": 0.0, "wall_seconds": 0.0})
        for key in entry:
            entry[key] += r[key]
    summary = {
        "experiment_id": base["experiment_id"], "validated_rows": counts, "trials": len(trials),
        "tasks": len({t["task_id"] for t in trials}), "repositories": len({t["repository_id"] for t in trials}),
        "initial_origin": {o: sum(t["initial_origin"] == o for t in trials) for o in ("primary", "fallback")},
        "final_public_test_passed": sum(g["final_public_test_passed"] for g in grid),
        "initially_correct": sum(g["deliver_correct"] is True for g in grid), "initially_wrong": len(wrong),
        "plausible_but_wrong": sum(g["final_public_test_passed"] for g in wrong),
        "diagnostic_failures": sum(bool(g["diagnostic_failure"]) for g in grid),
        "diagnostic_failures_on_wrong": sum(bool(g["diagnostic_failure"]) for g in wrong),
        "diagnostic_failures_on_public_pass": sum(bool(g["diagnostic_failure"]) and g["final_public_test_passed"] for g in grid),
        "recovered_of_initially_wrong": {a: sum(g[a + "_correct"] is True for g in wrong)
                                         for a in ("blind", "guided", "restart", "larger_initial")},
        "correct_to_wrong": {a: sum(g["deliver_correct"] is True and g[a + "_correct"] is False for g in grid)
                             for a in ("blind", "guided", "restart", "larger_initial")},
        "frontloaded_control": {"correct": sum(f["control_correct"] is True for f in front),
                                "task_weighted_units": task_mean(front, "control_units"),
                                "task_weighted_utility": task_mean(front, "control_utility"),
                                "recovered_of_initially_wrong": sum(f["control_correct"] is True and f["deliver_correct"] is False for f in front),
                                "correct_to_wrong": sum(f["control_correct"] is False and f["deliver_correct"] is True for f in front)},
        "collection_by_stage": {k: {m: round(v, 4) for m, v in e.items()} for k, e in by_stage.items()},
        "collection_totals": {m: round(sum(e[m] for e in by_stage.values()), 4)
                              for m in ("units", "candidate_evaluations", "sandbox_launches", "cpu_seconds", "wall_seconds")},
        "reward": reward, "loss": loss,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    reports = out / "case_reports"
    reports.mkdir(exist_ok=True)
    for task_id in sorted({t["task_id"] for t in trials}):
        mine = [t for t in trials if t["task_id"] == task_id]
        root = read_blob(data, "states", mine[0]["root_state_hash"])
        manifest = mine[0]["manifest"]
        lines = ["# Case report: %s" % task_id, "",
                 "Upstream %s at commit `%s`, file `%s`, license %s." % (
                     manifest["upstream"]["url"], manifest["upstream"]["commit"], manifest["upstream"]["path"],
                     manifest["upstream"]["license"]),
                 "Base tree `%s`. Issue text `%s`. Public cases `%s`." % (
                     manifest["base_tree_sha256"][:16], manifest["issue_sha256"][:16], manifest["public_tests_sha256"][:16]),
                 "Visible workflow cases: %d. No container image; environment `%s`, sandbox %s." % (
                     len(root["workflow_cases"]), manifest["environment_sha256"][:16], manifest["sandbox"]), ""]
        for trial in mine:
            tid = trial["trial_id"]
            state = read_blob(data, "states", trial["initial_state_hash"])
            signal = signals[tid]
            output = signal["diagnostic_output"] or {}
            lines += ["## Draw %d, seed %d" % (trial["draw"], trial["seed"]), "",
                      "Root `%s`, checkpoint `%s`, final candidate `%s`." % (
                          trial["root_state_hash"][:16], trial["initial_state_hash"][:16], trial["initial_candidate_id"][:16]), ""]
            for step in state["public_history"]:
                lines.append("- %s solver: %s. Visible cases %s." % (
                    step["solver"], edit_text(step.get("edit")), "pass" if step["passed"] else "fail"))
            lines.append("- Workflow fee %.2f units (%d candidate evaluations, %.2f s wall)." % (
                trial["initial_cost"]["units"], trial["initial_cost"]["candidate_evaluations"], trial["initial_cost"]["wall_seconds"]))
            lines.append("- Diagnostic: %s%s. Fee %.2f units." % (
                "failure reproduced, " + str(output.get("category")) + " at " + str(output.get("source_location"))
                if output.get("executable_failure") else "no failure on its permitted cases",
                "" if signal["execution_status"] == "completed" else " (status %s)" % signal["execution_status"],
                signal["diagnostic_cost"]["units"]))
            lines += ["", "| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |", "|---|---|---|---|---:|---:|---:|---|"]
            for action in ("deliver", "blind", "guided", "restart", "abstain", "larger_initial"):
                record, grade = branches[tid, action], grades[tid, action]
                verdict = {True: "correct", False: "wrong", None: grade["evaluation_status"]}[grade["correctness"]]
                detail = record["detail"]
                note = edit_text(detail.get("edit")) if detail.get("edit") else (detail.get("note") or record["reason"] or "")
                lines.append("| %s | %s | `%s` | %s | %.2f | %d | %.2f | %s |" % (
                    action, record["execution_status"], (record["candidate_id"] or "none")[:10], verdict,
                    record["action_cost"]["units"], record["action_cost"]["candidate_evaluations"],
                    record["action_cost"]["wall_seconds"], note.replace("|", "\\|")))
            control, grade = controls[tid], control_grades[tid]
            lines += ["", "Supplementary front-loaded control: candidate `%s`, %s, fee %.2f units." % (
                control["candidate_id"][:10], {True: "correct", False: "wrong", None: "ungraded"}[grade["correctness"]],
                control["cost"]["units"]), ""]
        (reports / (task_id + ".md")).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("trials", "tasks", "initially_correct", "initially_wrong",
                                              "plausible_but_wrong", "diagnostic_failures", "recovered_of_initially_wrong",
                                              "frontloaded_control")}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reward", type=float, default=100)
    parser.add_argument("--loss", type=float, default=100)
    options = parser.parse_args()
    main(options.data, options.out, options.reward, options.loss)
