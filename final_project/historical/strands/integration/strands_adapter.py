"""Real Strands AI Function adapter. Scripted inference is explicitly labelled.

The returned candidate is operational evidence, never evaluator truth. No model
is invoked at import time and no live provider is selected implicitly.
"""
import asyncio
from dataclasses import asdict, is_dataclass
import json
from time import perf_counter, process_time
from pydantic import BaseModel, ConfigDict, StrictInt
from ai_functions import ai_function
from ai_functions.testing import RuntimeHarness, ScriptedModel
from integration.contracts import ExecutionResult, artifact_hash


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_cents: StrictInt


def serial(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if is_dataclass(value):
        return asdict(value)
    if hasattr(value, "value"):
        return value.value
    return str(value)


def instrument_model(model):
    """Record every stream entry, including exhaustion; preserve upstream model."""
    original = model.stream
    records = []
    def stream(*args, **kwargs):
        record = {"index": len(records) + 1, "status": "started",
                  "tool_specs": kwargs.get("tool_specs", args[1] if len(args) > 1 else None)}
        records.append(record)
        start = perf_counter()
        async def consume():
            try:
                async for event in original(*args, **kwargs):
                    if "metadata" in event:
                        record["usage_event"] = event["metadata"]
                    yield event
                record["status"] = "completed"
            except BaseException as exc:
                record["status"] = type(exc).__name__
                raise
            finally:
                record["elapsed_seconds"] = perf_counter() - start
        return consume()
    model.stream = stream
    return records


async def invoke_native(model, amount, *, post_conditions=(), max_attempts=0,
                        structured=False, timeout_seconds=10, cancel_on_stream=False):
    start, cpu = perf_counter(), process_time()
    records = instrument_model(model)
    check_records = []
    # Preserve matching input argument binding while recording checker entries.
    conditions = []
    for condition in post_conditions:
        def tracked(answer, amount, _condition=condition):
            entry = {"index": len(check_records) + 1, "input_amount": amount}
            check_records.append(entry)
            try:
                outcome = _condition(answer, amount=amount)
                entry["outcome"] = serial(outcome) if outcome is not None else None
                return outcome
            except Exception as exc:
                entry["error"] = type(exc).__name__ + ": " + str(exc)
                raise
        conditions.append(tracked)
    settings = dict(model=model, structured_output=structured, max_attempts=max_attempts,
                    post_conditions=conditions, coordinator_tools_enabled=False,
                    callback_handler=None, tools=[])
    if structured:
        @ai_function(**settings)
        def normalize(amount: str) -> Candidate:
            return f"Normalize the accounting amount {amount} to integer amount_cents."
    else:
        @ai_function(**settings)
        def normalize(amount: str) -> str:
            return f"Normalize the accounting amount {amount}. Return JSON with integer amount_cents."
    events, result, error, status = [], None, None, "ok"
    async with RuntimeHarness() as harness:
        handle = await harness.spawn(normalize, thread_name="normalization_candidate")
        task = asyncio.ensure_future(handle.run(amount=amount))
        try:
            if cancel_on_stream:
                async with asyncio.timeout(timeout_seconds):
                    while not records:
                        await asyncio.sleep(0)
                    await handle.terminate_now()
            raw = await asyncio.wait_for(task, timeout_seconds)
            result = raw.model_dump() if structured else json.loads(raw)
        except asyncio.CancelledError:
            status, error = "cancelled", "CancelledError"
        except TimeoutError:
            status, error = "timeout", "TimeoutError"
            await handle.terminate_now()
        except Exception as exc:
            status = "malformed_output" if isinstance(exc, json.JSONDecodeError) else "error"
            error = type(exc).__name__ + ": " + str(exc)
        events = json.loads(json.dumps(await harness.events(handle.id), default=serial))
    provenance = "scripted_fixture_tokens_not_measured_model_usage" if isinstance(model, ScriptedModel) else "provider_reported_stream_events"
    output = ExecutionResult(result, status, "strands_native_scripted" if isinstance(model, ScriptedModel) else "strands_native_hosted",
                             artifact_hash(result) if result is not None else None,
                             perf_counter()-start, process_time()-cpu, 0, records,
                             provenance, error).to_dict()
    output.update(events=events, checker_calls=check_records, native_max_retries=max_attempts,
                  outer_restorations=0, structured_output=structured)
    return output
