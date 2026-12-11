"""Admission and usage accounting for hosted inference. The default is zero spend.

Nothing in the zero-inference pilot calls a model. This module exists so that no hosted request
can be sent later without a reservation that fits a written authorization. It keeps five
quantities apart: the estimated upper charge reserved before a call, provider-reported usage,
usage that was never reported (a timeout keeps its reservation outstanding), the computed
charge, and the provider's own bill, which only Kiko can reconcile.
"""
import json
import os
from pathlib import Path
import time

REQUIRED = ("authorization_id", "backend", "model_id", "max_total_requests", "max_total_usd",
            "max_input_tokens_per_request", "max_output_tokens_per_request",
            "usd_per_million_input_tokens", "usd_per_million_output_tokens", "rate_source", "rate_checked_on")


class Refused(RuntimeError):
    """The request was not sent. Nothing was charged."""


class SpendLedger:
    def __init__(self, path, authorization):
        self.path = Path(path)
        self.authorization = authorization or {}
        self.events = []
        if self.path.exists():
            self.events = [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    # ----- authorization ----------------------------------------------------------------
    def enabled(self):
        a = self.authorization
        return bool(a.get("enabled")) and all(a.get(key) not in (None, "", 0) for key in REQUIRED)

    def upper_charge(self, input_tokens, output_tokens):
        a = self.authorization
        return (input_tokens * a["usd_per_million_input_tokens"] + output_tokens * a["usd_per_million_output_tokens"]) / 1e6

    # ----- state ------------------------------------------------------------------------
    def totals(self):
        reserved, settled = {}, {}
        for event in self.events:
            if event["event"] == "reserve":
                reserved[event["request_id"]] = event["reserved_usd"]
            elif event["event"] == "settle":
                settled[event["request_id"]] = event
        outstanding = sum(v for k, v in reserved.items() if k not in settled or settled[k]["usage_reported"] is False)
        completed = sum(e["computed_usd"] for e in settled.values() if e["usage_reported"])
        return {"requests": len(reserved), "completed_usd": completed, "outstanding_reserved_usd": outstanding,
                "unreported": sum(1 for e in settled.values() if not e["usage_reported"])}

    def _append(self, event):
        event["at"] = time.time()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        self.events.append(event)

    # ----- admission --------------------------------------------------------------------
    def reserve(self, request_id, input_tokens, output_tokens):
        if not self.enabled():
            raise Refused("Hosted inference is disabled: no complete written authorization is loaded.")
        a = self.authorization
        if any(e["event"] == "reserve" and e["request_id"] == request_id for e in self.events):
            raise Refused("Duplicate request ID " + str(request_id))
        if input_tokens > a["max_input_tokens_per_request"] or output_tokens > a["max_output_tokens_per_request"]:
            raise Refused("Request exceeds the per-request token caps")
        now = self.totals()
        if now["requests"] + 1 > a["max_total_requests"]:
            raise Refused("Request count cap reached")
        charge = self.upper_charge(input_tokens, output_tokens)
        margin = a.get("inflight_margin_usd", 0)
        if now["completed_usd"] + now["outstanding_reserved_usd"] + charge > a["max_total_usd"] - margin:
            raise Refused("Reservation does not fit the authorized dollar cap")
        self._append({"event": "reserve", "request_id": request_id, "reserved_usd": charge,
                      "max_input_tokens": input_tokens, "max_output_tokens": output_tokens,
                      "authorization_id": a["authorization_id"], "model_id": a["model_id"]})
        return charge

    def settle(self, request_id, usage, status):
        """Record provider-reported usage, or keep the reservation when usage is unknown."""
        reported = isinstance(usage, dict) and usage.get("input_tokens") is not None and usage.get("output_tokens") is not None
        computed = self.upper_charge(usage["input_tokens"], usage["output_tokens"]) if reported else None
        self._append({"event": "settle", "request_id": request_id, "status": status, "usage_reported": reported,
                      "provider_usage": usage if reported else None, "computed_usd": computed})
        return computed


class Broker:
    """Host-side gate between a worker's inference request and a provider transport."""

    def __init__(self, ledger, transport=None):
        self.ledger, self.transport = ledger, transport

    def call(self, request_id, payload, max_input_tokens, max_output_tokens):
        self.ledger.reserve(request_id, max_input_tokens, max_output_tokens)
        if self.transport is None:
            self.ledger.settle(request_id, {"input_tokens": 0, "output_tokens": 0}, "no_transport_configured")
            raise Refused("No live transport ships with this package. See reports/AUTHORIZATION_REQUEST.md.")
        try:
            reply = self.transport(payload)
        except TimeoutError:
            self.ledger.settle(request_id, None, "timeout_usage_unknown")
            raise
        self.ledger.settle(request_id, reply.get("usage"), "completed")
        return reply


def cost_envelope(authorization, trials, calls_per_workflow, workflows_per_trial=6, diagnostics_per_trial=1):
    """Upper bound in dollars for collecting every branch once. Refuses to guess a rate."""
    for key in ("usd_per_million_input_tokens", "usd_per_million_output_tokens",
                "max_input_tokens_per_request", "max_output_tokens_per_request"):
        if not authorization.get(key):
            raise ValueError("Fill in %s from a rate sheet you verified today before estimating." % key)
    per_call = (authorization["max_input_tokens_per_request"] * authorization["usd_per_million_input_tokens"]
                + authorization["max_output_tokens_per_request"] * authorization["usd_per_million_output_tokens"]) / 1e6
    calls = trials * (workflows_per_trial + diagnostics_per_trial) * calls_per_workflow
    return {"calls_upper": calls, "usd_per_call_upper": per_call, "usd_upper": calls * per_call}
