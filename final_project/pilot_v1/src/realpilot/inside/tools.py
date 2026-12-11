"""Bounded execution of candidate programs on permitted cases. Standard library only."""
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

CHILD = Path(__file__).with_name("runner_child.py")
MEMORY_BYTES = 768 * 1024 * 1024
FILE_BYTES = 4 * 1024 * 1024


def _limits(cpu_seconds):
    def apply():
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
        resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_BYTES, FILE_BYTES))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.setsid()
    return apply


class Evaluator:
    """Run a candidate source text on cases in a fresh child process and count every run."""

    def __init__(self, workdir, target_file, entry, comparator, per_case_seconds, support_files=None):
        self.workdir = Path(workdir)
        self.target_file, self.entry, self.comparator = target_file, entry, comparator
        self.per_case_seconds = float(per_case_seconds)
        self.support_files = dict(support_files or {})
        self.evaluations = 0
        self.test_seconds = 0.0
        self.child_cpu_seconds = 0.0
        self.statuses = {"pass": 0, "fail": 0, "timeout": 0, "exception": 0, "crash": 0}

    def run(self, source, cases, fail_fast=True, trace=False):
        self.evaluations += 1
        folder = self.workdir / ("run%06d" % self.evaluations)
        target = folder / self.target_file
        target.parent.mkdir(parents=True, exist_ok=True)
        for name, text in self.support_files.items():
            other = folder / name
            other.parent.mkdir(parents=True, exist_ok=True)
            other.write_text(text, encoding="utf-8")
        target.write_text(source, encoding="utf-8")
        request = {"module_path": str(target), "entry": self.entry, "cases": cases,
                   "comparator": self.comparator, "per_case_seconds": self.per_case_seconds,
                   "fail_fast": fail_fast, "trace": trace}
        wall = self.per_case_seconds * (len(cases) + 1) + 2.0
        cpu = int(wall) + 1
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        started = time.perf_counter()
        results = None
        try:
            done = subprocess.run([sys.executable, "-I", "-S", "-B", str(CHILD)], input=json.dumps(request),
                                  capture_output=True, text=True, timeout=wall, cwd=str(folder), env={},
                                  preexec_fn=_limits(cpu))
            if done.returncode == 0:
                results = json.loads(done.stdout)["results"]
        except (subprocess.TimeoutExpired, ValueError, KeyError):
            results = None
        elapsed = time.perf_counter() - started
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        self.test_seconds += elapsed
        self.child_cpu_seconds += (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)
        if results is None:
            # A hard kill or a corrupted reply fails the first case and reports nothing else.
            results = [{"id": cases[0]["id"], "status": "crash", "observed": "child process did not report",
                        "seconds": elapsed}] if cases else []
        for path in sorted(folder.rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        folder.rmdir()
        for entry in results:
            self.statuses[entry["status"]] = self.statuses.get(entry["status"], 0) + 1
        return results

    def passes(self, source, cases):
        results = self.run(source, cases, fail_fast=True)
        good = len(results) == len(cases) and all(r["status"] == "pass" for r in results)
        return good, sum(r["status"] == "pass" for r in results)

    def usage(self):
        return {"candidate_evaluations": self.evaluations, "test_seconds": self.test_seconds,
                "child_cpu_seconds": self.child_cpu_seconds, "case_statuses": dict(self.statuses)}
