"""Select engineering tasks from an independently prepared PUBLIC feasibility projection."""
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = {"task_id", "repository_id", "base_commit", "image_digest", "issue_sha256", "public_tests_sha256", "eligible", "reason"}
def sha(data):
    return hashlib.sha256(data).hexdigest()

def freeze(source, reserved):
    plan=json.loads((ROOT/"configs/pilot_plan.json").read_text())
    lock=json.loads((ROOT/"experiments/benchmark/source_lock.json").read_text())
    exclusions=json.loads(reserved.read_bytes())
    if set(exclusions)!={"repository_ids","task_ids"} or not all(isinstance(v,list) and all(isinstance(s,str) for s in v) for v in exclusions.values()):
        raise ValueError("Expected repository_ids and task_ids arrays in custody exclusion list")
    accepted={}; ids=set(); excluded=[]
    for line in source.read_text().splitlines():
        if not line.strip():continue
        r=json.loads(line)
        if set(r)!=PUBLIC or not isinstance(r["eligible"],bool):
            raise ValueError("Input must be the exact public feasibility projection")
        if not all(isinstance(r[k],str) and r[k] for k in PUBLIC-{"eligible","reason"}) or not isinstance(r["reason"],str):
            raise ValueError("Invalid public identifiers")
        if r["task_id"] in ids:raise ValueError("Duplicate task ID")
        ids.add(r["task_id"])
        if not re.fullmatch(r"[0-9a-f]{40}",r["base_commit"]):raise ValueError("Expected full base commit")
        for k in ("issue_sha256","public_tests_sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}",r[k]):raise ValueError("Expected SHA-256 for "+k)
        if not re.fullmatch(r"sha256:[0-9a-f]{64}",r["image_digest"]):raise ValueError("Resolve immutable image digest first")
        reason=r["reason"] if not r["eligible"] else ""
        if not r["eligible"] and not reason:raise ValueError("Record public feasibility exclusion reason")
        if r["task_id"] in exclusions["task_ids"] or r["repository_id"] in exclusions["repository_ids"]:reason="reserved or exposed"
        if reason:excluded.append({"task_id":r["task_id"],"reason":reason});continue
        accepted[r["task_id"]]=r
    # Seeded ordering and repository round-robin precede access to model outcomes.
    order=sorted(accepted,key=lambda k:sha(f"{plan['seed']}|{k}".encode()))
    queues={}
    for tid in order:queues.setdefault(accepted[tid]["repository_id"],[]).append(tid)
    if len(queues)<plan["minimum_repositories"] or len(order)<plan["maximum_tasks"]:
        raise ValueError("Need five eligible distinct tasks across at least two permitted repositories")
    selected=[]
    while len(selected)<plan["maximum_tasks"]:
        for queue in queues.values():
            if queue and len(selected)<plan["maximum_tasks"]:selected.append(accepted[queue.pop(0)])
    return {"plan_sha256":sha((ROOT/"configs/pilot_plan.json").read_bytes()),"dataset_revision":lock["dataset"]["revision"],
            "harness_revision":lock["harness"]["revision"],"public_projection_sha256":sha(source.read_bytes()),
            "exclusions_sha256":sha(reserved.read_bytes()),"eligible_tasks":len(accepted),"excluded":excluded,"tasks":selected}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--public",type=Path,required=True)
    p.add_argument("--reserved",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    manifest=freeze(args.public,args.reserved)
    with args.out.open("x") as output:
        json.dump(manifest,output,sort_keys=True,indent=2)
        output.write("\n")
    print("Sealed",len(manifest["tasks"]),"engineering task IDs. No evaluation or collection executed.")
