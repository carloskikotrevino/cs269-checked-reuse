"""Execute one candidate module on a list of cases. Runs as a short-lived child process.

The parent sets CPU, memory and file-size limits and enforces a hard wall limit. This child adds
a per-case interval timer so one non-terminating case does not hide the remaining cases. Only a
JSON result is written to the real stdout; candidate prints are discarded.
"""
import copy
import importlib.util
import io
import json
import signal
import sys
import time
import types


class CaseTimeout(BaseException):
    pass


def _alarm(signum, frame):
    raise CaseTimeout()


def normalize(value, depth=0):
    """Generators and tuples become lists so JSON expectations compare by value."""
    if depth > 50:
        return value
    if isinstance(value, types.GeneratorType):
        value = list(value)
    if isinstance(value, (list, tuple)):
        return [normalize(v, depth + 1) for v in value]
    return value


def matches(comparator, observed, expected, arguments):
    if comparator == "approx_abs_last_argument":
        return isinstance(observed, (int, float)) and not isinstance(observed, bool) \
            and abs(observed - expected) <= abs(arguments[-1])
    return observed == expected


def main():
    request = json.load(sys.stdin)
    out, sys.stdout = sys.stdout, io.StringIO()
    target = request["module_path"]
    covered, current = {}, [None]
    trace = bool(request.get("trace"))

    def tracer(frame, event, arg):
        if frame.f_code.co_filename != target:
            return None
        if event == "line" and current[0] is not None:
            covered[current[0]].add(frame.f_lineno)
        return tracer

    results = []
    signal.signal(signal.SIGALRM, _alarm)
    limit = float(request["per_case_seconds"])
    function = None
    load_error = None
    try:
        signal.setitimer(signal.ITIMER_REAL, limit)
        spec = importlib.util.spec_from_file_location("candidate", target)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        function = getattr(module, request["entry"])
    except CaseTimeout:
        load_error = ("timeout", "module import did not finish")
    except BaseException as exc:  # noqa: B902 - a candidate may raise anything
        load_error = ("exception", type(exc).__name__)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    for case in request["cases"]:
        entry = {"id": case["id"], "status": None, "observed": None, "seconds": 0.0}
        covered[case["id"]] = set()
        started = time.perf_counter()
        if load_error:
            entry["status"], entry["observed"] = load_error
        else:
            arguments = copy.deepcopy(case["input"])
            try:
                current[0] = case["id"]
                if trace:
                    sys.settrace(tracer)
                signal.setitimer(signal.ITIMER_REAL, limit)
                observed = normalize(function(*arguments))
                signal.setitimer(signal.ITIMER_REAL, 0)
                sys.settrace(None)
                good = matches(request["comparator"], observed, case["expected"], case["input"])
                entry["status"] = "pass" if good else "fail"
                entry["observed"] = repr(observed)[:300]
            except CaseTimeout:
                entry["status"], entry["observed"] = "timeout", "no result within %.3gs" % limit
            except BaseException as exc:  # noqa: B902
                entry["status"], entry["observed"] = "exception", type(exc).__name__
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
                sys.settrace(None)
                current[0] = None
        entry["seconds"] = time.perf_counter() - started
        if trace:
            entry["lines"] = sorted(covered[case["id"]])
        results.append(entry)
        if request.get("fail_fast") and entry["status"] != "pass":
            break
    out.write(json.dumps({"results": results}))
    out.flush()


if __name__ == "__main__":
    main()
