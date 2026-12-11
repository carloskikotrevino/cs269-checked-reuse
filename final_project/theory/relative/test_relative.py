import unittest
from fractions import Fraction as F
from .relative import (Tables, empirical_tables, powerset, optimize_relative, worst_gain,
                       optimize_absolute, optimize_minimax_regret)
from .certificate import cluster_estimate, joint_lp, confidence_gain


def example():
    cells=((3,0,5,8),(3,7,0,7))
    return Tables([[F(x,33) for x in row] for row in cells],(F(16,33),F(7,33)),
                  100,100,(14,)*4)


class RelativeChecks(unittest.TestCase):
    def test_three_distinct(self):
        model = example()
        b = {3}
        self.assertEqual(optimize_absolute(model)[1].recover, {2})
        opt = optimize_relative(model,b)
        self.assertEqual(opt.recover, {2,3})
        self.assertEqual(opt.gain, F(430,33))
        self.assertEqual(optimize_minimax_regret(model)[1], {0,2,3})
        self.assertEqual(worst_gain(model,{2},b), -F(860,33))

    def test_lp_witness_for_all_pairs(self):
        t = example()
        for a in powerset(t.feasible):
            for b in powerset(t.feasible):
                self.assertAlmostEqual(float(worst_gain(t,a,b)),joint_lp(t,a,b))

    def test_affordability_and_ties(self):
        t = empirical_tables([(0,1,0),(1,0,1)],3,100,100,[14,None,14])
        self.assertEqual(optimize_relative(t,{2}).recover,{0,2})
        with self.assertRaises(ValueError):
            optimize_relative(t,{1})

    def test_forced_outside(self):
        t = empirical_tables([(0,0,0)]*5,1,10,8,[1],outside=('P',))
        self.assertEqual(t.outside, ('P',))
        self.assertEqual(worst_gain(t,{0},set()), -1)
        self.assertEqual(optimize_relative(t,set()).gain,0)

    def test_cluster_target_and_prior(self):
        c = [[(0,1,0)]*5,[(1,0,1)]]
        t = cluster_estimate(c,2,100,100,[14,14])
        self.assertEqual(t.m, ((F(1,2),0),(0,F(1,2))))
        self.assertLess(confidence_gain(t,{0},set(),len(c))[0],0)
        self.assertEqual(confidence_gain(t,{},set(),len(c))[0],0)
        t = empirical_tables([],2,100,100,[14]*2,pseudocount=1)
        self.assertEqual(t.f,(F(1,4),F(1,4)))

if __name__=="__main__":
    unittest.main()
