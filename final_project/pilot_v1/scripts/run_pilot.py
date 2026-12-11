"""Zero-spend engineering pilot on real executable tasks. No model account, no hosted call.

Subcommands, in order:

  intake   custodian side. Screen a QuixBugs checkout, write public and grader-only bundles,
           the public feasibility projection and the frozen selection with its reserve ledger.
  collect  run the frozen workflow and all branches for the selected tasks in worker sandboxes.
           Resumable: finished trials are kept, so the command can be repeated until done.
  seal     write the three public tables and their seal. Refuses if any trial is missing.

Grading is a different program: ``python -m realpilot.grader`` (see scripts/grade_pilot.py).
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import sys
import time

PILOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PILOT / "src"))
from realpilot import BACKEND, quixbugs  # noqa: E402
from realpilot.collector import Collector, seal_dataset  # noqa: E402
from realpilot.sandbox import INSIDE, detect  # noqa: E402
from realpilot.store import bytes_of, digest, file_sha256, jsonl_write  # noqa: E402


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_config(path, backend):
    config = json.loads(Path(path).read_text())
    config["worker_code_sha256"] = digest({p.name: file_sha256(p) for p in sorted(INSIDE.glob("*.py"))})
    config["environment_sha256"] = digest({
        "python": platform.python_version(), "implementation": platform.python_implementation(),
        "system": platform.system(), "machine": platform.machine(),
        "sandbox": backend.get("bwrap_version"), "worker_code_sha256": config["worker_code_sha256"]})
    return config


def host():
    return {"python": platform.python_version(), "system": platform.system(), "release": platform.release(),
            "machine": platform.machine(), "logical_cpus": os.cpu_count()}


def intake(options):
    backend = detect()
    if not backend["usable"]:
        raise SystemExit("A working bubblewrap sandbox is required for intake: " + str(backend["reason"]))
    config = load_config(options.config, backend)
    custody = options.custody
    if (custody / "selection.json").exists():
        raise SystemExit("This custody directory already holds a frozen selection. Use a new directory.")
    rows, ledger = quixbugs.intake(options.checkout, config, custody / "public", custody / "private", backend)
    exclusions = json.loads(options.reserved.read_text()) if options.reserved else {"repository_ids": [], "task_ids": []}
    selected, reserve, excluded = quixbugs.select(rows, exclusions, config["selection_seed"],
                                                  config["maximum_tasks"], config["minimum_repositories"])
    jsonl_write(custody, "public_projection.jsonl", rows)
    selection = {
        "protocol": config["protocol"], "frozen_at_utc": now(), "selection_seed": config["selection_seed"],
        "rule": "sha256('<seed>|<task_id>') ascending, repository round-robin, first maximum_tasks",
        "config_sha256": file_sha256(options.config), "public_projection_sha256": file_sha256(custody / "public_projection.jsonl"),
        "upstream": {"url": quixbugs.URL, "commit": quixbugs.revision(options.checkout), "license": quixbugs.LICENSE},
        "eligible_tasks": len(selected) + len(reserve), "engineering": selected,
        "reserve_untouched": reserve, "excluded": excluded, "exclusions_input": exclusions,
        "repositories": sorted({r["repository_id"] for r in rows if r["eligible"]}),
        "deviation": "One source repository. The handoff plan asks for at least two; see PROTOCOL.md.",
        "environment_sha256": config["environment_sha256"], "host": host(), "sandbox": backend,
    }
    (custody / "selection.json").write_text(json.dumps(selection, indent=2, sort_keys=True) + "\n")
    (custody / "case_ledger.json").write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
    print("Eligible %d, engineering %s, reserve %d, excluded %d" % (
        selection["eligible_tasks"], selected, len(reserve), len(excluded)))


def _one(arguments):
    config, custody, out, task_id, index, draw = arguments
    target = Path(out) / "_work" / ("%s.%d.json" % (task_id, draw))
    if target.exists():
        return task_id, draw, "kept"
    bundle = json.loads((Path(custody) / "public" / (task_id + ".json")).read_bytes())
    bundle["assignment"] = "engineering"
    started = time.perf_counter()
    result = Collector(Path(out), config, detect()).trial(bundle, index, draw)
    result["collection_wall_seconds"] = time.perf_counter() - started
    scratch = target.with_suffix(".tmp%d" % os.getpid())
    scratch.write_bytes(bytes_of(result))
    scratch.replace(target)
    return task_id, draw, "collected in %.1fs" % result["collection_wall_seconds"]


def plan(options, config):
    selection = json.loads((options.custody / "selection.json").read_text())
    tasks = selection["engineering"][:options.tasks or None]
    draws = options.draws or config["draws"]
    return selection, [(task_id, index, draw) for index, task_id in enumerate(tasks) for draw in range(draws)]


def collect(options):
    backend = detect()
    if not backend["usable"]:
        raise SystemExit("Collection needs the bubblewrap sandbox: " + str(backend["reason"]))
    config = load_config(options.config, backend)
    config["experiment_id"] = options.experiment
    selection, jobs = plan(options, config)
    if selection["environment_sha256"] != config["environment_sha256"]:
        raise SystemExit("Host, sandbox or worker code changed since the selection was frozen.")
    out = options.out
    (out / "_work").mkdir(parents=True, exist_ok=True)
    frozen = out / "run_config.json"
    snapshot = json.dumps({"config": config, "host": host(), "sandbox": backend, "backend": BACKEND,
                           "selection_frozen_at_utc": selection["frozen_at_utc"]}, indent=2, sort_keys=True) + "\n"
    if frozen.exists() and json.loads(frozen.read_text())["config"] != config:
        raise SystemExit("This run directory was started with a different configuration.")
    if not frozen.exists():
        frozen.write_text(snapshot)
    deadline = time.perf_counter() + options.time_budget
    pending = [(config, str(options.custody), str(out), *job) for job in jobs
               if not (out / "_work" / ("%s.%d.json" % (job[0], job[2]))).exists()]
    print("%d trials planned, %d pending" % (len(jobs), len(pending)))
    with ProcessPoolExecutor(max_workers=options.workers) as pool:
        futures = []
        for job in pending:
            futures.append(pool.submit(_one, job))
        for future in futures:
            remaining = deadline - time.perf_counter()
            try:
                print(*future.result(timeout=max(remaining, 1)))
            except TimeoutError:
                print("Time budget reached. Run the same command again to continue.")
                for other in futures:
                    other.cancel()
                break
    left = [job for job in jobs if not (out / "_work" / ("%s.%d.json" % (job[0], job[2]))).exists()]
    print("remaining trials:", len(left))


def seal(options):
    out = options.out
    snapshot = json.loads((out / "run_config.json").read_text())
    config = snapshot["config"]
    _, jobs = plan(options, config)
    results = []
    for task_id, _, draw in jobs:
        source = out / "_work" / ("%s.%d.json" % (task_id, draw))
        if not source.exists():
            raise SystemExit("Missing trial %s draw %d. Finish collection before sealing." % (task_id, draw))
        results.append(json.loads(source.read_bytes()))
    metadata = {"synthetic": False, "trial_count": len(results), "sealed_at_utc": now(), "provider_calls": 0,
                "hosted_inference": False,
                "summed_trial_wall_seconds": sum(r["collection_wall_seconds"] for r in results),
                "host": snapshot["host"], "sandbox": snapshot["sandbox"]["bwrap_version"], "backend": snapshot["backend"]}
    print("Sealed %d trials, %d branch records." % seal_dataset(out, results, metadata))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=PILOT / "configs/mechanical_pilot.json")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("intake")
    one.add_argument("--checkout", type=Path, required=True)
    one.add_argument("--custody", type=Path, required=True)
    one.add_argument("--reserved", type=Path)
    one.set_defaults(run=intake)
    for name, function in (("collect", collect), ("seal", seal)):
        sub = commands.add_parser(name)
        sub.add_argument("--custody", type=Path, required=True)
        sub.add_argument("--out", type=Path, required=True)
        sub.add_argument("--tasks", type=int, default=0, help="first N selected tasks (default all five)")
        sub.add_argument("--draws", type=int, default=0)
        if name == "collect":
            sub.add_argument("--experiment", required=True)
            sub.add_argument("--workers", type=int, default=1)
            sub.add_argument("--time-budget", type=float, default=1e9, help="seconds before stopping cleanly")
        sub.set_defaults(run=function)
    options = parser.parse_args()
    options.run(options)
