"""Host inventory for the real pilot. Reads local facts only. Opens no credential and pulls nothing."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

PILOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PILOT / "src"))
from realpilot.sandbox import detect  # noqa: E402


def command(arguments, limit=15):
    try:
        done = subprocess.run(arguments, capture_output=True, text=True, timeout=limit)
        return (done.stdout or done.stderr).strip().splitlines()[0][:200] if (done.stdout or done.stderr).strip() else ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "unavailable: " + type(exc).__name__


def memory():
    try:
        fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        return {"total_bytes": int(fields["MemTotal"].split()[0]) * 1024,
                "available_bytes": int(fields["MemAvailable"].split()[0]) * 1024}
    except (OSError, KeyError, ValueError):
        return {"total_bytes": None, "available_bytes": None, "note": "no /proc/meminfo on this system"}


def docker_daemon(docker):
    """Return (server description or None, reason). A CLI without a reachable daemon is not usable."""
    if not docker:
        return None, "docker CLI not on PATH"
    try:
        done = subprocess.run([docker, "info", "--format", "{{.ServerVersion}}|{{.OSType}}/{{.Architecture}}"],
                              capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, type(exc).__name__
    version = done.stdout.strip().split("|")[0]
    if done.returncode != 0 or not version:
        return None, (done.stderr.strip().splitlines() or ["daemon not reachable"])[-1][:200]
    return done.stdout.strip(), None


if __name__ == "__main__":
    docker = shutil.which("docker")
    daemon, why = docker_daemon(docker)
    disk = shutil.disk_usage(PILOT)
    print(json.dumps({
        "python": platform.python_version(), "python_supported": sys.version_info >= (3, 11),
        "system": platform.system(), "release": platform.release(), "architecture": platform.machine(),
        "logical_cpus": os.cpu_count(), "memory": memory(),
        "free_disk_bytes_on_pilot_volume": disk.free, "git": command(["git", "--version"]),
        "sandbox": detect(), "docker_cli": docker, "docker_daemon": daemon, "docker_daemon_unavailable_reason": why,
        "native_x86_64_linux": platform.system() == "Linux" and platform.machine() in ("x86_64", "AMD64"),
        "hosted_inference_enabled": False, "provider_spend_authorized_usd": 0,
        "note": "Image architecture, image sizes and registry access still need a live check with Kiko's approval.",
    }, indent=2))
