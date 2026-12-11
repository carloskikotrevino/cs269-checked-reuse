# Protocol mechanical-1.0 for the zero-spend engineering rehearsal

Frozen 2026-12-10T23:16Z by Kiko's coding session, before the sealed engineering runs. This file records what was fixed in advance, what departs from the handoff protocol and why, and what happened during development. It governs the runs under `runs/` in this directory. It does not replace [the prospective protocol](../EXPERIMENT_PROTOCOL.md) for the hosted SWE-bench-Live pilot.

## Status in one paragraph

The handoff asks for five SWE-bench-Live issues collected with a hosted solver in container images. Three things blocked that on 10 December 2026. The dataset host was not reachable from the session, no Docker daemon was available, and no model spending was authorized. The backend in `src/realpilot` was therefore built and exercised end to end on real executable Python programs with workers that use no language model. Everything else follows the handoff. Complete patches are sealed, every worker runs in its own sandbox, branches fork from saved checkpoints, grading runs in a separate process on sealed patches, and Anik's frozen analysis scores the result.

## Departures from the handoff protocol

| Handoff protocol | This rehearsal | Reason and consequence |
|---|---|---|
| SWE-bench-Live Python issues at the pinned release | QuixBugs Python programs at commit 4257f44b (MIT) | The pinned Hugging Face shard could not be fetched and no image could be run. QuixBugs is small, public and executable without an image. It is fully exposed, so nothing here is a fresh test. |
| At least two repositories | One source repository | Only one reachable source with real defects and official tests was available. The analysis suppresses repository bootstrap intervals with fewer than two repositories. |
| Hosted solver, diagnostic and repair workers | Deterministic mutation search and an executable diagnostic with line coverage | No spending was authorized. Outcomes are produced by real execution and are not authored, but they describe a search procedure. They say nothing about a language model. |
| One container image per task | bubblewrap sandbox over the host Python | No Docker daemon. The trial manifest records an environment digest in place of an image digest. |
| Official evaluator in grading custody | All feasible official QuixBugs cases, run by a separate grader process in its own sandbox | Same role, different harness. The adapter for the official evaluator is written and unit tested on fabricated rows only. |

## Fixed before collection

**Population and intake.** All 40 programs under `python_programs/` are listed. The nine graph programs have no JSON case file and are excluded for that public reason. The custodian runs the reference program once per official case. A case is feasible when the reference passes it within 20 percent of the 0.25 second per-case limit. A task is eligible with at least three feasible cases and a base program that fails at least one of them.

**Visible, permitted and grader-only cases.** Feasible cases are permuted with a seed derived from the task ID. The first case that the base program fails moves to the front, because a bug report normally carries one reproducer. The first quarter of the cases (at least one) are the workflow's visible cases. The next quarter (at least one) are the diagnostic's permitted cases. The grader uses every feasible case. No solver outcome enters this rule.

**Selection and reserve.** Eligible tasks are ranked by SHA-256 of `2691210|<task_id>`, the same rule and seed as `scripts/freeze_pilot.py` and `configs/pilot_plan.json`. The first five are the engineering sample. All other eligible tasks are an untouched reserve. No solver, diagnostic or repair worker has run on a reserve task.

**Initial workflow.** A primary solver searches relational and off-by-one edits for at most 40 candidate evaluations. The supervisor applies its patch to a clean base and runs the visible cases. On failure a fallback solver searches the broad edit set for at most 120 evaluations from the pristine base. The workflow delivers its last candidate, including a fallback candidate and including a candidate that still fails a visible case.

**Branches.** Deliver returns the saved candidate. Blind and guided repair run the same worker code with the same seed, edit set, 80-evaluation cap, tools and visible cases, from the same checkpoint. Guided repair additionally receives the diagnostic output. Without a failing case in view a repair worker returns the candidate unchanged. Restart restores the pristine root and runs the broad solver for at most 160 evaluations with its own seed offset. The larger initial control reruns the initial workflow from the root with the same seed and 85 more fallback evaluations, about the diagnostic and repair caps together (84 evaluations). Abstain delivers nothing. Blind repair for a trial finishes before that trial's diagnostic exists.

**Diagnostic.** One sandboxed run of the final candidate on the permitted and visible cases with line tracing. It reports the failing case, category, expected and observed values, the three most suspicious lines by Ochiai score and a suggested scope. The scope is repair after a failure and keep otherwise. The supervisor reruns the reported reproducer in a clean sandbox. A failure counts only when that rerun fails.

**Work units and budget.** One unit is 20 sandboxed candidate evaluations. Restoration in a restart is charged 0.1 unit. Declared upper limits are 8.1 for the initial workflow, 0.15 for the diagnostic, 4.05 for each repair, 8.2 for a restart and 12.35 for the larger initial control. Each trial has a path budget of 20 units. Admission compares fees already paid plus the next declared limit with the budget. A failed dispatch is charged its full reservation. Reward and loss are 100 units each. CPU seconds, wall seconds and units are kept in separate columns.

**Grading.** After the public tables are sealed, a separate process applies each sealed patch to the frozen base and runs every feasible official case in a sandbox. Correct means every case passes. A grading run that does not complete is recorded as an infrastructure failure with a null label.

**Comparisons.** The nine frozen policies in `src/paired/strategies.py` are replayed without change. One supplementary control sits outside that grid. It gives the initial workflow the diagnostic's permitted cases from the start with the same search caps. It is graded and reported in its own table.

**Reporting rule.** Five tasks from one exposed repository support statements about whether the instrument works. They do not support a claim that any policy is better.

## Development log

| Time (UTC) | Event |
|---|---|
| 2026-12-10 | Package verified and all starter checks reproduced on Kiko's machine before any new code was written. |
| 2026-12-10 | Backend written. First smoke run on the top-ranked task with a purely random case split. The base program passed its only visible case, so every arm delivered the unchanged program. |
| 2026-12-10 | Split rule changed to put one base-failing reproducer first among the visible cases. Selection, caps, edit sets and policies were not changed. |
| 2026-12-10 | One development run of the five selected tasks with one draw each, used to debug the pipeline, the grader and the reports. Outcomes on these five tasks were therefore seen before the sealed runs. No setting was changed after that run. |
| 2026-12-10T23:16Z | Protocol frozen. Sealed runs `eng-one-task` and `eng-five-task` collected after this point. |
| 2026-12-10T23:27Z | Deviation after the freeze. The first sealed collections under-reported CPU time, because a PID namespace hides worker and candidate CPU from the supervisor. The accounting was fixed in the supervisor and both runs were collected again. All state and candidate object IDs, statuses, fees, diagnostic outputs and grades were identical between the two collections (see `reports/receipts/replay_determinism_cloud_x86_64.json`). The first collections were discarded. No setting changed. |
| 2026-12-10T23:39Z | Found in review, not changed. Seeds are the collection seed plus 17 times the task index plus the draw, and stages add offsets 0 to 3. The restart of draw d therefore searches in the same order as the fallback solver of draw d+2 on the same task. Contrasts within a trial are unaffected, but draws of one task are more alike than independent seeds would make them. A later protocol version should derive each stage seed from a hash of the trial and the stage. |
| 2026-12-11T00:57Z | Checks on Kiko's machine after it came back online. The sealed data was rescored with the original `src/paired/analysis.py` and every analysis file was byte-identical to the shipped one, which had been produced against a retyped working copy while the originals were out of reach. All 18 tests passed. One custody probe failed, because the Python runtime under the home directory was mounted at its own path and exposed that directory chain inside the sandbox. The launcher in `sandbox.py` now mounts such a runtime at `/opt/python`. This is supervisor code. The worker code digest is unchanged and the sealed run, collected on a host with a system runtime, is unaffected. A separate intake, collection and grading on Kiko's machine reproduced every bundle, state, candidate, fee, diagnostic output and grade. |

## Open decisions for Anik and Kiko

1. Whether a diagnostic that can run existing permitted cases should be compared against a control that simply runs those cases up front. This rehearsal includes that control and it matters.
2. Whether blind repair without any failing evidence should be allowed to change the candidate. Here it cannot, so correct-to-wrong regressions from blind repair cannot occur.
3. How to price a diagnostic. Here it costs two candidate evaluations. A hosted diagnostic will cost tokens.
4. Whether to run this frozen protocol once on the 26 reserve tasks. It costs nothing and would be the first run on tasks that no setting has seen.
