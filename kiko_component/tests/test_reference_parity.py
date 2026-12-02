"""Comparison with the unchanged reference diagnostic.

Where semantics are preserved, the extracted modules must reproduce the
reference exactly: check decisions, policy traces and the recorded summary.
The reference evaluator (audit) is used here only to score finished runs.
"""
import asyncio
import csv
import hashlib
import json
import sys
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import checks  # noqa: E402
import local_executor as local  # noqa: E402
import run_checked as rc  # noqa: E402

ref = local.reference
REFERENCE_DIR = local.PACK_ROOT / "reference"

# The fields the reference's run_policy writes for each event kind.
REFERENCE_FIELDS = {
    "execute": ("event", "charged_operations", "spent_operations", "attempt",
                "stage", "implementation"),
    "verify": ("event", "charged_operations", "spent_operations", "attempt",
               "scope", "checker", "passed"),
    "restore_root": ("event", "charged_operations", "spent_operations", "attempt"),
}


def reference_view(events):
    """Our events reduced to the reference's fields (ours only add fields)."""
    return [{key: event[key] for key in REFERENCE_FIELDS[event["event"]]}
            for event in events if event["event"] != "decision"]


async def run_like_reference(root, initial, schedule, kind):
    """The reference's policy expressed with the new wrapper.

    P-first policies recover with H. H-first policies have no recovery.
    """
    return await rc.run_checked(root, local.execute_stage, checks.make_checker(kind),
                                schedule=schedule, initial=initial,
                                fallback="H" if initial == "P" else None)


class CheckDecisions(unittest.TestCase):
    def test_check_decisions_match_the_reference_checkers(self):
        compared = Counter()
        for regime in ref.REGIMES:
            for seed in range(25):
                root = ref.make_task(seed, regime)
                for implementation in ("P", "H"):
                    current = deepcopy(root["invoices"])
                    for stage in rc.STAGES:
                        output = ref.execute(stage, current, root, implementation)
                        args = (stage, current, output, root)
                        weak = checks.check_stage(*args, kind="weak")["passed"]
                        spot = checks.check_stage(*args, kind="spot")["passed"]
                        self.assertEqual(weak, ref.weak_check(*args), (regime, seed, stage))
                        self.assertEqual(spot, ref.spot_check(*args), (regime, seed, stage))
                        compared[(weak, spot)] += 1
                        current = output
        # The comparison is not vacuous: passes and both kinds of rejection occur.
        self.assertGreater(compared[(True, True)], 0)
        self.assertGreater(compared[(True, False)], 0)
        self.assertGreater(compared[(False, False)], 0)
        self.assertEqual(compared[(False, True)], 0)  # spot includes the weak check

    def test_source_parser_agrees_with_both_reference_parsers(self):
        for regime in ref.REGIMES:
            for seed in range(25):
                for row in ref.make_task(seed, regime)["invoices"]:
                    self.assertEqual(checks.spot_cents(row), ref.spot_cents(row))
                    self.assertEqual(checks.spot_cents(row), ref.reference_cents(row))


class PolicyTraces(unittest.TestCase):
    def same_as_reference(self, root, initial, schedule, kind, label):
        want = ref.run_policy(root, initial, schedule, kind)
        got = asyncio.run(run_like_reference(root, initial, schedule, kind))
        self.assertEqual(got["status"], want["status"], label)
        self.assertEqual(got["returned"], want["returned"], label)
        self.assertEqual(got["operations"], want["operations"], label)
        self.assertEqual(got["artifacts"], want["artifacts"], label)
        self.assertEqual(reference_view(got["events"]), want["events"], label)
        self.assertEqual([(c["attempt"], c["scope"], c["passed"]) for c in got["check_records"]],
                         [(c["attempt"], c["scope"], c["passed"]) for c in want["check_records"]],
                         label)
        return got

    def test_the_three_reference_demo_scenarios(self):
        missed = self.same_as_reference(ref.make_task(15, "accounting_refund"),
                                        "P", "immediate", "weak", "demo 1")
        self.assertEqual(missed["returned"]["totals"]["retail"], 196190)  # README: 189880
        root = ref.make_task(10, "padded_key")
        early = self.same_as_reference(root, "P", "immediate", "weak", "demo 2a")
        late = self.same_as_reference(root, "P", "terminal", "weak", "demo 2b")
        self.assertEqual((early["operations"], late["operations"]), (11, 13))
        self.assertEqual(early["returned"], late["returned"])

    def test_every_reference_policy_on_generated_tasks(self):
        for regime in ref.REGIMES:
            for seed in range(12):
                root = ref.make_task(seed, regime)
                for name, initial, schedule, kind in ref.configs():
                    self.same_as_reference(root, initial, schedule, kind,
                                           (regime, seed, name))


class RecordedResults(unittest.TestCase):
    def test_recorded_summary_is_reproduced(self):
        """Re-run all 10 policies on the reference's 64 + 256 tasks."""
        with (REFERENCE_DIR / "summary.csv").open(newline="") as handle:
            recorded = {(row["split"], row["policy"]): row for row in csv.DictReader(handle)}

        async def rerun():
            totals = {}
            for split in ("calibration", "test"):
                per_regime = ref.CONFIG[f"{split}_per_regime"]
                seed_base = ref.CONFIG[f"{split}_seed"]
                for name, initial, schedule, kind in ref.configs():
                    counts = Counter()
                    for k, regime in enumerate(ref.REGIMES):
                        for j in range(per_regime):
                            root = ref.make_task(seed_base + 1000 * k + j, regime)
                            result = await run_like_reference(root, initial, schedule, kind)
                            truth = ref.audit(root, result)  # offline, after the run
                            accounting = result["accounting"]
                            counts.update(
                                tasks=1, correct=int(truth["returned_correct"]),
                                wrong=int(truth["returned_wrong"]),
                                abstained=int(result["status"] == "abstained"),
                                operations=accounting["operations"],
                                executions=accounting["executions"],
                                replay_executions=accounting["replay_executions"],
                                restores=accounting["restores"],
                                elementary_checks=accounting["elementary_checks"])
                    totals[(split, name)] = counts
            return totals

        totals = asyncio.run(rerun())
        self.assertEqual(set(totals), set(recorded))
        self.assertEqual(len(totals), 20)
        for key, counts in totals.items():
            for column, value in recorded[key].items():
                if column not in ("split", "policy"):
                    self.assertEqual(counts[column], int(value), (key, column))


class ReferenceFolder(unittest.TestCase):
    def test_supplied_reference_and_example_files_are_unchanged(self):
        """Every supplied file still has the hash recorded in the pack manifest.

        Extra files are not judged here: Python may add a __pycache__ folder
        when reference/demo.py is run directly.
        """
        manifest_file = local.PACK_ROOT / "MANIFEST_SHA256.json"
        if not manifest_file.is_file():
            self.skipTest("MANIFEST_SHA256.json is not present (it is not in the repository)")
        manifest = json.loads(manifest_file.read_text())
        supplied = [name for name in manifest if name.startswith(("reference/", "examples/"))]
        self.assertEqual(len(supplied), 9)
        for name in supplied:
            data = (local.PACK_ROOT / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), manifest[name]["sha256"], name)


if __name__ == "__main__":
    unittest.main()
