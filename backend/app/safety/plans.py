"""Build validation context from live state and persist validated plans."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.events import hub
from app.database.models import Incident, RecoveryExecution, RemediationPlan
from app.database.models.enums import ActorType, PlanStatus
from app.infra.base import InfraError, InfrastructureAdapter
from app.safety.validator import PlanContext, Rejection, validate_plan

COOLDOWN_LOOKBACK_SECONDS = 600


@dataclass
class PlanOutcome:
    plan: RemediationPlan | None
    rejections: list[Rejection]


async def build_context(
    session: AsyncSession, adapter: InfrastructureAdapter, incident: Incident, now: datetime
) -> PlanContext:
    service = incident.service
    snap = None
    try:
        if service.name in adapter.service_names():
            snap = await adapter.get_snapshot(service.name)
    except InfraError:
        snap = None
    known = snap is not None
    since = now - timedelta(seconds=COOLDOWN_LOOKBACK_SECONDS)
    rows = (
        await session.execute(
            select(RecoveryExecution.action, func.max(RecoveryExecution.started_at))
            .join(RemediationPlan, RecoveryExecution.plan_id == RemediationPlan.id)
            .join(Incident, RemediationPlan.incident_id == Incident.id)
            .where(Incident.service_id == service.id, RecoveryExecution.started_at >= since)
            .group_by(RecoveryExecution.action)
        )
    ).all()
    return PlanContext(
        service=service.name,
        managed=bool(service.managed) and known,
        container_name=service.container_name,
        incident_status=incident.status,
        category=incident.category,
        service_down=known and not snap.reachable,
        seconds_since_action={action: (now - ts).total_seconds() for action, ts in rows},
    )


async def create_plan(
    session: AsyncSession,
    adapter: InfrastructureAdapter,
    incident: Incident,
    proposed: list[tuple[str, str]],
    *,
    execution_id: int | None = None,
    rationale: str | None = None,
    actor_type: ActorType = ActorType.AGENT,
    actor_id: str = "mitigation-agent",
) -> PlanOutcome:
    """Validate a proposal and persist it. Returns plan=None if nothing survives validation."""
    now = datetime.now(timezone.utc)
    ctx = await build_context(session, adapter, incident, now)
    steps, rejections = validate_plan(proposed, ctx)
    rejected = [{"action": r.action, "reason": r.reason} for r in rejections]

    if not steps:
        await write_audit(
            session, actor_type=actor_type, actor_id=actor_id, action="remediation.plan_rejected",
            entity_type="incident", entity_id=str(incident.id), details={"rejections": rejected},
        )
        await session.commit()
        return PlanOutcome(None, rejections)

    plan = RemediationPlan(
        incident_id=incident.id,
        execution_id=execution_id,
        status=PlanStatus.DRAFT.value,
        rationale=(rationale or "")[:2000] or None,
        steps=[s.to_json(i) for i, s in enumerate(steps)],
    )
    session.add(plan)
    await session.flush()
    await write_audit(
        session, actor_type=actor_type, actor_id=actor_id, action="remediation.plan_created",
        entity_type="incident", entity_id=str(incident.id),
        details={"plan_id": plan.id, "actions": [s.action for s in steps], "rejections": rejected},
    )
    await session.commit()
    await hub.broadcast("plan.created", {"plan_id": plan.id, "incident_id": incident.id, "steps": len(steps)})
    return PlanOutcome(plan, rejections)