# pilot_v1. Real execution backend and zero-spend engineering pilot

Kiko's engineering milestone for the final-candidate diagnosis study, 10 December 2026. Everything in this directory is new. Nothing in the original handoff was changed. The backend replaces the synthetic doubles in `src/paired` with real patches, real test execution in sandboxes, a separate grader and a resumable collector. It writes the same paired records, so `src/paired/analysis.py` scores them unchanged.

No model was called and no money was spent. The workers are deterministic search programs. Read [the protocol](PROTOCOL.md) for what was frozen and where this run departs from the handoff, [the engineering report](reports/ENGINEERING_REPORT.md) for measurements, and [the decision memo](reports/DECISION_MEMO.md) for what to do next.

| Purpose | Entry point |
|---|---|
| What was fixed in advance, deviations, development log | [PROTOCOL.md](PROTOCOL.md) |
| Milestone status, costs, custody tests, what failed | [reports/ENGINEERING_REPORT.md](reports/ENGINEERING_REPORT.md) |
| First milestone receipt and one hand-reconciled synthetic path | [reports/MILESTONE_1_RECEIPT.md](reports/MILESTONE_1_RECEIPT.md) |
| Record format 1.1 and how it extends the 1.0 contract | [reports/DATA_CONTRACT_1_1.md](reports/DATA_CONTRACT_1_1.md) |
| Review questions, costs and recommendation | [reports/DECISION_MEMO.md](reports/DECISION_MEMO.md) |
| What Kiko has to approve before any hosted or SWE-bench-Live run | [reports/AUTHORIZATION_REQUEST.md](reports/AUTHORIZATION_REQUEST.md) |
| Sealed data and scores | `runs/eng-one-task`, `runs/eng-five-task` and their `-analysis` directories |
| Five per-task case reports | `runs/eng-five-task-analysis/case_reports/` |

## Run it

Use Linux with Python 3.11 or later and bubblewrap (`bwrap`). No third-party Python package is needed. The collector refuses to run without a working sandbox. The unit tests that need the sandbox skip without it.

~~~sh
python3 -B -m unittest discover -s pilot_v1/tests -v
python3 pilot_v1/scripts/preflight.py

# Custodian side. Needs a QuixBugs checkout at commit 4257f44b0ff1181dedaedee6a447e133219fcebf.
git clone https://github.com/jkoppel/QuixBugs.git "$CUSTODY/QuixBugs"
git -C "$CUSTODY/QuixBugs" checkout --detach 4257f44b0ff1181dedaedee6a447e133219fcebf
python3 pilot_v1/scripts/run_pilot.py intake --checkout "$CUSTODY/QuixBugs" --custody NEW_CUSTODY_DIR

# Collection, seal, separate grading, analysis. Collection is resumable.
python3 pilot_v1/scripts/run_pilot.py collect --custody NEW_CUSTODY_DIR --out NEW_RUN --experiment my-run
python3 pilot_v1/scripts/run_pilot.py seal --custody NEW_CUSTODY_DIR --out NEW_RUN
python3 pilot_v1/scripts/grade_pilot.py --data NEW_RUN --private NEW_CUSTODY_DIR/private
python3 pilot_v1/scripts/analyze_pilot.py --data NEW_RUN --out NEW_RUN-analysis
python3 pilot_v1/scripts/custody_checks.py --custody NEW_CUSTODY_DIR --checkout "$CUSTODY/QuixBugs" --data NEW_RUN --out receipt.json
~~~

A new intake freezes a new selection for the host it runs on. The selection in `custody/mechanical-1` belongs to the host recorded in its `selection.json`. To score the shipped data again without collecting anything, run only the `analyze_pilot.py` line on `pilot_v1/runs/eng-five-task` with a fresh output directory.

## Layout

| Path | Contents |
|---|---|
| `src/realpilot/inside/` | Code that runs inside a worker sandbox. Standard library only. Mutation operators, bounded test runner, solver, repair and diagnostic workers, strict patch format. |
| `src/realpilot/sandbox.py` | bubblewrap launcher. Read-only allowlist of mounts, no network, no host home, no inherited environment, unprivileged user. A Python runtime outside the system directories is mounted at `/opt/python`. |
| `src/realpilot/collector.py` | Frozen workflow, checkpoint, six branches, diagnostic, supplementary control, seal. Holds no grading path. |
| `src/realpilot/grader.py` | Separate process. Checks the seal, applies sealed patches, runs the official cases in its own sandbox. |
| `src/realpilot/records.py` | Validator for sealed datasets. Rebuilds every repair request from public records and compares digests. |
| `src/realpilot/quixbugs.py` | Custodian intake, feasibility screen, case split, seeded selection and reserve. |
| `src/realpilot/swebench_live.py` | Public projection, prediction export and grade mapping for the pinned SWE-bench-Live harness. Tested on fabricated rows only. |
| `src/realpilot/ledger.py` | Spending ledger and broker for hosted inference. Disabled by default. No live transport ships. |
| `custody/mechanical-1/` | Public bundles for 31 eligible tasks, grader-only bundles, public projection, frozen selection, reserve ledger. |
| `runs/` | Sealed datasets with content-addressed states and candidates, grades, and analysis outputs. |
| `reports/receipts/` | Test log, preflight, custody check and replay receipts, upstream pin check. |

QuixBugs is distributed under the MIT license by James Koppel. The bundles under `custody/` contain program text and test cases from that repository and keep its license terms.
