"""Plot recorded cost versus correct deliveries without additional Python dependencies."""

import argparse
import csv
from html import escape
import json
import math
from pathlib import Path

LABELS = {
    "solve_test_escalate": "Original solve/test/escalate",
    "larger_initial": "Larger initial allocation",
    "always_review_repair": "Always review and repair",
    "blind_retry": "Blind retry",
    "full_restart": "Full restart",
    "executable_failure_rule": "Existing failure rule",
    "public_pass_or_abstain": "Public pass or abstain",
    "informed_blind": "Informed choice, blind repair",
    "informed_guided": "Informed choice, guided repair",
}


def plot(directory, out):
    run = json.loads((directory / "run.json").read_text())
    with (directory / "frontier.csv").open(newline="") as f:
        points = list(csv.DictReader(f))
    maximum = max(1, math.ceil(max(float(row["mean_units"]) for row in points)))
    height = 144 + 35 * len(points) + 78
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="920" height="{height}" '
        f'viewBox="0 0 920 {height}" role="img" aria-labelledby="title desc">',
        '<title id="title">Cost and correct deliveries by fixed policy</title>',
        '<desc id="desc">Each policy is one row. In the success panel a line between two points gives '
        "the identification interval from missing grades. The right panel gives mean per-task work.</desc>",
        "<style>text{font-family:Arial,sans-serif;fill:#1a2731} .label{font-size:14px} "
        ".tick{font-size:12px;fill:#51616d}.heading{font-size:15px;font-weight:bold}</style>",
        '<rect width="100%" height="100%" fill="white"/>',
    ]

    def text_at(x, y, s, style="label", anchor="start"):
        svg.append(
            f'<text x="{x}" y="{y}" class="{style}" text-anchor="{anchor}">{escape(str(s))}</text>'
        )

    def line(x, y, end_x, end_y, color, width=1):
        svg.append(
            f'<line x1="{x}" y1="{y}" x2="{end_x}" y2="{end_y}" stroke="{color}" stroke-width="{width}"/>'
        )

    def dot(x, y, color):
        svg.append(f'<circle cx="{x}" cy="{y}" r="4" fill="{color}"/>')

    title = "Synthetic policy replay" if run["synthetic"] else "Paired policy replay"
    svg.append(f'<text x="30" y="36" font-size="24" font-weight="bold">{title}</text>')
    text_at(
        30,
        64,
        f"{run['unique_tasks']} tasks in {run['unique_repositories']} repositories. "
        "Each task has equal weight.",
    )
    text_at(30, 105, "Deployment policy", "heading")
    text_at(350, 105, "Correct deliveries per task", "heading")
    text_at(665, 105, "Mean work units", "heading")
    for index, row in enumerate(points):
        y = 144 + 35 * index
        cost = float(row["mean_units"])
        low = float(row["correct_rate_low"])
        high = float(row["correct_rate_high"])
        color = {
            "efficient": "#16634d",
            "dominated": "#68747a",
            "unresolved": "#965627",
        }[row["pareto_status"]]
        line(30, y + 17, 887, y + 17, "#ebeff1")
        text_at(30, y + 5, LABELS.get(row["policy"], row["policy"]))
        line(350, y, 575, y, "#dce4e7")
        line(665, y, 850, y, "#dce4e7")
        line(350 + 225 * low, y, 350 + 225 * high, y, color, 3)
        dot(350 + 225 * low, y, color)
        if high != low:
            dot(350 + 225 * high, y, color)
        dot(665 + 185 * cost / maximum, y, color)
        text_at(886, y + 4, f"{cost:.2f}", "tick", "end")
    ticks_y = 164 + 35 * (len(points) - 1) + 18
    for i in range(5):
        text_at(350 + 225 * i / 4, ticks_y, f"{i * 25}%", "tick", "middle")
    for i in (0, 1, 2):
        text_at(665 + 185 * i / 2, ticks_y, f"{maximum * i / 2:g}", "tick", "middle")
    text_at(
        30,
        ticks_y + 39,
        "Green points are Pareto efficient. Gray points are dominated. "
        "A horizontal segment shows uncertainty from a missing grade.",
        "tick",
    )
    svg.append("</svg>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(svg) + "\n", encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--analysis", type=Path, default=Path("results/synthetic"))
    p.add_argument(
        "--out", type=Path, default=Path("figures/synthetic_policy_tradeoff.svg")
    )
    args = p.parse_args()
    plot(args.analysis, args.out)
