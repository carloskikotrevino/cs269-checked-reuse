"""Trusted blind/guided arithmetic repair. Its entire domain input is one JSON value on stdin."""
import json
from pathlib import Path
import sys
from time import process_time

from .model import Task,digest
from .mocks import repair


def execute(request):
    required={"task","candidate","seed","model","permissions","max_units","max_attempts","timeout_seconds"}
    if set(request) not in (required,required|{"diagnostic"}):
        raise ValueError("Unexpected repair request fields")
    if request["max_attempts"]!=1:raise ValueError("This mock performs one attempt")
    empty_workspace=not any(Path.cwd().iterdir())
    if not empty_workspace:raise ValueError("Trusted worker expected a fresh task directory")
    candidate=repair(Task(**request["task"]),dict(request["candidate"]),request["seed"],request.get("diagnostic"))
    return {"candidate":candidate,"receipt":{"request_sha256":digest(request),"input_fields":sorted(request),
            "empty_workdir":empty_workspace,"isolated_python":bool(sys.flags.isolated and sys.flags.no_site),
            "max_attempts":request["max_attempts"],"timeout_seconds":request["timeout_seconds"],
            "child_cpu_seconds":process_time()}}


if __name__=="__main__":
    print(json.dumps(execute(json.load(sys.stdin))))
