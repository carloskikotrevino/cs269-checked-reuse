"""Development and test helper. NOT part of the runtime component.

Wraps the supplied local executor (reference/diagnostic_workflow.py: execute)
as the execute_stage callback, so checks.py and run_checked.py can be
developed and tested without Anik's executors.

P and H here are the reference's two handwritten, deliberately limited
procedures. Neither is a language model and nothing in this file calls one.

checks.py and run_checked.py do not import this file. The reference module it
loads also contains the offline evaluator (audit, reference_stage,
reference_cents); only tests and the demo use those, after a run has finished.

The reference file is read and executed in memory, so nothing (not even a
__pycache__ folder) is written into reference/. Its main() is never called.
"""
import os
import types
from pathlib import Path

# The starter pack root (the folder holding reference/ and examples/). Set
# KIKO_PACK_ROOT if this component folder is moved somewhere else.
PACK_ROOT = Path(os.environ.get("KIKO_PACK_ROOT") or Path(__file__).resolve().parents[1])
REFERENCE_FILE = PACK_ROOT / "reference" / "diagnostic_workflow.py"


def _load_reference():
    if not REFERENCE_FILE.is_file():
        raise FileNotFoundError(
            f"{REFERENCE_FILE} not found. Set KIKO_PACK_ROOT to the starter pack "
            "folder that contains reference/ and examples/.")
    module = types.ModuleType("reference_diagnostic_workflow")
    module.__file__ = str(REFERENCE_FILE)
    exec(compile(REFERENCE_FILE.read_text(), str(REFERENCE_FILE), "exec"), module.__dict__)
    return module


reference = _load_reference()


async def execute_stage(stage, received, root, implementation):
    """The reference's handwritten P/H executor behind the callback interface."""
    return reference.execute(stage, received, root, implementation)
