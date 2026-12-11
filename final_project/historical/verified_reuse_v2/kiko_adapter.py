"""Source checking and staged execution on public inputs. No evaluator or model imports."""
import importlib.util
import random
import re
from collections import Counter
from contextvars import ContextVar
from copy import deepcopy
from pathlib import Path
from time import perf_counter_ns
from types import SimpleNamespace

from strands_potential_pilot import plans


COMPONENT = Path(__file__).resolve().parents[1] / "cs269-checked-reuse-main" / "kiko_component"


def _original(name):
    spec = importlib.util.spec_from_file_location(f"v2_original_kiko_{name}", COMPONENT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checks = _original("checks")
workflow = _original("run_checked")
_copy_meter = ContextVar("kiko_copy_meter", default=None)
_group_meter = ContextVar("kiko_group_meter", default=None)
_group_of = checks._group_of


def _measured_copy(value):
    meter = _copy_meter.get()
    if meter is None:
        return deepcopy(value)
    start = perf_counter_ns()
    copied = deepcopy(value)
    elapsed = perf_counter_ns() - start
    meter["timing"]["snapshot_ns"] += elapsed
    meter["work"]["snapshot_calls"] += 1
    if meter["pristine"] is None:
        meter["pristine"] = copied
    elif value is meter["pristine"]["invoices"]:
        # The original wrapper copies this exact list once per attempt;
        # subsequent copies for stage inputs are of distinct objects.
        if meter["started"]:
            meter["work"]["restart_snapshot_calls"] += 1
            meter["timing"]["restart_snapshot_ns"] += elapsed
        phase = "recovery" if meter["started"] else "first"
        meter["active"] = phase
        meter["phases"][phase] = {"start": start, "snapshot_ns": 0}
        meter["started"] = True
    if meter["active"] is not None:
        meter["phases"][meter["active"]]["snapshot_ns"] += elapsed
    return copied


def _observed_group(row, lookup):
    group = _group_of(row, lookup)
    meter = _group_meter.get()
    if meter is not None:
        if meter["calls"] < meter["k"]:
            meter["selected"].add(group)
        meter["calls"] += 1
    return group


# Private module instances; instrumentation delegates to the original operations.
# ContextVars keep simultaneous tasks' tallies separate across awaits.
workflow.deepcopy = _measured_copy
checks._group_of = _observed_group


# Exact supported public specification + ordered headers. No dataset IDs, regime
# labels, library contents or candidate plan enter the grammar.
GRAMMAR = {
    "The customer identifier is customer. Interpret amount as signed US dollars using a decimal point. A leading minus denotes a refund.":
        (("customer", "amount"), "customer", "amount", "decimal", None),
    "Use acct as the customer identifier. value is an unsigned integer count of cents. kind is RETURN for refunds and SALE for purchases.":
        (("acct", "value", "kind"), "acct", "value", "cents", "kind"),
    "The customer identifier is client_id. Interpret gross as signed US dollars using a decimal point. A leading minus denotes a refund.":
        (("gross", "client_id"), "client_id", "gross", "decimal", None),
    "Use buyer as the customer identifier. minor_amount is an unsigned integer count of cents. event is RETURN for refunds and SALE for purchases.":
        (("event", "buyer", "minor_amount"), "buyer", "minor_amount", "cents", "event"),
    "customer identifies the customer. amount is now an integer number of CENTS. A leading minus denotes a refund.":
        (("customer", "amount"), "customer", "amount", "cents", None),
    "acct identifies the customer. value is an unsigned US DOLLAR amount, written using a decimal point or whole dollars. kind is RETURN for refunds and SALE for purchases.":
        (("acct", "value", "kind"), "acct", "value", "decimal", "kind"),
}
INT = re.compile(r"-?[0-9]+")
DOLLARS = re.compile(r"(-?[0-9]+)(?:\.([0-9]{1,2}))?")


class UnsupportedSource(ValueError):
    pass


def sample_rows(n, seed):
    start = perf_counter_ns()
    selection = sorted(random.Random(seed).sample(range(n), min(3, n)))
    return selection, perf_counter_ns() - start


def build_source(public):
    """Create the verifier view. Original field tokens remain available separately."""
    if set(public) != {"headers", "rows", "specification"}:
        raise UnsupportedSource("unsupported public contract fields")
    rule = GRAMMAR.get(public["specification"])
    headers = tuple(public["headers"])
    if rule is None or headers != rule[0]:
        raise UnsupportedSource("unsupported public specification or headers")
    _, key, amount, fmt, direction = rule
    ci, ai = headers.index(key), headers.index(amount)
    fi = headers.index(direction) if direction else None
    invoices = []
    for index, raw in enumerate(public["rows"]):
        if len(raw) != len(headers) or not all(type(x) is str for x in raw):
            raise UnsupportedSource("unsupported source row")
        text = raw[ai]
        if fmt == "decimal":
            m = DOLLARS.fullmatch(text)
            if not m:
                raise UnsupportedSource("unsupported decimal token")
            text = m[1] + "." + (m[2] or "").ljust(2, "0")
        elif not INT.fullmatch(text):
            raise UnsupportedSource("unsupported integer token")
        if fi is not None:
            if text.startswith("-") or raw[fi] not in ("SALE", "RETURN"):
                raise UnsupportedSource("unsupported magnitude or refund indicator")
            if raw[fi] == "RETURN":
                text = "-" + text
        invoices.append({"row_id": str(index), "customer_id": raw[ci], "amount": text,
                         "format": fmt, "raw": list(raw)})
    customers = [{"customer_id": key, "category": value} for key, value in plans.CUSTOMERS.items()]
    return ({"headers": list(headers), "customers": customers, "invoices": invoices},
            {"view_source_invoices": len(invoices), "view_source_customers": len(customers),
             "view_amounts_lexed": len(invoices), "view_full_scans": 1})


def execute_stage(stage, received, root, plan):
    """Execute the selected plan using original raw tokens, then join and aggregate."""
    if stage == 1:
        headers = root["headers"]
        plans.check_plan(plan, SimpleNamespace(headers=headers))
        ci, ai = headers.index(plan["customer_column"]), headers.index(plan["amount_column"])
        mode = plan["refund_mode"]
        fi = headers.index(plan["refund_column"]) if mode == "flag" else None
        output = []
        for source in received:
            raw = source["raw"]
            text = raw[ai]
            negate = False
            if mode == "parentheses" and text.startswith("(") and text.endswith(")"):
                text, negate = text[1:-1], True
            if fi is not None:
                negate = raw[fi] == plan["refund_value"]
            if mode != "signed" and text.startswith("-"):
                raise ValueError("unsigned magnitude required for flag or parentheses")
            cents = plans._cents(text, plan["amount_format"])
            customer = raw[ci].strip(" \t\r\n\v\f").upper()
            output.append({"row_id": source["row_id"], "customer_id": customer,
                           "cents": -cents if negate else cents})
        return output
    if stage == 2:
        lookup = {r["customer_id"]: r["category"] for r in root["customers"]}
        return [dict(row, category=lookup.get(row["customer_id"], "UNMAPPED")) for row in received]
    if stage == 3:
        return {"totals": plans.category_totals(received), "row_count": len(received)}
    raise ValueError("unknown stage")


def canonical_rows(joined):
    return [{"row_number": int(r["row_id"]), "customer": r["customer_id"],
             "cents": r["cents"], "category": r["category"]} for r in joined]


def staged_artifacts(public, plan):
    root, _ = build_source(public)
    artifacts = []
    received = root["invoices"]
    for stage in (1, 2, 3):
        output = execute_stage(stage, received, root, plan)
        artifacts.append({"stage": stage, "received": received, "output": output})
        received = output
    return root, artifacts


def check_artifact(kind, selected, stage, received, candidate, root, *, base_checker=None):
    """Kiko's stage check plus verified customer identity on spot-audited rows."""
    base = base_checker or checks.make_checker(kind, selected)
    meter = {"calls": 0, "k": len(selected), "selected": set()}
    token = _group_meter.set(meter if kind == "spot" and stage == 3 else None)
    try:
        result = base(stage, received, candidate, root)
    finally:
        _group_meter.reset(token)
    native = result["inspected"]
    work = {
        "kiko_source_invoices": native["source_invoices"], "kiko_source_customers": native["source_customers"],
        "kiko_candidate_rows": native["candidate"], "kiko_received_rows": native["received"],
        "kiko_amounts_reparsed": result["audited_source_rows"], "selected_categories": len(meter["selected"]),
        "category_full_scans": int(meter["calls"] >= len(selected) + len(root["invoices"])
                                   and kind == "spot" and stage == 3),
        "identity_candidate_rows": 0, "identity_source_invoices": 0,
    }
    if kind == "spot" and stage in (1, 2) and result["passed"]:
        for i in selected:
            work["identity_source_invoices"] += 1
            work["identity_candidate_rows"] += 1
            expected = checks.canonical_key(root["invoices"][i]["customer_id"])
            if candidate[i].get("customer_id") != expected:
                result.update(passed=False, reason=f"selected row {i}: canonical customer differs from source")
                break
    result["inspected_rows"] += work["identity_source_invoices"] + work["identity_candidate_rows"]
    result["work"] = work
    return result


def execute_source(public):
    """Deterministic baseline defined solely by the public specification and customer table."""
    root, _ = build_source(public)
    return execute_source_root(root)


def execute_source_root(root):
    """Warm baseline with only the lexical source view already constructed."""
    lookup = {checks.canonical_key(r["customer_id"]): r["category"] for r in root["customers"]}
    rows, totals = [], Counter()
    for i, row in enumerate(root["invoices"]):
        customer = checks.canonical_key(row["customer_id"])
        cents = checks.spot_cents(row)
        category = lookup.get(customer, "UNMAPPED")
        rows.append({"row_number": i, "customer": customer, "cents": cents, "category": category})
        totals[category] += cents
    return {"rows": rows, "totals": dict(totals)}


def verify_full_source(public, rows, totals):
    """Check every graded field and the exact category set with strict numeric types."""
    root, _ = build_source(public)
    return verify_full_root(root, rows, totals)


def verify_full_root(root, rows, totals):
    expected = execute_source_root(root)
    if (type(rows) is not list or len(rows) != len(expected["rows"]) or type(totals) is not dict
            or any(type(v) is not int for v in totals.values()) or totals != expected["totals"]):
        return False
    return all(type(r) is dict and type(r.get("row_number")) is int and type(r.get("cents")) is int
               and r == ref for r, ref in zip(rows, expected["rows"], strict=True))


class _ControllerStop(BaseException):
    """Carry caller errors past the wrapper's intentional Exception-to-recovery rule."""


async def run_source(public, kind, selected_rows, obtain_plan, *, on_event=None, selection_ns=0):
    started = perf_counter_ns()
    details, attempts = [], []
    timing = Counter({k: 0 for k in ("adapter_ns", "selection_ns", "deterministic_execution_ns",
                    "checking_ns", "snapshot_ns", "restart_snapshot_ns", "obtain_plan_ns", "event_sink_ns")})
    timing["selection_ns"] = selection_ns
    try:
        root, counts = build_source(public)
    except UnsupportedSource as exc:
        timing["adapter_ns"] = perf_counter_ns() - started
        result = dict(status="unsupported", output=None, totals=None, reason=str(exc), trace=None,
                      checks=[], attempts=[], work={}, timing_ns=dict(timing, end_to_end_ns=perf_counter_ns()-started))
        if on_event:
            on_event({"event": "decision", "status": "unsupported", "reason": str(exc)})
        return result
    timing["adapter_ns"] = perf_counter_ns() - started
    work = Counter(counts)
    work["restart_snapshot_calls"] = 0
    indices = tuple(selected_rows)
    if kind not in ("weak", "spot") or any(type(i) is not int or not 0 <= i < len(root["invoices"])
                                            for i in indices) or len(set(indices)) != len(indices):
        raise ValueError("invalid checker or source selection")
    if kind == "spot" and len(indices) != min(3, len(root["invoices"])):
        raise ValueError("spot arm requires exactly three distinct rows, or all available rows")
    base = checks.make_checker(kind, indices)

    def emit(event):
        if on_event is not None:
            t = perf_counter_ns()
            try:
                on_event(event)
            except Exception as exc:
                raise _ControllerStop(exc) from exc
            finally:
                timing["event_sink_ns"] += perf_counter_ns() - t

    async def executor(stage, received, pristine, implementation):
        if stage == 1:
            t = perf_counter_ns()
            try:
                plan = await obtain_plan(implementation)
            except Exception as exc:
                raise _ControllerStop(exc) from exc
            finally:
                obtained_ns = perf_counter_ns() - t
                timing["obtain_plan_ns"] += obtained_ns
            attempts.append({"stage": implementation, "plan": plan, "failure": None, "stages": [],
                             "execution_ns_by_stage": {}, "obtain_plan_ns": obtained_ns, "checking_ns": 0})
            if plan is None:
                attempts[-1]["failure"] = "plan_rejected"
                emit({"event": "plan_rejected", "attempt": implementation})
                raise workflow.ExecutorError("no valid plan")
        attempt = attempts[-1]
        t = perf_counter_ns()
        try:
            output = execute_stage(stage, received, pristine, attempt["plan"])
        except (ValueError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
            attempt["failure"] = "execution_error"
            raise
        finally:
            elapsed = perf_counter_ns() - t
            timing["deterministic_execution_ns"] += elapsed
            attempt["execution_ns_by_stage"][str(stage)] = elapsed
            if attempt["failure"] == "execution_error":
                emit({"event": "execution_error", "attempt": implementation, "stage": stage})
        attempt["stages"].append(stage)
        emit({"event": "candidate", "attempt": implementation, "stage": stage, "output": output})
        return output

    def checker(stage, received, output, pristine):
        t = perf_counter_ns()
        observation = check_artifact(kind, indices, stage, received, output, pristine, base_checker=base)
        elapsed = perf_counter_ns() - t
        timing["checking_ns"] += elapsed
        attempts[-1]["checking_ns"] += elapsed
        work.update(observation["work"])
        detail = dict(observation, attempt=attempts[-1]["stage"], checking_ns=elapsed)
        details.append(detail)
        if not observation["passed"]:
            attempts[-1]["failure"] = "check_rejected"
        emit({"event": "observation", **detail})
        return observation

    checker.kind = kind
    checker.selected_rows = indices if kind == "spot" else ()
    copy_meter = {"timing": timing, "work": work, "pristine": None, "started": False,
                  "active": None, "phases": {}}
    token = _copy_meter.set(copy_meter)
    try:
        trace = await workflow.run_checked(root, executor, checker, schedule="immediate",
                    max_operations=13, max_restarts=1, initial="first", fallback="recovery")
        accepted = trace["status"] == "returned"
        output = canonical_rows(trace["artifacts"][-2]["output"]) if accepted else None
        totals = trace["returned"]["totals"] if accepted else None
        status = "accepted" if accepted else "abstained"
        emit(dict(event="decision", status=status, output=output, totals=totals))
    except _ControllerStop as exc:
        raise exc.args[0]
    finally:
        _copy_meter.reset(token)
    work["logical_operations"] = trace["operations"]
    work["restores"] = trace["accounting"]["restores"]
    finished = perf_counter_ns()
    for i, attempt in enumerate(attempts):
        phase = copy_meter["phases"][attempt["stage"]]
        end = copy_meter["phases"][attempts[i+1]["stage"]]["start"] if i+1 < len(attempts) else finished
        attempt.update(snapshot_ns=phase["snapshot_ns"], elapsed_ns=end-phase["start"])
    timing["end_to_end_ns"] = finished - started
    return dict(status=status, output=output, totals=totals, reason=trace["stop_reason"], trace=trace,
                checks=details, attempts=attempts, work=dict(work), timing_ns=dict(timing))
