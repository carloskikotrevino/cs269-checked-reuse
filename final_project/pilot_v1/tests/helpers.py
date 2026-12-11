"""Two tiny authored tasks so the tests need no benchmark checkout and no network."""
import json
from pathlib import Path
import sys

PILOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PILOT / "src"))
from realpilot.sandbox import INSIDE, detect  # noqa: E402
from realpilot.store import bytes_of, digest, file_sha256, text_sha256, tree_digest  # noqa: E402

COUNT_BELOW = '''def count_below(values, limit):
    count = 0
    for value in values:
        if value <= limit:
            count += 1
    return count
'''
SUBTRACT_ALL = '''def subtract_all(start, values):
    result = start
    for value in values:
        result += value
    return result
'''
TASKS = {
    "toy__count_below": ("count_below", COUNT_BELOW, [
        ([[1, 2, 3], 2], 1), ([[1, 1, 1], 2], 3), ([[5, 6], 5], 0), ([[], 3], 0), ([[2], 2], 0), ([[0, -1], 0], 1)]),
    "toy__subtract_all": ("subtract_all", SUBTRACT_ALL, [
        ([10, [1, 2]], 7), ([1, [2, 3]], -4), ([0, []], 0), ([5, [5]], 0), ([3, [0]], 3)]),
}


def config(experiment="unit-test", **changes):
    cfg = json.loads((PILOT / "configs/mechanical_pilot.json").read_text())
    cfg["experiment_id"] = experiment
    cfg["worker_code_sha256"] = digest({p.name: file_sha256(p) for p in sorted(INSIDE.glob("*.py"))})
    cfg["environment_sha256"] = digest(["unit-test", cfg["worker_code_sha256"]])
    cfg.update(changes)
    return cfg


def bundles(private_dir):
    """Return public bundles and write the grader-only files, mirroring the custodian's layout."""
    out = {}
    Path(private_dir).mkdir(parents=True, exist_ok=True)
    for task_id, (entry, source, raw) in TASKS.items():
        target = "src/%s.py" % entry
        cases = [{"id": "%s-case%02d" % (entry, i), "input": a, "expected": e} for i, (a, e) in enumerate(raw)]
        issue = "`%s` returns a wrong value for some inputs.\n" % entry
        files = {target: source, "ISSUE.md": issue}
        task = {"task_id": task_id, "repository_id": "toy/" + entry, "repository_revision": "0" * 40,
                "problem_family": "authored-unit-test", "issue": issue, "target_file": target, "entry": entry,
                "comparator": "normalized_equality"}
        out[task_id] = {"task": task, "files": files, "workflow_cases": cases[:1], "diagnostic_cases": cases[1:2],
                        "base_tree_sha256": tree_digest(files), "issue_sha256": text_sha256(issue),
                        "public_tests_sha256": digest([cases[:1], cases[1:2]]),
                        "upstream": {"url": "authored", "commit": "0" * 40, "license": "none", "path": target},
                        "assignment": "unit-test"}
        private = {"task_id": task_id, "evaluator": "authored-cases/1", "contract": "all-cases-pass/1",
                   "comparator": "normalized_equality", "cases": cases,
                   "grader_only_case_ids": [c["id"] for c in cases[2:]], "reference_sha256": "0" * 64,
                   "excluded_cases": []}
        (Path(private_dir) / (task_id + ".json")).write_bytes(bytes_of(private))
    return out


BACKEND = detect()
