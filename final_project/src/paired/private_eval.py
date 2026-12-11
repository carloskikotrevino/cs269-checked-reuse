"""Offline evaluator process for trusted toy records. Read sealed outputs, write grading table."""
from pathlib import Path
import argparse
import json
from time import perf_counter, process_time
from .model import digest, evaluate_rules, jsonl_read, jsonl_write, read_blob

# These inputs are available only to this grading stage. Production should run it in a
# different trust domain, with private test mounts inaccessible to all runtime workers.
PRIVATE_CASES=(-17,-2,0,1,11)
EVALUATOR="synthetic-magnitude-private/1"
CONTRACT="all-five-integer-outputs-match/1"


def grade(folder):
    folder=Path(folder)
    rows={name:jsonl_read(folder,name+".jsonl") for name in ("trials","diagnostics","branches")}
    if jsonl_read(folder,"public_seal.jsonl") != [{n:digest(rs) for n,rs in rows.items()}]:
        raise ValueError("Public collection differs from grading seal")
    trials={r["trial_id"]:r for r in rows["trials"]}
    grades=[]
    for br in rows["branches"]:
        tr=trials[br["trial_id"]]
        status="not_applicable"
        answer=None
        if br["execution_status"]=="completed":
            if tr["task_id"]=="toy-11" and tr["draw"]==0 and br["action"]=="larger_initial":
                status="infrastructure_failure"  # independent synthetic evaluator outage
            else:
                rules=read_blob(folder,"candidates",br["candidate_id"])
                multiplier=2 if tr["problem_family"]=="double_magnitude" else 1
                answer=all(evaluate_rules(rules,n)==abs(n)*multiplier for n in PRIVATE_CASES)
                status="graded"
        grades.append({"experiment_id":tr["experiment_id"],"trial_id":tr["trial_id"],"action":br["action"],
                       "candidate_id":br["candidate_id"],"correctness":answer,"evaluation_status":status,
                       "evaluator_version":EVALUATOR,"evaluation_contract":CONTRACT})
    jsonl_write(folder,"private/grades.jsonl",grades)
    return len(grades)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data",type=Path)
    folder=parser.parse_args().data
    wall,cpu=perf_counter(),process_time()
    n=grade(folder)
    print(json.dumps({"branch_count":n,"evaluator_wall_seconds":perf_counter()-wall,
                      "evaluator_cpu_seconds":process_time()-cpu}))
