"""Independent validation of proposed actions. Pure functions: no I/O, fully testable.

The model's output is only a PROPOSAL. Everything is re-checked here, and again at execution time.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from app.safety.catalog import CATALOG, MAX_STEPS, RISK_RANK


@dataclass(frozen=True)
class PlanContext:
    service: str
    managed: bool
    container_name: str | None
    incident_status: str
    category: str | None
    service_down: bool
    seconds_since_action: dict = field(default_factory=dict)  # action -> seconds since last run on this service


@dataclass(frozen=True)
class ValidatedStep:
    action: str
    description: str
    risk: str
    requires_approval: bool
    read_only: bool
    target: str
    rationale: str

    def to_json(self, index: int) -> dict:
        return {
            "index": index, "action": self.action, "description": self.description, "risk": self.risk,
            "requires_approval": self.requires_approval, "read_only": self.read_only,
            "target": self.target, "rationale": self.rationale,
        }


@dataclass(frozen=True)
class Rejection:
    action: str
    reason: str


def check_step(action: str, ctx: PlanContext) -> str | None:
    """Return a rejection reason, or None if the action may run now."""
    spec = CATALOG.get(action)
    if spec is None:
        return "action is not in the allowlisted catalog"
    if not ctx.managed or ctx.container_name != f"sre-{ctx.service}":
        return "target is not a managed service container"
    if ctx.incident_status == "resolved":
        return "incident is already resolved"
    if ctx.service_down and action != "restart_container":
        return "service is down; only a container restart can act on it"
    if action == "restart_container" and not ctx.service_down:
        return "restart_container is only allowed when the service is down"
    since = ctx.seconds_since_action.get(action)
    if since is not None and since < spec.cooldown_seconds:
        return f"cooldown: ran {int(since)}s ago (minimum {spec.cooldown_seconds}s)"
    return None


def validate_plan(
    proposed: Sequence[tuple[str, str]], ctx: PlanContext
) -> tuple[list[ValidatedStep], list[Rejection]]:
    steps: list[ValidatedStep] = []
    rejections: list[Rejection] = []
    seen: set[str] = set()
    for raw_action, rationale in proposed:
        action = str(raw_action)
        if action in seen:
            rejections.append(Rejection(action[:64], "duplicate action"))
            continue
        seen.add(action)
        reason = check_step(action, ctx)
        if reason is None and len(steps) >= MAX_STEPS:
            reason = f"plans are limited to {MAX_STEPS} steps"
        if reason:
            rejections.append(Rejection(action[:64], reason))
            continue
        spec = CATALOG[action]
        steps.append(
            ValidatedStep(action, spec.description, spec.risk, spec.requires_approval, spec.read_only,
                          ctx.service, str(rationale)[:300])
        )
    # Safety ordering is enforced here, regardless of what order the model proposed:
    # read-only first, then by increasing risk.
    steps.sort(key=lambda s: (0 if s.read_only else 1, RISK_RANK[s.risk]))
    return steps, rejections