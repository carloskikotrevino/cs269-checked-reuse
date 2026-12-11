"""Local readiness inventory. Reads pins and host totals; never opens model credentials."""
import json
import os
import platform
import shutil
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def main():
    plan=json.loads((ROOT/"configs/pilot_plan.json").read_text())
    lock=json.loads((ROOT/"experiments/benchmark/source_lock.json").read_text())
    disk=shutil.disk_usage(ROOT)
    report={
        "python":platform.python_version(), "starter_python_supported":sys.version_info >= (3,11),
        "os":platform.system(),"architecture":platform.machine(),"logical_cpus":os.cpu_count(),
        "free_disk_bytes_volume_containing_handoff":disk.free,"docker_cli_on_path":bool(shutil.which("docker")),
        "docker_daemon_and_per_image_architecture":"unverified","public_issue_projection":"to be built by custodian",
        "private_evaluator_isolation":"unverified on real tasks","upstream_revision":lock["harness"]["revision"],
        "cohort_target":plan["maximum_tasks"],"real_runner":"not connected","provider_spend_authorized_usd":0,
        "real_dispatch_enabled":False,"next_artifact":"Record one-image measurements and signed limits on Kiko's host."
    }
    print(json.dumps(report,indent=2))
if __name__=="__main__":main()
