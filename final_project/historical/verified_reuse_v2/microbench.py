"""Offline timing and verdict replay on the first saved Phase B candidate per cell."""
import argparse
import csv
import gzip
import hashlib
import itertools
import json
import math
import platform
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from time import get_clock_info, perf_counter_ns, process_time_ns

from . import kiko_adapter as ka


RESULTS = Path(__file__).resolve().parent / "results"
REPEATS = 25
ORDER_SEED = 91534148
METHODS = ("weak", "spot", "full_source", "direct_source")
CONDITIONS = ("fresh_view", "warm_view")
WORK_KEYS = ("view_source_invoices", "view_source_customers", "view_amounts_lexed", "view_full_scans",
             "kiko_source_invoices", "kiko_source_customers", "kiko_candidate_rows", "kiko_received_rows",
             "kiko_amounts_reparsed", "identity_candidate_rows", "identity_source_invoices", "selected_categories",
             "category_full_scans", "baseline_source_invoices", "baseline_source_customers",
             "baseline_amounts_reparsed", "baseline_full_scans", "baseline_candidate_rows", "baseline_candidate_totals")


def read(path):
    return json.loads(path.read_text())


def public_input(record):
    return {k: record[k] for k in ("specification", "headers", "rows")}


def cohort(results):
    inputs = {r["task_id"]: r for r in read(results / "dataset.json")}
    design = read(results / "design.json")
    samples, exclusions = [], Counter()
    scheduled = [item for item in design["schedule"] if item["phase"] == "B"]
    for item in scheduled:
        task, arm = item["task_id"], item["arm"]
        path = results / "cells" / f"B__{task}__{arm}.json"
        if not path.exists():
            exclusions["missing_cell"] += 1
            continue
        rec = read(path)
        if rec["provenance"] != "live":
            raise ValueError("Offline cohort requires genuine live provenance")
        if not rec.get("complete") or not rec.get("source_run"):
            exclusions["incomplete_or_no_source_run"] += 1
            continue
        source = rec["source_run"]
        attempts = source["attempts"]
        if not attempts or attempts[0]["plan"] is None:
            exclusions["no_first_plan"] += 1
            continue
        if attempts[0]["failure"] == "execution_error":
            exclusions["first_execution_failure"] += 1
            continue
        public = public_input(inputs[task])
        root, artifacts = ka.staged_artifacts(public, attempts[0]["plan"])
        prefix = [a for a in source["trace"]["artifacts"] if a["attempt"] == 0]
        if not prefix or any(p["stage"] != a["stage"] or p["received"] != a["received"]
                             or p["output"] != a["output"] for p, a in zip(prefix, artifacts)):
            raise ValueError(f"Offline reconstruction differs from the saved first candidate for {task}/{arm}")
        # Prefer actual recorded inputs/outputs for the executed prefix. An
        # unexecuted suffix only completes the fixed plan for alternative checks.
        artifacts[:len(prefix)] = prefix
        rows = ka.canonical_rows(artifacts[1]["output"])
        totals = artifacts[2]["output"]["totals"]
        samples.append(dict(task_id=task, producer=arm, regime=inputs[task]["regime"], public=public,
                            record_count=len(rows), root=root, artifacts=artifacts, saved_stages=len(prefix),
                            rows=rows, totals=totals, selected=design["selections"][task]["indices"],
                            saved_first_pass=attempts[0]["failure"] is None))
    return samples, dict(exclusions), len(scheduled)


def compare_all(reference, rows, totals):
    """Visit every candidate row and category total even on an early discrepancy."""
    valid = type(rows) is list and len(rows) == len(reference["rows"])
    for row, answer in itertools.zip_longest(rows, reference["rows"]):
        matched = (type(row) is dict and type(row.get("row_number")) is int and
                   type(row.get("cents")) is int and row == answer)
        valid &= matched
    valid &= type(totals) is dict and set(totals) == set(reference["totals"])
    for category, value in totals.items():
        valid &= type(value) is int and value == reference["totals"].get(category)
    return bool(valid)


def trial(sample, method, condition):
    if condition == "fresh_view":
        root, setup = ka.build_source(sample["public"])
        work = Counter(setup)
    else:
        root, work = sample["root"], Counter()
    if method in ("weak", "spot"):
        checked = 0
        checker = ka.checks.make_checker(method, sample["selected"])
        for part in sample["artifacts"]:
            obs = ka.check_artifact(method, sample["selected"], part["stage"], part["received"],
                                    part["output"], root, base_checker=checker)
            work.update(obs["work"])
            checked += 1
            if not obs["passed"]:
                return "rejected", checked, work
        return "passed", checked, work
    output = ka.execute_source_root(root)
    n = len(root["invoices"])
    work.update(baseline_source_invoices=n, baseline_source_customers=len(root["customers"]),
                baseline_amounts_reparsed=n, baseline_full_scans=1)
    if method == "direct_source":
        return "executed", 0, work
    if method != "full_source":
        raise ValueError("unknown method")
    valid = compare_all(output, sample["rows"], sample["totals"])
    work.update(baseline_candidate_rows=len(sample["rows"]), baseline_candidate_totals=len(sample["totals"]))
    return "passed" if valid else "rejected", 1, work


def verdict_rows(samples):
    results = []
    for sample in samples:
        full = ka.verify_full_root(sample["root"], sample["rows"], sample["totals"])
        for method, condition in itertools.product(METHODS, CONDITIONS):
            verdict, checked, work = trial(sample, method, condition)
            if method == "full_source" and ((verdict == "passed") != full):
                raise ValueError("Full verification disagrees with the fail-fast source implementation")
            if method == sample["producer"] and ((verdict == "passed") != sample["saved_first_pass"]):
                raise ValueError("Checker verdict disagrees with its saved live first attempt")
            results.append(dict(task_id=sample["task_id"], producer=sample["producer"], regime=sample["regime"],
                                record_count=sample["record_count"], saved_stages=sample["saved_stages"],
                                reconstructed_suffix_stages=3 - sample["saved_stages"], method=method,
                                condition=condition, verdict=verdict, stages_checked=checked,
                                full_source_candidate_correct=int(full), **{k: work[k] for k in WORK_KEYS}))
    return results


def write_csv(path, rows, fields):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def measure(samples, path):
    rng = random.Random(ORDER_SEED)
    pairs = list(itertools.product(METHODS, CONDITIONS))
    with gzip.open(path, "wt", newline="") as out:
        keys = ("task_id", "producer", "record_count", "iteration", "method", "condition", "wall_ns", "cpu_ns")
        writer = csv.writer(out)
        writer.writerow(keys)
        jobs = [(s, method, condition) for s in samples for method, condition in pairs]
        for repeat in range(REPEATS):
            rng.shuffle(jobs)
            for sample, method, condition in jobs:
                start_wall, start_cpu = perf_counter_ns(), process_time_ns()
                trial(sample, method, condition)
                elapsed_cpu = process_time_ns() - start_cpu
                elapsed_wall = perf_counter_ns() - start_wall
                writer.writerow((sample["task_id"], sample["producer"], sample["record_count"],
                                 repeat, method, condition, elapsed_wall, elapsed_cpu))


def summarize(raw_path):
    groups = defaultdict(lambda: {"cpu_ns": [], "wall_ns": [], "units": set(), "tasks": set()})
    with gzip.open(raw_path, "rt", newline="") as src:
        for row in csv.DictReader(src):
            for n in ("all", row["record_count"]):
                grp = groups[row["method"], row["condition"], n]
                for metric in ("cpu_ns", "wall_ns"):
                    grp[metric].append(int(row[metric]))
                grp["units"].add((row["task_id"], row["producer"]))
                grp["tasks"].add(row["task_id"])
    output = []
    for (method, condition, n), grp in sorted(groups.items()):
        summary = dict(method=method, condition=condition, record_count=n,
                       candidate_count=len(grp["units"]), distinct_tasks=len(grp["tasks"]),
                       repetitions=REPEATS, measurements=len(grp["wall_ns"]))
        if summary["measurements"] != REPEATS * summary["candidate_count"]:
            raise ValueError("Missing repeated measurements")
        for metric in ("wall_ns", "cpu_ns"):
            values = sorted(grp[metric])
            summary["median_" + metric] = statistics.median(values)
            summary["p90_" + metric] = values[math.ceil(.9 * len(values)) - 1]
        output.append(summary)
    return output


def match_csv(path, rows):
    with path.open(newline="") as src:
        actual = list(csv.DictReader(src))
    if actual != [{k: str(v) for k, v in row.items()} for row in rows]:
        raise ValueError(f"Saved table disagrees with offline reproduction: {path.name}")


def score_direct_baseline(results):
    """Post-hoc scorer, kept outside every timed call and source-check decision."""
    tasks = read(results / "design.json")["selections"]
    gold = read(results / "gold.json")
    inputs = {r["task_id"]: public_input(r) for r in read(results / "dataset.json")}
    correct = sum(ka.execute_source(inputs[task]) == gold[task] for task in tasks)
    return {"correct": correct, "tasks": len(tasks)}


def report(meta, summary, verdicts):
    labels = {"weak": "Weak structural", "spot": "Source spot", "full_source": "Full source verification",
              "direct_source": "Direct source execution"}
    fields = ["# Offline source-check timings", "",
        f"The cohort includes {meta['included_candidate_cells']} first candidates from {meta['unique_input_tasks']} "
        f"distinct Phase B inputs. The two live arms can contribute one candidate each. "
        f"{meta['first_plans_requiring_an_offline_deterministic_suffix']} candidates stopped before aggregation "
        "in the live run. For those cases the replay ran the same plan's remaining deterministic stages. "
        "The replay checked every available recorded stage input and output against the saved prefix.", "",
        f"We timed {REPEATS} calls per candidate, method and condition in a single Python process. "
        "Fresh-view calls rebuilt the public lexical source view. Warm-view calls reused that view. "
        "Both conditions reparse the amounts and rebuild the customer lookup when their method requires it. "
        "The process had loaded its code and warmed up each method before timing. The measurements include "
        "logical instrumentation and exclude file access, sampling, snapshots, model requests and recovery.", "",
        "| Method | Source view | Timed calls | Median wall µs | p90 wall µs | Median CPU µs | p90 CPU µs |",
        "|---|---|---:|---:|---:|---:|---:|"]
    totals = {(r["method"], r["condition"]):r for r in summary if r["record_count"] == "all"}
    for method, condition in itertools.product(METHODS, CONDITIONS):
        if (method, condition) not in totals:
            continue
        row = totals[method, condition]
        numbers = [row[k]/1000 for k in ("median_wall_ns","p90_wall_ns","median_cpu_ns","p90_cpu_ns")]
        fields.append(f"| {labels[method]} | {condition.replace('_', ' ')} | {row['measurements']:,} | "
                      + " | ".join(f"{x:.1f}" for x in numbers) + " |")
    fields += ["", "## Decisions and logical work on the fixed candidates", "",
        "| Method | Passed | Incorrect passes | Rejected | Source invoice reads | Customer reads | Received rows | Candidate rows or totals examined | Amounts reparsed | Selected-category full scans |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for method in METHODS:
        sample = [v for v in verdicts if v["condition"]=="fresh_view" and v["method"]==method]
        def total(*keys):
            return sum(int(row[k]) for row in sample for k in keys)
        decision_counts = (sum(v["verdict"]=="passed" for v in sample),
                           sum(v["verdict"]=="passed" and not v["full_source_candidate_correct"] for v in sample),
                           sum(v["verdict"]=="rejected" for v in sample))
        counts = [total("view_source_invoices","kiko_source_invoices","identity_source_invoices","baseline_source_invoices"),
                  total("view_source_customers","kiko_source_customers","baseline_source_customers"),
                  total("kiko_received_rows"),
                  total("kiko_candidate_rows","identity_candidate_rows","baseline_candidate_rows","baseline_candidate_totals"),
                  total("kiko_amounts_reparsed","baseline_amounts_reparsed"), total("category_full_scans")]
        first = decision_counts if method != "direct_source" else ("—","—","—")
        fields.append("| " + " | ".join(map(str, (labels[method], *first, *counts))) + " |")
    baseline = meta["direct_source_post_hoc"]
    fields += ["", "Each candidate contributes once to the work table. The source totals above include one "
        "fresh lexical view pass per candidate. Received rows count Kiko’s structural reads of the stage input. "
        "At stage 1 these reads examine the invoice snapshot’s row IDs. Later stages read intermediate tables. "
        "Amounts lexed while building the view appear separately from arithmetic reparses. "
        "Kiko checks stop on the first failed stage. Full verification compares every row and category total. "
        "Direct execution produces a result and has no accept or reject action.", "",
        f"Direct execution produced {baseline['correct']} fully correct results on all {baseline['tasks']} "
        "designated Phase B tasks when scored afterward against gold. This deterministic comparison uses the "
        "same restricted grammar and public lookup, with zero provider calls. The offline checks establish "
        "decisions on the fixed candidates. Recovery outcomes and provider charges come from the live records.", "",
        f"Timing summaries pool repeated calls across candidate cells, using the nearest-rank 90th percentile. "
        f"Measurements ran on {meta['environment']['os']} {meta['environment']['architecture']} with Python "
        f"{meta['environment']['python']}. The raw timing CSV, per-candidate work and verdict CSV, per-size "
        "summaries and exclusion counts accompany this report.", "",
        "From the workspace root, verify the saved timing summaries and all decisions with "
        "`python3 -m verified_reuse_v2.microbench --verify-only`. Use "
        "`python3 -m verified_reuse_v2.microbench --output /tmp/v2-new-timings` for a separate timing run."]
    return "\n".join(fields) + "\n"


def run(results, directory, verify_only):
    samples, exclusions, scheduled = cohort(results)
    verdicts = verdict_rows(samples)
    raw, totals, decisions, protocol = [directory / s for s in ("microbench_timings.csv.gz", "microbench_summary.csv",
                                                               "microbench_verdicts.csv", "microbench_protocol.json")]
    markdown = directory / "MICROBENCHMARK.md"
    if verify_only or protocol.exists():
        meta = read(protocol)
        if meta["included_candidate_cells"] != len(samples) or meta["exclusions"] != exclusions:
            raise ValueError("Saved timing cohort differs from current live records")
        if hashlib.sha256(raw.read_bytes()).hexdigest() != meta["raw_sha256"]:
            raise ValueError("Raw timing digest differs")
        match_csv(decisions, verdicts)
        summary = summarize(raw)
        match_csv(totals, summary)
        if meta["direct_source_post_hoc"] != score_direct_baseline(results) or markdown.read_text() != report(meta, summary, verdicts):
            raise ValueError("Saved baseline or report disagrees with offline reproduction")
        return len(samples)
    directory.mkdir(parents=True, exist_ok=True)
    measure(samples, raw)
    summary = summarize(raw)
    write_csv(totals, summary, list(summary[0]) if summary else ["method", "condition", "record_count"])
    write_csv(decisions, verdicts, list(verdicts[0]) if verdicts else ["task_id", "method", "condition"])
    meta = dict(scheduled_phase_B_cells=scheduled, included_candidate_cells=len(samples),
                unique_input_tasks=len({s["task_id"] for s in samples}),
                first_plans_requiring_an_offline_deterministic_suffix=sum(s["saved_stages"] < 3 for s in samples),
                direct_source_post_hoc=score_direct_baseline(results),
                exclusions=exclusions, repetitions_per_unit_method_condition=REPEATS, order_seed=ORDER_SEED,
                conditions={"fresh_view":"Rebuild the lexical source view and customer list inside each timed call.",
                            "warm_view":"Reuse only the prebuilt lexical source view. Customer joins and amount parsing still run."},
                environment={"python":sys.version.split()[0], "os":platform.system(), "release":platform.release(),
                             "architecture":platform.machine(), "wall_clock":get_clock_info("perf_counter").implementation,
                             "cpu_clock":get_clock_info("process_time").implementation},
                timing={"scope":"Single process with loaded Python code; no disk I/O, model inference, gold scoring, sampling, snapshots or recovery inside the timed section. Includes instrumentation. Checks stop at first rejected stage; full source comparison visits all rows and totals. Direct source execution constructs all canonical rows and totals.",
                        "statistics":"Median and nearest-rank p90 pooled over cells and repeats, weighted equally by candidate cell. Timings are descriptive repeated measurements; the paired arms share task inputs. No machine or OS cache flush."},
                observed_paid_requests=0, raw_sha256=hashlib.sha256(raw.read_bytes()).hexdigest())
    protocol.write_text(json.dumps(meta, indent=2) + "\n")
    markdown.write_text(report(meta, summary, verdicts))
    return len(samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument("--output", type=Path, help="Use a separate output directory for a fresh timing run")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    count = run(args.results, args.output or args.results, args.verify_only)
    print(f"Offline source comparison on {count} first candidate cells. No inference.")
