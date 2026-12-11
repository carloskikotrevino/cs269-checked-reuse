"""Launch only the trusted built-in fixture roles in a clean, empty working directory."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

SRC=Path(__file__).resolve().parents[1]
BOOTSTRAP=("import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); "
           "role=sys.argv.pop(1); runpy.run_module(role,run_name='__main__')")


def invoke(role, *, payload=None, arguments=(), timeout=20):
    if role not in {"paired.repair_worker","paired.private_eval"}:
        raise ValueError("Unknown fixture role")
    # Isolated mode ignores user site packages, Python environment settings and cwd
    # imports. Windows may require SystemRoot to launch a side-by-side assembly.
    environment={}
    if sys.platform=="win32" and "SystemRoot" in os.environ:
        environment["SystemRoot"]=os.environ["SystemRoot"]
    with TemporaryDirectory() as work:
        result=subprocess.run([sys.executable,"-I","-S","-B","-c",BOOTSTRAP,str(SRC),role,*arguments],
                              cwd=work,env=environment,input=json.dumps(payload) if payload is not None else "",
                              capture_output=True,check=True,text=True,encoding="utf-8",timeout=timeout)
    return json.loads(result.stdout)
