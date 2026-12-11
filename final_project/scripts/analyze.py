"""Replay nine fixed policies and score their paired, resource-limited outcomes."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from paired.analysis import run

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("examples/synthetic"))
    parser.add_argument("--out", type=Path, default=Path("results/synthetic"))
    parser.add_argument("--reward", type=float, default=100)
    parser.add_argument("--loss", type=float, default=100)
    parser.add_argument("--seed", type=int, default=269)
    parser.add_argument("--replicates", type=int, default=1000)
    args = parser.parse_args()
    m = run(args.data, args.out, args.reward, args.loss, args.seed, args.replicates)
    print(
        f"{m['unique_trials']} matched trials, {m['unique_tasks']} tasks, "
        f"{m['unique_repositories']} repositories, {m['policy_evaluations']} policy evaluations"
    )
