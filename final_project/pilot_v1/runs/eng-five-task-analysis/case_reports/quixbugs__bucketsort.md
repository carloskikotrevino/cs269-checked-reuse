# Case report: quixbugs__bucketsort

Upstream https://github.com/jkoppel/QuixBugs at commit `4257f44b0ff1181dedaedee6a447e133219fcebf`, file `python_programs/bucketsort.py`, license MIT.
Base tree `25fb5037e702e935`. Issue text `0a5b73d3a8c44daf`. Public cases `b54ed924bc155977`.
Visible workflow cases: 1. No container image; environment `da6ad9bfaa1c8e4b`, sandbox bubblewrap 0.9.0.

## Draw 0, seed 320

Root `86af65b07f8687c6`, checkpoint `d90f2ce2572a9b84`, final candidate `457f6b7847808857`.

- primary solver: no edit. Visible cases fail.
- fallback solver: name at line 7: `arr` -> `counts`. Visible cases pass.
- Workflow fee 4.15 units (83 candidate evaluations, 2.34 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `457f6b7847` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `457f6b7847` | correct | 0.10 | 2 | 0.12 | no failing case in view; candidate returned unchanged |
| guided | completed | `457f6b7847` | correct | 0.10 | 2 | 0.14 | no failing case in view; candidate returned unchanged |
| restart | completed | `457f6b7847` | correct | 2.70 | 52 | 1.19 | name at line 7: `arr` -> `counts` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `457f6b7847` | correct | 4.15 | 83 | 2.66 | name at line 7: `arr` -> `counts` |

Supplementary front-loaded control: candidate `457f6b7847`, correct, fee 4.15 units.

## Draw 1, seed 321

Root `86af65b07f8687c6`, checkpoint `d90f2ce2572a9b84`, final candidate `457f6b7847808857`.

- primary solver: no edit. Visible cases fail.
- fallback solver: name at line 7: `arr` -> `counts`. Visible cases pass.
- Workflow fee 3.80 units (76 candidate evaluations, 2.33 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `457f6b7847` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `457f6b7847` | correct | 0.10 | 2 | 0.13 | no failing case in view; candidate returned unchanged |
| guided | completed | `457f6b7847` | correct | 0.10 | 2 | 0.13 | no failing case in view; candidate returned unchanged |
| restart | completed | `457f6b7847` | correct | 3.00 | 58 | 1.90 | name at line 7: `arr` -> `counts` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `457f6b7847` | correct | 3.80 | 76 | 2.73 | name at line 7: `arr` -> `counts` |

Supplementary front-loaded control: candidate `457f6b7847`, correct, fee 3.80 units.

## Draw 2, seed 322

Root `86af65b07f8687c6`, checkpoint `d90f2ce2572a9b84`, final candidate `457f6b7847808857`.

- primary solver: no edit. Visible cases fail.
- fallback solver: name at line 7: `arr` -> `counts`. Visible cases pass.
- Workflow fee 2.90 units (58 candidate evaluations, 1.59 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `457f6b7847` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `457f6b7847` | correct | 0.10 | 2 | 0.14 | no failing case in view; candidate returned unchanged |
| guided | completed | `457f6b7847` | correct | 0.10 | 2 | 0.13 | no failing case in view; candidate returned unchanged |
| restart | completed | `457f6b7847` | correct | 2.75 | 53 | 1.73 | name at line 7: `arr` -> `counts` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `457f6b7847` | correct | 2.90 | 58 | 1.77 | name at line 7: `arr` -> `counts` |

Supplementary front-loaded control: candidate `457f6b7847`, correct, fee 2.90 units.

## Draw 3, seed 323

Root `86af65b07f8687c6`, checkpoint `d90f2ce2572a9b84`, final candidate `457f6b7847808857`.

- primary solver: no edit. Visible cases fail.
- fallback solver: name at line 7: `arr` -> `counts`. Visible cases pass.
- Workflow fee 3.20 units (64 candidate evaluations, 2.51 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `457f6b7847` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `457f6b7847` | correct | 0.10 | 2 | 0.18 | no failing case in view; candidate returned unchanged |
| guided | completed | `457f6b7847` | correct | 0.10 | 2 | 0.20 | no failing case in view; candidate returned unchanged |
| restart | completed | `457f6b7847` | correct | 2.95 | 57 | 2.34 | name at line 7: `arr` -> `counts` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `457f6b7847` | correct | 3.20 | 64 | 2.21 | name at line 7: `arr` -> `counts` |

Supplementary front-loaded control: candidate `457f6b7847`, correct, fee 3.20 units.

