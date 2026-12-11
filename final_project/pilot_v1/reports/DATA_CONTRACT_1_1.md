# Record format 1.1 for real execution runs

Version 1.1 keeps every table, key, field name and meaning of the 1.0 contract in [ANIK_KIKO_INTERFACE.md](../../ANIK_KIKO_INTERFACE.md). It adds provenance fields and nothing else. `src/paired/analysis.py` reads a 1.1 dataset unchanged. The bundled 1.0 schema validator targets the synthetic fixture and is skipped for records with `synthetic` false, so `pilot_v1/src/realpilot/records.py` validates 1.1 datasets.

| Table | Unchanged from 1.0 | Added in 1.1 |
|---|---|---|
| `trials.jsonl` | All identity, hash, observation, cost, budget, limit and status fields. `schema_version` is `"1.1"` and `synthetic` is false. | `manifest` with backend, provider, hosted inference flag, protocol, base tree, issue and public test digests, upstream URL, commit and license, image digest (null here), environment digest, split assignment, sandbox version, evaluation caps, edit sets, per-case limit and worker code digest. `events` is the ordered ledger of every sandbox launch with stage, role, thread ID, request digest, failure and evaluation count. |
| `diagnostics.jsonl` | All fields. `diagnostic_output` keeps `executable_failure` and `suggested_scope`. | Output also carries category, violated requirement, source location, suspicious lines with scores, the reproduction with expected and observed values, all reproducer cases, status and an uncertainty note. `detail` holds the worker receipt, the digest of the permitted cases and whether the supervisor reproduced the failure. |
| `branches.jsonl` | All fields. `worker_receipt` is null for actions without one worker call. | `worker_receipt` holds the request digest, input field names, sandbox version, network state, visible mounts, wall limit, exit status and measured time. `detail` holds the edit, the worker's note and whether the visible cases pass afterwards. |
| `private/grades.jsonl` | All fields. | `detail` with case status counts, failures among grader-only and visible cases and grading time. |
| Cost records | All 15 fields with the same reconciliation rule. `mock_solver_runs` is 0. | `candidate_evaluations`, `sandbox_launches`, `hosted_inference`. |
| `supplementary.jsonl` and `private/supplementary_grades.jsonl` | Not part of 1.0. | One row per trial for the front-loaded evidence control. It is outside the six-action grid and the nine policies. |
| `public_seal.jsonl` | Digests of trials, diagnostics and branches. | Also the digest of the supplementary table. |
| `run_config.json` | Not part of 1.0. | Frozen configuration, host and sandbox description for the run. |

Units are fractional in 1.1. One unit is 20 sandboxed candidate evaluations and a restart adds 0.1 for restoration. Solver, verification and restoration units still sum to the fee. Calls, tokens and dollars are zero because the run has no model. A hosted run must write null for any usage it did not observe.

Candidates are JSON objects `{"format": "unified-diff/1", "base_tree_sha256": ..., "patch": ...}` stored under their SHA-256, with the hashing rule of `src/paired/model.py`. A state is the public task, the tree as path to text, the visible cases and the public history. A checkpoint also carries the base tree, the final candidate ID and the transcript cutoff. Nothing answer-bearing is in any state or candidate.

Checksums for every file in `pilot_v1` are in `pilot_v1/MANIFEST_SHA256.tsv`. The software lock is short. The backend needs CPython 3.11 or later and bubblewrap and has no third-party dependency. Each trial manifest records the digest of the worker code that produced it.
