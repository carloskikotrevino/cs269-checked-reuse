"""Frozen plan decoder. The only task-specific information used here is the public header list."""

from collections import Counter
from decimal import Decimal
import json

from strands_potential_pilot import plans


MAX_RESPONSE_BYTES = 16_000  # Same raw UTF-8 ceiling as the legacy plan parser.


class ProtocolError(ValueError):
    """A bounded failure label suitable for trace records."""


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("duplicate_key")
        result[key] = value
    return result


def reject_constant(_):
    raise ProtocolError("nonfinite_constant")


def strict_json(text):
    try:
        return json.loads(text, object_pairs_hook=unique_pairs, parse_constant=reject_constant, parse_float=Decimal)
    except RecursionError:
        raise ProtocolError("nesting_limit") from None


def containers(text):
    """Yield outermost complete containers only. Escaped quotes and string content are opaque."""
    stack = []
    start = None
    quoted = escaped = False
    for i, char in enumerate(text):
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char in "{[":
            if not stack:
                start = i
            stack.append("}" if char == "{" else "]")
        elif char in "]}":
            if not stack or stack.pop() != char:
                raise ProtocolError("unbalanced_enclosure")
            if not stack:
                yield text[start:i+1]
    if stack or quoted:
        raise ProtocolError("unbalanced_enclosure")


def schema_error(obj, case):
    if not isinstance(obj, dict):
        return "wrong_type"
    try:
        plans.check_plan(obj, case)
    except (ValueError, TypeError):
        return "invalid_schema"
    return None


def decode_plan(text, case):
    result = {"plan": None, "interface_mode": None, "decoder_failure": None,
              "valid_spans": 0, "distinct_valid_plans": 0, "discarded_spans": {}}
    def reject(reason):
        return {**result, "decoder_failure": reason}
    if not isinstance(text, str):
        return reject("no_text")
    try:
        length = len(text.encode("utf-8"))
    except UnicodeError:
        return reject("invalid_utf8")
    if length > MAX_RESPONSE_BYTES:
        return reject("byte_limit")
    if not text.strip():
        return reject("empty_response")
    try:
        obj = strict_json(text)
    except ProtocolError as exc:
        return reject(str(exc))
    except (ValueError, TypeError):
        pass
    else:
        error = schema_error(obj, case)
        if error:
            return reject(error)
        return {**result, "plan": obj, "valid_spans": 1, "distinct_valid_plans": 1, "interface_mode": "whole_json"}

    valid = {}
    discarded = Counter()
    try:
        for span in containers(text):
            try:
                obj = strict_json(span)
            except ProtocolError:
                raise
            except (ValueError, TypeError):
                discarded["invalid_json"] += 1
                continue
            error = schema_error(obj, case)
            if error:
                discarded[error] += 1
                continue
            key = json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
            valid[key] = obj
            result["valid_spans"] += 1
    except ProtocolError as exc:
        result.update(discarded_spans=dict(discarded), distinct_valid_plans=len(valid))
        return reject(str(exc))
    result.update(discarded_spans=dict(discarded), distinct_valid_plans=len(valid))
    if len(valid) > 1:
        return reject("conflicting_plans")
    if not valid:
        return reject(next(iter(discarded)) if len(discarded) == 1 else "no_valid_object")
    return {**result, "plan": next(iter(valid.values())),
            "interface_mode": "deduplicated" if result["valid_spans"] > 1 else "extracted"}


def legacy_diagnostics(text, case, eligible):
    """Apply both historical gates independently. Diagnostics never choose the v2 action."""
    if not isinstance(text, str):
        return {"old_native_format":"unavailable", "old_strict_plan":"unavailable",
                "old_pipeline_status":"provider_ineligible" if not eligible else "invalid_json"}
    from strands_potential_pilot.native_backend import _invalid_constant, _unique_object
    try:
        obj = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
        native_ok = isinstance(obj, dict)
    except (ValueError, TypeError, RecursionError):
        native_ok = False
    try:
        plans.parse_plan(text, case)
        strict_ok = True
    except (ValueError, TypeError, RecursionError):
        strict_ok = False
    if not eligible:
        status = "provider_ineligible"
    elif not native_ok:
        status = "invalid_json"
    else:
        status = "valid" if strict_ok else "invalid_plan"
    return {"old_native_format":"accepted" if native_ok else "rejected",
            "old_strict_plan":"accepted" if strict_ok else "rejected","old_pipeline_status":status}
