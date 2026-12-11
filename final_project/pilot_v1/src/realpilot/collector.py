"""Collect paired public records on real executable tasks. Grading happens in a later process.

One trial is one task and one draw of a frozen solve, public test, escalate workflow. The final
candidate of that workflow is saved as a complete patch with its checkpoint. Six branches fork
from the saved states: deliver, blind repair, guided repair, full restart, abstain and a larger
initial budget control. Every worker runs in its own sandbox and receives only its own inputs.

This module holds no evaluator import, no reference program and no grading case.
"""
from pathlib import Path
import time

from . import BACKEND, SCHEMA_VERSION
from .inside.providers import DIAGNOSTIC, PROVIDER
from .inside.textpatch import PatchError, apply_patch
from .sandbox import run_worker
from .store import bytes_of, candidate_blob, digest, jsonl_write, read_blob, save_blob, tree_digest

ACTIONS = ("deliver", "blind", "guided", "restart", "abstain", "larger_initial")
COST_KEYS = ("units", "calls", "mock_solver_runs", "input_tokens", "output_tokens", "computed_usd",
             "test_seconds", "cpu_seconds", "wall_seconds", "restoration_seconds", "solver_units",
             "verification_units", "restoration_units", "repeated_units", "provider_usage")


class Meter:
    """Accumulate measured work for one stage and convert evaluations to declared work units."""

    def __init__(self, config):
        self.per = config["unit"]["evaluations_per_unit"]
        self.solver = self.verify = 0
        self.restoration_units = self.repeated_units = 0.0
        self.test_seconds = self.cpu_seconds = self.restoration_seconds = 0.0
        self.launches = 0
        self.started = time.perf_counter()

    def add(self, reply, receipt, kind):
        self.launches += 1
        usage = (reply or {}).get("usage") or {}
        # Launcher CPU seen by the supervisor, the worker's own CPU, and the CPU of the candidate
        # processes it waited for. A PID namespace hides the last two from the supervisor.
        self.cpu_seconds += receipt.get("cpu_seconds", 0.0) + ((receipt.get("worker") or {}).get("own_cpu_seconds") or 0.0) \
            + usage.get("child_cpu_seconds", 0.0)
        self.test_seconds += usage.get("test_seconds", 0.0)
        count = usage.get("candidate_evaluations", 0)
        if kind == "solver":
            self.solver += count
        else:
            self.verify += count

    def record(self, charge_solver=None):
        solver = self.solver if charge_solver is None else charge_solver
        solver_units = round(solver / self.per, 6)
        verification_units = round(self.verify / self.per, 6)
        return {
            "units": round(solver_units + verification_units + self.restoration_units, 6),
            "calls": 0, "mock_solver_runs": 0, "input_tokens": 0, "output_tokens": 0, "computed_usd": 0.0,
            "test_seconds": self.test_seconds, "cpu_seconds": self.cpu_seconds,
            "wall_seconds": time.perf_counter() - self.started,
            "restoration_seconds": self.restoration_seconds, "solver_units": solver_units,
            "verification_units": verification_units, "restoration_units": self.restoration_units,
            "repeated_units": self.repeated_units, "provider_usage": None,
            "candidate_evaluations": solver + self.verify, "sandbox_launches": self.launches,
            "hosted_inference": False,
        }


def zero_cost():
    return {k: (None if k == "provider_usage" else 0.0 if k.endswith("seconds") or k == "computed_usd" else 0)
            for k in COST_KEYS} | {"candidate_evaluations": 0, "sandbox_launches": 0, "hosted_inference": False}


def task_view(task):
    """The only task fields a worker ever receives."""
    return {k: task[k] for k in ("task_id", "issue", "target_file", "entry", "comparator")}


def repair_request(config, checkpoint, seed, diagnostic_output=None):
    """The complete input of a repair worker. Blind and guided differ in one optional field.

    The validator rebuilds this request from sealed public records and compares its digest with
    the worker receipt, so a diagnostic cannot reach a blind worker unnoticed.
    """
    request = {"role": "repair", "task": task_view(checkpoint["task"]), "base_files": checkpoint["base_files"],
               "checkpoint_files": checkpoint["files"], "cases": checkpoint["workflow_cases"],
               "public_history": [{"solver": h["solver"], "passed": h["passed"]} for h in checkpoint["public_history"]],
               "operator_set": config["operator_sets"]["repair"],
               "budget_evaluations": config["caps_evaluations"]["repair"], "seed": seed,
               "per_case_seconds": config["per_case_seconds"], "permissions": list(config["tool_permissions"])}
    if diagnostic_output is not None:
        request["diagnostic"] = diagnostic_output
    return request


class Collector:
    def __init__(self, folder, config, backend, allow_unsandboxed=False):
        self.folder, self.config, self.backend = Path(folder), config, backend
        self.allow_unsandboxed = allow_unsandboxed
        self.events = []

    # ----- sandboxed stages -------------------------------------------------------------
    def launch(self, request, wall, meter, kind, trial_id, stage):
        reply, receipt = run_worker(request, wall_seconds=wall, backend=self.backend,
                                    allow_unsandboxed=self.allow_unsandboxed)
        meter.add(reply, receipt, kind)
        receipt["thread_id"] = digest([trial_id, stage, len(self.events)])[:16]
        self.events.append({"sequence": len(self.events), "trial_id": trial_id, "stage": stage, "role": request["role"],
                            "thread_id": receipt["thread_id"], "request_sha256": receipt["request_sha256"],
                            "failure": receipt["failure"],
                            "evaluations": ((reply or {}).get("usage") or {}).get("candidate_evaluations", 0)})
        return reply, receipt

    def public_test(self, task, files, cases, meter, trial_id, stage):
        request = {"role": "public_test", "task": task_view(task), "files": files, "cases": cases,
                   "per_case_seconds": self.config["per_case_seconds"]}
        reply, receipt = self.launch(request, self.config["wall_seconds"]["public_test"], meter, "verify",
                                     trial_id, stage)
        if reply is None:
            return None, [], receipt
        return bool(reply["passed"]), [{"id": r["id"], "status": r["status"]} for r in reply["results"]], receipt

    def solve(self, task, files, cases, seed, operator_set, budget, offset, meter, trial_id, stage):
        request = {"role": "solve", "task": task_view(task), "files": files, "cases": cases, "seed": seed,
                   "stages": [{"operator_set": operator_set, "evaluations": budget, "seed_offset": offset}],
                   "budget_evaluations": budget, "per_case_seconds": self.config["per_case_seconds"]}
        return self.launch(request, self.config["wall_seconds"]["solve"], meter, "solver", trial_id, stage)

    def accept(self, task, base_files, reply, receipt):
        """Turn a worker reply into (status, files, candidate_id). The supervisor re-applies the patch."""
        base_tree = tree_digest(base_files)
        if reply is None:
            status = "timeout" if receipt["failure"] == "timeout" else "infrastructure_failure"
            return status, None, None
        try:
            files = apply_patch(base_files, reply.get("patch"), editable={task["target_file"]})
        except PatchError:
            return "invalid_output", None, save_blob(self.folder, "candidates", {"malformed": True, "base_tree_sha256": base_tree})
        return "completed", files, save_blob(self.folder, "candidates", candidate_blob(base_tree, reply["patch"]))

    def cascade(self, task, base_files, cases, seed, budgets, meter, trial_id, label):
        """Frozen initial workflow: cheap solver, public test, escalate once, deliver the last candidate."""
        cfg = self.config
        history, status, files, candidate_id, origin = [], "completed", dict(base_files), None, None
        for origin, budget in (("primary", budgets[0]), ("fallback", budgets[1])):
            reply, receipt = self.solve(task, base_files, cases, seed, cfg["operator_sets"][origin], budget,
                                        cfg["seed_offsets"][origin], meter, trial_id, label + "/" + origin)
            status, new_files, new_id = self.accept(task, base_files, reply, receipt)
            if status != "completed":
                history.append({"solver": origin, "candidate_id": new_id, "passed": None, "results": [],
                                "status": status, "edit": None})
                break
            files, candidate_id = new_files, new_id
            passed, results, _ = self.public_test(task, files, cases, meter, trial_id, label + "/" + origin + "/test")
            history.append({"solver": origin, "candidate_id": candidate_id, "passed": passed, "results": results,
                            "status": "completed" if passed is not None else "infrastructure_failure",
                            "edit": reply.get("edit"), "found_plausible": reply.get("found_plausible")})
            if passed is None:
                status = "infrastructure_failure"
                break
            if passed:
                break
        if candidate_id is None:
            # No usable candidate was produced. The workflow has nothing better than the unchanged tree.
            files = dict(base_files)
            candidate_id = save_blob(self.folder, "candidates", candidate_blob(tree_digest(base_files), ""))
        return {"history": history, "status": status, "files": files, "candidate_id": candidate_id, "origin": origin}

    # ----- one trial --------------------------------------------------------------------
    def initial(self, bundle, index, draw):
        cfg, task = self.config, bundle["task"]
        seed = cfg["collection_seed"] + 17 * index + draw
        trial_id = "%s.%s.%d" % (cfg["experiment_id"], task["task_id"], draw)
        if cfg["limits"]["initial"] > cfg["budget_units"]:
            raise ValueError("The declared budget must admit the full initial workflow")
        root = {"kind": "root", "task": task, "files": bundle["files"], "workflow_cases": bundle["workflow_cases"],
                "public_history": []}
        root_hash = save_blob(self.folder, "states", root)
        state = read_blob(self.folder, "states", root_hash)
        rebuilt = [tree_digest(read_blob(self.folder, "states", root_hash)["files"]) for _ in range(2)]
        if len(set(rebuilt)) != 1 or rebuilt[0] != bundle["base_tree_sha256"]:
            raise ValueError("Base tree does not rebuild to its sealed digest")
        meter = Meter(cfg)
        caps = cfg["caps_evaluations"]
        run = self.cascade(task, state["files"], state["workflow_cases"], seed,
                           (caps["primary"], caps["fallback"]), meter, trial_id, "initial")
        checkpoint = {"kind": "checkpoint", "task": task, "files": run["files"], "base_files": state["files"],
                      "workflow_cases": state["workflow_cases"], "public_history": run["history"],
                      "final_candidate_id": run["candidate_id"], "transcript_cutoff": len(self.events)}
        history = run["history"]
        trial = {
            "schema_version": SCHEMA_VERSION, "synthetic": False, "experiment_id": cfg["experiment_id"],
            "trial_id": trial_id, "task_id": task["task_id"], "repository_id": task["repository_id"],
            "problem_family": task["problem_family"], "repository_revision": task["repository_revision"],
            "seed": seed, "draw": draw, "initial_solver": PROVIDER + " solve-test-escalate S1->S2",
            "initial_origin": run["origin"], "root_state_hash": root_hash,
            "initial_state_hash": save_blob(self.folder, "states", checkpoint),
            "initial_candidate_id": run["candidate_id"],
            "public_observations": {"workflow_test_passed": bool(history[0]["passed"]),
                                    "workflow_escalated": len(history) == 2,
                                    "final_public_test_passed": bool(history[-1]["passed"])},
            "initial_cost": meter.record(), "budget": {"units": cfg["budget_units"]}, "limits": cfg["limits"],
            "execution_status": run["status"],
            "manifest": {"backend": BACKEND, "provider": PROVIDER, "hosted_inference": False,
                         "protocol": cfg["protocol"], "base_tree_sha256": bundle["base_tree_sha256"],
                         "issue_sha256": bundle["issue_sha256"], "public_tests_sha256": bundle["public_tests_sha256"],
                         "upstream": bundle["upstream"], "image_digest": None,
                         "environment_sha256": cfg["environment_sha256"], "split": bundle["assignment"],
                         "sandbox": self.backend.get("bwrap_version") or "none", "caps_evaluations": caps,
                         "operator_sets": cfg["operator_sets"], "per_case_seconds": cfg["per_case_seconds"],
                         "worker_code_sha256": cfg["worker_code_sha256"]},
        }
        return trial

    def branch(self, bundle, trial, action, diagnostic=None):
        if action not in ACTIONS:
            raise ValueError("Unknown action")
        if diagnostic is not None and action != "guided":
            raise ValueError("Only guided repair receives the diagnostic")
        if action == "guided" and (diagnostic is None or diagnostic["trial_id"] != trial["trial_id"]
                                   or diagnostic["initial_state_hash"] != trial["initial_state_hash"]):
            raise ValueError("Guided repair needs the matching trial's diagnostic record")
        cfg, task = self.config, bundle["task"]
        caps, limits = cfg["caps_evaluations"], trial["limits"]
        from_root = action in ("restart", "larger_initial")
        start = trial["root_state_hash"] if from_root else trial["initial_state_hash"]
        paid = 0 if action == "larger_initial" else trial["initial_cost"]["units"]
        paid += diagnostic["diagnostic_cost"]["units"] if diagnostic else 0
        repairing = action in ("blind", "guided")
        record = {
            "experiment_id": trial["experiment_id"], "trial_id": trial["trial_id"], "action": action,
            "initial_state_hash": trial["initial_state_hash"], "start_state_hash": start, "candidate_id": None,
            "execution_status": "completed", "reason": None, "action_cost": zero_cost(),
            "reserved_units": limits[action], "repair_model": PROVIDER if repairing else None,
            "repair_seed": trial["seed"] + cfg["seed_offsets"]["repair"] if repairing else None,
            "tool_permissions": list(cfg["tool_permissions"]) if repairing else [],
            "diagnostic_supplied": False, "fork_seconds": 0.0, "worker_receipt": None, "detail": {},
        }
        if diagnostic and diagnostic["execution_status"] != "completed":
            record.update(execution_status=diagnostic["execution_status"], reason="diagnostic_unavailable")
            return record
        if paid + limits[action] > trial["budget"]["units"] + 1e-9:
            record.update(execution_status="budget_exhausted", reason="prospective_path_limit")
            return record
        if action == "abstain":
            record.update(execution_status="abstained", reason="explicit_choice")
            return record
        if action == "deliver":
            record["candidate_id"] = trial["initial_candidate_id"]
            return record
        # Every branch restores its start state from the sealed, content-addressed bytes.
        restore = time.perf_counter()
        state = read_blob(self.folder, "states", start)
        restore_seconds = time.perf_counter() - restore
        base_files = state["files"] if from_root else state["base_files"]
        meter = Meter(cfg)
        trial_id = trial["trial_id"]
        if repairing:
            record["fork_seconds"] = restore_seconds
            request = repair_request(cfg, state, record["repair_seed"],
                                     diagnostic["diagnostic_output"] if diagnostic is not None else None)
            record["diagnostic_supplied"] = diagnostic is not None
            reply, receipt = self.launch(request, cfg["wall_seconds"]["repair"], meter, "solver", trial_id, action)
            status, files, candidate_id = self.accept(task, base_files, reply, receipt)
            record["worker_receipt"] = receipt
            record["candidate_id"] = candidate_id
            if status != "completed":
                record.update(execution_status=status, reason="worker_process_failed")
                record["action_cost"] = meter.record(charge_solver=caps["repair"])
                return record
            passed, results, _ = self.public_test(task, files, state["workflow_cases"], meter, trial_id, action + "/test")
            record["detail"] = {"edit": reply.get("edit"), "changed": reply.get("changed"), "note": reply.get("note"),
                                "workflow_cases_pass_after": passed, "parent_candidate_id": trial["initial_candidate_id"]}
            record["action_cost"] = meter.record()
            return record
        if action == "restart":
            meter.restoration_units = cfg["unit"]["restoration_units"]
            meter.restoration_seconds = restore_seconds
            reply, receipt = self.solve(task, base_files, state["workflow_cases"], trial["seed"],
                                        cfg["operator_sets"]["restart"], caps["restart"],
                                        cfg["seed_offsets"]["restart"], meter, trial_id, "restart")
            status, files, candidate_id = self.accept(task, base_files, reply, receipt)
            record["worker_receipt"], record["candidate_id"] = receipt, candidate_id
            if status != "completed":
                record.update(execution_status=status, reason="worker_process_failed")
                record["action_cost"] = meter.record(charge_solver=caps["restart"])
                return record
            passed, _, _ = self.public_test(task, files, state["workflow_cases"], meter, trial_id, "restart/test")
            record["detail"] = {"edit": reply.get("edit"), "found_plausible": reply.get("found_plausible"),
                                "workflow_cases_pass_after": passed}
            cost = meter.record()
            cost["repeated_units"] = round(min(cost["solver_units"], trial["initial_cost"]["solver_units"]), 6)
            record["action_cost"] = cost
            return record
        run = self.cascade(task, base_files, state["workflow_cases"], trial["seed"],
                           (caps["primary"], caps["fallback"] + caps["larger_initial_extra"]), meter, trial_id,
                           "larger_initial")
        record["candidate_id"] = run["candidate_id"]
        record["detail"] = {"origin": run["origin"], "workflow_cases_pass_after": run["history"][-1]["passed"],
                            "edit": run["history"][-1].get("edit")}
        if run["status"] != "completed":
            record.update(execution_status=run["status"], reason="worker_process_failed")
        record["action_cost"] = meter.record()
        return record

    def diagnose(self, bundle, trial):
        cfg, task = self.config, bundle["task"]
        reserve = trial["limits"]["diagnostic"]
        record = {"experiment_id": trial["experiment_id"], "trial_id": trial["trial_id"],
                  "initial_state_hash": trial["initial_state_hash"], "diagnostic_type": DIAGNOSTIC,
                  "diagnostic_output": None, "execution_status": "completed", "diagnostic_cost": zero_cost(),
                  "reserved_units": reserve, "detail": {}}
        if trial["initial_cost"]["units"] + reserve > trial["budget"]["units"] + 1e-9:
            record["execution_status"] = "budget_exhausted"
            return record
        state = read_blob(self.folder, "states", trial["initial_state_hash"])
        meter = Meter(cfg)
        request = {"role": "diagnose", "task": task_view(task), "base_files": state["base_files"],
                   "checkpoint_files": state["files"],
                   "candidate_patch": read_blob(self.folder, "candidates", trial["initial_candidate_id"]).get("patch"),
                   "permitted_cases": bundle["diagnostic_cases"], "observed_cases": state["workflow_cases"],
                   "per_case_seconds": cfg["per_case_seconds"], "top_lines": cfg["top_lines"]}
        reply, receipt = self.launch(request, cfg["wall_seconds"]["diagnose"], meter, "verify", trial["trial_id"],
                                     "diagnostic")
        record["detail"] = {"receipt": receipt, "permitted_cases_sha256": digest(bundle["diagnostic_cases"])}
        if reply is None:
            record["execution_status"] = "timeout" if receipt["failure"] == "timeout" else "infrastructure_failure"
            cost = meter.record()
            cost["verification_units"] = cost["units"] = reserve
            record["diagnostic_cost"] = cost
            return record
        output = reply["output"]
        if output["executable_failure"]:
            # A claimed failure counts as executable evidence only after the supervisor reproduces it.
            passed, results, _ = self.public_test(task, state["files"], output["reproduction_cases"], meter,
                                                  trial["trial_id"], "diagnostic/reproduce")
            record["detail"]["reproduced"] = passed is False
            if passed is not False:
                output = dict(output, executable_failure=False, category="unreproduced_claim",
                              suggested_scope="keep", status="inconclusive",
                              uncertainty="the supervisor could not reproduce the reported failure")
        record["diagnostic_output"] = output
        record["diagnostic_cost"] = meter.record()
        return record

    def frontloaded(self, bundle, trial):
        """Supplementary control outside the six-action grid: give the initial workflow the
        diagnostic's permitted cases from the start, with the same search caps."""
        cfg, task, caps = self.config, bundle["task"], self.config["caps_evaluations"]
        state = read_blob(self.folder, "states", trial["root_state_hash"])
        meter = Meter(cfg)
        cases = state["workflow_cases"] + bundle["diagnostic_cases"]
        run = self.cascade(task, state["files"], cases, trial["seed"], (caps["primary"], caps["fallback"]), meter,
                           trial["trial_id"], "frontloaded")
        return {"experiment_id": trial["experiment_id"], "trial_id": trial["trial_id"],
                "control": "frontloaded_evidence", "start_state_hash": trial["root_state_hash"],
                "candidate_id": run["candidate_id"], "execution_status": run["status"], "origin": run["origin"],
                "visible_cases_pass": run["history"][-1]["passed"], "cost": meter.record()}

    def trial(self, bundle, index, draw):
        """Blind repair finishes before the diagnostic for this trial exists."""
        self.events = []
        trial = self.initial(bundle, index, draw)
        branches = {"blind": self.branch(bundle, trial, "blind")}
        diagnostic = self.diagnose(bundle, trial)
        for action in ACTIONS:
            if action != "blind":
                branches[action] = self.branch(bundle, trial, action, diagnostic if action == "guided" else None)
        control = self.frontloaded(bundle, trial)
        trial["events"] = self.events
        return {"trial": trial, "diagnostic": diagnostic, "branches": [branches[a] for a in ACTIONS],
                "supplementary": control}


def seal_dataset(folder, results, metadata):
    """Write the public tables and their seal. Grading may start only after this returns."""
    folder = Path(folder)
    trials = [r["trial"] for r in results]
    diagnostics = [r["diagnostic"] for r in results]
    branches = [b for r in results for b in r["branches"]]
    supplementary = [r["supplementary"] for r in results]
    for index in range(0, len(branches), len(ACTIONS)):
        if [b["action"] for b in branches[index:index + len(ACTIONS)]] != list(ACTIONS):
            raise ValueError("Unexpected branch order")
    tables = (("trials", trials), ("diagnostics", diagnostics), ("branches", branches), ("supplementary", supplementary))
    for name, rows in tables:
        jsonl_write(folder, name + ".jsonl", rows)
    jsonl_write(folder, "public_seal.jsonl", [{name: digest(rows) for name, rows in tables}])
    (folder / "collection_metadata.json").write_bytes(bytes_of(metadata))
    return len(trials), len(branches)
