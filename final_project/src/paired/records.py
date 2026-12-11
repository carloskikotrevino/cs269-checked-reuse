"""Validate public and private row shapes, cross-table accounting and artifact bindings."""
import json
from math import isfinite
from pathlib import Path
import re

from .model import digest,jsonl_read,read_blob

SCHEMA=Path(__file__).resolve().parents[2]/"configs/paired.schema.json"
NAMES=("trials","diagnostics","branches","grades")
ACTIONS=("deliver","blind","guided","restart","abstain","larger_initial")


def require(condition, message):
    if not condition:raise ValueError(message)


def shape(value, rule, definitions, path):
    if "$ref" in rule:
        return shape(value,definitions[rule["$ref"].split("/")[-1]],definitions,path)
    if "const" in rule:require(value==rule["const"],f"{path}: wrong constant")
    if "enum" in rule:require(value in rule["enum"],f"{path}: unknown category")
    types=rule.get("type")
    if not types:return
    types=types if isinstance(types,list) else [types]
    actual={bool:"boolean",int:"integer",float:"number",type(None):"null",str:"string",
            list:"array",dict:"object"}.get(type(value))
    require(actual in types or (actual=="integer" and "number" in types),f"{path}: wrong type")
    if actual=="object":
        require(set(rule["required"])<=set(value),f"{path}: missing required field")
        require(not (set(value)-set(rule["properties"])),f"{path}: unexpected field")
        for key, child in value.items():
            shape(child,rule["properties"][key],definitions,path+"."+key)
    elif actual=="array":
        for index,child in enumerate(value):
            shape(child,rule["items"],definitions,f"{path}[{index}]")
    elif actual in ("number","integer"):
        require(isfinite(value),f"{path}: non-finite number")
        if "minimum" in rule:require(value>=rule["minimum"],f"{path}: negative number")
    elif actual=="string":
        if "minLength" in rule:require(len(value)>=rule["minLength"],f"{path}: empty string")
        if "pattern" in rule:require(re.fullmatch(rule["pattern"],value) is not None,f"{path}: pattern mismatch")


def index_by(rows, *columns):
    out={}
    for row in rows:
        key=tuple(row[c] for c in columns)
        require(key not in out,"Duplicate key "+str(key))
        out[key]=row
    return out


def check_accounting(cost, cap):
    require(cost["units"]<=cap, "Reservation exceeded")
    require(abs(cost["units"]-cost["solver_units"]-cost["verification_units"]-cost["restoration_units"])<=1e-9,
            "Solver, verification and restoration components do not reconcile")
    require(cost["repeated_units"]+cost["restoration_units"]<=cost["units"],
            "Repeated execution and restoration are subcomponents of action cost")


def validate(folder):
    folder=Path(folder)
    schema=json.loads(SCHEMA.read_text())
    rows={n:jsonl_read(folder,("private/" if n=="grades" else "")+n+".jsonl") for n in NAMES}
    shape(rows,schema,schema["$defs"],"tables")
    seals=[{n:digest(rows[n]) for n in ("trials","diagnostics","branches")}]
    require(jsonl_read(folder,"public_seal.jsonl")==seals,"Public tables differ from pre-grading seal")
    trials=index_by(rows["trials"],"trial_id")
    signals=index_by(rows["diagnostics"],"trial_id")
    actions=index_by(rows["branches"],"trial_id","action")
    labels=index_by(rows["grades"],"trial_id","action")
    require(trials.keys()==signals.keys(),"Diagnostic/trial keys differ")
    expected={(t[0],a) for t in trials for a in ACTIONS}
    require(actions.keys()==expected==labels.keys(),"Branch/grade keys differ from paired design")
    for row in rows["trials"]:
        tid=row["trial_id"]; paid=row["initial_cost"]["units"]; cap=row["budget"]["units"]; fees=row["limits"]
        require(paid<=cap,"Initial budget exceeded")
        check_accounting(row["initial_cost"],fees["initial"])
        signal=signals[(tid,)]
        require(signal["experiment_id"]==row["experiment_id"] and signal["initial_state_hash"]==row["initial_state_hash"],
                "Diagnostic changed experiment or checkpoint")
        d=signal["diagnostic_cost"]["units"]
        require(signal["reserved_units"]==fees["diagnostic"] and paid+d<=cap,"Diagnostic exceeds path budget")
        check_accounting(signal["diagnostic_cost"],fees["diagnostic"])
        require((signal["diagnostic_output"] is not None)==(signal["execution_status"]=="completed"),"Diagnostic output/status mismatch")
        require(not(paid+fees["diagnostic"]>cap and (d or signal["execution_status"]!="budget_exhausted")),"Diagnostic admission mismatch")
        root=read_blob(folder,"states",row["root_state_hash"])
        state=read_blob(folder,"states",row["initial_state_hash"])
        require(state["task"]==root["task"] and state["task"]["task_id"]==row["task_id"],"Unexpected checkpoint origin")
        require(root["task"]["repository_id"]==row["repository_id"] and
                root["task"]["base_revision"]==row["repository_revision"],"Repository provenance mismatch")
        history=state["public_history"]
        expected_order=["primary","fallback"] if row["public_observations"]["workflow_escalated"] else ["primary"]
        require([h["solver"] for h in history]==expected_order,"Invalid workflow execution order")
        require(history[-1]["solver"]==row["initial_origin"] and
                history[-1]["candidate_id"]==row["initial_candidate_id"],"Final candidate trace mismatch")
        require(history[0]["passed"]==row["public_observations"]["workflow_test_passed"] and
                history[-1]["passed"]==row["public_observations"]["final_public_test_passed"],
                "Public observation trace mismatch")
        for event in history:
            read_blob(folder,"candidates",event["candidate_id"])
        candidate=read_blob(folder,"candidates",row["initial_candidate_id"])
        require(candidate==state["files"]["rules.json"],"Initial candidate/checkpoint mismatch")
        for a in ACTIONS:
            rec=actions[(tid,a)];grade=labels[(tid,a)]
            require(rec["experiment_id"]==grade["experiment_id"]==row["experiment_id"],"Experiment ID mismatch")
            is_root=a in ("larger_initial","restart")
            expected_start=row["root_state_hash"] if is_root else row["initial_state_hash"]
            require(rec["start_state_hash"]==expected_start and rec["initial_state_hash"]==row["initial_state_hash"],"Wrong branch start")
            require(rec["reserved_units"]==fees[a],"Wrong reservation")
            check_accounting(rec["action_cost"],fees[a])
            sunk=(0 if a=="larger_initial" else paid)+(d if a=="guided" else 0)
            require(sunk+rec["action_cost"]["units"]<=cap,"Branch exceeds path budget")
            failed_diag=a=="guided" and signal["execution_status"]!="completed"
            if failed_diag:
                require(rec["action_cost"]["units"]==0 and rec["execution_status"]==signal["execution_status"],"Unavailable guidance incorrectly used")
            elif sunk+fees[a]>cap:
                require(rec["action_cost"]["units"]==0 and rec["execution_status"]=="budget_exhausted","Unaffordable action dispatched")
            require(a=="guided" or not rec["diagnostic_supplied"],"Diagnostic leaked to other branch")
            if a=="guided" and rec["execution_status"]=="completed":require(rec["diagnostic_supplied"],"Guided success missing feedback")
            if a in ("blind","guided") and rec["execution_status"]=="completed":
                receipt=rec["worker_receipt"]
                require(receipt and receipt["empty_workdir"] and receipt["isolated_python"],"Missing matched worker evidence")
                request={"task":state["task"],"candidate":candidate,"seed":rec["repair_seed"],"model":rec["repair_model"],
                         "permissions":rec["tool_permissions"],"max_units":rec["reserved_units"],
                         "max_attempts":1,"timeout_seconds":20}
                if a=="guided":request["diagnostic"]=signal["diagnostic_output"]
                require(receipt["request_sha256"]==digest(request) and receipt["input_fields"]==sorted(request),
                        "Worker input differs from allowed public view")
            if a in ("blind","guided"):
                twin=actions[(tid,"guided" if a=="blind" else "blind")]
                for key in ("repair_seed","repair_model","tool_permissions","reserved_units","start_state_hash"):
                    require(rec[key]==twin[key],"Mismatched repair protocols")
            if a=="deliver":require(rec["candidate_id"]==row["initial_candidate_id"],"Delivery changed initial candidate")
            if a=="abstain":require(rec["execution_status"]=="abstained" and rec["candidate_id"] is None,"Invalid abstention")
            require((rec["execution_status"]=="completed")==(grade["evaluation_status"]!="not_applicable"),"Inconsistent evaluation eligibility")
            require((grade["correctness"] is not None)==(grade["evaluation_status"]=="graded"),"Missing or polluted grade")
            require(grade["candidate_id"]==rec["candidate_id"],"Wrong graded candidate")
            if rec["execution_status"]=="completed":require(rec["candidate_id"] is not None,"Completed without candidate")
            if rec["candidate_id"] is not None:read_blob(folder,"candidates",rec["candidate_id"])
    return {n:len(v) for n,v in rows.items()}
