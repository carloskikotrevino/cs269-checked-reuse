#!/usr/bin/env python3
"""Two small public execution traces, followed by explicitly offline evaluation."""
import json
from diagnostic_workflow import make_task, run_policy, audit


def show(name, root, schedule):
    print("\n" + name)
    print("Raw invoice input:", json.dumps(root["invoices"]))
    result = run_policy(root, "P", schedule, "weak")
    print("PUBLIC EXECUTION (no reference labels supplied to the controller)")
    for event in result["events"]:
        print(json.dumps(event))
    print("Status:", result["status"], "Returned:", json.dumps(result["returned"]))
    truth = audit(root, result)
    print("OFFLINE EVALUATION AFTER EXECUTION")
    print(json.dumps({"returned_correct": truth["returned_correct"],
                      "returned_wrong": truth["returned_wrong"],
                      "reference_final": truth["reference_final"],
                      "local_and_prefix_labels": truth["annotations"]}, indent=2))


if __name__ == "__main__":
    show("1. Weak checks pass a corrupted amount", make_task(15, "accounting_refund"), "immediate")
    root = make_task(10, "padded_key")
    show("2a. Immediate rejection, then root replay", root, "immediate")
    show("2b. Same checks delayed: one extra downstream stage before root replay", root, "terminal")
