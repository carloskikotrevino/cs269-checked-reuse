#!/usr/bin/env python3
"""Standalone audit of recovery-aware verification theory. No provider calls.
Exact rational calculations; independent continuous LP check (SciPy optional).
Run python audit_theory.py --output audit_results.json
"""
from fractions import Fraction as F
from itertools import product, combinations
import argparse, json, random
from pathlib import Path

def f(x): return F(str(x))
def pos(x): return max(F(0),x)
def num(x): return {'exact':str(x),'decimal':float(x)} if isinstance(x,F) else x

def atoms_metrics(atoms, v=F(100), ell=F(100), cr=F(20), sunk=F(2)):
    # atoms[i,j,s] correctness of procedural and fallback, observation s; 0=reject
    assert sum(atoms.values())==1 and min(atoms.values())>=0
    p=sum(m for (i,j,s),m in atoms.items() if i==1)
    t=sum(m for (i,j,s),m in atoms.items() if j==1)
    r=sum(m for (i,j,s),m in atoms.items() if s==0)
    r1=sum(m for (i,j,s),m in atoms.items() if i==1 and s==0)
    h=sum(m for (i,j,s),m in atoms.items() if j==1 and s==0)
    u=[]; action=[]
    for s in (0,1):
        w=sum(m for (i,j,o),m in atoms.items() if o==s)
        a=sum(m for (i,j,o),m in atoms.items() if i==1 and o==s)
        b=sum(m for (i,j,o),m in atoms.items() if j==1 and o==s)
        vals={'return':(v+ell)*a-ell*w,'recover':(v+ell)*b-(ell+cr)*w,'abstain':F(0)}
        act=max(vals,key=vals.get); action.append(act); u.append(vals[act])
    # independently enumerate all 9 decision maps and sum atom rewards
    def value(policy):
        return -sunk+sum(m*(v if (i if policy[s]=='return' else j)==1 else -ell)
                           -m*(cr if policy[s]=='recover' else 0)
                           for (i,j,s),m in atoms.items() if policy[s]!='abstain')
    exact=max(value(a) for a in product(('return','recover','abstain'),repeat=2))
    assert exact == sum(u)-sunk
    return {'p':p,'t':t,'reject':r,'detection':(r-r1)/(1-p),
            'false_rejection':r1/p,'t_given_reject':h/r,
            'actions_reject_pass':action,'optimal_checked_utility':exact}

def law_from_reject(masses, rejects):
    a={}
    for ij,m,r in zip(((1,1),(1,0),(0,1),(0,0)),masses,rejects):
        a[(*ij,0)]=f(r); a[(*ij,1)]=f(m)-f(r)
    return a

def robust(m, f_i, v, ell, costs, sunk=F(0), allowed=None):
    # m[i][s] = mass ZP=i,S=s; f_i = mass ZP=i,ZT=1
    # costs conditional deterministic recovery costs; allow recovery in a subset
    n=len(m[0]); lam=v+ell; assert lam>0
    assert len(m)==2 and all(len(row)==n for row in m)
    assert sum(map(sum,m))==1 and all(0<=f_i[i]<=sum(m[i]) for i in range(2))
    w=[m[0][s]+m[1][s] for s in range(n)]
    a=[pos(lam*m[1][s]-ell*w[s]) for s in range(n)]
    pi=list(map(sum,m)); k=[(a[s]+(ell+costs[s])*w[s])/lam for s in range(n)]
    allowed=set(range(n)) if allowed is None else set(allowed)
    candidates=[]
    for bits in product((0,1),repeat=2):
        inds=[i for i in range(2) if bits[i]]
        score=[sum((m[i][s] for i in inds),F(0))-k[s] for s in range(n)]
        A=tuple(s for s in sorted(allowed) if score[s]>0)
        gain=sum((f_i[i]-pi[i] for i in inds),F(0))+sum((pos(score[s]) for s in allowed),F(0))
        candidates.append((gain,A))
    gain,A=max(candidates,key=lambda x:x[0]); base=sum(a)-sunk
    def worst(A):
        return base+lam*(sum(pos(f_i[i]-sum(m[i][s] for s in range(n) if s not in A)) for i in range(2))-sum(k[s] for s in A))
    def best(A):
        return base+lam*(sum(min(f_i[i],sum(m[i][s] for s in A)) for i in range(2))-sum(k[s] for s in A))
    subsets=[tuple(s for s,b in zip(sorted(allowed),bits) if b) for bits in product((0,1),repeat=len(allowed))]
    lower=base+lam*gain; upper=max(map(best,subsets))
    assert worst(A)==lower==max(map(worst,subsets))
    return {'lower':lower,'upper':upper,'fallback_obs':list(A), 'baseline':base,'k':k}

def lp_lower(m,fi,v,ell,costs,sunk,allowed=None):
    import numpy as np
    from scipy.optimize import linprog
    n=len(m[0]); allowed=set(range(n)) if allowed is None else set(allowed)
    lam=v+ell; w=[m[0][s]+m[1][s] for s in range(n)]
    a=[pos(lam*m[1][s]-ell*w[s]) for s in range(n)]
    k=[(a[s]+(ell+costs[s])*w[s])/lam for s in range(n)]
    # min sum y_s, y_s >= (h_0s+h_1s-k_s)_+ for allowed s
    c=np.array([0.]*(2*n)+[1. if s in allowed else 0. for s in range(n)])
    eq=np.zeros((2,3*n)); eq[0,:n]=1; eq[1,n:2*n]=1
    ub=[]; rhs=[]
    for s in allowed:
        row=np.zeros(3*n); row[s]=row[n+s]=1; row[2*n+s]=-1
        ub.append(row); rhs.append(float(k[s]))
    sol=linprog(c,A_ub=np.array(ub) if ub else None,b_ub=np.array(rhs) if ub else None,
                A_eq=eq,b_eq=list(map(float,fi)),
                bounds=[(0.,float(x)) for row in m for x in row]+[(0.,None)]*n,method='highs')
    assert sol.success,sol.message
    return float(sum(a)-sunk)+float(lam)*sol.fun

def binary_value(h):
    return -2+max(F(0),200*h-F('20.16'))+max(F(62),F('88.16')-200*h)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--output',type=Path,default=Path(__file__).with_name('audit_results.json')); p.add_argument('--trials',type=int,default=1200); args=p.parse_args()
    masses=['.78','.02','.08','.12']
    A=atoms_metrics(law_from_reject(masses,['.08','0','.08','0']))
    B=atoms_metrics(law_from_reject(masses,['.02','.02','0','.12']))
    assert A['optimal_checked_utility']==F('70.8') and B['optimal_checked_utility']==F(66)
    assert B['detection']>A['detection'] and B['false_rejection']<A['false_rejection']
    # Original example, now with SAME joint ZP,ZT distribution.
    # Rows i=0,1, cols reject,pass. f0=.18, f1=.72.
    m=[[f('.10'),f('.10')],[f('.08'),f('.72')]]; fi=[f('.18'),f('.72')]
    rb=robust(m,fi,F(100),F(100),[F(12)]*2,F(2))
    hmin=sum(pos(fi[i]+m[i][0]-sum(m[i])) for i in range(2))
    hmax=sum(min(fi[i],m[i][0]) for i in range(2))
    assert (hmin,hmax)==(f('.08'),f('.18'))
    assert rb['lower']==F(66) and rb['upper']==f('75.84')
    assert min(binary_value(h) for h in [hmin,hmax,f('.1008'),f('.1308')])==rb['lower']
    assert max(binary_value(hmin),binary_value(hmax))==rb['upper']
    # Same p,d,alpha, t, same (ZP,ZT), opposing preferred initial route.
    assert binary_value(f('.09'))==f('68.16') and binary_value(f('.162'))==f('72.24')
    # Garbling for every grid-ordered informative binary ROC pair.
    grid=[F(i,10) for i in range(11)]; garbling=0
    for aB,dB,aA,dA in product(grid,repeat=4):
        if not (aB<=aA<=dA<=dB):continue
        delta=(dA-aA)/(dB-aB) if dB>aB else F(0)
        g0=aA-aB*delta; g1=g0+delta
        assert 0<=g0<=g1<=1
        assert g0+(g1-g0)*aB==aA and g0+(g1-g0)*dB==dA
        garbling+=1
    rng=random.Random(20261204); lp_count=0; maxerr=0.; selective_example=None
    for j in range(args.trials):
        n=rng.randint(1,6); counts=[[rng.randint(0,15) for _ in range(n)] for _ in range(2)]
        if not sum(map(sum,counts)):counts[0][0]=1
        den=sum(map(sum,counts)); m=[[F(z,den) for z in row] for row in counts]
        fi=[F(rng.randrange(sum(row)+1),den) for row in counts]
        v=F(rng.randint(0,100)); ell=F(rng.randint(0,100));
        if v+ell==0:v=F(1)
        costs=[F(rng.randrange(61)) for _ in range(n)]; sunk=F(rng.randrange(10))
        allowed={s for s in range(n) if rng.random()>.2}
        rr=robust(m,fi,v,ell,costs,sunk,allowed)
        assert rr['lower']<=rr['upper']
        if j<300:
            try: lp=lp_lower(m,fi,v,ell,costs,sunk,allowed)
            except ImportError: pass
            else:
                err=abs(lp-float(rr['lower'])); maxerr=max(maxerr,err); assert err<1e-8
                lp_count+=1
        if selective_example is None and 0<len(rr['fallback_obs'])<len(allowed) and rr['lower']>rr['baseline']+2 and n>=3:
            selective_example={'m':m,'fi':fi,'v':v,'ell':ell,'costs':costs,'sunk':sunk,'allowed':sorted(allowed),'result':rr}
    result={'status':'passed','roc_counterexample':{'A':A,'B':B},'binary_fixed_joint_bounds':{'hmin':hmin,'hmax':hmax,'lower':F(66),'upper':f('75.84'),'direct':F(70),'h_low':f('.09'),'h_high':f('.162'),'utility_low':binary_value(f('.09')),'utility_high':binary_value(f('.162'))},'garbling_grid_checks':garbling,'exact_policy_subset_checks':args.trials,'independent_lp_checks':lp_count,'max_lp_error':maxerr,'selective_example':selective_example,'qualification':'All constructed examples and randomized summary laws are mathematical fixtures, not live LLM evidence.'}
    def encode(x):
        if isinstance(x,F):return num(x)
        raise TypeError(type(x))
    args.output.write_text(json.dumps(result,default=encode,indent=2)+'\n'); print(json.dumps(result,default=encode,indent=2))
if __name__=='__main__':main()
