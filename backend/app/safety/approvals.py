"""Human decisions on approval requests."""

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.events import hub
from app.database.models import ApprovalRequest, RemediationPlan, User
from app.database.models.enums import ActorType, ApprovalStatus


class ApprovalError(Exception):
    """kind: not_found | conflict | expired"""

    def __init__(self, kind: str, message: str, plan_id: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.plan_id = plan_id


async def decide(
    session: AsyncSession, approval_id: int, user: User, *, approve: bool, reason: str | None
) -> ApprovalRequest:
    # Row lock: two simultaneous decisions cannot both succeed.
    approval = await session.get(ApprovalRequest, approval_id, with_for_update=True, populate_existing=True)
    if approval is None:
        raise ApprovalError("not_found", "Approval request not found")
    if approval.status != ApprovalStatus.PENDING.value:
        raise ApprovalError("conflict", f"Approval request is already {approval.status}", approval.plan_id)

    plan = await session.get(RemediationPlan, approval.plan_id)
    now = datetime.now(timezone.utc)
    if approval.expires_at <= now:
        approval.status = ApprovalStatus.EXPIRED.value
        approval.reason = "expired without a decision"
        await session.commit()
        raise ApprovalError("expired", "Approval request has expired", approval.plan_id)

    approval.status = (ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED).value
    approval.decided_by = user.id
    approval.decided_at = now
    approval.reason = (reason or "").strip()[:500] or None
    await write_audit(
        session, actor_type=ActorType.USER, actor_id=str(user.id),
        action="approval.approved" if approve else "approval.rejected",
        entity_type="incident", entity_id=str(plan.incident_id),
        details={"approval_id": approval.id, "plan_id": plan.id, "action": approval.action,
                 "risk": approval.risk_level, "reason": approval.reason},
    )
    await session.commit()
    await hub.broadcast(
        "approval.decided",
        {"approval_id": approval.id, "plan_id": plan.id, "incident_id": plan.incident_id,
         "status": approval.status, "action": approval.action},
    )
    return approval