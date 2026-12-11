"""Tests for checks.py: what the two checker options catch, miss and count.

The supplied tiny input and its expected outputs are used here as test
fixtures only. The checker itself never sees the expected outputs.
"""
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import checks  # noqa: E402
import local_executor as local  # noqa: E402

ref = local.reference
EXAMPLE = json.loads((local.PACK_ROOT / "examples" / "input.json").read_text())
EXPECTED = json.loads(
    (local.PACK_ROOT / "examples" / "expected_for_tests_only.json").read_text())

# Correct artifacts for the example input: (stage, received, output).
CORRECT = [(1, EXAMPLE["invoices"], EXPECTED["stage_1"]),
           (2, EXPECTED["stage_1"], EXPECTED["stage_2"]),
           (3, EXPECTED["stage_2"], EXPECTED["final"])]


def fast_stage_1():
    """What the fast handwritten procedure P produces for stage 1."""
    return ref.execute(1, deepcopy(EXAMPLE["invoices"]), EXAMPLE, "P")


class CorrectOutputs(unittest.TestCase):
    def test_correct_outputs_pass_both_checkers(self):
        for kind in checks.CHECKER_KINDS:
            for stage, received, output in CORRECT:
                result = checks.check_stage(stage, received, output, EXAMPLE, kind=kind)
                self.assertTrue(result["passed"], (kind, stage, result["reason"]))
                self.assertFalse(result["malformed"])
                self.assertIn("not a proof of correctness", result["reason"])


class WhatTheChecksMiss(unittest.TestCase):
    def test_weak_check_passes_an_incorrect_output(self):
        wrong = fast_stage_1()
        # P loses the accounting sign of r2 and reads r3's cents as dollars.
        self.assertNotEqual(wrong, EXPECTED["stage_1"])
        self.assertEqual([r["cents"] for r in wrong], [1250, 300, 25000])
        self.assertEqual([r["cents"] for r in EXPECTED["stage_1"]], [1250, -300, 250])
        result = checks.check_stage(1, EXAMPLE["invoices"], wrong, EXAMPLE, kind="weak")
        self.assertTrue(result["passed"])  # schema and row ids look fine

    def test_spot_check_detects_the_error_only_on_a_selected_row(self):
        wrong = fast_stage_1()
        args = (1, EXAMPLE["invoices"], wrong, EXAMPLE)
        # Row 0 (12.50) is right, so auditing row 0 still misses the error.
        self.assertTrue(checks.check_stage(*args, kind="spot", selected_rows=(0,))["passed"])
        sign = checks.check_stage(*args, kind="spot", selected_rows=(1,))
        self.assertFalse(sign["passed"])
        self.assertIn("'r2'", sign["reason"])
        self.assertIn("-300", sign["reason"])
        unit = checks.check_stage(*args, kind="spot", selected_rows=(2,))
        self.assertFalse(unit["passed"])
        self.assertIn("'r3'", unit["reason"])

    def test_weak_check_misses_a_wrong_category_and_a_shifted_total(self):
        wrong_join = deepcopy(EXPECTED["stage_2"])
        wrong_join[0]["category"] = "Wholesale"
        args = (2, EXPECTED["stage_1"], wrong_join, EXAMPLE)
        self.assertTrue(checks.check_stage(*args, kind="weak")["passed"])
        spot = checks.check_stage(*args, kind="spot")
        self.assertFalse(spot["passed"])
        self.assertIn("category", spot["reason"])

        shifted = {"totals": {"Retail": 900, "UNMAPPED": 300}, "row_count": 3}
        args = (3, EXPECTED["stage_2"], shifted, EXAMPLE)  # sum is still 1200
        self.assertTrue(checks.check_stage(*args, kind="weak")["passed"])
        spot = checks.check_stage(*args, kind="spot")
        self.assertFalse(spot["passed"])
        self.assertIn("'Retail'", spot["reason"])


class WeakRejections(unittest.TestCase):
    def reject(self, stage, received, candidate, expected_text):
        result = checks.check_stage(stage, received, candidate, EXAMPLE, kind="weak")
        self.assertFalse(result["passed"])
        self.assertFalse(result["malformed"])
        self.assertIn(expected_text, result["reason"])

    def test_dropped_rows(self):
        dropped = ref.execute(2, deepcopy(EXPECTED["stage_1"]), EXAMPLE, "P")
        self.assertEqual(len(dropped), 1)  # P drops the padded and missing keys
        self.reject(2, EXPECTED["stage_1"], dropped, "row count changed")

    def test_reordered_rows(self):
        self.reject(1, EXAMPLE["invoices"], EXPECTED["stage_1"][::-1], "order changed")

    def test_cents_total_not_conserved(self):
        changed = deepcopy(EXPECTED["stage_2"])
        changed[1]["cents"] = 300
        self.reject(2, EXPECTED["stage_1"], changed, "not conserved")

    def test_aggregate_row_count_and_sum(self):
        self.reject(3, EXPECTED["stage_2"],
                    {"totals": {"Retail": 950, "UNMAPPED": 250}, "row_count": 2},
                    "row_count 2")
        self.reject(3, EXPECTED["stage_2"],
                    {"totals": {"Retail": 950}, "row_count": 3}, "sum to 950")


class InspectionCounts(unittest.TestCase):
    """Counts worked out by hand: 3 invoices, 1 customer, 2 category totals."""

    def count(self, index, kind):
        stage, received, output = CORRECT[index]
        return checks.check_stage(stage, received, output, EXAMPLE, kind=kind)

    def test_weak_counts_every_row_read(self):
        self.assertEqual(self.count(0, "weak")["inspected_rows"], 3 + 3)
        self.assertEqual(self.count(1, "weak")["inspected_rows"], 3 + 3)
        self.assertEqual(self.count(2, "weak")["inspected_rows"], 3 + 2)
        for index in range(3):
            self.assertEqual(self.count(index, "weak")["audited_source_rows"], 0)

    def test_spot_adds_its_source_reads(self):
        stage_1 = self.count(0, "spot")
        self.assertEqual(stage_1["inspected"], {"received": 3, "candidate": 4,
                                                "source_invoices": 1, "source_customers": 0})
        stage_2 = self.count(1, "spot")
        self.assertEqual(stage_2["inspected"], {"received": 3, "candidate": 4,
                                                "source_invoices": 1, "source_customers": 1})
        self.assertEqual((stage_1["inspected_rows"], stage_2["inspected_rows"]), (8, 9))
        self.assertEqual((stage_1["audited_source_rows"], stage_2["audited_source_rows"]), (1, 1))

    def test_final_group_audit_counts_the_full_source_scan(self):
        result = self.count(2, "spot")
        # 1 read of the selected row + a scan of all 3 source rows.
        self.assertEqual(result["inspected"]["source_invoices"], 1 + 3)
        self.assertEqual(result["inspected_rows"], 11)
        self.assertEqual(result["audited_source_rows"], 2)  # r1 and r2 are Retail
        self.assertEqual(result["inspected_rows"], sum(result["inspected"].values()))

    def test_full_scan_grows_with_the_input_not_with_the_selection(self):
        root = ref.make_task(10, "plain")  # 8 invoices, 4 customers
        current = deepcopy(root["invoices"])
        for stage in (1, 2):
            current = ref.execute(stage, current, root, "H")
        final = ref.execute(3, current, root, "H")
        result = checks.check_stage(3, current, final, root, kind="spot")
        self.assertTrue(result["passed"])
        self.assertEqual(result["inspected"]["source_invoices"], 1 + len(root["invoices"]))
        self.assertEqual(result["inspected"]["source_customers"], len(root["customers"]))

    def test_a_rejection_reports_the_rows_read_so_far(self):
        result = checks.check_stage(1, EXAMPLE["invoices"],
                                    [EXPECTED["stage_1"][0], "junk", "junk"], EXAMPLE)
        self.assertFalse(result["passed"])
        self.assertEqual(result["inspected"], {"received": 3, "candidate": 2,
                                               "source_invoices": 0, "source_customers": 0})


class MalformedOutput(unittest.TestCase):
    ROW_STAGES = {
        1: [None, "text", 42, {}, [None, None, None], [{}, {}, {}],
            [{"row_id": "r1"}], [{"row_id": "r1", "customer_id": "C1"}],
            [{"row_id": "r1", "customer_id": "C1", "cents": "1250"}],
            [{"row_id": "r1", "customer_id": "C1", "cents": 12.5}],
            [{"row_id": "r1", "customer_id": "C1", "cents": True}],
            [{"row_id": "r1", "customer_id": 7, "cents": 1250}]],
        2: [None, "text", {}, [None], [{"row_id": "r1", "cents": 1250}],
            [{"row_id": "r1", "cents": "1250", "category": "Retail"}],
            [{"row_id": "r1", "cents": 1250.0, "category": "Retail"}],
            [{"row_id": "r1", "cents": 1250, "category": None}]],
        3: [None, "text", [], {}, {"totals": {}}, {"row_count": 3},
            {"totals": [], "row_count": 3}, {"totals": {"Retail": 1200}, "row_count": "3"},
            {"totals": {"Retail": 1200}, "row_count": True},
            {"totals": {"Retail": "1200"}, "row_count": 3},
            {"totals": {"Retail": 1200.0}, "row_count": 3},
            {"totals": {7: 1200}, "row_count": 3}],
    }

    def test_malformed_candidates_are_rejected_not_raised(self):
        for stage, received, _ in CORRECT:
            for candidate in self.ROW_STAGES[stage]:
                for kind in checks.CHECKER_KINDS:
                    result = checks.check_stage(stage, received, candidate, EXAMPLE, kind=kind)
                    label = (stage, kind, candidate)
                    self.assertIs(result["passed"], False, label)
                    self.assertIs(result["malformed"], True, label)
                    self.assertTrue(result["reason"].startswith("malformed candidate"), label)
                    self.assertIsInstance(result["inspected_rows"], int)

    def test_malformed_received_input_is_a_rejection(self):
        broken_upstream = [{"row_id": "r1"}, {"row_id": "r2"}, {"row_id": "r3"}]
        result = checks.check_stage(2, broken_upstream, EXPECTED["stage_2"], EXAMPLE)
        self.assertFalse(result["passed"])
        self.assertTrue(result["malformed"])
        self.assertTrue(result["reason"].startswith("malformed received input"))

    def test_a_source_row_that_cannot_be_audited_fails_closed(self):
        cases = {"amount": "about twelve", "format": "yen"}
        for field, value in cases.items():
            root = deepcopy(EXAMPLE)
            root["invoices"][0][field] = value
            result = checks.check_stage(1, root["invoices"], EXPECTED["stage_1"], root,
                                        kind="spot")
            self.assertFalse(result["passed"], field)
            self.assertFalse(result["malformed"])
            self.assertTrue(result["reason"].startswith("cannot audit"), result["reason"])

    def test_unusable_source_fails_closed(self):
        stage, received, output = CORRECT[1]
        for root in ({}, {"invoices": []}, {"invoices": EXAMPLE["invoices"]},
                     {"invoices": [{"row_id": "r1"}], "customers": []}):
            result = checks.check_stage(stage, received, output, root, kind="spot")
            self.assertFalse(result["passed"], root)
            self.assertTrue(result["reason"].startswith("cannot audit"), result["reason"])
        out_of_range = checks.check_stage(stage, received, output, EXAMPLE,
                                          kind="spot", selected_rows=(9,))
        self.assertFalse(out_of_range["passed"])
        self.assertIn("no row at index 9", out_of_range["reason"])


class Configuration(unittest.TestCase):
    def test_programming_errors_raise_value_error(self):
        stage, received, output = CORRECT[0]
        with self.assertRaises(ValueError):
            checks.check_stage(4, received, output, EXAMPLE)
        with self.assertRaises(ValueError):
            checks.check_stage(stage, received, output, EXAMPLE, kind="perfect")
        for bad in ((), (-1,), ("0",), (True,)):
            with self.assertRaises(ValueError):
                checks.make_checker("spot", bad)

    def test_factory_fixes_the_kind_and_the_selected_rows(self):
        checker = checks.make_checker("spot", [1])
        self.assertEqual((checker.kind, checker.selected_rows), ("spot", (1,)))
        stage, received, output = CORRECT[0]
        first = checker(stage, received, output, EXAMPLE)
        self.assertEqual(first, checker(stage, received, output, EXAMPLE))
        self.assertEqual(first, checks.check_stage(stage, received, output, EXAMPLE,
                                                   kind="spot", selected_rows=(1,)))
        self.assertEqual({"passed", "reason", "inspected_rows"} - set(first), set())

    def test_checks_do_not_modify_their_arguments(self):
        for kind in checks.CHECKER_KINDS:
            for stage, received, output in CORRECT:
                before = deepcopy((received, output, EXAMPLE))
                checks.check_stage(stage, received, output, EXAMPLE, kind=kind)
                self.assertEqual((received, output, EXAMPLE), before)


if __name__ == "__main__":
    unittest.main()
