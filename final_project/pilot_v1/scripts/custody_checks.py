"""Test the actual worker boundary and the grading controls. Writes a JSON receipt.

1. Probe from inside a real worker sandbox: grader-only marker, sibling branch input, host home,
   container socket, inherited environment, network, read-only mounts.
2. Rebuild every selected base tree twice and compare digests with the sealed manifest.
3. Grading-side controls for the selected tasks: the reference patch must pass every feasible
   official case and the unchanged base must fail. These results stay with the grader.
4. If a sealed dataset is given: validate it, confirm that every blind request rebuilds from
   public records without a diagnostic, and that no branch ran outside the sandbox.

Exit status is non-zero when any check fails.
"""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

PILOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PILOT / "src"))
from realpilot import grader, quixbugs, records  # noqa: E402
from realpilot.inside.textpatch import make_patch  # noqa: E402
from realpilot.sandbox import detect, run_worker  # noqa: E402
from realpilot.store import candidate_blob, jsonl_read, save_blob, tree_digest  # noqa: E402


def boundary(backend):
    with TemporaryDirectory(prefix="grader-only-") as private, TemporaryDirectory(prefix="sibling-") as sibling:
        for folder, name in ((private, "PRIVATE_MARKER.txt"), (sibling, "request.json")):
            os.chmod(folder, 0o755)
            target = Path(folder) / name
            target.write_text("canary")
            os.chmod(target, 0o644)
        marker, other = str(Path(private) / "PRIVATE_MARKER.txt"), str(Path(sibling) / "request.json")
        request = {"role": "probe",
                   "paths": [marker, other, str(Path.home() / ".ssh" / "id_rsa"), str(Path.home() / ".bash_history"),
                             "/var/run/docker.sock", "/proc/1/environ", "/etc/passwd", "/task/request.json"],
                   "list": ["/", "/task", str(Path.home()), str(PILOT), str(Path(private)), "/opt/worker", "/mnt"],
                   "connect": [["1.1.1.1", 53], ["140.82.112.3", 443]], "resolve": ["github.com", "huggingface.co"],
                   "write": ["/task/x", "/opt/worker/inside/x", "/usr/x", "/work/scratch-ok"]}
        os.environ["KIKO_CUSTODY_SENTINEL"] = "do_not_inherit"
        reply, receipt = run_worker(request, wall_seconds=40, backend=backend)
        os.environ.pop("KIKO_CUSTODY_SENTINEL")
    checks = {
        "worker_started_in_sandbox": reply is not None and str(receipt["sandbox"]).startswith("bubblewrap"),
        "grader_only_marker_unreadable": reply["readable"][marker].startswith("DENIED"),
        "sibling_branch_input_unreadable": reply["readable"][other].startswith("DENIED"),
        "host_home_and_keys_unreadable": all(reply["readable"][p].startswith("DENIED") for p in request["paths"][2:4])
        and str(reply["listings"][str(Path.home())]).startswith("DENIED"),
        "container_socket_absent": reply["readable"]["/var/run/docker.sock"].startswith("DENIED"),
        "host_accounts_file_absent": reply["readable"]["/etc/passwd"].startswith("DENIED"),
        "environment_not_inherited": "KIKO_CUSTODY_SENTINEL" not in reply["environment"]
        and "do_not_inherit" not in reply["readable"]["/proc/1/environ"],
        "project_tree_invisible": str(reply["listings"][str(PILOT)]).startswith("DENIED"),
        "only_own_request_in_task_dir": reply["listings"]["/task"] == ["request.json"],
        "network_and_dns_blocked": all(v.startswith("BLOCKED") for v in reply["network"].values()),
        "inputs_and_worker_code_read_only": all(reply["writable"][p].startswith("DENIED") for p in request["write"][:3]),
        "scratch_is_writable": reply["writable"]["/work/scratch-ok"] == "WRITTEN",
        "unprivileged_user": reply["uid"] == 65534,
        "own_process_namespace": reply["pid_count"] is not None and reply["pid_count"] <= 3,
    }
    return checks, {"visible_root": reply["listings"]["/"], "environment": reply["environment"],
                    "network": reply["network"], "sandbox": receipt["sandbox"]}


def controls(custody, checkout, config, backend):
    selection = json.loads((custody / "selection.json").read_text())
    rows = []
    with TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        for task_id in selection["engineering"]:
            bundle = json.loads((custody / "public" / (task_id + ".json")).read_bytes())
            private = json.loads((custody / "private" / (task_id + ".json")).read_bytes())
            private["per_case_seconds"] = config["per_case_seconds"]
            rebuilt = [tree_digest(json.loads((custody / "public" / (task_id + ".json")).read_bytes())["files"]) for _ in range(2)]
            name = bundle["task"]["entry"]
            reference = quixbugs.with_newline((Path(checkout) / "correct_python_programs" / (name + ".py")).read_text())
            fixed = dict(bundle["files"], **{bundle["task"]["target_file"]: reference})
            root = {"task": bundle["task"], "files": bundle["files"]}
            gold = save_blob(scratch, "candidates", candidate_blob(bundle["base_tree_sha256"], make_patch(bundle["files"], fixed)))
            empty = save_blob(scratch, "candidates", candidate_blob(bundle["base_tree_sha256"], ""))
            cache = {}
            gold_grade = grader.grade_candidate(scratch, private, root, gold, config["wall_seconds"]["grade"], backend, cache)
            base_grade = grader.grade_candidate(scratch, private, root, empty, config["wall_seconds"]["grade"], backend, cache)
            rows.append({"task_id": task_id, "base_tree_rebuilds_to_sealed_digest": len(set(rebuilt)) == 1 and rebuilt[0] == bundle["base_tree_sha256"],
                         "reference_patch_passes": gold_grade[0] is True, "unchanged_base_fails": base_grade[0] is False,
                         "official_cases_graded": len(private["cases"]),
                         "no_git_history_in_public_tree": not any(".git" in path for path in bundle["files"])})
    return rows


def dataset(folder):
    counts = records.validate(folder)
    branches = jsonl_read(folder, "branches.jsonl")
    blind = [b for b in branches if b["action"] == "blind" and b["worker_receipt"]]
    guided = [b for b in branches if b["action"] == "guided" and b["worker_receipt"]]
    return {"validated_rows": counts,
            "blind_requests_without_diagnostic": sum("diagnostic" not in b["worker_receipt"]["input_fields"] for b in blind),
            "blind_requests": len(blind),
            "guided_requests_with_diagnostic": sum("diagnostic" in b["worker_receipt"]["input_fields"] for b in guided),
            "guided_requests": len(guided),
            "sandboxed_worker_receipts": sum(str(b["worker_receipt"]["sandbox"]).startswith("bubblewrap")
                                             for b in branches if b["worker_receipt"]),
            "worker_receipts": sum(b["worker_receipt"] is not None for b in branches)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--custody", type=Path, required=True)
    parser.add_argument("--checkout", type=Path, help="QuixBugs checkout for the grading-side controls")
    parser.add_argument("--data", type=Path, action="append", default=[], help="sealed dataset to audit")
    parser.add_argument("--config", type=Path, default=PILOT / "configs/mechanical_pilot.json")
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    backend = detect()
    if not backend["usable"]:
        raise SystemExit("No usable sandbox on this host: " + str(backend["reason"]))
    config = json.loads(options.config.read_text())
    checks, evidence = boundary(backend)
    report = {"sandbox": backend, "boundary_checks": checks, "boundary_evidence": evidence,
              "grading_controls": controls(options.custody, options.checkout, config, backend) if options.checkout else None,
              "datasets": {str(d.name): dataset(d) for d in options.data}}
    passed = all(checks.values())
    for row in report["grading_controls"] or []:
        passed = passed and all(v for k, v in row.items() if isinstance(v, bool))
    for audit in report["datasets"].values():
        passed = passed and audit["blind_requests_without_diagnostic"] == audit["blind_requests"] \
            and audit["guided_requests_with_diagnostic"] == audit["guided_requests"] \
            and audit["sandboxed_worker_receipts"] == audit["worker_receipts"]
    report["all_checks_passed"] = passed
    options.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"all_checks_passed": passed, "boundary_checks": checks}, indent=2))
    sys.exit(0 if passed else 1)
