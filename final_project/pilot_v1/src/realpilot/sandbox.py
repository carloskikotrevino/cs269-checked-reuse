"""Launch one worker in a bubblewrap sandbox with an explicit allowlist of read-only mounts.

What the worker can see: system libraries and the Python runtime (read-only), the ``inside``
worker code (read-only), its own input directory (read-only) and two empty tmpfs scratch
directories. It has its own user, PID, IPC, UTS and network namespaces, so there is no network,
no host home directory, no container socket, no inherited environment and no sibling workspace.
A hash or a fresh directory alone would not give that boundary.
"""
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import tempfile
import time

from .store import digest

INSIDE = Path(__file__).resolve().parent / "inside"
SYSTEM_DIRS = ("/usr", "/lib", "/lib64", "/bin", "/sbin")
MAX_REPLY_BYTES = 8 * 1024 * 1024


class SandboxUnavailable(RuntimeError):
    pass


def detect():
    """Describe the sandbox backend on this host without running any task code."""
    path = shutil.which("bwrap")
    info = {"backend": None, "bwrap_path": path, "bwrap_version": None, "usable": False, "reason": None}
    if not path:
        info["reason"] = "bubblewrap (bwrap) is not installed"
        return info
    try:
        info["bwrap_version"] = subprocess.run([path, "--version"], capture_output=True, text=True,
                                               timeout=10).stdout.strip()
        check = subprocess.run(_command("/", [], None) + [_runtime()[1], "-I", "-S", "-c", "print('ok')"],
                               capture_output=True, text=True, timeout=20)
        info["usable"] = check.returncode == 0 and check.stdout.strip() == "ok"
        info["reason"] = None if info["usable"] else (check.stderr.strip()[:300] or "sandbox self-test failed")
    except (OSError, subprocess.TimeoutExpired, SandboxUnavailable) as exc:
        info["reason"] = str(exc) or type(exc).__name__
    info["backend"] = "bubblewrap" if info["usable"] else None
    return info


def _python():
    return str(Path(sys.executable).resolve())


def _runtime():
    """Return (bind arguments, interpreter path as seen inside the sandbox).

    A runtime under the system directories keeps its path. Any other runtime, for example one that
    a tool installed under a home directory, is mounted at /opt/python, so that no part of the home
    directory path exists inside the sandbox.
    """
    binds = []
    for folder in SYSTEM_DIRS:
        if Path(folder).is_symlink():
            binds += ["--symlink", os.readlink(folder), folder]
        elif Path(folder).is_dir():
            binds += ["--ro-bind", folder, folder]
    executable, prefix = Path(_python()), Path(sys.base_prefix).resolve()
    if any(str(prefix) == d or str(prefix).startswith(d + "/") for d in SYSTEM_DIRS):
        return binds, str(executable)
    try:
        inside = "/opt/python/" + str(executable.relative_to(prefix))
    except ValueError:
        raise SandboxUnavailable("The Python executable is outside its own prefix; cannot mount it safely") from None
    return binds + ["--ro-bind", str(prefix), "/opt/python"], inside


def _command(task_dir, extra_ro, private_dir):
    command = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
               "--uid", "65534", "--gid", "65534", "--hostname", "worker", "--clearenv",
               "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8",
               "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/work", "--chdir", "/work"]
    command += _runtime()[0]
    if task_dir != "/":
        command += ["--ro-bind", str(INSIDE), "/opt/worker/inside", "--ro-bind", str(task_dir), "/task"]
    for source, target in extra_ro:
        command += ["--ro-bind", str(source), str(target)]
    if private_dir is not None:
        command += ["--ro-bind", str(private_dir), "/private"]
    return command


def mounts_description(private=False):
    visible = ["system libraries and Python runtime (read-only)", "/opt/worker/inside (read-only worker code)",
               "/task (read-only, this worker's inputs only)", "/work and /tmp (empty tmpfs, discarded)"]
    if private:
        visible.append("/private (read-only, grader only)")
    return visible


def run_worker(request, *, wall_seconds, private_dir=None, allow_unsandboxed=False, backend=None):
    """Run one worker role. Returns (reply or None, receipt). Never raises on worker failure."""
    backend = backend or detect()
    payload = json.dumps(request, ensure_ascii=False, sort_keys=True)
    receipt = {"request_sha256": digest(request), "input_fields": sorted(request), "role": request.get("role"),
               "wall_limit_seconds": wall_seconds, "exit_status": None, "failure": None,
               "network": None, "visible": None, "sandbox": None}
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="realpilot-in-") as task_dir:
        os.chmod(task_dir, 0o755)
        target = Path(task_dir) / "request.json"
        target.write_text(payload, encoding="utf-8")
        os.chmod(target, 0o644)
        if backend["usable"]:
            command = _command(task_dir, [], private_dir) + [_runtime()[1], "-I", "-S", "-B", "/opt/worker/inside/worker.py"]
            receipt.update(sandbox="bubblewrap " + str(backend["bwrap_version"]), network="unshared namespace",
                           visible=mounts_description(private_dir is not None),
                           launch_sha256=digest([c for c in command if not c.startswith(tempfile.gettempdir())]))
            cwd, env, stdin = None, {"PATH": "/usr/bin:/bin"}, None
        elif allow_unsandboxed:
            # Trusted-code fallback for hosts without bubblewrap. It gives a scrubbed environment and an
            # empty working directory only. It is not a custody boundary and is never used for collection.
            command = [_python(), "-I", "-S", "-B", str(INSIDE / "worker.py")]
            receipt.update(sandbox="none (trusted code, scrubbed environment)", network="NOT isolated",
                           visible=["entire host filesystem"])
            cwd, env, stdin = tempfile.mkdtemp(prefix="realpilot-cwd-"), {}, payload
        else:
            raise SandboxUnavailable(backend["reason"] or "no sandbox backend")
        reply = None
        try:
            done = subprocess.run(command, input=stdin, capture_output=True, text=True, timeout=wall_seconds,
                                  cwd=cwd, env=env, start_new_session=True)
            receipt["exit_status"] = done.returncode
            if done.returncode != 0:
                receipt["failure"] = "worker_exit:" + done.stderr.strip()[-300:]
            elif len(done.stdout.encode("utf-8", "replace")) > MAX_REPLY_BYTES:
                receipt["failure"] = "reply_too_large"
            else:
                reply = json.loads(done.stdout)
        except subprocess.TimeoutExpired:
            receipt["failure"] = "timeout"
        except ValueError:
            receipt["failure"] = "malformed_reply"
        finally:
            if cwd and not backend["usable"]:
                shutil.rmtree(cwd, ignore_errors=True)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    receipt["wall_seconds"] = time.perf_counter() - started
    receipt["cpu_seconds"] = (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)
    if reply is not None:
        receipt["worker"] = reply.pop("worker", None)
    return reply, receipt
