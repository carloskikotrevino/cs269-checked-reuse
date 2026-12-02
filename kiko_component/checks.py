"""Runtime checks for the invoice workflow: normalize > join > aggregate.

Extracted and adapted from reference/diagnostic_workflow.py (weak_check,
spot_check, spot_cents, canonical_key). The checked properties are the same;
what is new is an explicit result (pass/reject, reason, rows inspected) and
rejection, instead of an uncaught exception, when a candidate is malformed.

Two checker options
  weak  structure, row preservation and local totals. It never re-reads the
        source amounts, so a wrong sign or a wrong category can pass.
  spot  the weak check plus a recomputation from the original input of a small
        set of source rows fixed before execution (default: the first row).
        Errors outside the selected rows or their category can still pass.

A PASS IS AN OBSERVATION, NOT A CORRECTNESS LABEL. Neither option establishes
that the whole output is correct.

Information boundary: this module imports no other module, opens no file and
never sees the evaluator or the expected answers. Its only evidence is the
arguments of check_stage.

Inspection counts. inspected_rows is the number of record reads the check
actually performed: one per row each time a row is read, in any of four
tables (the stage's received input, the candidate, the source invoices, the
source customers). A full scan of the source therefore costs its full length.
For stage 3 the candidate's records are its category totals. A rejection stops
the check, so it reports the rows read up to that point.
"""

STAGES = (1, 2, 3)
CHECKER_KINDS = ("weak", "spot")
FORMATS = ("decimal", "currency", "accounting", "cents", "european")
UNMAPPED = "UNMAPPED"


def canonical_key(customer_id):
    """Customer keys are joined after trimming and uppercasing (task rule)."""
    return customer_id.strip().upper()


def spot_cents(row):
    """Re-parse one source amount into signed integer cents.

    Same integer string parsing as the reference's spot_cents: independent of
    the evaluator's Decimal parser. Raises ValueError for an amount it cannot
    parse; the check then rejects instead of guessing.
    """
    amount, fmt = row["amount"], row["format"]
    if fmt not in FORMATS:
        raise ValueError(f"unknown format {fmt!r}")
    try:
        if fmt == "cents":
            return int(amount)
        negative = amount.startswith("-") or fmt == "accounting"
        text = amount.strip("-()$")
        if fmt == "european":
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
        whole, fraction = text.split(".")
        if len(fraction) != 2:
            raise ValueError("two decimal places are required")
        return (-1 if negative else 1) * (int(whole) * 100 + int(fraction))
    except ValueError:
        raise ValueError(f"cannot read amount {amount!r} as {fmt}") from None


class _Reject(Exception):
    """Internal: stop the check with a reason. Never leaves this module."""

    def __init__(self, reason, malformed=False):
        super().__init__(reason)
        self.reason = reason
        self.malformed = malformed


class _Tally:
    """Counts every record the check reads, per table."""

    def __init__(self):
        self.rows = {"received": 0, "candidate": 0,
                     "source_invoices": 0, "source_customers": 0}
        self.audited = 0  # source amounts re-parsed (the semantic part)


def _rows(table, where, label, required, tally):
    """Read a list-of-dicts table once; reject if it does not have that shape."""
    if not isinstance(table, list):
        raise _Reject(f"malformed {label}: expected a list of rows, got "
                      f"{type(table).__name__}", malformed=True)
    out = []
    for index, row in enumerate(table):
        tally.rows[where] += 1
        if not isinstance(row, dict):
            raise _Reject(f"malformed {label}: row {index} is "
                          f"{type(row).__name__}, not a dict", malformed=True)
        for key in required:
            if key not in row:
                raise _Reject(f"malformed {label}: row {index} has no {key!r}",
                              malformed=True)
        out.append(row)
    return out


def _require(condition, label, index, message):
    if not condition:
        raise _Reject(f"malformed {label}: row {index} {message}", malformed=True)


def _int_cents(rows, label):
    for index, row in enumerate(rows):
        _require(type(row["cents"]) is int, label, index,
                 f"cents is {type(row['cents']).__name__}, not int")


def _same_rows(received, candidate):
    if len(candidate) != len(received):
        raise _Reject(f"row count changed: received {len(received)}, "
                      f"candidate has {len(candidate)}")
    if [r["row_id"] for r in candidate] != [r["row_id"] for r in received]:
        raise _Reject("row ids or their order changed")


# ---------------------------------------------------------------- weak checks

def _weak_1(received, candidate, tally):
    source = _rows(received, "received", "received input", ("row_id",), tally)
    rows = _rows(candidate, "candidate", "candidate",
                 ("row_id", "customer_id", "cents"), tally)
    _int_cents(rows, "candidate")
    for index, row in enumerate(rows):
        _require(isinstance(row["customer_id"], str), "candidate", index,
                 "customer_id is not a string")
    _same_rows(source, rows)


def _weak_2(received, candidate, tally):
    source = _rows(received, "received", "received input", ("row_id", "cents"), tally)
    _int_cents(source, "received input")
    rows = _rows(candidate, "candidate", "candidate",
                 ("row_id", "cents", "category"), tally)
    _int_cents(rows, "candidate")
    for index, row in enumerate(rows):
        _require(isinstance(row["category"], str), "candidate", index,
                 "category is not a string")
    _same_rows(source, rows)
    before, after = sum(r["cents"] for r in source), sum(r["cents"] for r in rows)
    if before != after:
        raise _Reject(f"cents total not conserved: received {before}, candidate {after}")


def _weak_3(received, candidate, tally):
    source = _rows(received, "received", "received input", ("cents",), tally)
    _int_cents(source, "received input")
    if not isinstance(candidate, dict) or not isinstance(candidate.get("totals"), dict):
        raise _Reject("malformed candidate: expected {'totals': {...}, 'row_count': int}",
                      malformed=True)
    if type(candidate.get("row_count")) is not int:
        raise _Reject("malformed candidate: row_count is missing or not an int",
                      malformed=True)
    for category, total in candidate["totals"].items():
        tally.rows["candidate"] += 1
        if not isinstance(category, str) or type(total) is not int:
            raise _Reject(f"malformed candidate: total for {category!r} must map "
                          "a string category to an int", malformed=True)
    if candidate["row_count"] != len(source):
        raise _Reject(f"row_count {candidate['row_count']} does not match the "
                      f"{len(source)} received rows")
    before, after = sum(r["cents"] for r in source), sum(candidate["totals"].values())
    if before != after:
        raise _Reject(f"category totals sum to {after}, received cents sum to {before}")


# ------------------------------------------- spot checks (partial source audit)

def _source_invoices(root):
    invoices = root.get("invoices") if isinstance(root, dict) else None
    if not isinstance(invoices, list):
        raise _Reject("cannot audit: root has no 'invoices' list")
    return invoices


def _selected_source_row(root, index, tally):
    invoices = _source_invoices(root)
    if index >= len(invoices):
        raise _Reject(f"cannot audit: source has no row at index {index}")
    tally.rows["source_invoices"] += 1
    return _usable(invoices[index], index)


def _usable(row, index):
    keys = ("row_id", "customer_id", "amount", "format")
    if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in keys):
        raise _Reject(f"cannot audit: source row at index {index} is not a "
                      "{row_id, customer_id, amount, format} record of strings")
    return row


def _audit_cents(row, tally):
    tally.audited += 1
    try:
        return spot_cents(row)
    except ValueError as error:
        raise _Reject(f"cannot audit source row {row['row_id']!r}: {error}") from None


def _customer_lookup(root, tally):
    customers = root.get("customers") if isinstance(root, dict) else None
    if not isinstance(customers, list):
        raise _Reject("cannot audit: root has no 'customers' list")
    lookup = {}
    for index, row in enumerate(customers):
        tally.rows["source_customers"] += 1
        if (not isinstance(row, dict) or not isinstance(row.get("customer_id"), str)
                or "category" not in row):
            raise _Reject(f"cannot audit: customer row at index {index} is unusable")
        lookup[canonical_key(row["customer_id"])] = row["category"]
    return lookup


def _group_of(row, lookup):
    return lookup.get(canonical_key(row["customer_id"]), UNMAPPED)


def _spot_1(candidate, root, selected, tally):
    for index in selected:
        source = _selected_source_row(root, index, tally)
        expected = _audit_cents(source, tally)
        if index >= len(candidate):
            raise _Reject(f"source row {source['row_id']!r} is missing from the candidate")
        tally.rows["candidate"] += 1
        got = candidate[index]["cents"]
        if got != expected:
            raise _Reject(f"source row {source['row_id']!r}: candidate has {got} cents, "
                          f"the source amount {source['amount']!r} is {expected}")


def _spot_2(candidate, root, selected, tally):
    lookup = _customer_lookup(root, tally)
    for index in selected:
        source = _selected_source_row(root, index, tally)
        found = None
        for row in candidate:
            tally.rows["candidate"] += 1
            if row["row_id"] == source["row_id"]:
                found = row
                break
        if found is None:
            raise _Reject(f"source row {source['row_id']!r} is missing from the candidate")
        expected = _audit_cents(source, tally)
        if found["cents"] != expected:
            raise _Reject(f"source row {source['row_id']!r}: candidate has "
                          f"{found['cents']} cents, the source amount "
                          f"{source['amount']!r} is {expected}")
        group = _group_of(source, lookup)
        if found["category"] != group:
            raise _Reject(f"source row {source['row_id']!r}: candidate category "
                          f"{found['category']!r}, the customer table gives {group!r}")


def _spot_3(candidate, root, selected, tally):
    lookup = _customer_lookup(root, tally)
    expected = {}
    for index in selected:
        expected[_group_of(_selected_source_row(root, index, tally), lookup)] = 0
    # Group audit: recompute each selected category's total from the source.
    # This reads EVERY source row, and every read is counted.
    for index, row in enumerate(_source_invoices(root)):
        tally.rows["source_invoices"] += 1
        group = _group_of(_usable(row, index), lookup)
        if group in expected:
            expected[group] += _audit_cents(row, tally)
    for group, total in expected.items():
        tally.rows["candidate"] += 1
        got = candidate["totals"].get(group)
        if got != total:
            raise _Reject(f"category {group!r}: candidate total is {got}, "
                          f"the source rows give {total}")


_WEAK = {1: _weak_1, 2: _weak_2, 3: _weak_3}
_SPOT = {1: _spot_1, 2: _spot_2, 3: _spot_3}


def _selection(selected_rows):
    selected = tuple(selected_rows)
    if not selected or any(type(i) is not int or i < 0 for i in selected):
        raise ValueError("selected_rows must be a non-empty set of source row "
                         f"indices (0, 1, ...); got {selected_rows!r}")
    return selected


def check_stage(stage, received, candidate, root, *, kind="weak", selected_rows=(0,)):
    """Check one stage's candidate output. Never raises for bad candidate data.

    stage          1 normalize, 2 join, 3 aggregate
    received       the input that stage was given
    candidate      the output the executor produced for it
    root           the unchanged original input (read only by kind="spot")
    kind           "weak" or "spot"
    selected_rows  source row indices the spot check recomputes (ignored by
                   the weak check); fix them before execution and keep them
                   the same in a paired immediate/delayed comparison

    Returns a dict:
      passed               bool; True is NOT a correctness label
      reason               short text explaining the observation
      inspected_rows       record reads performed (see module docstring)
      inspected            the same count split by table
      audited_source_rows  source amounts re-parsed (0 for the weak check)
      malformed            True when rejected because the candidate, or the
                           input it was computed from, has the wrong shape
      stage, checker       echoed for the trace

    Only a programming error raises ValueError: an unknown stage, an unknown
    kind or an invalid selected_rows.
    """
    if stage not in STAGES:
        raise ValueError(f"stage must be one of {STAGES}; got {stage!r}")
    if kind not in CHECKER_KINDS:
        raise ValueError(f"kind must be one of {CHECKER_KINDS}; got {kind!r}")
    selected = _selection(selected_rows) if kind == "spot" else ()
    tally = _Tally()
    try:
        _WEAK[stage](received, candidate, tally)
        if kind == "spot":
            _SPOT[stage](candidate, root, selected, tally)
        passed, malformed = True, False
        reason = "weak properties hold"
        if kind == "spot":
            reason += f"; source audit of row index {list(selected)} agrees"
        reason += " (not a proof of correctness)"
    except _Reject as rejection:
        passed, reason, malformed = False, rejection.reason, rejection.malformed
    return {"passed": passed, "reason": reason,
            "inspected_rows": sum(tally.rows.values()),
            "inspected": dict(tally.rows),
            "audited_source_rows": tally.audited,
            "malformed": malformed, "stage": stage, "checker": kind}


def make_checker(kind="weak", selected_rows=(0,)):
    """Checker factory: returns checker(stage, received, candidate, root).

    Build it once and pass the same object to both schedules, so the checked
    properties and the selected rows are identical in a paired comparison.
    """
    if kind not in CHECKER_KINDS:
        raise ValueError(f"kind must be one of {CHECKER_KINDS}; got {kind!r}")
    selected = _selection(selected_rows) if kind == "spot" else ()  # weak audits none

    def checker(stage, received, candidate, root):
        return check_stage(stage, received, candidate, root,
                           kind=kind, selected_rows=selected)

    checker.kind = kind
    checker.selected_rows = selected
    return checker
