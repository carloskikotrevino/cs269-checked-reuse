"""Exact one-recovery decision rules for two observed pairwise probability tables."""
from dataclasses import dataclass
from fractions import Fraction as F
from itertools import combinations


def subsets(values):
    items = tuple(values)
    for size in range(len(items) + 1):
        yield from combinations(items, size)


@dataclass(frozen=True)
class Model:
    m: tuple  # m[i][s] = Pr(P correct = i, signal = s)
    f: tuple  # f[i] = Pr(P correct = i, fallback correct)
    v: F
    loss: F
    initial_cost: F
    recovery_costs: tuple  # None means unaffordable at that signal.

    def __post_init__(self):
        # String conversion accepts decimal literals without their binary expansion.
        def exact(x):
            return F(x) if isinstance(x, (F, int)) else F(str(x))
        object.__setattr__(self, "m", tuple(tuple(map(exact, row)) for row in self.m))
        object.__setattr__(self, "f", tuple(map(exact, self.f)))
        for name in ("v", "loss", "initial_cost"):
            object.__setattr__(self, name, exact(getattr(self,name)))
        object.__setattr__(self, "recovery_costs", tuple(None if c is None else exact(c)
                                                         for c in self.recovery_costs))
        k = len(self.recovery_costs)
        if len(self.m) != 2 or len(self.f) != 2 or not k or any(len(row) != k for row in self.m):
            raise ValueError("Expected two equally sized stratum rows and one cost per signal")
        if (any(x < 0 for row in self.m for x in row) or sum(map(sum,self.m)) != 1
                or any(not 0 <= f <= sum(row) for row,f in zip(self.m,self.f))
                or min(self.v,self.loss,self.initial_cost) < 0 or self.v+self.loss <= 0
                or any(c is not None and c<0 for c in self.recovery_costs)):
            raise ValueError("Incompatible probabilities, payoffs or costs")

    @property
    def scale(self):
        return self.v+self.loss

    @property
    def weights(self):
        return tuple(a+b for a,b in zip(*self.m))

    @property
    def affordable(self):
        return tuple(s for s,c in enumerate(self.recovery_costs) if c is not None)

    def components(self):
        w = self.weights
        accept = [self.scale*self.m[1][s] - self.loss*weight for s,weight in enumerate(w)]
        a = [max(0,x) for x in accept]
        threshold = {s:(a[s]+(self.loss+self.recovery_costs[s])*w[s])/self.scale for s in self.affordable}
        return -self.initial_cost+sum(a), tuple("return" if x>=0 else "abstain" for x in accept), threshold


def robust_policy(model):
    """Return the sharp lower value and a deterministic maximizing policy in O(signals)."""
    base, baseline, k = model.components()
    best, recover = None, ()
    for I in subsets(range(2)):
        scores = {s:sum(model.m[i][s] for i in I)-ks for s,ks in k.items()}
        gain = sum(model.f[i]-sum(model.m[i]) for i in I)+sum(max(0,x) for x in scores.values())
        if best is None or gain > best:
            best, recover = gain, {s for s,x in scores.items() if x > 0}
    return base + model.scale*best, tuple("recover" if s in recover else a for s,a in enumerate(baseline))


def sharp_upper(model):
    """Sharp upper envelope by enumeration of affordable recovery subsets."""
    base, _, k = model.components()
    def gain(A):
        return sum(min(f,sum(row[s] for s in A)) for row,f in zip(model.m,model.f)) - sum(k[s] for s in A)
    return base + model.scale*max(gain(A) for A in subsets(model.affordable))


def law_value(model, h, policy=None):
    """Optimize or evaluate a continuation policy under one feasible complete joint law."""
    if (len(h)!=2 or any(len(row)!=len(model.weights) for row in h)
            or any(sum(row)!=f for row,f in zip(h,model.f))
            or any(not 0<=x<=cap for row,caps in zip(h,model.m) for x,cap in zip(row,caps))):
        raise ValueError("Infeasible latent success allocation")
    value = -model.initial_cost
    for s,w in enumerate(model.weights):
        payoffs = {"return":model.scale*model.m[1][s]-model.loss*w, "abstain":0}
        if model.recovery_costs[s] is not None:
            payoffs["recover"] = model.scale*(h[0][s]+h[1][s]) - (model.loss+model.recovery_costs[s])*w
        value += max(payoffs.values()) if policy is None else payoffs[policy[s]]
    return value
