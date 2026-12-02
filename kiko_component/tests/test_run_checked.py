"""Tests for run_checked.py: the check-and-recover rule, schedules and accounting.

Execution uses the supplied local handwritten executor (P fast, H broader).
Expected answers appear only in assertions, after a run has finished.
"""
import ast
import asyncio
import builtins
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import checks  # noqa: E402
import local_executor as local  # noqa: E402
import run_checked as rc  # noqa: E402

ref = local.reference
COMPONENT = Path(__file__).resolve().parents[1]
EXAMPLE = json.loads((local.PACK_ROOT / "examples" / "input.json").read_text())
EXPECTED = json.loads(
    (local.PACK_ROOT / "examples" / "expected_for_tests_only.json").read_text())

CUSTOMERS = [{"customer_id": "C1", "category": "retail"},
             {"customer_id": "C2", "category": "services"}]


def invoice(row_id, customer_id, amount, fmt):
    return {"row_id": row_id, "customer_id": customer_id, "amount": amount, "format": fmt}


# Nothing here is outside what the fast procedure P handles.
CLEAN = {"invoices": [invoice("r1", "C1", "12.50", "decimal"),
                      invoice("r2", "C2", "$1,234.50", "currency"),
                      invoice("r3", "C1", "7.25", "decimal")],
         "customers": CUSTOMERS}
CLEAN_FINAL = {"totals": {"retail": 1975, "services": 123450}, "row_count": 3}

# '(3.00)' means -300 cents. P returns +300 and no weak check notices.
SIGN_ERROR = {"invoices": [invoice("r1", "C1", "12.50", "decimal"),
                           invoice("r2", "C2", "(3.00)", "accounting")],
              "customers": CUSTOMERS}
SIGN_FINAL = {"totals": {"retail": 1250, "services": -300}, "row_count": 2}
SIGN_WRONG = {"totals": {"retail": 1250, "services": 300}, "row_count": 2}

# Both handwritten procedures misread a European decimal comma.
EUROPEAN_FIRST = {"invoices": [invoice("r1", "C1", "12,50", "european"),
                               invoice("r2", "C2", "3.00", "decimal")],
                  "customers": CUSTOMERS}

ROOTS = {"example": EXAMPLE, "clean": CLEAN, "sign": SIGN_ERROR, "european": EUROPEAN_FIRST}


def run(root, kind="weak", schedule="immediate", execute=local.execute_stage,
        selected_rows=(0,), **options):
    checker = checks.make_checker(kind, selected_rows)
    return rc.run_checked_sync(root, execute, checker, schedule=schedule, **options)


def kinds(result):
    return [e["event"] for e in result["events"]]


def verify_events(result):
    return [e for e in result["events"] if e["event"] == "verify"]


class CountingExecutor:
    """Local executor that counts calls and can misbehave for one implementation."""

    def __init__(self, misbehave=None):
        self.calls = []
        self.misbehave = misbehave or (lambda stage, implementation: None)

    async def __call__(self, stage, received, root, implementation):
        self.calls.append((stage, implementation))
        override = self.misbehave(stage, implementation)
        if isinstance(override, Exception):
            raise override
        if override is not None:
            return override["output"]
        return ref.execute(stage, received, root, implementation)


class CleanCompletion(unittest.TestCase):
    def test_clean_input_returns_without_recovery(self):
        for kind in ("weak", "spot"):
            for schedule in ("immediate", "delayed"):
                result = run(CLEAN, kind, schedule)
                self.assertEqual(result["status"], "returned")
                self.assertEqual(result["stop_reason"], "accepted")
                self.assertEqual(result["returned"], CLEAN_FINAL)
                accounting = result["accounting"]
                self.assertEqual(accounting["restores"], 0)
                self.assertEqual(accounting["executions"], 3)
                self.assertEqual(accounting["elementary_checks"], 3)
                self.assertEqual(result["operations"], 6)
                self.assertEqual(kinds(result)[-1], "decision")
                self.assertTrue(all(e["implementation"] == "P"
                                    for e in result["events"] if e["event"] == "execute"))

    def test_result_carries_no_correctness_label(self):
        result = run(CLEAN)
        self.assertEqual(set(result), {"status", "returned", "stop_reason", "operations",
                                       "events", "artifacts", "check_records",
                                       "accounting", "config"})
        self.assertIn(result["status"], ("returned", "abstained"))


class MissedError(unittest.TestCase):
    def test_weak_checks_return_an_incorrect_candidate(self):
        for schedule in ("immediate", "delayed"):
            result = run(SIGN_ERROR, "weak", schedule)
            self.assertEqual(result["status"], "returned")
            self.assertTrue(all(e["passed"] for e in verify_events(result)))
            self.assertEqual(result["accounting"]["restores"], 0)
            self.assertEqual(result["returned"], SIGN_WRONG)
            self.assertNotEqual(result["returned"], SIGN_FINAL)
            # The offline evaluator agrees, after the controller has decided.
            self.assertTrue(ref.audit(SIGN_ERROR, result)["returned_wrong"])

    def test_spot_check_detects_it_only_if_the_affected_row_is_selected(self):
        missed = run(SIGN_ERROR, "spot", selected_rows=(0,))
        self.assertEqual((missed["status"], missed["returned"]), ("returned", SIGN_WRONG))
        self.assertEqual(missed["accounting"]["restores"], 0)

        caught = run(SIGN_ERROR, "spot", selected_rows=(1,))
        first_check = verify_events(caught)[0]
        self.assertFalse(first_check["passed"])
        self.assertIn("'r2'", first_check["reason"])
        self.assertEqual(caught["accounting"]["restores"], 1)
        self.assertEqual((caught["status"], caught["returned"]), ("returned", SIGN_FINAL))


class Recovery(unittest.TestCase):
    def test_rejection_then_successful_recovery(self):
        result = run(EXAMPLE, "weak", "immediate")
        self.assertEqual(kinds(result), [
            "execute", "verify", "execute", "verify", "restore_root",
            "execute", "verify", "execute", "verify", "execute", "verify", "decision"])
        rejected = result["events"][3]
        self.assertEqual((rejected["attempt"], rejected["scope"], rejected["passed"]),
                         (0, [2], False))
        self.assertIn("row count changed", rejected["reason"])
        restore = result["events"][4]
        self.assertEqual((restore["cause"], restore["next_implementation"]),
                         ("check_rejected", "H"))
        self.assertEqual([(e["attempt"], e["implementation"]) for e in result["events"]
                          if e["event"] == "execute"],
                         [(0, "P"), (0, "P"), (1, "H"), (1, "H"), (1, "H")])
        self.assertEqual(result["status"], "returned")
        self.assertEqual(result["returned"], EXPECTED["final"])
        self.assertEqual(result["accounting"]["restores"], 1)
        self.assertEqual(result["operations"], 11)

    def test_recovery_restarts_from_the_original_input(self):
        result = run(EXAMPLE, "weak", "immediate")
        replay = [a for a in result["artifacts"] if a["attempt"] == 1]
        self.assertEqual(replay[0]["received"], EXAMPLE["invoices"])
        self.assertEqual([a["output"] for a in replay],
                         [EXPECTED["stage_1"], EXPECTED["stage_2"], EXPECTED["final"]])

    def test_rejection_during_recovery_abstains(self):
        for schedule, calls, operations in (("immediate", 2, 5), ("delayed", 6, 13)):
            executor = CountingExecutor()
            result = run(EUROPEAN_FIRST, "spot", schedule, execute=executor)
            self.assertEqual(result["status"], "abstained")
            self.assertIsNone(result["returned"])
            self.assertEqual(result["stop_reason"], "check_rejected")
            self.assertEqual([e["passed"] for e in verify_events(result)], [False, False])
            self.assertEqual(result["accounting"]["restores"], 1)
            self.assertEqual(len(executor.calls), calls)
            self.assertEqual(result["operations"], operations)
            self.assertEqual(result["events"][-1]["status"], "abstained")

    def test_it_never_restarts_twice(self):
        garbage = CountingExecutor(lambda stage, implementation: {"output": None})
        result = run(EXAMPLE, "weak", "immediate", execute=garbage, max_operations=1000)
        self.assertEqual(result["status"], "abstained")
        self.assertEqual(garbage.calls, [(1, "P"), (1, "H")])
        self.assertEqual(kinds(result).count("restore_root"), 1)

    def test_no_recovery_when_none_is_allowed(self):
        for options in ({"max_restarts": 0}, {"fallback": None}):
            result = run(EXAMPLE, "weak", "immediate", **options)
            self.assertEqual(result["status"], "abstained")
            self.assertEqual(result["accounting"]["restores"], 0)
            self.assertEqual(result["accounting"]["replay_executions"], 0)
        with self.assertRaises(ValueError):
            run(EXAMPLE, max_restarts=2)


class Schedules(unittest.TestCase):
    def setUp(self):
        self.checker = checks.make_checker("weak")  # one object, both schedules
        self.immediate = rc.run_checked_sync(EXAMPLE, local.execute_stage, self.checker,
                                             schedule="immediate")
        self.delayed = rc.run_checked_sync(EXAMPLE, local.execute_stage, self.checker,
                                           schedule="delayed")

    def test_same_decision_and_more_work_when_delayed(self):
        self.assertEqual(self.immediate["status"], self.delayed["status"])
        self.assertEqual(self.immediate["returned"], self.delayed["returned"])
        early, late = self.immediate["accounting"], self.delayed["accounting"]
        # The join error is seen after stage 2 immediately, after stage 3 when
        # delayed: one extra stage execution on already wrong data.
        self.assertEqual((early["executions"], late["executions"]), (5, 6))
        self.assertEqual((early["elementary_checks"], late["elementary_checks"]), (5, 6))
        self.assertEqual((early["operations"], late["operations"]), (11, 13))
        self.assertEqual((early["restores"], late["restores"]), (1, 1))

    def test_both_schedules_use_identical_evidence(self):
        delayed = {(a["attempt"], a["stage"]): a for a in self.delayed["artifacts"]}
        for record in self.immediate["check_records"]:
            artifact = record["artifacts"][0]
            twin = delayed[(artifact["attempt"], artifact["stage"])]
            self.assertEqual(twin, artifact)  # same saved inputs and outputs
            observed = self.checker(twin["stage"], twin["received"], twin["output"], EXAMPLE)
            for key in ("passed", "reason", "inspected_rows"):
                self.assertEqual(record[key], observed[key])
        for record in self.delayed["check_records"]:
            observed = [self.checker(a["stage"], a["received"], a["output"], EXAMPLE)
                        for a in record["artifacts"]]
            self.assertEqual([a["stage"] for a in record["artifacts"]], [1, 2, 3])
            self.assertEqual(record["passed"], all(o["passed"] for o in observed))
            self.assertEqual(record["inspected_rows"],
                             sum(o["inspected_rows"] for o in observed))

    def test_delayed_is_the_conjunction_not_a_final_stage_check(self):
        first_attempt = self.delayed["check_records"][0]
        observed = [self.checker(a["stage"], a["received"], a["output"], EXAMPLE)["passed"]
                    for a in first_attempt["artifacts"]]
        self.assertEqual(observed, [True, False, True])  # the last stage alone passes
        self.assertFalse(first_attempt["passed"])

    def test_delayed_rejection_reveals_no_stage(self):
        bundle = verify_events(self.delayed)[0]
        self.assertEqual((bundle["scope"], bundle["charged_operations"], bundle["passed"]),
                         ([1, 2, 3], 3, False))
        self.assertNotIn("stage", bundle)
        self.assertNotIn("row count", bundle["reason"])
        self.assertEqual(self.delayed["check_records"][0]["scope"], "terminal_bundle")
        # Nothing is checked before all three stages have run.
        self.assertEqual(kinds(self.delayed)[:4], ["execute", "execute", "execute", "verify"])

    def test_schedule_names(self):
        terminal = rc.run_checked_sync(EXAMPLE, local.execute_stage, self.checker,
                                       schedule="terminal")
        self.assertEqual(terminal, self.delayed)
        with self.assertRaises(ValueError):
            run(EXAMPLE, schedule="eventually")
        with self.assertRaises(ValueError):
            rc.run_checked_sync(EXAMPLE, local.execute_stage, None, schedule="immediate")

    def test_unchecked_baseline(self):
        result = rc.run_checked_sync(SIGN_ERROR, local.execute_stage, schedule="none")
        self.assertEqual((result["status"], result["stop_reason"]), ("returned", "unchecked"))
        self.assertEqual(result["returned"], SIGN_WRONG)
        self.assertEqual(result["operations"], 3)
        self.assertEqual(result["accounting"]["elementary_checks"], 0)


class RootStaysUnchanged(unittest.TestCase):
    def test_root_is_unchanged_in_every_configuration(self):
        for name, root in ROOTS.items():
            before = deepcopy(root)
            for kind in ("weak", "spot"):
                for schedule in ("immediate", "delayed", "none"):
                    run(root, kind, schedule)
                    self.assertEqual(root, before, (name, kind, schedule))

    def test_an_executor_that_mutates_its_arguments_changes_nothing(self):
        handles = []

        def vandal(stage, received, root, implementation):
            output = ref.execute(stage, received, root, implementation)
            for earlier in handles:  # tamper with outputs handed over earlier
                if isinstance(earlier, list):
                    earlier.clear()
                else:
                    earlier["totals"].clear()
            handles.append(output)
            received.clear()
            root["invoices"].clear()
            root["customers"].clear()
            return output

        before = deepcopy(EXAMPLE)
        for schedule in ("immediate", "delayed"):
            damaged = run(EXAMPLE, "spot", schedule, execute=vandal)
            self.assertEqual(EXAMPLE, before)
            self.assertEqual(damaged, run(EXAMPLE, "spot", schedule))
            self.assertEqual(damaged["returned"], EXPECTED["final"])


class BudgetAndAccounting(unittest.TestCase):
    def test_the_ledger_adds_up_and_nothing_is_refunded(self):
        for name, root in ROOTS.items():
            for kind in ("weak", "spot"):
                for schedule in ("immediate", "delayed"):
                    result = run(root, kind, schedule)
                    accounting, events = result["accounting"], result["events"]
                    label = (name, kind, schedule)
                    self.assertEqual(result["operations"],
                                     sum(e["charged_operations"] for e in events), label)
                    self.assertEqual(result["operations"], accounting["operations"], label)
                    self.assertEqual(result["operations"],
                                     accounting["executions"] + accounting["elementary_checks"]
                                     + accounting["restores"], label)
                    spent = 0
                    for event in events:  # the running total only ever grows
                        spent += event["charged_operations"]
                        self.assertEqual(event["spent_operations"], spent, label)
                    self.assertEqual(accounting["inspected_rows"],
                                     sum(r["inspected_rows"] for r in result["check_records"]))
                    self.assertLessEqual(accounting["restores"], 1, label)

    def test_inspected_rows_of_the_example_by_hand(self):
        # Rows read per check: P stage 1 = 3+3, P stage 2 = 3+1 (rejected),
        # P stage 3 = 1+1, H stages = 3+3, 3+3, 3+2.
        self.assertEqual(run(EXAMPLE, "weak", "immediate")["accounting"]["inspected_rows"],
                         6 + 4 + 6 + 6 + 5)
        self.assertEqual(run(EXAMPLE, "weak", "delayed")["accounting"]["inspected_rows"],
                         6 + 4 + 2 + 6 + 6 + 5)
        self.assertEqual(run(EXAMPLE, "weak")["accounting"]["audited_source_rows"], 0)
        self.assertEqual(run(EXAMPLE, "spot")["accounting"]["audited_source_rows"], 5)

    def test_the_budget_is_a_hard_bound(self):
        needed = {"immediate": 11, "delayed": 13}
        for schedule, enough in needed.items():
            for bound in range(0, 15):
                executor = CountingExecutor()
                result = run(EXAMPLE, "weak", schedule, execute=executor, max_operations=bound)
                self.assertLessEqual(result["operations"], bound)
                self.assertEqual(result["accounting"]["executions"], len(executor.calls))
                if bound < enough:
                    self.assertEqual(result["status"], "abstained", (schedule, bound))
                    self.assertEqual(result["stop_reason"], "budget_exhausted")
                    self.assertIsNone(result["returned"])
                else:
                    self.assertEqual(result["status"], "returned", (schedule, bound))
                    self.assertEqual(result["operations"], enough)

    def test_an_unaffordable_action_is_refused_before_it_runs(self):
        executor = CountingExecutor()
        result = run(EXAMPLE, "weak", "immediate", execute=executor, max_operations=2)
        self.assertEqual(executor.calls, [(1, "P")])  # stage 2 was never started
        self.assertEqual(result["operations"], 2)
        # A delayed bundle costs three: with 12 it cannot be paid for, and the
        # ten operations already spent stay spent.
        late = run(EXAMPLE, "weak", "delayed", max_operations=12)
        self.assertEqual((late["status"], late["operations"]), ("abstained", 10))
        self.assertIn("costs 3", late["events"][-1]["reason"])
        for bad in (-1, 2.5, "13", None):
            with self.assertRaises(ValueError):
                run(EXAMPLE, max_operations=bad)


class MalformedOutputAndOperationalErrors(unittest.TestCase):
    def test_malformed_output_is_rejected_then_recovered(self):
        executor = CountingExecutor(
            lambda stage, implementation: {"output": "not a table"}
            if (stage, implementation) == (1, "P") else None)
        result = run(EXAMPLE, "weak", "immediate", execute=executor)
        check = verify_events(result)[0]
        self.assertFalse(check["passed"])
        self.assertTrue(check["reason"].startswith("malformed candidate"))
        self.assertEqual(result["accounting"]["restores"], 1)
        self.assertEqual((result["status"], result["returned"]), ("returned", EXPECTED["final"]))

    def test_malformed_output_from_both_implementations_abstains(self):
        for schedule in ("immediate", "delayed"):
            executor = CountingExecutor(lambda stage, implementation: {"output": [{"oops": 1}]})
            result = run(EXAMPLE, "weak", schedule, execute=executor)
            self.assertEqual((result["status"], result["returned"]), ("abstained", None))
            self.assertEqual(result["stop_reason"], "check_rejected")
            self.assertEqual(result["accounting"]["restores"], 1)

    def test_executor_error_is_recorded_charged_and_recovered(self):
        executor = CountingExecutor(
            lambda stage, implementation: rc.ExecutorError("provider timeout")
            if (stage, implementation) == (2, "P") else None)
        for schedule in ("immediate", "delayed"):
            result = run(EXAMPLE, "weak", schedule, execute=executor)
            failed = [e for e in result["events"] if "error" in e]
            self.assertEqual(len(failed), 1)
            self.assertEqual((failed[0]["event"], failed[0]["stage"], failed[0]["charged_operations"]),
                             ("execute", 2, 1))
            self.assertEqual(failed[0]["error"], "ExecutorError: provider timeout")
            restore = next(e for e in result["events"] if e["event"] == "restore_root")
            self.assertEqual(restore["cause"], "executor_error")
            accounting = result["accounting"]
            self.assertEqual((accounting["executions"], accounting["failed_executions"]), (5, 1))
            self.assertEqual(len(result["artifacts"]), 4)  # no artifact for the failure
            self.assertEqual((result["status"], result["returned"]),
                             ("returned", EXPECTED["final"]))
            self.assertEqual(result["operations"],
                             sum(e["charged_operations"] for e in result["events"]))

    def test_executor_error_during_recovery_abstains(self):
        executor = CountingExecutor(lambda stage, implementation: KeyError("amount"))
        result = run(EXAMPLE, "weak", "immediate", execute=executor)
        self.assertEqual((result["status"], result["stop_reason"]),
                         ("abstained", "executor_error"))
        self.assertEqual(executor.calls, [(1, "P"), (1, "H")])
        self.assertEqual(result["operations"], 3)  # 2 failed executions + 1 restore
        self.assertEqual(result["artifacts"], [])

    def test_delayed_run_survives_a_malformed_upstream_artifact(self):
        # Nothing checks stage 1 before stage 2 runs, so the local stage-2
        # executor crashes on the malformed rows. That is an operational error.
        executor = CountingExecutor(
            lambda stage, implementation: {"output": [None, None, None]}
            if (stage, implementation) == (1, "P") else None)
        result = run(EXAMPLE, "weak", "delayed", execute=executor)
        failed = [e for e in result["events"] if "error" in e]
        self.assertEqual([(e["stage"], e["implementation"]) for e in failed], [(2, "P")])
        self.assertEqual((result["status"], result["returned"]), ("returned", EXPECTED["final"]))

    def test_sync_and_async_executors_are_both_accepted(self):
        sync_result = run(EXAMPLE, execute=ref.execute)
        async_result = asyncio.run(rc.run_checked(EXAMPLE, local.execute_stage,
                                                  checks.make_checker("weak")))
        self.assertEqual(sync_result, async_result)

    def test_a_broken_checker_is_a_rejection_never_a_pass(self):
        def crashes(stage, received, candidate, root):
            raise RuntimeError("checker bug")

        def vague(stage, received, candidate, root):
            return {"passed": "yes"}

        for checker in (crashes, vague, lambda *args: None):
            result = rc.run_checked_sync(CLEAN, local.execute_stage, checker)
            self.assertEqual((result["status"], result["returned"]), ("abstained", None))
            self.assertIn("checker failed", verify_events(result)[0]["reason"])
            self.assertEqual(result["accounting"]["restores"], 1)

    def test_invalid_root_is_refused_before_any_work(self):
        executor = CountingExecutor()
        for bad in (None, [], {}, {"invoices": []}, {"invoices": "r1", "customers": []}):
            with self.assertRaises(ValueError):
                run(bad, execute=executor)
        self.assertEqual(executor.calls, [])


class SavedDemo(unittest.TestCase):
    """The saved trace and demo output are what the code produces today."""

    def test_saved_trace_matches_a_fresh_run(self):
        import demo_trace
        saved = json.loads(demo_trace.TRACE_FILE.read_text())
        self.assertEqual(saved, json.loads(json.dumps(demo_trace.build_trace())))
        self.assertEqual(saved["input"], EXAMPLE)
        self.assertEqual(saved["returned"], EXPECTED["final"])
        self.assertEqual([e["event"] for e in saved["events"]].count("restore_root"), 1)

    def test_saved_demo_output_matches_a_fresh_run(self):
        import contextlib
        import io
        import demo_trace
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            demo_trace.walk_through()
        saved = (COMPONENT / "traces" / "demo_output.txt").read_text()
        self.assertTrue(saved.startswith(printed.getvalue()))
        for phrase in ("OFFLINE CHECK WRONG", "RESTORE the original input",
                       "ABSTAINED", "DELAYED minus IMMEDIATE: +1 stage execution"):
            self.assertIn(phrase, saved)


class InformationBoundary(unittest.TestCase):
    """Runtime modules must not reach the evaluator or the expected answers."""

    FORBIDDEN = {"audit", "reference_stage", "reference_cents", "open", "exec", "eval",
                 "__import__"}

    def test_runtime_modules_have_no_evaluator_or_file_access(self):
        allowed = {"checks.py": set(), "run_checked.py": {"asyncio", "inspect", "copy"}}
        for filename, allowed_imports in allowed.items():
            tree = ast.parse((COMPONENT / filename).read_text())
            imported, names = set(), set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    imported.add(node.module)
                elif isinstance(node, ast.Name):
                    names.add(node.id)
                elif isinstance(node, ast.Attribute):
                    names.add(node.attr)
            self.assertEqual(imported, allowed_imports, filename)
            self.assertEqual(names & self.FORBIDDEN, set(), filename)

    def test_runs_with_the_evaluator_and_file_access_disabled(self):
        def forbidden(*args, **kwargs):
            raise AssertionError("runtime reached the evaluator or the file system")

        with mock.patch.object(ref, "reference_stage", forbidden), \
                mock.patch.object(ref, "reference_cents", forbidden), \
                mock.patch.object(ref, "audit", forbidden), \
                mock.patch.object(builtins, "open", forbidden):
            for root in ROOTS.values():
                for kind in ("weak", "spot"):
                    for schedule in ("immediate", "delayed"):
                        self.assertIn(run(root, kind, schedule)["status"],
                                      ("returned", "abstained"))


if __name__ == "__main__":
    unittest.main()
