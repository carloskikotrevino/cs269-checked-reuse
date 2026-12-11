import json
from pathlib import Path
import pytest
from ai_functions.ai_thread import PostConditionResult
from ai_functions.testing import ScriptedModel, Turn
from strands.tools.structured_output.structured_output_tool import StructuredOutputTool
from integration.strands_adapter import Candidate, invoke_native

TRACES = Path("results/integration_traces")
TRACES.mkdir(exist_ok=True, parents=True)


def schema(answer, *, amount):
    assert amount == "(31.55)"  # proves native matching-input binding
    obj = json.loads(answer)
    if type(obj.get("amount_cents")) is not int:
        return PostConditionResult(passed=False, message="amount_cents must be integer")


def save(name, result):
    (TRACES / f"{name}.json").write_text(json.dumps(result, indent=2))
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,expected", [(-3155, True), (3155, False)])
async def test_weak_pass_is_not_truth(answer, expected):
    r = save(f"weak_pass_{answer}", await invoke_native(
        ScriptedModel([Turn(text=json.dumps({"amount_cents":answer}), input_tokens=7, output_tokens=3)]),
        "(31.55)", post_conditions=[schema]))
    assert r["status"] == "ok"
    assert (r["artifact"]["amount_cents"] == -3155) == expected
    assert len(r["checker_calls"]) == len(r["invocation_records"]) == 1
    assert "fixture" in r["usage_provenance"]
    assert any(e["kind"] == "token_usage" for e in r["events"])


@pytest.mark.asyncio
@pytest.mark.parametrize("retries,calls,status", [(0,1,"error"), (1,2,"ok")])
async def test_native_rejection_then_repair(retries,calls,status):
    model = ScriptedModel([Turn(text='{"amount_cents":"bad"}'), Turn(text='{"amount_cents":-3155}')])
    r = save(f"retries_{retries}", await invoke_native(model, "(31.55)", post_conditions=[schema], max_attempts=retries))
    assert r["status"] == status
    assert len(r["invocation_records"]) == len(r["checker_calls"]) == calls
    assert model.remaining_turns == 2-calls
    assert r["outer_restorations"] == 0
    if retries:
        assert any("VALIDATION ERROR" in e.get("text", "") for e in r["events"])


@pytest.mark.asyncio
async def test_candidate_only_external_check():
    r = save("candidate_only", await invoke_native(ScriptedModel([Turn(text='{"amount_cents":3155}')]), "(31.55)"))
    assert r["checker_calls"] == [] and len(r["invocation_records"]) == 1
    assert r["native_max_retries"] == 0
    # External semantic assertion occurs after the immutable candidate hash.
    assert r["artifact_hash"] and r["artifact"]["amount_cents"] != -3155


@pytest.mark.asyncio
async def test_malformed_and_exhaustion():
    r = save("malformed", await invoke_native(ScriptedModel([Turn(text="not json")]), "(31.55)"))
    assert r["status"] == "malformed_output"
    r = save("exhausted", await invoke_native(ScriptedModel([]), "(31.55)"))
    assert r["status"] == "error" and "ScriptExhausted" in r["error"]
    assert len(r["invocation_records"]) == 1


@pytest.mark.asyncio
async def test_native_structured_tool_schema():
    tool = StructuredOutputTool(Candidate)
    model = ScriptedModel([Turn(tool_calls=((tool.tool_name, {"amount_cents":-3155}),))])
    r = save("structured", await invoke_native(model, "(31.55)", structured=True))
    assert r["status"] == "ok" and r["artifact"] == {"amount_cents":-3155}
    specs = [s for call in r["invocation_records"] for s in (call["tool_specs"] or [])]
    actual = next(s for s in specs if s["name"] == tool.tool_name)
    assert actual["inputSchema"]["json"]["properties"]["amount_cents"]["type"] == "integer"
    (TRACES / "generated_output_schema.json").write_text(json.dumps(actual, indent=2))


@pytest.mark.asyncio
async def test_cancellation():
    r = save("cancelled", await invoke_native(ScriptedModel([Turn(text="blocked",await_before="pause")]), "(31.55)", cancel_on_stream=True))
    assert r["status"] == "cancelled"
    assert r["artifact"] is None and len(r["invocation_records"]) == 1
    assert any(e["kind"] in {"cancelled", "terminated"} for e in r["events"])


@pytest.mark.asyncio
async def test_boolean_is_not_validator_contract():
    def unsupported(answer, *, amount):
        return False
    r = save("unsupported_boolean", await invoke_native(ScriptedModel([Turn(text='{}')]), "(31.55)", post_conditions=[unsupported]))
    assert r["status"] == "error" and "passed" in r["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("attempts,expected_calls",[(0,1),(1,1),(2,2)])
async def test_external_helper_counts_total_turns(attempts,expected_calls):
    from types import SimpleNamespace
    from ai_functions.ai_thread.postcondition import run_post_condition_loop
    from ai_functions.ai_thread.errors import AIFunctionError
    calls=[];events=[]
    async def send_turn(prompt):
        calls.append(prompt);return "candidate"
    def reject(answer):
        return PostConditionResult(passed=False,message="fixture rejection")
    with pytest.raises(AIFunctionError):
        await run_post_condition_loop(SimpleNamespace(on_event=events.append),"input",
                                      thread_name="external_helper",post_conditions=(reject,),
                                      max_attempts=attempts,inject_buffer=[],send_turn=send_turn)
    assert len(calls)==expected_calls
    save(f"external_helper_{attempts}",{"configured_attempts":attempts,"actual_turns":len(calls),
                                      "prompts":calls,"event_count":len(events),
                                      "provenance":"real helper with async turn fixture; CodexAgent not launched"})
