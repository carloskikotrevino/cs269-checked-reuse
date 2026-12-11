"""Sharp deterministic improvement for a fixed observation protocol, in exact arithmetic."""
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations


def exact(value):
    return value if isinstance(value, Fraction) else Fraction(str(value))


@dataclass(frozen=True)
class Tables:
    """m[i][s]=Pr(P=i,S=s), f[i]=Pr(P=i,T=1). None cost means unavailable."""
    m: tuple
    f: tuple
    v: Fraction
    loss: Fraction
    recovery_costs: tuple
    outside: tuple | None = None

    def __post_init__(self):
        m = tuple(tuple(exact(x) for x in row) for row in self.m)
        f = tuple(exact(x) for x in self.f)
        costs = tuple(None if x is None else exact(x) for x in self.recovery_costs)
        v, loss = exact(self.v), exact(self.loss)
        n = len(costs)
        if len(m) != 2 or len(f) != 2 or not n or any(len(row) != n for row in m):
            raise ValueError("two binary correctness rows and one cost per signal required")
        if (sum(map(sum, m)) != 1 or any(x < 0 for row in m for x in row)
                or any(not 0 <= x <= sum(row) for x, row in zip(f, m))):
            raise ValueError("m and f must be coherent normalized joint probabilities")
        if min(v, loss) < 0 or v + loss <= 0 or any(c is not None and c < 0 for c in costs):
            raise ValueError("invalid reward, loss or recovery cost")
        outside = self.outside
        if outside is None:
            outside = tuple("P" if (v + loss) * col[1] >= loss * sum(col) else "A"
                            for col in zip(*m))
        outside = tuple(outside)
        if len(outside) != n or not set(outside) <= {"P", "A"}:
            raise ValueError("outside actions must be P (return) or A (abstain)")
        for field, value in (("m", m), ("f", f), ("v", v), ("loss", loss),
                             ("recovery_costs", costs), ("outside", outside)):
            object.__setattr__(self, field, value)

    @property
    def scale(self):
        return self.v + self.loss

    @property
    def feasible(self):
        return frozenset(s for s, c in enumerate(self.recovery_costs) if c is not None)

    def components(self):
        outside = []
        thresholds = {}
        for s, (wrong, correct) in enumerate(zip(*self.m)):
            weight = wrong + correct
            contribution = self.scale * correct - self.loss * weight if self.outside[s] == "P" else 0
            outside.append(contribution)
            if self.recovery_costs[s] is not None:
                thresholds[s] = (contribution + (self.loss + self.recovery_costs[s]) * weight) / self.scale
        return sum(outside), thresholds


def empirical_tables(observations, n_signals, v, loss, recovery_costs, outside=None, pseudocount=0):
    """Count paired training triples (P, T, signal index). Pseudocount is per joint cell."""
    alpha = exact(pseudocount)
    if alpha < 0 or len(recovery_costs) != n_signals or n_signals < 1:
        raise ValueError("invalid prior or signal vocabulary")
    counts = [[2 * alpha for _ in range(n_signals)] for _ in range(2)]
    successes = [n_signals * alpha, n_signals * alpha]
    for p, t, s in observations:
        if p not in (0, 1) or t not in (0, 1) or s not in range(n_signals):
            raise ValueError("expected binary outcomes and an in-vocabulary signal")
        counts[int(p)][s] += 1
        successes[int(p)] += int(t)
    total = sum(map(sum, counts))
    if not total:
        raise ValueError("empty sample without prior")
    return Tables([[x / total for x in row] for row in counts], [x / total for x in successes],
                  v, loss, recovery_costs, outside)


def powerset(values):
    values = sorted(values)
    for size in range(len(values) + 1):
        for items in combinations(values, size):
            yield frozenset(items)


def checked_set(tables, indices):
    indices = frozenset(indices)
    if not indices <= tables.feasible:
        raise ValueError("recovery set contains an unaffordable or unrecognized signal")
    return indices


def worst_gain(tables, proposed, baseline):
    """Exact common-law minimum of U(proposed) - U(baseline)."""
    a, b = (checked_set(tables, x) for x in (proposed, baseline))
    d, e = a - b, b - a
    _, k = tables.components()
    marginal = sum(k[s] for s in e) - sum(k[s] for s in d)
    for row, f in zip(tables.m, tables.f):
        marginal += max(0, f - sum(row) + sum(row[s] for s in d))
        marginal -= min(f, sum(row[s] for s in e))
    return tables.scale * marginal


@dataclass(frozen=True)
class Decision:
    recover: frozenset
    gain: Fraction  # relative to the stated B; for optimize_absolute, relative to empty
    outside: tuple

    def action(self, signal):
        return "T" if signal in self.recover else self.outside[signal]


def optimize_relative(tables, baseline):
    """Choose a maximizing A, retaining baseline on ties with the same guarantee."""
    b = checked_set(tables, baseline)
    _, k = tables.components()
    eligible = tables.feasible - b
    row_mass = [sum(row) for row in tables.m]
    best_add, best_remove = Fraction(0), Fraction(0)
    add, remove = frozenset(), frozenset()
    for group in powerset(range(len(tables.m))):
        complement = set(range(len(tables.m))) - group
        add_coefs = {s: sum(tables.m[i][s] for i in group) - k[s] for s in eligible}
        remove_coefs = {s: k[s] - sum(tables.m[i][s] for i in complement) for s in b}
        d = frozenset(s for s, x in add_coefs.items() if x > 0)
        e = frozenset(s for s, x in remove_coefs.items() if x > 0)
        add_score = sum(tables.f[i] - row_mass[i] for i in group) + sum(add_coefs[s] for s in d)
        remove_score = -sum(tables.f[i] for i in group) + sum(remove_coefs[s] for s in e)
        if (add_score, -len(d)) > (best_add, -len(add)):
            best_add, add = add_score, d
        if (remove_score, -len(e)) > (best_remove, -len(remove)):
            best_remove, remove = remove_score, e
    selected = (b - remove) | add
    return Decision(selected, tables.scale * (best_add + best_remove), tables.outside)


def optimize_absolute(tables):
    """Best utility floor after the common observation costs have been sunk."""
    plan = optimize_relative(tables, ())
    outside_payoff, _ = tables.components()
    return outside_payoff + plan.gain, plan


def optimize_minimax_regret(tables):
    """Exponential deterministic reference for small signal vocabularies; loss to a law-aware map."""
    policies = list(powerset(tables.feasible))
    # sup_h max_C [U(C,h)-U(A,h)] = max_C {-inf_h [U(A,h)-U(C,h)]}.
    choices = ((max(-worst_gain(tables, a, c) for c in policies), a) for a in policies)
    return min(choices, key=lambda pair: pair[0])
