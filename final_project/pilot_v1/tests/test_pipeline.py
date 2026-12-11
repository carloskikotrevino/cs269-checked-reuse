"""End-to-end checks with real code execution in worker sandboxes. No hosted inference."""
import ast
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from realpilot import collector, grader, records, sandbox  # noqa: E402
from realpilot.collector import ACTIONS, Collector, repair_request, seal_dataset  # noqa: E402
from realpilot.store import digest, jsonl_read, read_blob  # noqa: E402
from paired.analysis import run as paired_run  # noqa: E402

NEEDS_SANDBOX = unittest.skipUnless(helpers.BACKEND["usable"], "bubblewrap sandbox not available on this host")


@NEEDS_SANDBOX
class SandboxTests(unittest.TestCase):
    def test_worker_cannot_reach_private_marker_sibling_network_or_environment(self):
        with TemporaryDirectory() as tmp:
            marker = Path(tmp) / "PRIVATE_MARKER.txt"
            marker.write_text("grader-only")
            os.chmod(tmp, 0o755)
            os.chmod(marker, 0o644)
            request = {"role": "probe", "paths": [str(marker), str(Path.home() / ".profile"), "/var/run/docker.sock",
                                                  "/proc/1/environ"],
                       "list": ["/", "/task", str(Path(tmp)), str(helpers.PILOT)], "connect": [["1.1.1.1", 53]],
                       "resolve": ["github.com"], "write": ["/task/x", "/opt/worker/inside/x", "/work/ok"]}
            with patch.dict(os.environ, {"KIKO_SENTINEL": "do_not_inherit"}):
                reply, receipt = sandbox.run_worker(request, wall_seconds=30, backend=helpers.BACKEND)
        self.assertIsNone(receipt["failure"])
        self.assertTrue(reply["readable"][str(marker)].startswith("DENIED"))
        self.assertTrue(reply["readable"]["/var/run/docker.sock"].startswith("DENIED"))
        self.assertNotIn("do_not_inherit", reply["readable"]["/proc/1/environ"])
        self.assertNotIn("KIKO_SENTINEL", reply["environment"])
        self.assertTrue(str(reply["listings"][str(helpers.PILOT)]).startswith("DENIED"))
        self.assertEqual(reply["listings"]["/task"], ["request.json"])
        self.assertTrue(all(v.startswith("BLOCKED") for v in reply["network"].values()))
        self.assertEqual({k: v.split(":")[0] for k, v in reply["writable"].items()},
                         {"/task/x": "DENIED", "/opt/worker/inside/x": "DENIED", "/work/ok": "WRITTEN"})
        self.assertNotEqual(reply["uid"], os.getuid() if os.getuid() else -1)

    def test_bounded_execution_of_a_non_terminating_candidate(self):
        task = {"task_id": "t", "issue": "", "target_file": "src/loop.py", "entry": "loop", "comparator": "normalized_equality"}
        request = {"role": "public_test", "task": task, "per_case_seconds": 0.2,
                   "files": {"src/loop.py": "def loop(n):\n    while n:\n        pass\n    return 0\n"},
                   "cases": [{"id": "a", "input": [0], "expected": 0}, {"id": "b", "input": [1], "expected": 0}]}
        reply, receipt = sandbox.run_worker(request, wall_seconds=20, backend=helpers.BACKEND)
        self.assertEqual([r["status"] for r in reply["results"]], ["pass", "timeout"])
        self.assertFalse(reply["passed"])
        self.assertLess(receipt["wall_seconds"], 5)
        slow = dict(request, per_case_seconds=30)
        reply, receipt = sandbox.run_worker(slow, wall_seconds=1, backend=helpers.BACKEND)
        self.assertIsNone(reply)
        self.assertEqual(receipt["failure"], "timeout")


@NEEDS_SANDBOX
class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.private = root / "grader_only"
        cls.bundles = helpers.bundles(cls.private)
        cls.config = helpers.config()
        cls.data = root / "run"
        cls.data.mkdir()
        (cls.data / "run_config.json").write_text(json.dumps({"config": cls.config}))
        worker = Collector(cls.data, cls.config, helpers.BACKEND)
        cls.results = [worker.trial(bundle, index, draw)
                       for index, bundle in enumerate(cls.bundles.values()) for draw in range(2)]
        seal_dataset(cls.data, cls.results, {"synthetic": False, "trial_count": len(cls.results), "provider_calls": 0})
        cls.sealed = (cls.data / "public_seal.jsonl").read_bytes()
        grader.grade(cls.data, cls.private, cls.config["per_case_seconds"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_complete_grid_validates_and_scores_with_the_paired_analysis(self):
        counts = records.validate(self.data)
        self.assertEqual((counts["trials"], counts["branches"], counts["grades"]), (4, 24, 24))
        self.assertEqual((self.data / "public_seal.jsonl").read_bytes(), self.sealed)
        with TemporaryDirectory() as out:
            summary = paired_run(self.data, Path(out) / "analysis", replicates=50)
            self.assertEqual((summary["unique_trials"], summary["policy_evaluations"], summary["synthetic"]), (4, 36, False))
            self.assertTrue((Path(out) / "analysis/feedback.csv").is_file())

    def test_both_routes_and_real_grades(self):
        trials = {t["trial_id"]: t for t in jsonl_read(self.data, "trials.jsonl")}
        self.assertEqual({t["initial_origin"] for t in trials.values() if "subtract_all" in t["task_id"]}, {"fallback"})
        grades = {(g["trial_id"], g["action"]): g for g in jsonl_read(self.data, "private/grades.jsonl")}
        for trial in trials.values():
            if "subtract_all" in trial["task_id"]:      # only the augmented-assignment edit passes the visible case
                self.assertIs(grades[trial["trial_id"], "deliver"]["correctness"], True)
            self.assertIsNone(grades[trial["trial_id"], "abstain"]["correctness"])
            self.assertEqual(grades[trial["trial_id"], "abstain"]["evaluation_status"], "not_applicable")
            self.assertLessEqual(trial["initial_cost"]["units"], trial["limits"]["initial"])

    def test_blind_input_is_public_and_independent_of_the_diagnostic(self):
        trials = jsonl_read(self.data, "trials.jsonl")
        signals = {d["trial_id"]: d for d in jsonl_read(self.data, "diagnostics.jsonl")}
        branches = {(b["trial_id"], b["action"]): b for b in jsonl_read(self.data, "branches.jsonl")}
        for trial in trials:
            state = read_blob(self.data, "states", trial["initial_state_hash"])
            blind, guided = branches[trial["trial_id"], "blind"], branches[trial["trial_id"], "guided"]
            request = repair_request(self.config, state, blind["repair_seed"])
            self.assertEqual(blind["worker_receipt"]["request_sha256"], digest(request))
            self.assertNotIn("diagnostic", blind["worker_receipt"]["input_fields"])
            self.assertIn("diagnostic", guided["worker_receipt"]["input_fields"])
            # Changing the diagnostic artifact changes the guided input and leaves the blind input alone.
            changed = dict(signals[trial["trial_id"]]["diagnostic_output"], category="tampered")
            self.assertEqual(digest(repair_request(self.config, state, blind["repair_seed"])), blind["worker_receipt"]["request_sha256"])
            self.assertNotEqual(digest(repair_request(self.config, state, guided["repair_seed"], changed)),
                                guided["worker_receipt"]["request_sha256"])
            stages = [e["stage"] for e in trial["events"]]
            self.assertLess(stages.index("blind"), stages.index("diagnostic"))
            for key in ("repair_seed", "repair_model", "tool_permissions", "reserved_units", "start_state_hash"):
                self.assertEqual(blind[key], guided[key])

    def test_matching_rules_and_tampering_are_rejected(self):
        worker = Collector(self.data, self.config, helpers.BACKEND)
        first, second = self.results[0], self.results[2]
        bundle = self.bundles[first["trial"]["task_id"]]
        with self.assertRaises(ValueError):
            worker.branch(bundle, first["trial"], "blind", first["diagnostic"])
        with self.assertRaises(ValueError):
            worker.branch(bundle, first["trial"], "guided", second["diagnostic"])
        with self.assertRaises(ValueError):
            worker.branch(bundle, first["trial"], "guided")
        with TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copy"
            shutil.copytree(self.data, copy)
            rows = jsonl_read(copy, "branches.jsonl")
            rows[1]["diagnostic_supplied"] = True
            (copy / "branches.jsonl").write_text("".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows))
            with self.assertRaises(ValueError):
                records.validate(copy)
            with self.assertRaises(ValueError):
                grader.check_seal(copy)
        with TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copy"
            shutil.copytree(self.data, copy)
            rows = jsonl_read(copy, "private/grades.jsonl")
            rows[0]["correctness"] = None
            (copy / "private/grades.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            with self.assertRaises(ValueError):
                records.validate(copy)

    def test_restoration_reproduces_checkpoint_bytes_and_artifacts(self):
        with TemporaryDirectory() as tmp:
            again = Path(tmp) / "again"
            again.mkdir()
            worker = Collector(again, self.config, helpers.BACKEND)
            bundle = next(iter(self.bundles.values()))
            repeat = worker.trial(bundle, 0, 0)
            original = self.results[0]
            for key in ("root_state_hash", "initial_state_hash", "initial_candidate_id"):
                self.assertEqual(repeat["trial"][key], original["trial"][key])
            self.assertEqual([b["candidate_id"] for b in repeat["branches"]], [b["candidate_id"] for b in original["branches"]])
            self.assertEqual(repeat["diagnostic"]["diagnostic_output"], original["diagnostic"]["diagnostic_output"])

    def test_path_budget_paid_failures_and_invalid_output(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tight = helpers.config(budget_units=8.2)
            worker = Collector(folder, tight, helpers.BACKEND)
            bundle = self.bundles["toy__subtract_all"]
            trial = worker.initial(bundle, 1, 0)
            signal = worker.diagnose(bundle, trial)
            # Admission compares fees already paid plus the next stage's declared upper limit with the budget.
            for action in ("restart", "larger_initial"):
                record = worker.branch(bundle, trial, action)
                self.assertEqual((record["execution_status"], record["action_cost"]["units"]), ("budget_exhausted", 0))
            self.assertEqual(worker.branch(bundle, trial, "guided", signal)["execution_status"], "completed")
            with self.assertRaises(ValueError):
                Collector(folder, helpers.config(budget_units=8.0), helpers.BACKEND).initial(bundle, 1, 0)
            roomy = Collector(folder, helpers.config(), helpers.BACKEND)
            trial = roomy.initial(bundle, 1, 0)
            lost = (None, {"failure": "timeout", "request_sha256": "0" * 64, "cpu_seconds": 0.0})
            with patch.object(collector, "run_worker", return_value=lost):
                record = roomy.branch(bundle, trial, "blind")
                self.assertEqual((record["execution_status"], record["action_cost"]["units"]), ("timeout", 4.0))
                failed = roomy.diagnose(bundle, trial)
                self.assertEqual((failed["execution_status"], failed["diagnostic_output"], failed["diagnostic_cost"]["units"]),
                                 ("timeout", None, trial["limits"]["diagnostic"]))
            self.assertEqual(roomy.branch(bundle, trial, "guided", failed)["reason"], "diagnostic_unavailable")
            garbage = ({"patch": "--- a/ISSUE.md\n+++ b/ISSUE.md\n@@ -1 +1 @@\n-x\n+y\n", "usage": {"candidate_evaluations": 3}},
                       {"failure": None, "request_sha256": "0" * 64, "cpu_seconds": 0.0})
            with patch.object(collector, "run_worker", return_value=garbage):
                record = roomy.branch(bundle, trial, "blind")
                self.assertEqual(record["execution_status"], "invalid_output")
                self.assertTrue(read_blob(folder, "candidates", record["candidate_id"])["malformed"])

    def test_collection_code_holds_no_grading_path(self):
        banned = {"grader", "quixbugs", "private", "grades", "reference"}
        for module in (collector, sandbox):
            tree = ast.parse(Path(module.__file__).read_text())
            imported = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            imported |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
            self.assertFalse({name.split(".")[-1] for name in imported} & banned)
        for path in sorted(sandbox.INSIDE.glob("*.py")):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertGreaterEqual(node.level, 0)
                    self.assertNotIn("realpilot", node.module or "")
                    self.assertNotIn("paired", node.module or "")
        self.assertFalse((self.data / "private").exists() and not (self.data / "public_seal.jsonl").exists())
        self.assertEqual(len(ACTIONS), 6)


if __name__ == "__main__":
    unittest.main()
