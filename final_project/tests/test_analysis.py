import csv
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from paired.analysis import contrast, frontiers, run, table, task_mean  # noqa: E402
from paired.strategies import choose  # noqa: E402

DATA = ROOT / "examples/synthetic"


class ReplayTests(unittest.TestCase):
    def test_action_admission_uses_only_history_and_reservations(self):
        trial = {
            "budget": {"units": 6},
            "execution_status": "completed",
            "initial_cost": {"units": 2},
            "limits": {
                "initial": 4,
                "diagnostic": 2,
                "blind": 3,
                "guided": 3,
                "deliver": 0,
                "larger_initial": 8,
            },
            "public_observations": {"final_public_test_passed": True},
        }

        def finding():
            return {
                "execution_status": "completed",
                "diagnostic_cost": {"units": 2},
                "diagnostic_output": {
                    "executable_failure": True,
                    "suggested_scope": "repair",
                },
            }

        def withheld():
            self.fail("The policy observed a diagnostic it never purchased")

        self.assertEqual(
            choose("solve_test_escalate", trial, withheld).action, "deliver"
        )
        result = choose("informed_blind", trial, finding)
        self.assertEqual(
            (result.status, result.stopped_at), ("budget_exhausted", "blind")
        )
        self.assertEqual(sum(v["units"] for _, v in result.costs), 4)
        self.assertEqual(choose("larger_initial", trial, withheld).costs, ())

    def test_matched_repairs_change_only_feedback(self):
        trials = table(DATA / "trials.jsonl", ("trial_id",))
        signals = table(DATA / "diagnostics.jsonl", ("trial_id",))
        for k, trial in trials.items():
            blind = choose("informed_blind", trial, lambda: signals[k])
            guided = choose("informed_guided", trial, lambda: signals[k])
            self.assertEqual(blind.costs, guided.costs)
            self.assertEqual(blind.acquired_diagnostic, guided.acquired_diagnostic)
            self.assertEqual(
                guided.action, "guided" if blind.action == "blind" else blind.action
            )

    def test_equal_task_weight_and_shared_missing_grade(self):
        rows = [
            {"repository_id": "a", "task_id": "x", "trial_id": "1", "delta": 0},
            {"repository_id": "a", "task_id": "x", "trial_id": "2", "delta": 0},
            {"repository_id": "b", "task_id": "y", "trial_id": "3", "delta": 6},
        ]
        self.assertEqual(task_mean(rows, "delta"), 3)
        left = [
            dict(
                r,
                policy="a",
                action="deliver",
                stopped_at=None,
                utility_lower=-101,
                utility_upper=99,
                units=1,
            )
            for r in rows
        ]
        right = [
            dict(r, policy="b", units=3, utility_lower=-103, utility_upper=97)
            for r in left
        ]
        paired = contrast(left, right, 1, 50)
        self.assertEqual(paired["paired_delta_utility"], 2)
        self.assertEqual(
            (paired["repo_bootstrap_low"], paired["repo_bootstrap_high"]), (2, 2)
        )

    def test_partial_frontier(self):
        def row(p, c, lo, hi):
            return dict(
                policy=p,
                task_weighted_mean_units=c,
                task_weighted_correct_rate_lower=lo,
                task_weighted_correct_rate_upper=hi,
            )

        arr = frontiers(
            [
                row("a", 1, 0.2, 0.6),
                row("b", 1, 0.4, 0.4),
                row("c", 3, 0.1, 0.1),
                row("d", 8, 1, 1),
            ]
        )
        self.assertEqual(
            [p["pareto_status"] for p in arr],
            ["unresolved", "unresolved", "dominated", "efficient"],
        )

    def test_complete_fixture_analysis_and_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            summary = run(DATA, out, replicates=30)
            self.assertTrue(summary["synthetic"])
            self.assertEqual(
                (
                    summary["unique_trials"],
                    summary["unique_tasks"],
                    summary["unique_repositories"],
                    summary["policy_evaluations"],
                ),
                (24, 12, 4, 216),
            )
            self.assertEqual(
                summary["all_collected_solver_and_diagnostic_cost"]["calls"], 0
            )
            with (out / "policy_trials.csv").open() as f:
                paths = list(csv.DictReader(f))
            self.assertTrue(
                all(float(r["units"]) <= float(r["budget_units"]) for r in paths)
            )
            self.assertTrue(
                all(
                    r["initial_units"] == "0"
                    for r in paths
                    if r["policy"] == "larger_initial"
                )
            )
            with (out / "feedback.csv").open() as f:
                all_rows = next(csv.DictReader(f))
            self.assertEqual(int(all_rows["trials"]), 21)
            self.assertEqual(int(all_rows["blind_wrong_guided_right"]), 2)
            with (out / "policy_summary.csv").open() as f:
                p = next(
                    r for r in csv.DictReader(f) if r["policy"] == "larger_initial"
                )
            self.assertEqual(int(p["ungraded_delivery"]), 1)
            self.assertEqual(p["task_weighted_mean_utility"], "")
            self.assertGreater(
                float(p["task_weighted_utility_upper"]),
                float(p["task_weighted_utility_lower"]),
            )


if __name__ == "__main__":
    unittest.main()
