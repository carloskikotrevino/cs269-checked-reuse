"""Sandbox entry point. Reads /task/request.json (or stdin), writes one JSON reply to stdout.

The supervisor mounts this directory read-only together with a per-worker input directory.
The worker gets no network, no host home, no environment and a disposable scratch directory.
"""
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from inside import providers  # noqa: E402

ROLES = {"solve": providers.solve, "repair": providers.repair, "diagnose": providers.diagnose,
         "public_test": providers.public_test}


def probe(request, workdir):
    """Report what this worker can actually reach. Used only by the custody checks."""
    report = {"readable": {}, "listings": {}, "environment": sorted(os.environ), "network": {},
              "writable": {}, "uid": os.getuid(), "pid_count": None}
    for path in request.get("paths", []):
        try:
            with open(path, "rb") as stream:
                report["readable"][path] = stream.read(64).decode("utf-8", "replace")
        except OSError as exc:
            report["readable"][path] = "DENIED:" + type(exc).__name__
    for path in request.get("list", []):
        try:
            report["listings"][path] = sorted(os.listdir(path))[:200]
        except OSError as exc:
            report["listings"][path] = "DENIED:" + type(exc).__name__
    for host, port in request.get("connect", []):
        try:
            socket.create_connection((host, port), timeout=2).close()
            report["network"]["%s:%s" % (host, port)] = "OPEN"
        except OSError as exc:
            report["network"]["%s:%s" % (host, port)] = "BLOCKED:" + type(exc).__name__
    for name in request.get("resolve", []):
        try:
            socket.getaddrinfo(name, 443)
            report["network"]["dns:" + name] = "RESOLVED"
        except OSError as exc:
            report["network"]["dns:" + name] = "BLOCKED:" + type(exc).__name__
    for path in request.get("write", []):
        try:
            with open(path, "w") as stream:
                stream.write("probe")
            report["writable"][path] = "WRITTEN"
        except OSError as exc:
            report["writable"][path] = "DENIED:" + type(exc).__name__
    try:
        report["pid_count"] = len([p for p in os.listdir("/proc") if p.isdigit()])
    except OSError:
        pass
    return report


def main():
    source = Path("/task/request.json")
    request = json.loads(source.read_text(encoding="utf-8")) if source.is_file() else json.load(sys.stdin)
    started, cpu = time.perf_counter(), time.process_time()
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as workdir:
        role = request["role"]
        reply = probe(request, workdir) if role == "probe" else ROLES[role](request, workdir)
    reply["worker"] = {"role": role, "wall_seconds": time.perf_counter() - started,
                       "own_cpu_seconds": time.process_time() - cpu,
                       "isolated_python": bool(sys.flags.isolated and sys.flags.no_site),
                       "cwd": os.getcwd(), "input_fields": sorted(request)}
    sys.stdout.write(json.dumps(reply))


if __name__ == "__main__":
    main()
