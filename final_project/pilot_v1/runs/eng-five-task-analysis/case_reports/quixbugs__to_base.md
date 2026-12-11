# Case report: quixbugs__to_base

Upstream https://github.com/jkoppel/QuixBugs at commit `4257f44b0ff1181dedaedee6a447e133219fcebf`, file `python_programs/to_base.py`, license MIT.
Base tree `89f2e5596a5f0b68`. Issue text `f236298937d42c9f`. Public cases `cfcd553bd15ae2e6`.
Visible workflow cases: 2. No container image; environment `da6ad9bfaa1c8e4b`, sandbox bubblewrap 0.9.0.

## Draw 0, seed 337

Root `fd11d8da0b0f68aa`, checkpoint `96f03d609e73888d`, final candidate `042d28f6163719f8`.

- primary solver: no edit. Visible cases fail.
- fallback solver: operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result`. Visible cases pass.
- Workflow fee 3.75 units (75 candidate evaluations, 4.27 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `042d28f616` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `042d28f616` | correct | 0.10 | 2 | 0.17 | no failing case in view; candidate returned unchanged |
| guided | completed | `042d28f616` | correct | 0.10 | 2 | 0.14 | no failing case in view; candidate returned unchanged |
| restart | completed | `042d28f616` | correct | 3.15 | 61 | 3.60 | operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `042d28f616` | correct | 3.75 | 75 | 4.48 | operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result` |

Supplementary front-loaded control: candidate `042d28f616`, correct, fee 3.75 units.

## Draw 1, seed 338

Root `fd11d8da0b0f68aa`, checkpoint `96f03d609e73888d`, final candidate `042d28f6163719f8`.

- primary solver: no edit. Visible cases fail.
- fallback solver: operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result`. Visible cases pass.
- Workflow fee 2.05 units (41 candidate evaluations, 3.48 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `042d28f616` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `042d28f616` | correct | 0.10 | 2 | 0.12 | no failing case in view; candidate returned unchanged |
| guided | completed | `042d28f616` | correct | 0.10 | 2 | 0.12 | no failing case in view; candidate returned unchanged |
| restart | completed | `042d28f616` | correct | 3.90 | 76 | 5.38 | operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `042d28f616` | correct | 2.05 | 41 | 3.26 | operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result` |

Supplementary front-loaded control: candidate `042d28f616`, correct, fee 2.05 units.

## Draw 2, seed 339

Root `fd11d8da0b0f68aa`, checkpoint `96f03d609e73888d`, final candidate `042d28f6163719f8`.

- primary solver: no edit. Visible cases fail.
- fallback solver: operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result`. Visible cases pass.
- Workflow fee 3.60 units (72 candidate evaluations, 5.19 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `042d28f616` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `042d28f616` | correct | 0.10 | 2 | 0.21 | no failing case in view; candidate returned unchanged |
| guided | completed | `042d28f616` | correct | 0.10 | 2 | 0.18 | no failing case in view; candidate returned unchanged |
| restart | completed | `042d28f616` | correct | 3.70 | 72 | 5.24 | operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `042d28f616` | correct | 3.60 | 72 | 4.55 | operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result` |

Supplementary front-loaded control: candidate `042d28f616`, correct, fee 3.60 units.

## Draw 3, seed 340

Root `fd11d8da0b0f68aa`, checkpoint `96f03d609e73888d`, final candidate `042d28f6163719f8`.

- primary solver: no edit. Visible cases fail.
- fallback solver: operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result`. Visible cases pass.
- Workflow fee 4.35 units (87 candidate evaluations, 6.19 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `042d28f616` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `042d28f616` | correct | 0.10 | 2 | 0.14 | no failing case in view; candidate returned unchanged |
| guided | completed | `042d28f616` | correct | 0.10 | 2 | 0.15 | no failing case in view; candidate returned unchanged |
| restart | completed | `042d28f616` | correct | 1.60 | 30 | 1.72 | operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `042d28f616` | correct | 4.35 | 87 | 6.36 | operand_swap at line 9: `result + alphabet[i]` -> `alphabet[i] + result` |

Supplementary front-loaded control: candidate `042d28f616`, correct, fee 4.35 units.

