"""Collect synthetic public execution records only. The evaluator runs in a later process."""
from dataclasses import asdict
from pathlib import Path
from time import perf_counter, process_time
import subprocess
from . import mocks
from .isolation import invoke
from .model import Budget, CostRecord, digest, jsonl_write, read_blob, save_blob

ACTIONS=("deliver","blind","guided","restart","abstain","larger_initial")
MODEL="authored-rules-mock/1"
PERMISSIONS=["read_public_issue","read_permitted_cases","edit_rule_table"]


def timed_cost(started, cpu, units=0, runs=0, **values):
    return CostRecord(units=units, mock_solver_runs=runs, wall_seconds=perf_counter()-started,
                      cpu_seconds=process_time()-cpu, **values).record()


def initial_run(task, seed, profile, draw, folder, config):
    budget=Budget(config["budgets"][profile])
    if not budget.admits(0,config["limits"]["initial"]):
        raise ValueError("Fixture requires affordable full initial cascade")
    root=task.state()
    root_hash=save_blob(folder,"states",root)
    state=read_blob(folder,"states",root_hash)
    trial_id=f'{config["experiment_id"]}.{task.task_id}.{draw}'
    started,cpu=perf_counter(),process_time()
    test_seconds=0.0
    for origin in ("primary","fallback"):
        rules=mocks.propose_initial(task,profile,draw,fallback=origin=="fallback")
        cid=save_blob(folder,"candidates",rules)
        passed,observed,seconds=mocks.run_public(task,rules)
        test_seconds+=seconds
        state["public_history"].append({"solver":origin,"candidate_id":cid,
                                        "value":task.public_input,"observed":observed,"passed":passed})
        if passed:break
    state["files"]["rules.json"]=rules
    checkpoint=save_blob(folder,"states",state)
    count=len(state["public_history"])
    return {
        "schema_version":"1.0","synthetic":True,"experiment_id":config["experiment_id"],"trial_id":trial_id,
        "task_id":task.task_id,"repository_id":task.repository_id,"problem_family":task.problem_family,
        "repository_revision":task.base_revision,"seed":seed,"draw":draw,"initial_solver":MODEL,
        "initial_origin":origin,"root_state_hash":root_hash,"initial_state_hash":checkpoint,
        "initial_candidate_id":cid,"public_observations":{
            "workflow_test_passed":state["public_history"][0]["passed"],"workflow_escalated":count==2,
            "final_public_test_passed":passed},
        "initial_cost":timed_cost(started,cpu,units=count*2,runs=count,solver_units=count,verification_units=count,test_seconds=test_seconds),
        "budget":{"units":budget.ceiling},"limits":config["limits"],"execution_status":"completed",
    }


def collect_diagnostic(task,trial,folder,fixture_fault=False):
    start,cpu=perf_counter(),process_time()
    reserve=trial["limits"]["diagnostic"]
    budget=Budget(trial["budget"]["units"])
    eligible=budget.admits(trial["initial_cost"]["units"],reserve)
    result=None
    if not eligible:
        status="budget_exhausted"
        cost=CostRecord().record()
    elif fixture_fault:
        status="infrastructure_failure"
        cost=timed_cost(start,cpu,units=1,verification_units=1)
    else:
        state=read_blob(folder,"states",trial["initial_state_hash"])
        result,elapsed=mocks.diagnostic(task,state["files"]["rules.json"])
        status="completed"
        cost=timed_cost(start,cpu,units=reserve,verification_units=reserve,test_seconds=elapsed)
    return {"experiment_id":trial["experiment_id"],"trial_id":trial["trial_id"],
            "initial_state_hash":trial["initial_state_hash"],"diagnostic_type":"permitted_case/1",
            "diagnostic_output":result,"execution_status":status,"diagnostic_cost":cost,
            "reserved_units":reserve}


def branch(task,trial,action,folder,signal=None,fault=None):
    if action not in ACTIONS:raise ValueError("Unknown action")
    if signal is not None and action!="guided":raise ValueError("Only guided repair receives the diagnostic")
    if action=="guided" and (signal is None or signal["trial_id"]!=trial["trial_id"] or
                             signal["initial_state_hash"]!=trial["initial_state_hash"]):
        raise ValueError("Guided repair needs the matching trial's diagnostic record")
    from_root=action in ("restart","larger_initial")
    state_id=trial["root_state_hash"] if from_root else trial["initial_state_hash"]
    paid=0 if action=="larger_initial" else trial["initial_cost"]["units"]
    diag_units=signal["diagnostic_cost"]["units"] if signal else 0
    reserve=trial["limits"][action]
    budget=Budget(trial["budget"]["units"])
    record={
        "experiment_id":trial["experiment_id"],"trial_id":trial["trial_id"],"action":action,
        "initial_state_hash":trial["initial_state_hash"],"start_state_hash":state_id,
        "candidate_id":None,"execution_status":"completed","reason":None,
        "action_cost":CostRecord().record(),"reserved_units":reserve,
        "repair_model":MODEL if action in ("blind","guided") else None,
        "repair_seed":trial["seed"] if action in ("blind","guided") else None,
        "tool_permissions":list(PERMISSIONS) if action in ("blind","guided") else [],
        "diagnostic_supplied":False,"fork_seconds":0.0,"worker_receipt":None,
    }
    if signal and signal["execution_status"]!="completed":
        record.update(execution_status=signal["execution_status"],reason="diagnostic_unavailable")
        return record
    if not budget.admits(paid+diag_units,reserve):
        record.update(execution_status="budget_exhausted",reason="prospective_path_limit")
        return record
    if action=="abstain":
        record.update(execution_status="abstained",reason="explicit_choice")
        return record
    if action=="deliver":
        record["candidate_id"]=trial["initial_candidate_id"]
        return record

    # JSON deserialization creates a fresh independent object. All actions start from the
    # sealed state, not from an object mutated by another branch. For the trusted fixture,
    # callbacks receive only value objects and cannot enumerate the artifact store by API.
    read_start,read_cpu=perf_counter(),process_time()
    state=read_blob(folder,"states",state_id)
    clone_seconds=perf_counter()-read_start
    clone_cpu=process_time()-read_cpu
    record["fork_seconds"]=0.0 if action=="restart" else clone_seconds
    start,cpu=perf_counter(),process_time()
    diagnostic_output=signal["diagnostic_output"] if signal else None
    record["diagnostic_supplied"]=diagnostic_output is not None
    child_cpu=0.0
    if fault:
        record.update(execution_status=fault,reason="authored_operational_fixture")
        work=min(2,reserve)
        if fault=="invalid_output":
            record["candidate_id"]=save_blob(folder,"candidates",{"malformed":True})
    else:
        if action in ("blind","guided"):
            request={"task":asdict(task),"candidate":state["files"]["rules.json"],"seed":trial["seed"],
                     "model":MODEL,"permissions":list(PERMISSIONS),"max_units":reserve,
                     "max_attempts":1,"timeout_seconds":20}
            if diagnostic_output is not None:
                request["diagnostic"]=diagnostic_output
            try:
                reply=invoke("paired.repair_worker",payload=request,timeout=request["timeout_seconds"])
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError,OSError) as exc:
                status="timeout" if isinstance(exc,subprocess.TimeoutExpired) else "infrastructure_failure"
                record.update(execution_status=status,reason="worker_process_failed")
                # The fixture charges the admitted tariff for an actual dispatch failure.
                # A real provider must reconcile observed usage even when the client times out.
                record["action_cost"]=timed_cost(start,cpu,units=reserve,runs=1,solver_units=reserve)
                return record
            rules=reply["candidate"]
            record["worker_receipt"]=reply["receipt"]
            child_cpu=reply["receipt"]["child_cpu_seconds"]
        else:
            rules=mocks.from_root(task,trial["seed"],larger=action=="larger_initial")
        # Each branch stores the complete final candidate as content-addressed data.
        state["files"]["rules.json"]=rules
        record["candidate_id"]=save_blob(folder,"candidates",rules)
        work=reserve
    cost=timed_cost(start,cpu,units=work,runs=1,solver_units=work)
    cost["cpu_seconds"]+=child_cpu
    if action=="restart":
        cost["restoration_seconds"]=clone_seconds
        cost["wall_seconds"]+=clone_seconds
        cost["cpu_seconds"]+=clone_cpu
        cost["restoration_units"]=min(work,1)
        cost["solver_units"]-=cost["restoration_units"]
        cost["repeated_units"]=min(work-cost["restoration_units"],trial["initial_cost"]["units"])
    record["action_cost"]=cost
    return record


def repair_fixture_fault(profile,draw):
    if profile==9 and draw==1:return "timeout"
    if profile==10 and draw==0:return "invalid_output"
    return None


def collect(folder,config):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    if any(folder.iterdir()):raise FileExistsError("Use an empty output directory")
    if config["limits"]!={"initial":4,"diagnostic":2,"deliver":0,"blind":3,"guided":3,
                           "restart":7,"abstain":0,"larger_initial":8}:
        raise ValueError("The synthetic fixture is costed at its frozen tariff")
    trials,diagnostics,branches=[],[],[]
    tasks={}
    # Complete every blind branch before the first independent diagnostic exists.
    # This even prevents a future guided artifact from entering a blind trial by a path mixup.
    blind={}
    for profile in range(len(config["budgets"])):
        task=mocks.task_for(profile)
        for draw in range(config["draws"]):
            seed=config["seed"]+17*profile+draw
            trial=initial_run(task,seed,profile,draw,folder,config)
            trials.append(trial)
            tasks[trial["trial_id"]]=(task,profile,draw)
            fault=repair_fixture_fault(profile,draw)
            blind[trial["trial_id"]]=branch(task,trial,"blind",folder,fault=fault)
    for trial in trials:
        tid=trial["trial_id"]
        task,profile,draw=tasks[tid]
        signal=collect_diagnostic(task,trial,folder,fixture_fault=profile==10 and draw==1)
        diagnostics.append(signal)
        for action in ACTIONS:
            if action=="blind":
                branches.append(blind[tid])
                continue
            fault=repair_fixture_fault(profile,draw) if action=="guided" else None
            if profile==11 and draw==1 and action=="restart":fault="infrastructure_failure"
            branches.append(branch(task,trial,action,folder,signal if action=="guided" else None,fault))
    for name,rows in (("trials",trials),("diagnostics",diagnostics),("branches",branches)):
        jsonl_write(folder,name+".jsonl",rows)
    seal={name:digest(rows) for name,rows in (("trials",trials),("diagnostics",diagnostics),("branches",branches))}
    jsonl_write(folder,"public_seal.jsonl",[seal])
    return len(trials)
