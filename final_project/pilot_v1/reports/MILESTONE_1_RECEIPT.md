# Milestone 1 receipt. Package verification and one traced path

Run on 10 December 2026 in the Linux VM that the Claude desktop app provides on Kiko's Mac (aarch64, 4 logical CPUs, system Python 3.10.12). The starter needs Python 3.11 or later, so CPython 3.12.16 was installed with `uv` into the VM's scratch space. Commands ran against a scratch copy of the handoff, except the package verification, which read the original files in place.

| Command | Result |
|---|---|
| `scripts/verify_package.py` | Verified 211 handoff payloads and 89 frozen historical artifacts. |
| `unittest discover -s tests -v` | 15 tests ran, all passed, none skipped. |
| `scripts/demo.py --out runs/first-demo` | 24 synthetic trial checkpoints, 144 paired branch records, no provider calls. |
| `scripts/validate.py --data runs/first-demo` | trials 24, diagnostics 24, branches 144, grades 144. |
| `scripts/analyze.py --data runs/first-demo --out runs/first-analysis` | 24 matched trials, 12 tasks, 4 repositories, 216 policy evaluations. |
| Comparison with `results/synthetic/` | `frontier`, `feedback`, `paired_contrasts`, `conditional_recovery` and `branch_complementarity` are byte-identical. `policy_summary` differs only in its measured time columns, as documented. |
| `scripts/check_math.py` | Row-audit and same-marginals records match. 16 deterministic recovery sets checked, gain floor 430/33. |
| `scripts/replay_findings.py` | All assertions passed. 120 of 120 direct source executions correct, 247 additional parser admissions, SQL counts 16, 13, 12 and 9, Brier .17574 and .13888, transfer difference -1,824, oracle headroom 12.915 and 12.475. |
| `scripts/pilot_preflight.py` | Python 3.12.16, Linux, aarch64, 4 logical CPUs, no Docker CLI on PATH, real dispatch disabled, spending authorized 0. |
| Historical checker tests | 59 tests ran, 58 passed, 1 skipped (the optional upstream manifest is absent, as the handoff says). |

Counts of distinct units in the regenerated demo are 4 repositories, 12 tasks and 2 draws per task, so 24 trials. Fourteen final candidates came from the primary solver and ten from the fallback.

## One fallback-origin trial traced by hand

Trial `synthetic-paired-1.toy-02.0` is task `toy-02` in `toy-repo-0`, profile 2, draw 0, seed 269 + 17 x 2 + 0 = 303, budget 15. The task asks for the absolute value. The trace follows the rules in `src/paired/mocks.py`. It was recomputed with an independent script and then compared with the nine rows for this trial in `results/synthetic/policy_trials.csv`. Action, fee, outcome and utility agree for every policy.

1. Mode is (2 + 0) mod 8 = 2. The primary solver proposes zero for positive inputs and identity for negative inputs. The permitted public input 2 returns 0, expected 2. The public test fails.
2. The workflow escalates. The fallback proposes identity for positive, identity for negative and zero for zero. The public input now returns 2 and passes. This rule table is the final candidate. It is wrong, because it returns -17 for -17.
3. The initial workflow ran two solvers and two public tests. Its fee is 4 units, 2 solver and 2 verification, equal to its declared limit.
4. The diagnostic checks input 0 and sees 0. It reports no failure and suggests keep. Its fee is 2 units.
5. Blind repair with seed 303 resets the positive rule, which is already right, and 303 is not a multiple of 7, so no regression is added. Guided repair receives a diagnostic without a failure and takes the same route. Both return the candidate unchanged for 3 units each.
6. Restart restores the root and the seed is not a multiple of 5, so the broader solver returns the intended rules, correct, for 7 units including 1 for restoration. The larger initial solve from the root is correct for 8 units, since 303 is not a multiple of 9.

| Deployed policy | Path | Fee in units | Outcome | Utility |
|---|---|---:|---|---:|
| solve_test_escalate | initial, deliver | 4 | wrong | -104 |
| executable_failure_rule | initial, final public test passed, deliver | 4 | wrong | -104 |
| public_pass_or_abstain | initial, final public test passed, deliver | 4 | wrong | -104 |
| blind_retry | initial, blind repair | 4 + 3 = 7 | wrong | -107 |
| informed_blind, informed_guided | initial, diagnostic, no failure, deliver | 4 + 2 = 6 | wrong | -106 |
| always_review_repair | initial, diagnostic, guided repair | 4 + 2 + 3 = 9 | wrong | -109 |
| full_restart | initial, restart | 4 + 7 = 11 | correct | 89 |
| larger_initial | larger initial solve only | 8 | correct | 92 |

Every path fits the budget of 15. Collecting all branches for this one trial costs 4 + 2 + 3 + 3 + 7 + 8 = 27 units, which no single deployed policy pays. The public pass on the fallback candidate is the plausible-but-wrong case the project started from. Only the two arms that start again from the root fix it.
