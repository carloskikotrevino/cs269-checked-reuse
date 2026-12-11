"""Rebuild the portable JSON Schema used by the standard-library checker."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
STR={"type":"string","minLength":1}
NULLSTR={"type":["string","null"],"minLength":1}
NUM={"type":"number","minimum":0}
INT={"type":"integer","minimum":0}
B={"type":"boolean"}
HASH={"type":"string","pattern":"^[0-9a-f]{64}$"}
MAYBE_HASH={**HASH,"type":["string","null"]}
ACTIONS=["deliver","blind","guided","restart","abstain","larger_initial"]
STATUSES=["completed","abstained","invalid_output","infrastructure_failure","timeout","budget_exhausted"]

def obj(props):
    return {"type":"object","required":list(props),"additionalProperties":False,"properties":props}

def enum(values):
    return {"type":"string","enum":values}

def array(s):
    return {"type":"array","items":s}

def ref(name):return {"$ref":"#/$defs/"+name}


def build():
    cost_fields=["units","calls","mock_solver_runs","input_tokens","output_tokens","computed_usd","test_seconds",
                 "cpu_seconds","wall_seconds","restoration_seconds","solver_units","verification_units","restoration_units","repeated_units"]
    usage=obj({"provider":STR,"model":STR,"scope":enum(["request","turn","aggregate"]),
               "source":STR,"counts":obj({k:{"type":["integer","null"],"minimum":0} for k in
                                         ("input_tokens","output_tokens","cache_read_tokens","cache_write_tokens")})})
    usage["type"]=["object","null"]
    costs=obj({k:(INT if k in ("calls","mock_solver_runs","input_tokens","output_tokens") else NUM)
               for k in cost_fields}|{"provider_usage":usage})
    # Null values express unobserved duration, provider token count or provider charge.
    # Utility units and explicit reservations are compulsory in this accounting protocol.
    for k in ("input_tokens","output_tokens","computed_usd","test_seconds","cpu_seconds","wall_seconds","restoration_seconds"):
        field=dict(costs["properties"][k]);field["type"]=[field["type"],"null"];costs["properties"][k]=field
    limits=obj({k:NUM for k in ["initial","diagnostic",*ACTIONS]})
    common={"experiment_id":STR,"trial_id":STR}
    trials=obj({"schema_version":{"const":"1.0"},"synthetic":B,**common,"task_id":STR,
                "repository_id":STR,"problem_family":STR,"repository_revision":STR,
                "seed":INT,"draw":INT,"initial_solver":STR,"initial_origin":enum(["primary","fallback"]),
                "root_state_hash":HASH,"initial_state_hash":HASH,"initial_candidate_id":HASH,
                "initial_cost":ref("cost"),"budget":obj({"units":NUM}),"limits":limits,
                "public_observations":obj({"workflow_test_passed":B,"workflow_escalated":B,
                                           "final_public_test_passed":B}),"execution_status":{"const":"completed"}})
    signal=obj({"executable_failure":B,"category":STR,"violated_requirement":NULLSTR,
                "source_location":STR,"reproduction":obj({"operator":STR,"input":{"type":["integer","string"]},
                "expected":{"type":["integer","string"]},"observed":{"type":["integer","string"]}}),
                "suggested_scope":enum(["keep","repair","restart","abstain"])})
    signal["type"]=["object","null"]
    diagnostics=obj({**common,"initial_state_hash":HASH,"diagnostic_type":STR,"diagnostic_output":signal,
                     "execution_status":enum([x for x in STATUSES if x!="abstained"]),
                     "diagnostic_cost":ref("cost"),"reserved_units":NUM})
    receipt=obj({"request_sha256":HASH,"input_fields":array(STR),"empty_workdir":B,"isolated_python":B,
                 "max_attempts":INT,"timeout_seconds":NUM,"child_cpu_seconds":NUM})
    receipt["type"]=["object","null"]
    branches=obj({**common,"action":enum(ACTIONS),"initial_state_hash":HASH,"start_state_hash":HASH,
                  "candidate_id":MAYBE_HASH,"execution_status":enum(STATUSES),"reason":NULLSTR,"action_cost":ref("cost"),
                  "reserved_units":NUM,"repair_model":NULLSTR,"repair_seed":{"type":["integer","null"],"minimum":0},
                  "tool_permissions":array(STR),"diagnostic_supplied":B,"fork_seconds":NUM,"worker_receipt":receipt})
    grades=obj({**common,"action":enum(ACTIONS),"candidate_id":MAYBE_HASH,"correctness":{"type":["boolean","null"]},
                "evaluation_status":enum(["graded","not_applicable","infrastructure_failure","timeout"]),
                "evaluator_version":STR,"evaluation_contract":STR})
    names=("trials","diagnostics","branches","grades")
    return {"$schema":"https://json-schema.org/draft/2020-12/schema",
            "title":"Paired diagnosis and recovery, normalized four-table collection",
            "description":"Validate as an object of row arrays; rows on disk are JSON Lines. Only grades belongs to the evaluator.",
            "$defs":{"cost":costs,**dict(zip(names,(trials,diagnostics,branches,grades)))},
            **obj({n:array(ref(n)) for n in names})}

if __name__=="__main__":
    (ROOT/"configs/paired.schema.json").write_text(json.dumps(build(),indent=2)+"\n")
