"""Checks that need no sandbox: patches, mutation operators, ledger, benchmark projection."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
from realpilot import ledger, swebench_live  # noqa: E402
from realpilot.inside.mutate import enumerate_mutants  # noqa: E402
from realpilot.inside.textpatch import PatchError, apply_patch, make_patch  # noqa: E402
from realpilot.store import REPO  # noqa: E402


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.files = {"src/a.py": "one\ntwo\nthree\nfour\n", "ISSUE.md": "text\n"}

    def test_round_trip_and_empty_patch(self):
        new = dict(self.files, **{"src/a.py": "one\n2\nthree\nfour\nfive\n"})
        patch = make_patch(self.files, new)
        self.assertEqual(apply_patch(self.files, patch), new)
        self.assertEqual(make_patch(self.files, self.files), "")
        self.assertEqual(apply_patch(self.files, ""), self.files)

    def test_strict_rejections(self):
        patch = make_patch(self.files, dict(self.files, **{"src/a.py": "one\n2\nthree\nfour\n"}))
        with self.assertRaises(PatchError):  # context no longer matches
            apply_patch(dict(self.files, **{"src/a.py": "one\nTWO\nthree\nfour\n"}), patch)
        with self.assertRaises(PatchError):  # outside the editable scope
            apply_patch(self.files, patch, editable={"ISSUE.md"})
        for bad in ("--- a/../x\n+++ b/../x\n@@ -1 +1 @@\n-a\n+b\n", "--- a/src/b.py\n+++ b/src/b.py\n@@ -1 +1 @@\n-a\n+b\n",
                    patch[:-6], "not a patch\n", None):
            with self.assertRaises(PatchError):
                apply_patch(self.files, bad)


class MutationTests(unittest.TestCase):
    def test_operator_sets_are_deterministic_and_nested(self):
        narrow = enumerate_mutants(helpers.COUNT_BELOW, "S1")
        broad = enumerate_mutants(helpers.COUNT_BELOW, "S2")
        self.assertEqual(narrow, enumerate_mutants(helpers.COUNT_BELOW, "S1"))
        self.assertLess({m["source"] for m in narrow}, {m["source"] for m in broad})
        self.assertIn(helpers.COUNT_BELOW.replace("<=", "<"), {m["source"] for m in narrow})
        for mutant in broad:
            compile(mutant["source"], "<mutant>", "exec")
            self.assertNotEqual(mutant["source"], helpers.COUNT_BELOW)
        self.assertEqual(len({m["source"] for m in broad}), len(broad))

    def test_broad_only_edits(self):
        fix = helpers.SUBTRACT_ALL.replace("+=", "-=")
        self.assertNotIn(fix, {m["source"] for m in enumerate_mutants(helpers.SUBTRACT_ALL, "S1")})
        self.assertIn(fix, {m["source"] for m in enumerate_mutants(helpers.SUBTRACT_ALL, "S2")})
        swapped = {m["source"] for m in enumerate_mutants("def f(a, b):\n    return g(a % b, b)\n", "S2")}
        self.assertIn("def f(a, b):\n    return g(b, a % b)\n", swapped)
        with self.assertRaises(ValueError):
            enumerate_mutants(helpers.COUNT_BELOW, "S9")


class LedgerTests(unittest.TestCase):
    def authorization(self, **changes):
        base = {"enabled": True, "authorization_id": "test-1", "backend": "fake", "model_id": "fake-model",
                "max_total_requests": 3, "max_total_usd": 0.95, "max_input_tokens_per_request": 1000,
                "max_output_tokens_per_request": 1000, "usd_per_million_input_tokens": 100.0,
                "usd_per_million_output_tokens": 300.0, "inflight_margin_usd": 0.1, "rate_source": "unit test",
                "rate_checked_on": "2026-12-10"}
        base.update(changes)
        return base

    def test_shipped_configuration_spends_nothing(self):
        shipped = json.loads((helpers.PILOT / "configs/provider.disabled.json").read_text())
        with TemporaryDirectory() as tmp:
            book = ledger.SpendLedger(Path(tmp) / "ledger.jsonl", shipped)
            with self.assertRaises(ledger.Refused):
                ledger.Broker(book, transport=lambda payload: self.fail("transport must not run")).call("r1", {}, 10, 10)
            self.assertEqual(book.events, [])
            with self.assertRaises(ValueError):
                ledger.cost_envelope(shipped, trials=5, calls_per_workflow=10)

    def test_reservations_caps_and_unreported_usage(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            book = ledger.SpendLedger(path, self.authorization())
            broker = ledger.Broker(book, transport=lambda payload: {"usage": {"input_tokens": 500, "output_tokens": 100}})
            broker.call("r1", {}, 1000, 1000)                      # reserves 0.40, settles 0.08
            self.assertAlmostEqual(book.totals()["completed_usd"], 0.08)

            def lost(payload):
                raise TimeoutError()
            with self.assertRaises(TimeoutError):
                ledger.Broker(book, transport=lost).call("r2", {}, 1000, 1000)
            totals = book.totals()                                 # the 0.40 reservation stays outstanding
            self.assertEqual((totals["unreported"], round(totals["outstanding_reserved_usd"], 2)), (1, 0.40))
            with self.assertRaises(ledger.Refused):                # 0.08 + 0.40 + 0.40 > 0.95 - 0.10
                book.reserve("r3", 1000, 1000)
            with self.assertRaises(ledger.Refused):
                book.reserve("r1", 10, 10)                         # duplicate request ID
            with self.assertRaises(ledger.Refused):
                book.reserve("r4", 2000, 10)                       # per-request cap
            reopened = ledger.SpendLedger(path, self.authorization())
            self.assertEqual(reopened.totals(), totals)            # durable across a restart
            envelope = ledger.cost_envelope(self.authorization(), trials=5, calls_per_workflow=10)
            self.assertEqual(envelope["calls_upper"], 350)
            self.assertAlmostEqual(envelope["usd_upper"], 140.0)


class BenchmarkIntakeTests(unittest.TestCase):
    def row(self, name, text, repo="acme/widgets"):
        return {"instance_id": name, "repo": repo, "base_commit": "a" * 40, "problem_statement": text,
                "patch": "SECRET GOLD", "test_patch": "SECRET TESTS", "FAIL_TO_PASS": ["t::x"], "PASS_TO_PASS": ["t::y"],
                "hints_text": "SECRET HINT"}

    def test_projection_is_public_only_and_screens_security(self):
        image = "sha256:" + "b" * 64
        good = swebench_live.project(self.row("acme__widgets-1", "Sorting drops the last element."), image, ["t::y"])
        self.assertEqual(set(good), {"task_id", "repository_id", "base_commit", "image_digest", "issue_sha256",
                                     "public_tests_sha256", "eligible", "reason"})
        self.assertTrue(good["eligible"])
        self.assertNotIn("SECRET", json.dumps(good))
        for text in ("Fix CVE-2026-1234 in the parser", "XSS in the template renderer", "",
                     "Apply this:\ndiff --git a/x.py b/x.py\n"):
            self.assertFalse(swebench_live.project(self.row("acme__widgets-2", text), image, ["t::y"])["eligible"])
        self.assertFalse(swebench_live.project(self.row("acme__widgets-3", "Units are wrong."), image, [])["eligible"])
        with self.assertRaises(ValueError):
            swebench_live.project(self.row("acme__widgets-4", "Units are wrong."), "latest", ["t::y"])
        self.assertEqual(set(swebench_live.solver_view(self.row("acme__widgets-1", "text"))), {"instance_id", "problem_statement"})

    def test_grade_mapping_keeps_unknown_grades_unknown(self):
        results = {"success_ids": ["a"], "failure_ids": ["b"], "empty_patch_ids": ["c"], "incomplete_ids": ["d"], "error_ids": ["e"]}
        self.assertEqual([swebench_live.map_results(results, k) for k in "abcdef"],
                         [(True, "graded"), (False, "graded"), (False, "graded"), (None, "infrastructure_failure"),
                          (None, "infrastructure_failure"), (None, "infrastructure_failure")])

    @unittest.skipUnless((REPO / "scripts/freeze_pilot.py").is_file() and (REPO / "configs/pilot_plan.json").is_file(),
                         "original freezer not present in this checkout")
    def test_projection_feeds_the_original_freezer(self):
        sys.path.insert(0, str(REPO / "scripts"))
        import freeze_pilot
        image = "sha256:" + "c" * 64
        rows = [swebench_live.project(self.row("r%d__p-%d" % (i % 3, i), "Formatting bug %d" % i, "r%d/p" % (i % 3)), image, ["t"])
                for i in range(9)]
        rows.append(swebench_live.project(self.row("r9__p-9", "Fix the XSS vulnerability", "r9/p"), image, ["t"]))
        with TemporaryDirectory() as tmp:
            public, reserved = Path(tmp) / "public.jsonl", Path(tmp) / "reserved.json"
            public.write_text("".join(json.dumps(r) + "\n" for r in rows))
            reserved.write_text(json.dumps({"repository_ids": ["r2/p"], "task_ids": []}))
            frozen = freeze_pilot.freeze(public, reserved)
        self.assertEqual(len(frozen["tasks"]), 5)
        self.assertEqual({t["repository_id"] for t in frozen["tasks"]}, {"r0/p", "r1/p"})


if __name__ == "__main__":
    unittest.main()
