"""Fixed deployment rules. The interface exposes observations only after their acquisition."""

from dataclasses import dataclass


POLICIES = (
    "solve_test_escalate",
    "larger_initial",
    "always_review_repair",
    "blind_retry",
    "full_restart",
    "executable_failure_rule",
    "public_pass_or_abstain",
    "informed_blind",
    "informed_guided",
)
USES_DIAGNOSTIC = frozenset(
    {"always_review_repair", "informed_blind", "informed_guided"}
)


@dataclass(frozen=True)
class Decision:
    action: str
    costs: tuple
    acquired_diagnostic: bool
    stopped_at: str | None = None
    status: str | None = None


def terminal(policy, observed, diagnostic):
    if policy == "solve_test_escalate":
        return "deliver"
    if policy == "always_review_repair":
        return "guided"
    if policy == "blind_retry":
        return "blind"
    if policy == "full_restart":
        return "restart"
    if policy in {"executable_failure_rule", "public_pass_or_abstain"}:
        if observed["final_public_test_passed"]:
            return "deliver"
        return "blind" if policy == "executable_failure_rule" else "abstain"
    if policy in {"informed_blind", "informed_guided"}:
        if not diagnostic["executable_failure"]:
            return "deliver"
        scope = diagnostic["suggested_scope"]
        if scope in {"restart", "abstain"}:
            return scope
        if scope == "keep":
            return "deliver"
        if scope == "repair":
            return "blind" if policy == "informed_blind" else "guided"
        raise ValueError(f"Unknown diagnostic scope {scope}")
    raise ValueError(f"Unknown policy {policy}")


def choose(policy, trial, acquire):
    """Admit using precommitted upper limits. Only previously incurred costs reduce balance."""
    if policy not in POLICIES:
        raise ValueError(f"Unknown policy {policy}")
    limits = trial["limits"]
    budget = trial["budget"]["units"]
    initial_action = "larger_initial" if policy == "larger_initial" else "initial"
    if limits[initial_action] > budget:
        return Decision(initial_action, (), False, initial_action, "budget_exhausted")
    if policy == "larger_initial":
        return Decision("larger_initial", (), False)

    paid = [("initial", trial["initial_cost"])]
    remaining = budget - trial["initial_cost"]["units"]
    if not 0 <= trial["initial_cost"]["units"] <= limits["initial"]:
        raise ValueError("Initial fee exceeds its reservation or is negative")
    status = trial.get("execution_status", "completed")
    if status != "completed":
        return Decision("deliver", tuple(paid), False, "initial", status)
    inspected = policy in USES_DIAGNOSTIC
    finding = None
    if inspected:
        if limits["diagnostic"] > remaining:
            return Decision(
                "diagnostic", tuple(paid), False, "diagnostic", "budget_exhausted"
            )
        diagnostic = acquire()
        fee = diagnostic["diagnostic_cost"]
        if not 0 <= fee["units"] <= limits["diagnostic"]:
            raise ValueError("Diagnostic fee exceeds its reservation or is negative")
        paid.append(("diagnostic", fee))
        remaining -= fee["units"]
        if diagnostic["execution_status"] != "completed":
            return Decision(
                "diagnostic",
                tuple(paid),
                True,
                "diagnostic",
                diagnostic["execution_status"],
            )
        finding = diagnostic["diagnostic_output"]

    action = terminal(policy, trial["public_observations"], finding)
    if limits[action] > remaining:
        return Decision(action, tuple(paid), inspected, action, "budget_exhausted")
    return Decision(action, tuple(paid), inspected)
