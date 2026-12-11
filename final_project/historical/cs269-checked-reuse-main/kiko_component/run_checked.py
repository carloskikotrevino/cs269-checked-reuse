"""Checked reuse with one bounded recovery, for the three-stage workflow.

Extracted and adapted from run_policy in reference/diagnostic_workflow.py.
The rule is fixed:

  1. Run the fast implementation stage by stage and check it.
  2. If every required check passes, return the candidate.
  3. On a rejection (or an executor error), discard the intermediate results,
     restore the unchanged original input and rerun everything once with the
     broader implementation.
  4. If that attempt is also rejected, abstain. There is no third attempt.

Two check schedules use the SAME checker on the SAME saved artifacts:
  immediate  check each stage right after it runs; stop at the first rejection
  delayed    run all three stages, then evaluate the three saved stage checks
             and reveal only whether all of them passed. The controller is
             not told which stage failed.
(schedule="none" runs no checks: the unchecked baseline of the reference.)

Operation accounting follows the reference: one operation per stage execution,
one per elementary check (so a delayed bundle costs three) and one per root
restore. An action that the budget cannot pay for is refused before it starts
and the run abstains. Work is never refunded. These are counts, not dollars
or latency.

Execution is injected: this module contains no executor, no checker, no
evaluator and no file access. "returned" means "the required checks passed",
never "correct".
"""
import asyncio
import inspect
from copy import deepcopy

STAGES = (1, 2, 3)
SCHEDULES = ("immediate", "delayed", "none")
BUNDLE_SCOPE = "terminal_bundle"  # the reference's label for a delayed check


class ExecutorError(RuntimeError):
    """An execute_stage adapter can raise this for an operational failure.

    Any other Exception raised by the callback is handled the same way: the
    attempt fails, the charged work stays charged and the one-restart rule
    applies.
    """


def _observe(checker, artifact, root):
    """Evaluate one elementary check on a saved artifact.

    A checker that raises or returns something unusable counts as a rejection:
    a broken check must never be read as a pass.
    """
    try:
        result = checker(artifact["stage"], artifact["received"], artifact["output"], root)
        if type(result["passed"]) is not bool:
            raise TypeError("checker result 'passed' must be a bool")
        return {"passed": result["passed"],
                "reason": str(result.get("reason", "")),
                "inspected_rows": int(result.get("inspected_rows", 0)),
                "audited_source_rows": int(result.get("audited_source_rows", 0))}
    except Exception as error:
        return {"passed": False,
                "reason": f"checker failed, treated as a rejection "
                          f"({type(error).__name__}: {error})",
                "inspected_rows": 0, "audited_source_rows": 0}


def _accounting(events, max_operations):
    """Totals derived from the event trace, so the two cannot disagree."""
    executes = [e for e in events if e["event"] == "execute"]
    verifies = [e for e in events if e["event"] == "verify"]
    return {
        "operations": sum(e["charged_operations"] for e in events),
        "max_operations": max_operations,
        "executions": len(executes),
        "failed_executions": sum("error" in e for e in executes),
        "replay_executions": sum(e["attempt"] > 0 for e in executes),
        "elementary_checks": sum(e["charged_operations"] for e in verifies),
        "restores": sum(e["event"] == "restore_root" for e in events),
        "inspected_rows": sum(e["inspected_rows"] for e in verifies),
        "audited_source_rows": sum(e["audited_source_rows"] for e in verifies),
    }


async def run_checked(root, execute_stage, checker=None, *, schedule="immediate",
                      max_operations=13, max_restarts=1, initial="P", fallback="H"):
    """Run the workflow under the fixed check-and-recover rule.

    root            {"invoices": [...], "customers": [...]}. Never modified:
                    the executor only ever receives copies.
    execute_stage   callback(stage, received, root, implementation) returning
                    the stage's candidate artifact. May be sync or async. Raise
                    an exception for an operational failure.
    checker         callback(stage, received, candidate, root) returning
                    {"passed": bool, "reason": str, "inspected_rows": int},
                    for example checks.make_checker("weak"). Must not modify
                    its arguments. Use the same object for both schedules.
    schedule        "immediate", "delayed" ("terminal" is accepted as the
                    reference's name for it) or "none".
    max_operations  hard budget in operation counts.
    max_restarts    0 or 1. The rule allows at most one root restart.
    initial         implementation ID tried first (reference: "P").
    fallback        implementation ID for the single recovery attempt
                    (reference: "H"), or None for no recovery.

    Returns a dict:
      status         "returned" or "abstained"
      returned       the stage-3 candidate, or None
      stop_reason    "accepted", "unchecked", "check_rejected",
                     "executor_error" or "budget_exhausted"
      operations     total charged operations
      events         ordered execute / verify / restore_root records, each with
                     its charge and the cumulative spend, then one uncharged
                     "decision" record
      artifacts      every saved stage input and output, all attempts
      check_records  the check observations with the artifacts they covered
      accounting     executions, checks, restores and inspected rows
      config         the settings of this run

    Raises ValueError only for invalid arguments, before any work is charged.
    """
    schedule = {"terminal": "delayed"}.get(schedule, schedule)
    if schedule not in SCHEDULES:
        raise ValueError(f"schedule must be one of {SCHEDULES}; got {schedule!r}")
    if schedule != "none" and not callable(checker):
        raise ValueError("a checker is required unless schedule='none'")
    if max_restarts not in (0, 1):
        raise ValueError("max_restarts must be 0 or 1: at most one root restart")
    if type(max_operations) is not int or max_operations < 0:
        raise ValueError("max_operations must be a non-negative int")
    if (not isinstance(root, dict) or not isinstance(root.get("invoices"), list)
            or not isinstance(root.get("customers"), list)):
        raise ValueError("root must be a dict with 'invoices' and 'customers' lists")

    pristine = deepcopy(root)  # private copy; every attempt starts from it
    checker_name = "none" if schedule == "none" else getattr(
        checker, "kind", getattr(checker, "__name__", "custom"))
    plan = [initial] + ([fallback] if fallback is not None and max_restarts else [])
    events, artifacts, check_records = [], [], []
    spent = 0

    def charge(kind, amount=1, **fields):
        """Pay for the next action, or return None if the budget refuses it."""
        nonlocal spent
        if spent + amount > max_operations:
            return None
        spent += amount
        event = {"event": kind, "charged_operations": amount,
                 "spent_operations": spent, **fields}
        events.append(event)
        return event

    def finish(status, returned, stop_reason, reason):
        events.append({"event": "decision", "charged_operations": 0,
                       "spent_operations": spent, "status": status,
                       "stop_reason": stop_reason, "reason": reason})
        selected = getattr(checker, "selected_rows", None)
        return {"status": status, "returned": returned, "stop_reason": stop_reason,
                "operations": spent, "events": events, "artifacts": artifacts,
                "check_records": check_records,
                "accounting": _accounting(events, max_operations),
                "config": {"schedule": schedule, "checker": checker_name,
                           "selected_rows": None if selected is None else list(selected),
                           "initial": initial, "fallback": fallback,
                           "max_operations": max_operations,
                           "max_restarts": max_restarts}}

    def refused(action, amount=1):
        return finish("abstained", None, "budget_exhausted",
                      f"the next {action} costs {amount} but only "
                      f"{max_operations - spent} of {max_operations} operations remain")

    for attempt, implementation in enumerate(plan):
        current = deepcopy(pristine["invoices"])  # restart from the original input
        saved, failure = [], None
        for stage in STAGES:
            event = charge("execute", attempt=attempt, stage=stage,
                           implementation=implementation)
            if event is None:
                return refused("stage execution")
            try:
                output = execute_stage(stage, deepcopy(current), deepcopy(pristine),
                                       implementation)
                if inspect.isawaitable(output):
                    output = await output
                output = deepcopy(output)  # the executor keeps no handle on it
            except Exception as error:
                event["error"] = f"{type(error).__name__}: {error}"
                failure = "executor_error"
                break
            artifact = {"attempt": attempt, "stage": stage,
                        "implementation": implementation,
                        "received": current, "output": output}
            artifacts.append(artifact)
            saved.append(artifact)
            current = output
            if schedule == "immediate":
                event = charge("verify", attempt=attempt, scope=[stage],
                               checker=checker_name)
                if event is None:
                    return refused("check")
                observation = _observe(checker, artifact, pristine)
                event.update(observation)
                check_records.append({"attempt": attempt, "scope": stage,
                                      **observation, "artifacts": [artifact]})
                if not observation["passed"]:
                    failure = "check_rejected"
                    break

        if failure is None and schedule == "delayed":
            # The same three stage checks, on the saved artifacts, after the
            # workflow. All three are evaluated and charged; only their
            # conjunction is revealed, so no failing stage is identified.
            event = charge("verify", len(STAGES), attempt=attempt,
                           scope=list(STAGES), checker=checker_name)
            if event is None:
                return refused("delayed check bundle", len(STAGES))
            observations = [_observe(checker, artifact, pristine) for artifact in saved]
            passed = all(o["passed"] for o in observations)
            observation = {
                "passed": passed,
                "reason": (f"all {len(STAGES)} saved stage checks passed "
                           "(not a proof of correctness)" if passed else
                           f"at least one of the {len(STAGES)} saved stage checks "
                           "rejected; the failing stage is not revealed"),
                "inspected_rows": sum(o["inspected_rows"] for o in observations),
                "audited_source_rows": sum(o["audited_source_rows"] for o in observations)}
            event.update(observation)
            check_records.append({"attempt": attempt, "scope": BUNDLE_SCOPE,
                                  **observation, "artifacts": saved})
            if not passed:
                failure = "check_rejected"

        if failure is None:
            if schedule == "none":
                return finish("returned", current, "unchecked",
                              f"{implementation} ran with no checks scheduled")
            return finish("returned", current, "accepted",
                          f"{implementation} passed every required check; "
                          "a pass is not a correctness label")
        if attempt + 1 == len(plan):
            break
        if charge("restore_root", attempt=attempt, cause=failure,
                  next_implementation=plan[attempt + 1]) is None:
            return refused("root restore")

    return finish("abstained", None, failure,
                  f"{implementation} failed ({failure.replace('_', ' ')}) and "
                  "no restart is available")


def run_checked_sync(root, execute_stage, checker=None, **options):
    """Blocking convenience wrapper. Do not call it from inside an event loop."""
    return asyncio.run(run_checked(root, execute_stage, checker, **options))
