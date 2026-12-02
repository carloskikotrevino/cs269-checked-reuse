#!/usr/bin/env python3
"""Walk through the check-and-recover rule on tiny inputs and save one trace.

Run from this folder:    python3 demo_trace.py

Each run prints the PUBLIC trace first: what the controller did and observed.
The offline evaluation is printed afterwards and is never shown to the
controller. Execution uses the supplied local executor: P (fast) and H
(broader) are handwritten diagnostic procedures, not model inference.

The run on examples/input.json is also written to traces/demo_trace.json.
"""
import json
from pathlib import Path

import checks
import local_executor as local
import run_checked as rc

HERE = Path(__file__).resolve().parent
TRACE_FILE = HERE / "traces" / "demo_trace.json"
EXAMPLE_FILE = local.PACK_ROOT / "examples" / "input.json"

CUSTOMERS = [{"customer_id": "C1", "category": "retail"},
             {"customer_id": "C2", "category": "services"}]


def invoice(row_id, customer_id, amount, fmt):
    return {"row_id": row_id, "customer_id": customer_id, "amount": amount, "format": fmt}


CLEAN = {"invoices": [invoice("r1", "C1", "12.50", "decimal"),
                      invoice("r2", "C2", "$1,234.50", "currency"),
                      invoice("r3", "C1", "7.25", "decimal")],
         "customers": CUSTOMERS}
SIGN_ERROR = {"invoices": [invoice("r1", "C1", "12.50", "decimal"),
                           invoice("r2", "C2", "(3.00)", "accounting")],
              "customers": CUSTOMERS}
EUROPEAN_FIRST = {"invoices": [invoice("r1", "C1", "12,50", "european"),
                               invoice("r2", "C2", "3.00", "decimal")],
                  "customers": CUSTOMERS}


def describe(event):
    """One readable line per trace event."""
    last = event["spent_operations"]
    first = last - event["charged_operations"] + 1
    op = f"{first:02d}" if first >= last else f"{first:02d}-{last:02d}"
    kind = event["event"]
    if kind == "decision":
        return f"  decision      {event['status'].upper()}: {event['reason']}"
    head = f"  op {op:<5}  try {event['attempt']}  "
    if kind == "execute":
        line = f"run   stage {event['stage']} with {event['implementation']}"
        return head + line + (f"   FAILED: {event['error']}" if "error" in event else "")
    if kind == "verify":
        stages = "+".join(str(stage) for stage in event["scope"])
        verdict = "PASS  " if event["passed"] else "REJECT"
        return (head + f"check stage {stages} [{event['checker']}]  {verdict}  "
                f"{event['reason']}  [{event['inspected_rows']} rows read]")
    return head + (f"RESTORE the original input, switch to {event['next_implementation']}"
                   f"  (cause: {event['cause'].replace('_', ' ')})")


def show(title, note, root, kind, schedule, selected_rows=(0,)):
    print(f"\n{title}")
    print(f"  {note}")
    print(f"  checker={kind}, schedule={schedule}, audited source row index="
          f"{list(selected_rows) if kind == 'spot' else 'none'}")
    for row in root["invoices"]:
        print(f"    input {row['row_id']}: customer {row['customer_id']!r}, "
              f"amount {row['amount']!r} ({row['format']})")
    checker = checks.make_checker(kind, selected_rows)
    result = rc.run_checked_sync(root, local.execute_stage, checker, schedule=schedule)
    print("  PUBLIC TRACE")
    for event in result["events"]:
        print(describe(event))
    work = result["accounting"]
    print(f"  returned      {json.dumps(result['returned'])}")
    print(f"  work          {work['operations']} operations: {work['executions']} stage "
          f"executions, {work['elementary_checks']} checks, {work['restores']} root "
          f"restore(s); {work['inspected_rows']} rows read by the checks")
    # Offline evaluation, after the controller has decided. Evaluation only.
    truth = local.reference.audit(root, result)
    verdict = ("CORRECT" if truth["returned_correct"] else
               "WRONG" if truth["returned_wrong"] else "NOTHING RETURNED")
    print(f"  OFFLINE CHECK {verdict}; the reference answer is "
          f"{json.dumps(truth['reference_final'])}")
    return result


def build_trace():
    """The saved example: examples/input.json, weak checks, immediate schedule."""
    root = json.loads(EXAMPLE_FILE.read_text())
    result = rc.run_checked_sync(root, local.execute_stage, checks.make_checker("weak"),
                                 schedule="immediate")
    return {
        "about": ("Public trace of run_checked on examples/input.json. The fast "
                  "handwritten procedure P is rejected at stage 2, the original input "
                  "is restored and the broader handwritten procedure H runs once. "
                  "No evaluator labels are included: 'returned' means the required "
                  "checks passed, not that the output is correct. P and H are "
                  "handwritten diagnostic code, not model inference."),
        "command": "python3 demo_trace.py",
        "input": root,
        "config": result["config"],
        "events": result["events"],
        "status": result["status"],
        "stop_reason": result["stop_reason"],
        "returned": result["returned"],
        "accounting": result["accounting"],
        "artifacts": result["artifacts"],
    }


def pretty(value, depth=0):
    """JSON with one record per line, so the trace stays short and readable."""
    pad, end = "  " * (depth + 1), "  " * depth
    if isinstance(value, dict) and depth < 2 and any(
            isinstance(item, (dict, list)) for item in value.values()):
        body = ",\n".join(f"{pad}{json.dumps(key)}: {pretty(item, depth + 1)}"
                          for key, item in value.items())
        return "{\n" + body + "\n" + end + "}"
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        return "[\n" + ",\n".join(pad + json.dumps(item) for item in value) + "\n" + end + "]"
    return json.dumps(value)


def walk_through():
    """Print every demo run. Writes nothing."""
    example = json.loads(EXAMPLE_FILE.read_text())
    print("CHECKED REUSE: execution traces (handwritten P/H executors, no model calls)")

    show("1. Clean input: the fast procedure passes its checks and is returned",
         "No recovery is needed.", CLEAN, "weak", "immediate")

    show("2. Weak checks MISS an error",
         "'(3.00)' means -300 cents. P returns +300. Structure, row ids and totals "
         "still look fine.", SIGN_ERROR, "weak", "immediate")

    show("3. A source audit of the affected row DETECTS it: one restart",
         "Same input. The spot check re-reads source row index 1 and sees the sign.",
         SIGN_ERROR, "spot", "immediate", selected_rows=(1,))
    missed = rc.run_checked_sync(SIGN_ERROR, local.execute_stage,
                                 checks.make_checker("spot", (0,)))
    print(f"  NOTE          auditing row index 0 instead still misses it: status "
          f"{missed['status']}, restores {missed['accounting']['restores']}, returned "
          f"{json.dumps(missed['returned'])}")

    early = show("4a. Detected error, checked IMMEDIATELY (the saved trace)",
                 "The supplied example. P drops two rows in the join; the stage-2 "
                 "check rejects.", example, "weak", "immediate")
    late = show("4b. The same checks DELAYED until after the workflow",
                "Same input, same checker. The rejection arrives after stage 3 and "
                "names no stage.", example, "weak", "delayed")
    a, b = early["accounting"], late["accounting"]
    print("\n  DELAYED minus IMMEDIATE: "
          f"{b['executions'] - a['executions']:+d} stage execution, "
          f"{b['elementary_checks'] - a['elementary_checks']:+d} check, "
          f"{b['operations'] - a['operations']:+d} operations, "
          f"{b['inspected_rows'] - a['inspected_rows']:+d} rows read. "
          f"Same decision: {early['status'] == late['status']}. "
          f"Same returned candidate: {early['returned'] == late['returned']}.")

    show("5. The recovery attempt is rejected too: ABSTAIN",
         "Both handwritten procedures misread the European '12,50'. The audit of "
         "row index 0 rejects both.", EUROPEAN_FIRST, "spot", "immediate")


def main():
    walk_through()
    TRACE_FILE.parent.mkdir(exist_ok=True)
    TRACE_FILE.write_text(pretty(build_trace()) + "\n")
    print(f"\nSaved the trace of run 4a to {TRACE_FILE.relative_to(HERE)}")


if __name__ == "__main__":
    main()
