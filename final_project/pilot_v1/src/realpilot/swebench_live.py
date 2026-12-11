"""SWE-bench-Live adapter: custody-side projection, prediction export and grade mapping.

Status: prepared and unit tested on fabricated rows only. No real benchmark row, image or
evaluator run has passed through this module. The interface follows the pinned harness
(microsoft/SWE-bench-Live at f04ca5c1, evaluation/evaluation.py sha256 3f354c78...):

* a rollout may read only ``problem_statement`` and the task image;
* predictions are one JSON object ``{instance_id: {"model_patch": "<git diff>"}}`` passed as
  ``--patch_dir <file>``;
* ``results.json`` lists success_ids, failure_ids, incomplete_ids, error_ids and empty_patch_ids.

The full row holds the reference patch, the test patch and the expected test outcomes. Only the
custodian process may open it. ``project`` returns the exact field set that
``scripts/freeze_pilot.py`` accepts and nothing else.
"""
from hashlib import sha256
import json
from pathlib import Path
import re

from .store import digest, jsonl_read, read_blob

HARNESS_REVISION = "f04ca5c17493fea076b3ae0eee7d21916c074bda"
SOLVER_FIELDS = ("instance_id", "problem_statement")
ANSWER_FIELDS = ("patch", "test_patch", "FAIL_TO_PASS", "PASS_TO_PASS", "hints_text", "hint", "hints",
                 "pull_number", "merge_commit", "fix_commit", "resolved_by", "difficulty")
SECURITY = re.compile(
    r"\b(cve-\d{4}-\d+|vulnerab\w*|exploit\w*|security (issue|fix|bug|advisory|hole)|xss|csrf|ssrf|rce|"
    r"sql injection|command injection|path traversal|directory traversal|privilege escalation|"
    r"auth(entication|orization)? bypass|access control|sandbox escape|deserializ\w* attack|"
    r"denial of service|redos|credential leak|secret leak)\b", re.IGNORECASE)
NETWORK = re.compile(r"\b(requires? (internet|network) access|live (api|server|endpoint)|docker-in-docker)\b",
                     re.IGNORECASE)
SOLUTION_LEAK = re.compile(r"(^|\n)(diff --git |--- a/|\+\+\+ b/|@@ -\d+)")


def screen(problem_statement):
    """Public-text feasibility reasons. An empty string means no exclusion from the text alone."""
    if not isinstance(problem_statement, str) or not problem_statement.strip():
        return "missing issue text"
    if SECURITY.search(problem_statement):
        return "security-related issue text"
    if NETWORK.search(problem_statement):
        return "needs a network service or privileged host access"
    if SOLUTION_LEAK.search(problem_statement):
        return "issue text contains a patch-like solution"
    return ""


def repository_of(row):
    return row.get("repo") or row["instance_id"].rsplit("-", 1)[0].replace("__", "/")


def project(row, image_digest, public_tests, exposed_reason=""):
    """One line of the public feasibility projection. Uses public fields and image metadata only.

    ``image_digest`` is the registry digest resolved by the custodian (``sha256:<64 hex>``).
    ``public_tests`` is the allowlist of tests that already exist at the base commit.
    """
    reason = exposed_reason or screen(row.get("problem_statement"))
    if not reason and not re.fullmatch(r"[0-9a-f]{40}", str(row.get("base_commit", ""))):
        reason = "base commit is not a full Git object ID"
    if not reason and not public_tests:
        reason = "no bounded public test available at the base commit"
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", str(image_digest)):
        raise ValueError("Resolve the immutable image digest before projecting " + row["instance_id"])
    return {"task_id": row["instance_id"], "repository_id": repository_of(row),
            "base_commit": row.get("base_commit") or "0" * 40, "image_digest": image_digest,
            "issue_sha256": sha256(str(row.get("problem_statement", "")).encode("utf-8")).hexdigest(),
            "public_tests_sha256": digest(sorted(public_tests or [])), "eligible": not reason, "reason": reason}


def solver_view(row):
    """The only dataset fields a solver or diagnostic may receive."""
    view = {key: row[key] for key in SOLVER_FIELDS}
    leaked = [key for key in view if key in ANSWER_FIELDS]
    if leaked:
        raise ValueError("Answer-bearing field in solver view: " + ", ".join(leaked))
    return view


def export_predictions(folder, out_dir, instance_of_task):
    """Write one prediction file per (action, draw) from a sealed dataset. Returns the file list.

    A branch that did not complete has no prediction and is left out of its file.
    """
    folder, out_dir = Path(folder), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    trials = {t["trial_id"]: t for t in jsonl_read(folder, "trials.jsonl")}
    files = {}
    for branch in jsonl_read(folder, "branches.jsonl"):
        if branch["execution_status"] != "completed":
            continue
        trial = trials[branch["trial_id"]]
        patch = read_blob(folder, "candidates", branch["candidate_id"])["patch"]
        key = "predictions_%s_draw%d.json" % (branch["action"], trial["draw"])
        files.setdefault(key, {})[instance_of_task[trial["task_id"]]] = {
            "model_patch": patch, "trial_id": trial["trial_id"], "candidate_id": branch["candidate_id"]}
    written = []
    for name, predictions in sorted(files.items()):
        target = out_dir / name
        with target.open("x", encoding="utf-8") as stream:
            json.dump(predictions, stream, indent=1, sort_keys=True)
        written.append(target)
    return written


def evaluator_command(dataset_jsonl, prediction_file, log_dir):
    return ["python", "-m", "evaluation.evaluation", "--dataset", str(dataset_jsonl), "--platform", "linux",
            "--patch_dir", str(prediction_file), "--output_dir", str(log_dir), "--workers", "1", "--overwrite", "0"]


def map_results(results, instance_id):
    """Map one instance in the harness's results.json to (correctness, evaluation_status)."""
    if instance_id in results.get("success_ids", []):
        return True, "graded"
    if instance_id in results.get("failure_ids", []) or instance_id in results.get("empty_patch_ids", []):
        return False, "graded"
    # Incomplete runs, harness errors and instances the harness never reported stay unknown.
    return None, "infrastructure_failure"
