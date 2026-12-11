# Case report: quixbugs__sieve

Upstream https://github.com/jkoppel/QuixBugs at commit `4257f44b0ff1181dedaedee6a447e133219fcebf`, file `python_programs/sieve.py`, license MIT.
Base tree `4129b0471e21ca8e`. Issue text `aa7081b296a75422`. Public cases `1510ba56807029e8`.
Visible workflow cases: 1. No container image; environment `da6ad9bfaa1c8e4b`, sandbox bubblewrap 0.9.0.

## Draw 0, seed 286

Root `16d92dbe602fba1a`, checkpoint `04259d43fdc18a23`, final candidate `7a09e5a841102e4a`.

- primary solver: no edit. Visible cases fail.
- fallback solver: unwrap at line 4: `any(n % p > 0 for p in primes)` -> `(n % p > 0 for p in primes)`. Visible cases pass.
- Workflow fee 1.55 units (31 candidate evaluations, 0.94 s wall).
- Diagnostic: failure reproduced, value_mismatch at python_programs/sieve.py:2. Fee 0.10 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `7a09e5a841` | wrong | 0.00 | 0 | 0.00 |  |
| blind | completed | `7a09e5a841` | wrong | 0.10 | 2 | 0.13 | no failing case in view; candidate returned unchanged |
| guided | completed | `7a09e5a841` | wrong | 4.05 | 81 | 1.73 | budget spent without a repair; candidate returned unchanged |
| restart | completed | `1f4e3c4ada` | wrong | 1.30 | 24 | 0.59 | negate at line 4: `any(n % p > 0 for p in primes)` -> `not any((n % p > 0 for p in primes))` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `7a09e5a841` | wrong | 1.55 | 31 | 0.85 | unwrap at line 4: `any(n % p > 0 for p in primes)` -> `(n % p > 0 for p in primes)` |

Supplementary front-loaded control: candidate `cf1d713b24`, correct, fee 2.40 units.

## Draw 1, seed 287

Root `16d92dbe602fba1a`, checkpoint `04259d43fdc18a23`, final candidate `7a09e5a841102e4a`.

- primary solver: no edit. Visible cases fail.
- fallback solver: unwrap at line 4: `any(n % p > 0 for p in primes)` -> `(n % p > 0 for p in primes)`. Visible cases pass.
- Workflow fee 0.85 units (17 candidate evaluations, 0.65 s wall).
- Diagnostic: failure reproduced, value_mismatch at python_programs/sieve.py:2. Fee 0.10 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `7a09e5a841` | wrong | 0.00 | 0 | 0.00 |  |
| blind | completed | `7a09e5a841` | wrong | 0.10 | 2 | 0.14 | no failing case in view; candidate returned unchanged |
| guided | completed | `cf1d713b24` | correct | 0.70 | 14 | 0.41 | method at line 4: `any(n % p > 0 for p in primes)` -> `all((n % p > 0 for p in primes))` |
| restart | completed | `1f4e3c4ada` | wrong | 0.75 | 13 | 0.42 | negate at line 4: `any(n % p > 0 for p in primes)` -> `not any((n % p > 0 for p in primes))` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `7a09e5a841` | wrong | 0.85 | 17 | 0.66 | unwrap at line 4: `any(n % p > 0 for p in primes)` -> `(n % p > 0 for p in primes)` |

Supplementary front-loaded control: candidate `cf1d713b24`, correct, fee 1.85 units.

## Draw 2, seed 288

Root `16d92dbe602fba1a`, checkpoint `ea11ee78ba9c67dd`, final candidate `1f4e3c4adab77fd7`.

- primary solver: no edit. Visible cases fail.
- fallback solver: negate at line 4: `any(n % p > 0 for p in primes)` -> `not any((n % p > 0 for p in primes))`. Visible cases pass.
- Workflow fee 1.90 units (38 candidate evaluations, 1.16 s wall).
- Diagnostic: failure reproduced, value_mismatch at python_programs/sieve.py:2. Fee 0.10 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `1f4e3c4ada` | wrong | 0.00 | 0 | 0.00 |  |
| blind | completed | `1f4e3c4ada` | wrong | 0.10 | 2 | 0.14 | no failing case in view; candidate returned unchanged |
| guided | completed | `9f92738087` | correct | 2.15 | 43 | 1.11 | cmp at line 4: `n % p > 0` -> `n % p <= 0` |
| restart | completed | `1f4e3c4ada` | wrong | 0.40 | 6 | 0.26 | negate at line 4: `any(n % p > 0 for p in primes)` -> `not any((n % p > 0 for p in primes))` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `1f4e3c4ada` | wrong | 1.90 | 38 | 1.20 | negate at line 4: `any(n % p > 0 for p in primes)` -> `not any((n % p > 0 for p in primes))` |

Supplementary front-loaded control: candidate `cf1d713b24`, correct, fee 3.80 units.

## Draw 3, seed 289

Root `16d92dbe602fba1a`, checkpoint `ea11ee78ba9c67dd`, final candidate `1f4e3c4adab77fd7`.

- primary solver: no edit. Visible cases fail.
- fallback solver: negate at line 4: `any(n % p > 0 for p in primes)` -> `not any((n % p > 0 for p in primes))`. Visible cases pass.
- Workflow fee 1.35 units (27 candidate evaluations, 0.78 s wall).
- Diagnostic: failure reproduced, value_mismatch at python_programs/sieve.py:2. Fee 0.10 units.

| Branch | Status | Candidate | Grade | Fee (units) | Evaluations | Wall s | Note |
|---|---|---|---|---:|---:|---:|---|
| deliver | completed | `1f4e3c4ada` | wrong | 0.00 | 0 | 0.00 |  |
| blind | completed | `1f4e3c4ada` | wrong | 0.10 | 2 | 0.13 | no failing case in view; candidate returned unchanged |
| guided | completed | `9f92738087` | correct | 1.65 | 33 | 0.77 | cmp at line 4: `n % p > 0` -> `n % p <= 0` |
| restart | completed | `7a09e5a841` | wrong | 0.95 | 17 | 0.45 | unwrap at line 4: `any(n % p > 0 for p in primes)` -> `(n % p > 0 for p in primes)` |
| abstain | abstained | `none` | not_applicable | 0.00 | 0 | 0.00 | explicit_choice |
| larger_initial | completed | `1f4e3c4ada` | wrong | 1.35 | 27 | 0.84 | negate at line 4: `any(n % p > 0 for p in primes)` -> `not any((n % p > 0 for p in primes))` |

Supplementary front-loaded control: candidate `cf1d713b24`, correct, fee 2.40 units.

