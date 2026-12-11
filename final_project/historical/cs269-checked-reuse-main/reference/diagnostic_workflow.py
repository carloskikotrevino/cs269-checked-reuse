#!/usr/bin/env python3
"""Executable, deliberately constructed diagnostic; no LLM/Strands/API calls.

All costs are operation COUNTS. Neither handwritten implementation's latency is
claimed to represent transductive inference cost. Run from any working directory.
"""
from __future__ import annotations

import csv
import hashlib
import json
import platform
import random
from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGIMES = ("plain", "currency", "accounting_refund", "integer_cents",
           "padded_key", "unmapped_key", "case_sensitive_category", "european")
CONFIG = {
    "regimes": REGIMES, "calibration_per_regime": 8, "test_per_regime": 32,
    "calibration_seed": 20261101, "test_seed": 20261201,
    "max_operation_count": 13, "max_root_replays": 1,
    "cost_semantics": "one per stage execution, elementary check, and root restore; no monetary/latency inference",
    "parameter_fitting": "none; fixed diagnostic implementations/checks/policies",
}


def canonical_key(s):
    return s.strip().upper()


def reference_cents(row):
    """Offline full-reference parsing; Decimal, exact cents, specified grammar."""
    s, fmt = row["amount"], row["format"]
    if fmt == "cents":
        return int(s)
    if fmt == "currency":
        s = s.removeprefix("$").replace(",", "")
    elif fmt == "accounting":
        s = "-" + s[1:-1]
    elif fmt == "european":
        s = s.replace(".", "").replace(",", ".")
    val = Decimal(s) * 100
    assert val == val.to_integral_value()
    return int(val)


def spot_cents(row):
    """Separate executable source audit: integer string parsing, no reference call."""
    s, fmt = row["amount"], row["format"]
    if fmt == "cents":
        return int(s)
    neg = s.startswith("-") or fmt == "accounting"
    s = s.strip("-()$")
    if fmt == "european":
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    whole, frac = s.split(".")
    assert len(frac) == 2
    return (-1 if neg else 1) * (int(whole) * 100 + int(frac))


def reference_stage(stage, received, root):
    """Evaluator only. Runtime procedures, verifiers and controller do not call it."""
    if stage == 1:
        return [{"row_id": r["row_id"], "customer_id": r["customer_id"],
                 "cents": reference_cents(r)} for r in received]
    if stage == 2:
        lookup = {canonical_key(r["customer_id"]): r["category"] for r in root["customers"]}
        return [{**r, "category": lookup.get(canonical_key(r["customer_id"]), "UNMAPPED")}
                for r in received]
    out = defaultdict(int)
    for r in received:
        out[r["category"]] += r["cents"]
    return {"totals": dict(sorted(out.items())), "row_count": len(received)}


def execute(stage, received, root, implementation):
    """Frozen diagnostic implementations P and H; BOTH are handwritten and fallible."""
    if stage == 1:
        out = []
        for r in received:
            s, fmt = r["amount"], r["format"]
            if implementation == "H" and fmt == "cents":
                cents = int(s)
            else:
                # P deliberately loses accounting signs and treats cents as dollars.
                # Both deliberately interpret European comma decimals as US grouping.
                sign = -1 if implementation == "H" and fmt == "accounting" else 1
                s = s.replace("$", "").replace(",", "").strip("()")
                cents = sign * int(Decimal(s) * 100)
            out.append({"row_id": r["row_id"], "customer_id": r["customer_id"], "cents": cents})
        return out
    if stage == 2:
        canon = canonical_key if implementation == "H" else (lambda x: x)
        lookup = {canon(r["customer_id"]): r["category"] for r in root["customers"]}
        out = []
        for r in received:
            key = canon(r["customer_id"])
            if key in lookup:
                out.append({**r, "category": lookup[key]})
            elif implementation == "H":
                out.append({**r, "category": "UNMAPPED"})
            # P deliberately drops unmatched rows; specification requires preserving them.
        return out
    out = defaultdict(int)
    for r in received:
        key = r["category"].lower() if implementation == "P" else r["category"]
        out[key] += r["cents"]
    return {"totals": dict(sorted(out.items())), "row_count": len(received)}


def weak_check(stage, received, output, root):
    """Actual executable local postconditions. No full-reference output or label."""
    if stage == 1:
        return (len(output) == len(received)
                and [r["row_id"] for r in output] == [r["row_id"] for r in received]
                and all(type(r["cents"]) is int and isinstance(r["customer_id"], str) for r in output))
    if stage == 2:
        return (len(output) == len(received)
                and [r["row_id"] for r in output] == [r["row_id"] for r in received]
                and sum(r["cents"] for r in output) == sum(r["cents"] for r in received)
                and all(isinstance(r["category"], str) for r in output))
    return (output["row_count"] == len(received)
            and sum(output["totals"].values()) == sum(r["cents"] for r in received)
            and all(isinstance(k, str) and type(v) is int for k, v in output["totals"].items()))


def spot_check(stage, received, output, root):
    """Weak check plus one source-derived record/group check; not universally perfect.

    Access to immutable source data is explicit. The group audit can scan every
    source row; its cost is NOT equated to weak-check latency or dollar cost.
    """
    if not weak_check(stage, received, output, root):
        return False
    raw = root["invoices"][0]
    if stage == 1:
        return output[0]["cents"] == spot_cents(raw)
    lookup = {canonical_key(r["customer_id"]): r["category"] for r in root["customers"]}
    selected_group = lookup.get(canonical_key(raw["customer_id"]), "UNMAPPED")
    if stage == 2:
        selected = next((r for r in output if r["row_id"] == raw["row_id"]), None)
        return (selected is not None and selected["cents"] == spot_cents(raw)
                and selected["category"] == selected_group)
    expected = sum(spot_cents(r) for r in root["invoices"]
                   if lookup.get(canonical_key(r["customer_id"]), "UNMAPPED") == selected_group)
    return output["totals"].get(selected_group) == expected


def make_task(seed, regime):
    rng = random.Random(seed)
    n = rng.randint(4, 8)
    rows = []
    for i in range(n):
        cents = rng.randint(100, 250000)
        rows.append({"row_id": f"r{i:02d}", "customer_id": f"C{i if i < 4 else rng.randrange(4)}",
                     "amount": f"{cents // 100}.{cents % 100:02d}", "format": "decimal"})
    customers = [{"customer_id": f"C{i}", "category": "retail" if i % 2 == 0 else "services"}
                 for i in range(4)]
    j = rng.randrange(n)
    r = rows[j]
    if regime == "currency":
        cents = reference_cents(r)
        r.update(amount=f"${cents // 100:,}.{cents % 100:02d}", format="currency")
    elif regime == "accounting_refund":
        r.update(amount=f"({r['amount']})", format="accounting")
    elif regime == "integer_cents":
        cents = reference_cents(r)
        r.update(amount=str(cents), format="cents")
    elif regime == "padded_key":
        r["customer_id"] = "  " + r["customer_id"].lower() + " "
    elif regime == "unmapped_key":
        r["customer_id"] = "ABSENT"
    elif regime == "case_sensitive_category":
        for i, c in enumerate(customers):
            c["category"] = "Food" if i % 2 == 0 else "food"
    elif regime == "european":
        r.update(amount=r["amount"].replace(".", ","), format="european")
    return {"invoices": rows, "customers": customers}


def run_policy(root, initial, schedule, checker_kind):
    """Runtime only: no reference_stage, reference_cents, injected-fault labels or RNG.

    If P is rejected, restore original input and execute all H once. If H is
    rejected, abstain. A fixed deterministic H retry would add no new evidence.
    A terminal rejection is one bit and carries no failure localization.
    """
    checker = weak_check if checker_kind == "weak" else spot_check
    events, artifacts, check_records = [], [], []
    operations = 0
    impl = initial
    def charge(kind, amount=1, **fields):
        nonlocal operations
        if operations + amount > CONFIG["max_operation_count"]:
            return False
        operations += amount
        events.append({"event": kind, "charged_operations": amount, "spent_operations": operations, **fields})
        return True
    returned = None
    status = "abstained"
    def _result():
        return {"status": "abstained", "returned": None, "operations": operations,
                "events": events, "artifacts": artifacts, "check_records": check_records}
    for attempt in range(2):
        current = deepcopy(root["invoices"])
        this_attempt = []
        rejected = False
        for stage in (1, 2, 3):
            if not charge("execute", attempt=attempt, stage=stage, implementation=impl):
                return _result()
            received = current
            current = execute(stage, received, root, impl)
            artifact = {"attempt": attempt, "stage": stage, "implementation": impl,
                        "received": received, "output": current}
            artifacts.append(artifact)
            this_attempt.append(artifact)
            if schedule == "immediate":
                if not charge("verify", attempt=attempt, scope=[stage], checker=checker_kind):
                    return _result()
                passed = checker(stage, received, current, root)
                events[-1]["passed"] = passed
                check_records.append({"attempt": attempt, "scope": stage, "passed": passed,
                                      "artifacts": [artifact]})
                if not passed:
                    rejected = True
                    break
        if schedule == "terminal":
            if not charge("verify", 3, attempt=attempt, scope=[1, 2, 3], checker=checker_kind):
                return _result()
            elementary = [checker(a["stage"], a["received"], a["output"], root) for a in this_attempt]
            passed = all(elementary)
            events[-1]["passed"] = passed
            check_records.append({"attempt": attempt, "scope": "terminal_bundle", "passed": passed,
                                  "artifacts": this_attempt})
            rejected = not passed
        if not rejected:
            returned, status = current, "returned"
            break
        if impl == "P" and attempt == 0:
            if not charge("restore_root", attempt=attempt):
                return _result()
            impl = "H"
        else:
            break
    return {"status": status, "returned": returned, "operations": operations,
            "events": events, "artifacts": artifacts, "check_records": check_records}

def audit(root, run):
    """Called AFTER runtime decisions. Evaluator outputs are saved separately."""
    prefixes = []
    current = root["invoices"]
    for stage in (1, 2, 3):
        current = reference_stage(stage, current, root)
        prefixes.append(current)
    annotations = []
    for a in run["artifacts"]:
        stage = a["stage"]
        annotations.append({"attempt": a["attempt"], "stage": stage,
                            "local_correct": a["output"] == reference_stage(stage, a["received"], root),
                            "prefix_correct": a["output"] == prefixes[stage-1]})
    checks = []
    for c in run["check_records"]:
        last = c["artifacts"][-1]
        correct = last["output"] == prefixes[last["stage"]-1]
        checks.append({"attempt": c["attempt"], "scope": c["scope"],
                       "passed": c["passed"], "prefix_correct": correct})
    return {"returned_correct": run["status"] == "returned" and run["returned"] == prefixes[-1],
            "returned_wrong": run["status"] == "returned" and run["returned"] != prefixes[-1],
            "annotations": annotations, "checks": checks, "reference_final": prefixes[-1]}


def configs():
    yield "P_unchecked", "P", "none", "weak"
    yield "H_unchecked", "H", "none", "weak"
    for kind in ("weak", "spot"):
        for schedule in ("immediate", "terminal"):
            for initial in ("P", "H"):
                yield f"{initial}_{kind}_{schedule}", initial, schedule, kind


def invariants():
    # Prefix corruption can coexist with correct downstream local execution.
    root = make_task(15, "accounting_refund")
    r = run_policy(root, "P", "immediate", "weak")
    a = audit(root, r)
    assert a["returned_wrong"] and all(e["passed"] for e in r["events"] if e["event"] == "verify")
    assert a["annotations"][1]["local_correct"] and not a["annotations"][1]["prefix_correct"]
    assert a["annotations"][2]["local_correct"] and not a["annotations"][2]["prefix_correct"]
    # Deterministic repeated checks provide the same outcome; no statistical update.
    for regime in REGIMES:
        root = make_task(10, regime)
        original = deepcopy(root)
        for _, impl, schedule, kind in configs():
            r = run_policy(root, impl, schedule, kind)
            assert root == original
            assert r["operations"] <= CONFIG["max_operation_count"]
            assert r["operations"] == sum(e["charged_operations"] for e in r["events"])
            assert sum(e["event"] == "restore_root" for e in r["events"]) <= 1
            for art in r["artifacts"]:
                args = art["stage"], art["received"], art["output"], root
                assert weak_check(*args) == weak_check(*args)
                assert spot_check(*args) == spot_check(*args)
        # Every valid source format agrees across the two independent parsers.
        for row in root["invoices"]:
            assert reference_cents(row) == spot_cents(row)
    # The high-coverage handwritten alternative remains fallible.
    root = make_task(10, "european")
    assert audit(root, run_policy(root, "H", "none", "weak"))["returned_wrong"]
    # The controller and executable checkers run even when evaluator functions
    # are replaced by guards. This tests a real information boundary.
    saved_stage, saved_cents = globals()["reference_stage"], globals()["reference_cents"]
    def forbidden(*args):
        raise AssertionError("Runtime accessed offline evaluator")
    globals()["reference_stage"], globals()["reference_cents"] = forbidden, forbidden
    try:
        for _, impl, schedule, kind in configs():
            run_policy(root, impl, schedule, kind)
    finally:
        globals()["reference_stage"], globals()["reference_cents"] = saved_stage, saved_cents
    # Lowering a hard bound must refuse the next action, never refund or exceed it.
    root = make_task(10, "padded_key")
    old_bound = CONFIG["max_operation_count"]
    try:
        for bound in range(14):
            CONFIG["max_operation_count"] = bound
            for _, impl, schedule, kind in configs():
                r = run_policy(root, impl, schedule, kind)
                assert r["operations"] <= bound
                assert r["operations"] == sum(e["charged_operations"] for e in r["events"])
    finally:
        CONFIG["max_operation_count"] = old_bound
    return {"passed": True, "checks": ["local/prefix distinction", "root immutability", "operation ledger and budget",
            "one replay bound", "deterministic-check repeatability", "independent parser agreement", "fallible H",
            "runtime independent of offline reference functions", "hard bounds zero through thirteen"]}


def main():
    source_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    frozen = {**CONFIG, "source_sha256": source_hash, "python": platform.python_version(),
              "freeze_semantics": "written before evaluating either split; no tuning/estimation"}
    (HERE / "frozen_config.json").write_text(json.dumps(frozen, indent=2))
    checks = invariants()
    (HERE / "validation.json").write_text(json.dumps(checks, indent=2))
    results, by_regime, confusions = [], [], []
    with (HERE / "public_test_traces.jsonl").open("w") as public, (HERE / "offline_test_labels.jsonl").open("w") as offline:
        for split in ("calibration", "test"):
            n = CONFIG[f"{split}_per_regime"]
            seed_base = CONFIG[f"{split}_seed"]
            for name, impl, schedule, kind in configs():
                total = Counter()
                confusion = defaultdict(Counter)
                for k, regime in enumerate(REGIMES):
                    counts = Counter()
                    for j in range(n):
                        seed = seed_base + 1000*k+j
                        # Public identities must not reveal the diagnostic regime.
                        task_id = hashlib.sha256(f"{split}:{seed}".encode()).hexdigest()[:24]
                        root = make_task(seed, regime)
                        before = deepcopy(root)
                        r = run_policy(root, impl, schedule, kind)
                        assert before == root and r["operations"] <= CONFIG["max_operation_count"]
                        a = audit(root, r)
                        counts.update(tasks=1, correct=int(a["returned_correct"]), wrong=int(a["returned_wrong"]),
                                      abstained=int(r["status"] == "abstained"), operations=r["operations"],
                                      executions=len(r["artifacts"]),
                                      replay_executions=sum(x["attempt"] == 1 for x in r["artifacts"]),
                                      restores=sum(e["event"] == "restore_root" for e in r["events"]),
                                      elementary_checks=sum(e["charged_operations"] for e in r["events"] if e["event"] == "verify"))
                        for c in a["checks"]:
                            outcome = ("pass_correct" if c["passed"] else "reject_correct") if c["prefix_correct"] else ("pass_incorrect" if c["passed"] else "reject_incorrect")
                            confusion[str(c["scope"])][outcome] += 1
                        if split == "test":
                            public.write(json.dumps({"task_id": task_id, "policy": name, "root": root,
                                "status": r["status"], "returned": r["returned"], "events": r["events"], "artifacts": r["artifacts"]})+"\n")
                            offline.write(json.dumps({"task_id": task_id, "policy": name, "regime": regime, **a})+"\n")
                    total.update(counts)
                    by_regime.append({"split": split, "policy": name, "regime": regime, **counts})
                results.append({"split": split, "policy": name, **total})
                for scope, counts in confusion.items():
                    confusions.append({"split": split, "policy": name, "scope": scope,
                                       **{x: counts[x] for x in ("pass_correct", "reject_correct", "pass_incorrect", "reject_incorrect")}})
    for filename, rows in (("summary.csv", results), ("by_regime.csv", by_regime), ("verifier_confusion.csv", confusions)):
        with (HERE / filename).open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    root = make_task(15, "accounting_refund")
    r = run_policy(root, "P", "immediate", "weak")
    (HERE / "illustrative_public_trace.json").write_text(json.dumps({"root": root, "events": r["events"], "artifacts": r["artifacts"], "returned": r["returned"]}, indent=2))
    (HERE / "illustrative_offline_labels.json").write_text(json.dumps(audit(root, r), indent=2))
    (HERE / "results.json").write_text(json.dumps({"configuration": frozen, "validation": checks,
                                                 "summary": results, "by_regime": by_regime, "confusion": confusions}, indent=2))
    for row in results:
        if row["split"] == "test":
            print(json.dumps(row))


if __name__ == "__main__":
    main()
