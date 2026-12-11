"""Exact finite calculations supporting the presentation memo.

These are theorem/implementation checks, not empirical model results.
Uses only the Python standard library. Writes exact_results.json next to itself.
"""
from __future__ import annotations

from fractions import Fraction as F
from itertools import combinations, product
from math import comb
from pathlib import Path
import hashlib
import json
import platform


def number(x: F) -> dict[str, object]:
    return {"exact": str(x), "decimal": float(x)}


V = L = F(100)
C_P = C_V = F(1)
C_T = F(10)
RESTORE = F(2)
P_CORRECT = F(4, 5)
DETECT = F(1, 2)
FALSE_REJECT = F(1, 10)
T_MARGINAL = F(9, 10)
OBS = ("pass", "reject")
ACTIONS = ("return_P", "fallback_T", "abstain")


def candidate_reward(correct: int) -> F:
    return V if correct else -L


def make_joint(t_reject: F):
    """One valid joint law of (checker observation, P correctness, T correctness).

    Conditional independence of the two correctness bits GIVEN the observation
    is just an explicit construction of a valid example, not a premise of the
    decision-value proposition. The resulting unconditional errors can correlate.
    T is the same potential fallback result for direct and recovery execution.
    """
    reject_mass = P_CORRECT * FALSE_REJECT + (1 - P_CORRECT) * DETECT
    mass = {"reject": reject_mass, "pass": 1 - reject_mass}
    q = {
        "reject": P_CORRECT * FALSE_REJECT / reject_mass,
        "pass": P_CORRECT * (1 - FALSE_REJECT) / (1 - reject_mass),
    }
    t = {
        "reject": t_reject,
        "pass": (T_MARGINAL - reject_mass * t_reject) / (1 - reject_mass),
    }
    assert all(F(0) <= value <= F(1) for value in t.values())
    joint = {}
    for s, z_p, z_t in product(OBS, (0, 1), (0, 1)):
        joint[s, z_p, z_t] = (
            mass[s]
            * (q[s] if z_p else 1 - q[s])
            * (t[s] if z_t else 1 - t[s])
        )
    return joint


def event_probability(joint, predicate):
    return sum((p for state, p in joint.items() if predicate(*state)), F(0))


def conditional(joint, numerator, denominator):
    den = event_probability(joint, denominator)
    assert den > 0
    return event_probability(joint, lambda *s: denominator(*s) and numerator(*s)) / den


def enumerate_policy_value(joint, policy):
    """Sum realized branch utilities, without using posterior-value formulas."""
    total = F(0)
    for (s, z_p, z_t), probability in joint.items():
        action = policy[s]
        utility = -C_P - C_V
        if action == "return_P":
            utility += candidate_reward(z_p)
        elif action == "fallback_T":
            utility += candidate_reward(z_t) - C_T - RESTORE
        else:
            assert action == "abstain"
        total += probability * utility
    return total


def check_world(name: str, t_reject: F):
    joint = make_joint(t_reject)
    assert sum(joint.values(), F(0)) == 1
    assert all(p >= 0 for p in joint.values())
    p_p = event_probability(joint, lambda s, zp, zt: zp == 1)
    p_t = event_probability(joint, lambda s, zp, zt: zt == 1)
    d = conditional(joint, lambda s, zp, zt: s == "reject", lambda s, zp, zt: zp == 0)
    f = conditional(joint, lambda s, zp, zt: s == "reject", lambda s, zp, zt: zp == 1)
    assert (p_p, p_t, d, f) == (P_CORRECT, T_MARGINAL, DETECT, FALSE_REJECT)

    formula_value = -C_P - C_V
    branch_values = {}
    formula_policy = {}
    for s in OBS:
        ps = event_probability(joint, lambda obs, zp, zt: obs == s)
        q = conditional(joint, lambda obs, zp, zt: zp == 1, lambda obs, zp, zt: obs == s)
        t = conditional(joint, lambda obs, zp, zt: zt == 1, lambda obs, zp, zt: obs == s)
        values = {
            "return_P": (V + L) * q - L,
            "fallback_T": (V + L) * t - L - C_T - RESTORE,
            "abstain": F(0),
        }
        chosen = max(ACTIONS, key=lambda action: values[action])
        formula_policy[s] = chosen
        formula_value += ps * values[chosen]
        branch_values[s] = {
            "probability": number(ps),
            "candidate_correctness": number(q),
            "fallback_correctness": number(t),
            "continuation_values": {action: number(value) for action, value in values.items()},
            "optimal_action": chosen,
        }

    policies = []
    for pair in product(ACTIONS, repeat=len(OBS)):
        policy = dict(zip(OBS, pair))
        policies.append((policy, enumerate_policy_value(joint, policy)))
    optimum = max(value for _, value in policies)
    assert optimum == formula_value == enumerate_policy_value(joint, formula_policy)

    # Restricted family: always return P after pass, choose recovery or abstain
    # after rejection. This is DISTINCT from the optimal three-action family.
    restricted = max(
        enumerate_policy_value(joint, {"pass": "return_P", "reject": action})
        for action in ("fallback_T", "abstain")
    )
    forced = enumerate_policy_value(joint, {"pass": "return_P", "reject": "fallback_T"})
    direct_t = (V + L) * p_t - L - C_T
    direct_p = (V + L) * p_p - L - C_P
    initial_values = {"checked_P": optimum, "direct_T": direct_t, "direct_P": direct_p, "abstain": F(0)}
    return {
        "name": name,
        "joint_distribution": [
            {"observation": s, "P_correct": zp, "T_correct": zt, "probability": number(probability)}
            for (s, zp, zt), probability in joint.items()
        ],
        "verified_marginals": {"P_correct": number(p_p), "T_correct": number(p_t), "detect": number(d), "false_reject": number(f)},
        "branches": branch_values,
        "complete_policy_count": len(policies),
        "complete_policy_values": [{"policy": policy, "utility": number(value)} for policy, value in policies],
        "optimal_checked_P": number(optimum),
        "formula_equals_complete_enumeration": True,
        "restricted_accept_pass_value": number(restricted),
        "forced_accept_pass_recover_reject_value": number(forced),
        "initial_values": {key: number(value) for key, value in initial_values.items()},
        "optimal_initial_route": max(initial_values, key=initial_values.get),
    }


def audit_checks():
    count = 0
    for n in range(1, 9):
        for m in range(n + 1):
            # A fixed bad set suffices by permutation symmetry of uniform sampling.
            bad = set(range(m))
            for k in range(n + 1):
                subsets = list(combinations(range(n), k))
                enumerated = F(sum(not (bad & set(s)) for s in subsets), len(subsets))
                formula = F(comb(n - m, k), comb(n, k)) if k <= n - m else F(0)
                assert enumerated == formula
                assert formula <= (1 - F(m, n)) ** k
                if m == 1:
                    assert formula == 1 - F(k, n)
                count += 1
    assert count == 284
    examples = []
    for m in (1, 2, 4, 8, 16):
        probability = F(comb(64 - m, 8), comb(64, 8))
        examples.append({"n": 64, "k": 8, "m": m, "escape_probability": number(probability)})
    return {"enumerated_parameter_triples": count, "all_equal_exactly": True, "n_range": [1, 8], "examples": examples}


def main():
    worlds = [check_world("A", F(9, 10)), check_world("B", F(1, 2))]
    assert worlds[0]["optimal_checked_P"]["exact"] == "1806/25"
    assert worlds[1]["optimal_checked_P"]["exact"] == "1704/25"
    assert worlds[0]["optimal_initial_route"] == "checked_P"
    assert worlds[1]["optimal_initial_route"] == "direct_T"
    result = {
        "status": "all_exact_checks_passed",
        "evidence_type": "exact numerical/theoretical checks, not empirical model results",
        "method": "fractions.Fraction; complete observation-policy enumeration and exact subset enumeration",
        "python_version": platform.python_version(),
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "parameters": {"V": 100, "L": 100, "c_P": 1, "c_V": 1, "c_T": 10, "restore": 2},
        "routing_counterexample": worlds,
        "audit_identity": audit_checks(),
    }
    destination = Path(__file__).with_name("exact_results.json")
    destination.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"output": str(destination), "status": result["status"], "worlds": len(worlds), "policy_trees_per_world": 9, "audit_identity_parameter_triples": 284}, indent=2))


if __name__ == "__main__":
    main()
