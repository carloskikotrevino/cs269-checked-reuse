# Engineering report for the first milestone

Kiko Trevino, 10 December 2026. Measured facts first, then what failed and what is blocked. Numbers come from the sealed run `runs/eng-five-task` and its analysis directory unless stated otherwise. Five tasks from one exposed repository show that the instrument works. They do not show that any policy is better.

## What was built and what was run

A real execution backend now sits beside the synthetic fixture. It seals complete patches, runs every worker in a bubblewrap sandbox with no network, restores branches from content-addressed checkpoints, grades sealed patches in a separate process and exports the paired records that Anik's analysis reads. It was exercised end to end on five QuixBugs Python programs with workers that use no language model. The hosted SWE-bench-Live pilot did not run. The dataset host was unreachable, there was no Docker daemon and no spending was authorized. The [protocol](../PROTOCOL.md) lists every departure.

| Order in KIKO_TASKS | Status | Evidence |
|---|---|---|
| 1. Verify package, tests, trace one branch | Done on Kiko's machine | [Milestone receipt](MILESTONE_1_RECEIPT.md) |
| 2. Inspect benchmark, evaluator and machine | Partly done | Pins verified in [upstream_pin_check.json](receipts/upstream_pin_check.json). Two Linux hosts inventoried. Kiko's native macOS host, image sizes and image architecture are unmeasured. |
| 3. Intake projection, isolated workspace, five IDs, reserve | Done on the substitute benchmark | `custody/mechanical-1/selection.json`. The SWE-bench-Live projection is written and tested on fabricated rows. |
| 4. Real patch executor and public-test adapter | Done with bubblewrap in place of Docker | [custody_checks_cloud_x86_64.json](receipts/custody_checks_cloud_x86_64.json) |
| 5. Frozen initial cascade and saved final patch | Done with zero-inference solvers | `runs/eng-five-task/artifacts/` |
| 6. Bounded diagnostic provider | Done as an executable diagnostic | `runs/eng-five-task/diagnostics.jsonl` |
| 7. Six branches with matched repairs | Done | `runs/eng-five-task/branches.jsonl` |
| 8. Resource admission and usage reporting | Unit budget enforced on every path. Hosted spending ledger written and tested with a fake transport. No live transport exists. | `src/realpilot/ledger.py`, [authorization request](AUTHORIZATION_REQUEST.md) |
| 9. Seal, grade separately, export, run the analysis | Done | `runs/eng-five-task-analysis/` |
| 10. Repeat on five tasks, report, decision memo | Done on the substitute benchmark | This report, five case reports, [decision memo](DECISION_MEMO.md) |

## Installation and hosts

| Host | Python | CPU and memory | Sandbox | Docker | Used for |
|---|---|---|---|---|---|
| Linux VM of the Claude desktop app on Kiko's Mac, aarch64 | 3.12.16 installed with uv beside the system 3.10.12 | 4 logical CPUs, about 4 GB RAM | bubblewrap 0.6.1, usable | No CLI | Package verification, all starter checks, the new test suite, custody probes and an independent replay of the five-task run |
| Claude cloud session container, x86_64 | 3.12.3 | 2 logical CPUs, 8.4 GB RAM | bubblewrap 0.9.0 installed from the Ubuntu archive | CLI present, no daemon | Backend development, all pilot runs in this report |

Kiko's computer went offline partway through the session, so the pilot ran in the cloud container. Nothing outside the Python standard library is needed. The handoff's 15 tests and 59 historical checker tests (one skip) passed on Kiko's machine. The new suite has 18 tests. 17 passed in the cloud container. One was skipped because the original `scripts/freeze_pilot.py` was not present in that working copy. After Kiko's computer came back, all 18 passed on Kiko's machine inside the handoff, including the test that feeds the public projection to the original freezer.

While the computer was offline the analysis ran against a working copy of `src/paired` that had been retyped from the handoff. Rescoring the sealed data on Kiko's machine with the original `src/paired/analysis.py` reproduced all twelve analysis tables and summaries and the five case reports byte for byte, so the numbers below are what the original code computes.

## Intake, selection and reserve

The custodian listed 40 QuixBugs programs at commit 4257f44b. Nine graph programs have no JSON case file and were excluded for that reason. All other 31 were eligible. Four official cases across three tasks were dropped because the reference program needs more than 20 percent of the 0.25 second limit. The seeded rank selected `next_palindrome`, `sieve`, `lcs_length`, `bucketsort` and `to_base`. The other 26 tasks form an untouched reserve. No solver, diagnostic or repair has run on them.

## Custody and leakage tests

All 14 boundary checks passed from inside a real worker sandbox. A grader-only marker, a sibling branch's input, the host home directory, the project tree and a container socket path were unreadable. The environment held three variables set by the launcher and no inherited sentinel. TCP connections and DNS lookups failed. The input directory and worker code were read-only. The worker ran as an unprivileged user in its own process namespace.

Grading-side controls passed for all five tasks. The reference patch passed every feasible official case, the unchanged base failed, and each base tree rebuilt twice to its sealed digest. The validator rebuilt all 20 blind repair requests from sealed public records without a diagnostic and matched their digests to the worker receipts. All 20 guided requests carried the diagnostic. All 60 worker receipts on branches report the sandbox. Blind repair finished before the diagnostic existed in every trial.

The same probes found a gap on Kiko's machine. The Python runtime there is installed under the home directory, and the first launcher mounted it at its own path. The chain of directories leading to the runtime was therefore visible inside the sandbox, read-only and with nothing else in it. Keys, history files, the scratch area and the project folder stayed unreadable. The launcher now mounts any runtime outside the system directories at `/opt/python`. After that change all 14 probes pass on both hosts. The sealed run was collected on the host whose runtime sits under `/usr`, so it was not affected. The receipts from [before](receipts/custody_checks_kiko_vm_aarch64_before_fix.json) and [after](receipts/custody_checks_kiko_vm_aarch64.json) the change are both kept.

Two independent collections of each sealed run on the first host produced identical state objects, candidate objects, statuses, fees, diagnostic outputs and grades ([replay receipt](receipts/replay_determinism_cloud_x86_64.json)). A separate intake, collection and grading on Kiko's machine, with a different CPU architecture, Python patch release and bubblewrap version, reproduced the public bundles of all 31 tasks, the same selection, and every state, candidate, fee, evaluation count, diagnostic output, grade and policy table ([cross-host receipt](receipts/cross_host_replay_kiko_vm_aarch64.json)). That replay took 173 wall seconds and 149 CPU seconds, against 235 and 219 in the container.

## Outcomes on 20 trials (5 tasks, 4 draws each, 1 repository)

| Quantity | Count |
|---|---:|
| Final candidates produced by the fallback solver | 20 of 20 |
| Final candidates that pass the visible cases | 16 |
| Initially correct under the official cases | 12 |
| Initially wrong | 8 |
| Wrong although the visible cases pass | 4 |
| Diagnostic reported a reproduced failure | 8, all on wrong candidates |
| Diagnostic failures on candidates that had passed the visible cases | 4 |
| Diagnostic failures on correct candidates | 0 of 12 |

| Recovery among the 8 initially wrong | Blind | Guided | Restart | Larger initial | Front-loaded control |
|---|---:|---:|---:|---:|---:|
| Became correct | 0 | 3 | 0 | 0 | 4 |
| Correct candidates turned wrong (of 12) | 0 | 0 | 0 | 0 | 0 |

Blind and guided repair disagreed on three trials, all in favor of guided and all on `sieve`. Restart never succeeded where the workflow had failed. `next_palindrome` was never solved by any arm. Its fix subtracts one from a call that is an operand of a multiplication. The edit sets apply plus or minus one only to indexes, call arguments, comparison operands, return values and assigned values, so the fix lies outside the search space.

## Policy replay with Anik's frozen analysis

Task-weighted means, reward and loss 100, fees in work units.

| Policy | Correct | Wrong | Abstained | Mean fee | Mean utility |
|---|---:|---:|---:|---:|---:|
| solve_test_escalate | 12 | 8 | 0 | 3.82 | 16.18 |
| larger_initial | 12 | 8 | 0 | 4.67 | 15.33 |
| blind_retry | 12 | 8 | 0 | 4.71 | 15.29 |
| full_restart | 12 | 8 | 0 | 7.24 | 12.76 |
| executable_failure_rule | 12 | 8 | 0 | 4.63 | 15.37 |
| public_pass_or_abstain | 12 | 4 | 4 | 3.82 | 36.18 |
| informed_blind | 12 | 8 | 0 | 4.72 | 15.28 |
| always_review_repair | 15 | 5 | 0 | 5.19 | 44.81 |
| informed_guided | 15 | 5 | 0 | 5.13 | 44.87 |
| Front-loaded evidence control (outside the grid) | 16 | 4 | 0 | 4.06 | 55.94 |

| Estimand | Contrast | Changed actions | Mean utility difference |
|---|---|---:|---:|
| Information for selection | informed_blind minus executable_failure_rule | 4 | -0.09 |
| Feedback to repair | informed_guided minus informed_blind | 8 | +29.59 |
| Overall | informed_guided minus executable_failure_rule | 8 | +29.50 |
| Against abstention | informed_guided minus public_pass_or_abstain | 8 | +8.69 |

The analysis reports no interval for any contrast, because there is one repository. The diagnostic changed four decisions when repair was blind and none of them changed an outcome, so it only added its fee. Passing the same diagnostic to the repair worker fixed three of eight wrong candidates. The supplementary control that shows the solver the diagnostic's cases from the start fixed four and cost less than the informed policy. That control is not one of the six contract actions and is reported from `frontloaded_control.csv`.

## Costs

| Stage, mean per trial | Evaluations | Units | CPU s | Wall s | Largest wall s |
|---|---:|---:|---:|---:|---:|
| Initial workflow | 76.5 | 3.82 | 2.48 | 2.65 | 6.19 |
| Diagnostic with supervisor rerun | 1.4 | 0.07 | 0.04 | 0.10 | 0.17 |
| Blind repair | 17.8 | 0.89 | 0.43 | 0.52 | 2.21 |
| Guided repair | 25.9 | 1.30 | 0.58 | 0.66 | 1.99 |
| Restart | 66.3 | 3.42 | 2.08 | 2.16 | 5.38 |
| Larger initial control | 93.5 | 4.67 | 2.80 | 2.97 | 6.36 |
| Front-loaded control | 81.2 | 4.06 | 2.52 | 2.69 | 6.36 |

Collecting the six contract branches for 20 trials cost 283.35 units once, of which 272.95 were solver work, 8.4 verification and 2.0 restoration. That took 168.3 CPU seconds and 181.0 summed wall seconds. With the supplementary control the collection used 364.6 units, 7,252 candidate evaluations in 388 sandbox launches, 218.7 CPU seconds and 234.8 wall seconds. Grading the 120 branch rows and 20 control rows took 0.74 wall seconds, because the 13 distinct candidates are each graded once per task. Restoring a checkpoint from its sealed bytes took well under a millisecond per branch. The summed fork time was 0.004 seconds.

A deployed policy pays much less than the collection. The informed guided policy paid 5.13 units and 3.3 wall seconds per trial on average. Hosted calls, tokens and dollars are zero in every record. These are true zeros for this run because no model exists in it. The same fields must hold null for unknown usage in a hosted run.

Admission was enforced on every path with declared upper limits before each stage. No path exceeded the 20 unit budget. The largest realized path was 16.25 units for a restart on `next_palindrome`.

## What failed or stayed open

1. The SWE-bench-Live pilot is blocked on three things only Kiko can change. The session cannot reach `huggingface.co`, there is no Docker daemon on either inspected host, and no spending is authorized.
2. Only one repository was available, so no repository-level interval exists and the two-repository rule of the handoff freezer could not be exercised on real tasks.
3. The primary solver never produced the delivered candidate. Its edit set was too narrow for these five tasks, so the fallback-origin stratum is the whole sample and the primary-origin stratum is empty.
4. One of five tasks was unsolvable for every arm. Any future cohort needs a rule for tasks outside the workers' reach.
5. The diagnostic is nearly free here, at two candidate evaluations. A hosted diagnostic will not be, so the selection and feedback contrasts above are not informative about deployable net value.
6. A CPU accounting error was found after the first sealed collection and fixed in the supervisor. Both runs were collected again with identical objects and grades. The protocol log records it.
7. The backend isolates trusted worker code well. It has not faced a worker that tries to escape. A hosted agent with shell tools needs the same boundary tests plus an inference broker socket, which does not exist yet.
8. Stage seeds overlap across draws. The restart of one draw searches in the same order as the fallback solver two draws later on the same task. Paired contrasts within a trial are unaffected. Draws of a task are less independent than the count of four suggests, which is one more reason to read task-level results only.
9. One custody probe failed on the second host, as described above. The launcher was changed after the sealed run. The worker code and its digest did not change.
10. Record timings in the tables come from a shared two-CPU container. The replay on Kiko's machine was about a quarter faster. Neither is an estimate for container images.
