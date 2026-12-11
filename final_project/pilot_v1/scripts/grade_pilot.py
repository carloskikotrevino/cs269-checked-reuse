"""Start the grader as a separate process with a scrubbed environment.

The collector never imports the grader. This launcher is the only place where the sealed public
dataset and the grader-only bundle directory meet.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

PILOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True, help="sealed public dataset")
    parser.add_argument("--private", type=Path, required=True, help="grader-only bundle directory")
    options = parser.parse_args()
    config = json.loads((options.data / "run_config.json").read_text())["config"]
    if (options.data / "private" / "grades.jsonl").exists():
        raise SystemExit("This dataset is already graded. Grades are written once.")
    done = subprocess.run([sys.executable, "-I", "-B", "-c",
                           "import sys; sys.path.insert(0, sys.argv.pop(1)); import runpy; "
                           "runpy.run_module('realpilot.grader', run_name='__main__')",
                           str(PILOT / "src"), "--data", str(options.data.resolve()),
                           "--private", str(options.private.resolve()),
                           "--per-case-seconds", str(config["per_case_seconds"])],
                          capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}, cwd="/")
    if done.returncode != 0:
        raise SystemExit(done.stderr[-2000:])
    timing = json.loads(done.stdout)
    metadata = options.data / "collection_metadata.json"
    merged = json.loads(metadata.read_text()) | timing
    metadata.write_text(json.dumps(merged, sort_keys=True, separators=(",", ":")) + "\n")
    print(json.dumps(timing))
