"""Offline checks of historical claims. Runs on packaged evidence and outputs JSON."""
import csv
import hashlib
import json
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "historical"))
from verified_reuse_v2.microbench import score_direct_baseline

def rows(name):
    with (BASE / "results" / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))

def obj(name):
    return json.loads((BASE / "results" / name).read_bytes())

def main():
    files=json.loads((BASE / "manifest/historical.json").read_bytes())["files"]
    for item in files:
        if hashlib.sha256((BASE/item["file"]).read_bytes()).hexdigest()!=item["sha256"]:
            raise ValueError("Changed original evidence: "+item["file"])
    cells=rows("procedures/cell_metrics.csv")
    early={}
    for r in cells:
        arm=early.setdefault(r["phase"]+"/"+r["arm"],[0,0,0])
        for i,k in enumerate(("correct","accepted_incorrect","http_responses")):
            arm[i]+=int(r[k])
    assert len(cells)==960 and early["B/weak"]==[80,40,40] and early["B/spot"]==[119,1,79]
    assert [early["A/"+k] for k in ("always_infer","exact_context_reuse","header_only_reuse")]==[[240,0,242],[240,0,160],[208,32,128]]
    direct=score_direct_baseline(BASE/"datasets/invoices")
    assert direct=={"correct":120,"tasks":120}
    parsers=rows("procedures/parser_pairs.csv")
    newly_admitted=sum(r["phase"]=="A" and r["old_pipeline_status"]!="valid" and r["accepted_v2"]=="1" for r in parsers)
    assert newly_admitted==247
    measured=rows("procedures/microbench_summary.csv")
    times={r["method"]:[round(float(r[x])/1000,1) for x in ("median_wall_ns","median_cpu_ns")]
           for r in measured if r["condition"]=="fresh_view" and r["record_count"]=="all"}
    sql=obj("sql/primary_results.json")
    assert sql["root_count"]==8 and sql["primary_policy"]["utility"]==24.5 and sql["primary_utility"]["fixed/gated_search"]==42
    pilot=rows("sql/paired_results.csv")
    errors=[r for r in pilot if r["procedure_correct"]=="False"]
    guided_by_parser=sum(r["extraction_outcome"]=="correct" for r in errors)
    beyond=sum(r["extraction_outcome"]=="correct" and not (r["search_correct"]=="True" and r["search_public_pass"]=="True") for r in pilot)
    assert (len(pilot),len(errors),guided_by_parser,beyond)==(16,13,12,9)
    brier=rows("sql/nested_logistic_actions.csv")
    brier_scores=[round(sum((float(r[k])-float(r["t"]))**2 for r in brier)/len(brier),5) for k in ("pre","post")]
    assert len(brier)==32 and brier_scores==[0.17574,0.13888]
    assert sum(float(r["realized_gross"]) for r in brier)/32==-0.9375
    sources=rows("cascades/main_table.csv")
    deficit=sum(int(r["total"]) for r in rows("cascades/reconciliation.csv"))
    assert deficit==-1824 and len(rows("cascades/abstentions.csv"))==26
    assert len(sources)==4 and sum(int(r["n"]) for r in sources)==922
    q=["qwen_fable","flash_terra"]
    for pair in q:
        primary=next(r for r in rows(f"cascades/{pair}/primary.csv") if r["method"]=="guarded")
        assert float(primary["delta"])==float(primary["lo95"])==float(primary["hi95"])==0 and int(primary["draw_records"])==124
    ceiling={}; evidence=[]
    for r in rows("acquisition/strata.csv"):
        if (r["split"],r["oracle"],r["loss"],r["budget"])!=("all","start","100","20"):continue
        parts=[float(r["mean_"+k]) for k in ("net_inference_fee_saved","net_verification_fee_saved","wrong_return_penalty_avoided","missed_successful_recovery_reward","correct_P_reward_restored")]
        assert abs(sum(parts)-float(r["mean_headroom"]))<1e-9
        ceiling[r["pair"]]=dict(cascade=float(r["mean_baseline_utility"]),oracle=float(r["mean_oracle_utility"]),parts=parts)
    for pair in q:
        r=next(r for r in rows("acquisition/group_transfer.csv") if r["pair"]==pair and r["panel"]=="fit_leave_one_contest_out")
        evidence.append((r["pair"],int(r["purchases"]),int(r["terminal_changes"]),float(r["net_vs_first_lookup"])))
    assert sorted(ceiling)==sorted(q) and [x[1:3] for x in evidence]==[(36,0),(0,0)]
    print(json.dumps(dict(frozen_files=len(files),controlled_correct_wrong_calls=early,direct_source=direct,
                          repaired_parser_additional_admissions=newly_admitted,fresh_wall_cpu_microseconds=times,
                          sql_hosted=dict(inputs=len(pilot),procedure_errors=len(errors),extracted_recoveries=guided_by_parser,
                                          extra_correct_over_gated_search=beyond),brier=brier_scores,
                          v6_transfer_total_difference=deficit,v8_primary=ceiling,v8_contest_transfers=evidence),indent=2))
if __name__=="__main__":main()
