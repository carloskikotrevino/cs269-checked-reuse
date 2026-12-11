"""Finite-sample lower certificate for a common-protocol policy contrast."""
from fractions import Fraction
from math import log, sqrt
import numpy as np
from scipy.optimize import linprog
from .relative import Tables, checked_set, empirical_tables


def cluster_estimate(clusters, n_signals, v, loss, recovery_costs, outside=None):
    """Equal-weight independent contest means; each contest gives one vector in [0,1]^K."""
    fitted = [empirical_tables(c, n_signals, v, loss, recovery_costs) for c in clusters]
    if not fitted:
        raise ValueError("at least one nonempty independent cluster required")
    m = [[sum(t.m[i][s] for t in fitted)/len(fitted) for s in range(n_signals)] for i in range(2)]
    f = [sum(t.f[i] for t in fitted)/len(fitted) for i in range(2)]
    return Tables(m, f, v, loss, recovery_costs, outside)


def atom_utility(tables, recover, i, s, t):
    if s in recover:
        return tables.scale * t - tables.loss - tables.recovery_costs[s]
    if tables.outside[s] == "P":
        return tables.scale * i - tables.loss
    return Fraction(0)


def joint_lp(tables, proposed, baseline, *, radius=0.0):
    """Minimize the utility contrast on original (P,S,T) atoms; bounds on measured margins."""
    a, b = [checked_set(tables, x) for x in (proposed, baseline)]
    n = len(tables.recovery_costs)
    atoms = [(i, s, t) for i in range(2) for s in range(n) for t in range(2)]
    obj = [float(atom_utility(tables, a, *atom) - atom_utility(tables, b, *atom)) for atom in atoms]
    features, targets = [], []
    for i in (0,1):
        for s in range(n):
            features.append([int((i,s) == (j,z)) for j,z,t in atoms])
            targets.append(float(tables.m[i][s]))
        features.append([int(i == j and t == 1) for j,z,t in atoms])
        targets.append(float(tables.f[i]))
    x = np.asarray(features)
    target = np.asarray(targets)
    if radius < 0:
        raise ValueError("negative confidence radius")
    if radius:
        res = linprog(obj, A_eq=[np.ones(len(atoms))], b_eq=[1],
                      A_ub=np.vstack([x,-x]), b_ub=np.r_[target + radius, -target + radius],
                      bounds=(0,1), method="highs")
    else:
        res = linprog(obj, A_eq=x, b_eq=target, bounds=(0,1), method="highs")
    if not res.success:
        raise ArithmeticError(res.message)
    return float(res.fun)


def confidence_gain(raw_estimate, proposed, baseline, independent_units, delta=.05):
    """Family-wise joint-margin box, for an unsmoothed arithmetic mean of independent units."""
    if type(independent_units) is not int or independent_units < 1 or not 0 < delta < 1:
        raise ValueError("invalid independent-unit count or miscoverage probability")
    n_coordinates = 2 * len(raw_estimate.recovery_costs) + 2
    radius = min(1., sqrt(log(2*n_coordinates/delta) / (2*independent_units)))
    return joint_lp(raw_estimate, proposed, baseline, radius=radius), radius
