"""Reproduce the row-audit examples and a robust policy enumeration offline."""
import json
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / "theory/relative"))
from relative import Tables, optimize_relative, powerset, worst_gain

def main():
    folder = ROOT / "theory/row_audit"
    saved = json.loads((folder/"exact_results.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copyfile(folder/"check_theory.py",work/"check_theory.py")
        subprocess.run([sys.executable, "-B", "check_theory.py"],cwd=work,check=True,stdout=subprocess.DEVNULL)
        actual=json.loads((work/"exact_results.json").read_text())
    for obj in (saved,actual):
        obj.pop("python_version", None)
    if actual!=saved:
        raise ValueError("Exact archived audit differs")
    f=Fraction
    table=Tables([[f(x,33) for x in row] for row in ((3,0,5,8),(3,7,0,7))],(f(16,33),f(7,33)),100,100,(14,)*4)
    baseline={3}
    optimum=optimize_relative(table,baseline)
    best=max(worst_gain(table,a,baseline) for a in powerset(table.feasible))
    if best!=optimum.gain or best!=f(430,33) or optimum.recover!={2,3}:
        raise ValueError("Relative optimizer differs from exhaustive enumeration")
    print("Row-audit and same-marginals records match; 16 deterministic recovery sets checked, gain floor",best)
if __name__=="__main__":main()
