# Case report: quixbugs__lcs_length

Upstream https://github.com/jkoppel/QuixBugs at commit `4257f44b0ff1181dedaedee6a447e133219fcebf`, file `python_programs/lcs_length.py`, license MIT.
Base tree `c7cf2d67c8a96e96`. Issue text `68e951eacb0088e1`. Public cases `a3f435b7bad00a0a`.
Visible workflow cases: 2. No container image; environment `da6ad9bfaa1c8e4b`, sandbox bubblewrap 0.9.0.

## Draw 0, seed 303

Root `d8aba2f698368820`, checkpoint `d216e04509631bfe`, final candidate `7c4b4f7e151fd274`.

- primary solver: no edit. Visible cases fail.
- fallback solver: offby1 at line 9: `j` -> `j + 1`. Visible cases pass.
- Workflow fee 2.50 units (50 candidate evaluations, 1.20 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `7c4b4f7e15` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `7c4b4f7e15` | correct | 0.10 | 2 | 0.12 | no failing case in view; candidate returned unchanged |
| guided | completed | `7c4b4f7e15` | correct | 0.10 | 2 | 0.12 | no failing case in view; candidate returned unchanged |
| restart | completed | `914e8bc9eb` | correct | 0.95 | 17 | 0.47 | offby1 at line 9: `j` -> `j - 1` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `7c4b4f7e15` | correct | 2.50 | 50 | 1.27 | offby1 at line 9: `j` -> `j + 1` |

Supplementary front-loaded control: candidate `7c4b4f7e15`, correct, fee 2.50 units.

## Draw 1, seed 304

Root `d8aba2f698368820`, checkpoint `8346c0755e817bde`, final candidate `914e8bc9eb0aad8f`.

- primary solver: no edit. Visible cases fail.
- fallback solver: offby1 at line 9: `j` -> `j - 1`. Visible cases pass.
- Workflow fee 3.05 units (61 candidate evaluations, 1.56 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `914e8bc9eb` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `914e8bc9eb` | correct | 0.10 | 2 | 0.18 | no failing case in view; candidate returned unchanged |
| guided | completed | `914e8bc9eb` | correct | 0.10 | 2 | 0.14 | no failing case in view; candidate returned unchanged |
| restart | completed | `914e8bc9eb` | correct | 2.80 | 54 | 1.41 | offby1 at line 9: `j` -> `j - 1` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `914e8bc9eb` | correct | 3.05 | 61 | 1.71 | offby1 at line 9: `j` -> `j - 1` |

Supplementary front-loaded control: candidate `914e8bc9eb`, correct, fee 3.05 units.

## Draw 2, seed 305

Root `d8aba2f698368820`, checkpoint `8346c0755e817bde`, final candidate `914e8bc9eb0aad8f`.

- primary solver: no edit. Visible cases fail.
- fallback solver: offby1 at line 9: `j` -> `j - 1`. Visible cases pass.
- Workflow fee 1.60 units (32 candidate evaluations, 1.10 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `914e8bc9eb` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `914e8bc9eb` | correct | 0.10 | 2 | 0.15 | no failing case in view; candidate returned unchanged |
| guided | completed | `914e8bc9eb` | correct | 0.10 | 2 | 0.14 | no failing case in view; candidate returned unchanged |
| restart | completed | `914e8bc9eb` | correct | 2.75 | 53 | 1.22 | offby1 at line 9: `j` -> `j - 1` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `914e8bc9eb` | correct | 1.60 | 32 | 0.83 | offby1 at line 9: `j` -> `j - 1` |

Supplementary front-loaded control: candidate `914e8bc9eb`, correct, fee 1.60 units.

## Draw 3, seed 306

Root `d8aba2f698368820`, checkpoint `8346c0755e817bde`, final candidate `914e8bc9eb0aad8f`.

- primary solver: no edit. Visible cases fail.
- fallback solver: offby1 at line 9: `j` -> `j - 1`. Visible cases pass.
- Workflow fee 3.45 units (69 candidate evaluations, 1.76 s wall).
- Diagnostic: no failure on its permitted cases. Fee 0.05 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `914e8bc9eb` | correct | 0.00 | 0 | 0.00 |  |
| blind | completed | `914e8bc9eb` | correct | 0.10 | 2 | 0.15 | no failing case in view; candidate returned unchanged |
| guided | completed | `914e8bc9eb` | correct | 0.10 | 2 | 0.13 | no failing case in view; candidate returned unchanged |
| restart | completed | `7c4b4f7e15` | correct | 2.05 | 39 | 0.89 | offby1 at line 9: `j` -> `j + 1` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `914e8bc9eb` | correct | 3.45 | 69 | 1.63 | offby1 at line 9: `j` -> `j - 1` |

Supplementary front-loaded control: candidate `914e8bc9eb`, correct, fee 3.45 units.

