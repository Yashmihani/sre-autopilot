"""Remediation routes: approvals, executions and plans."""

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.api.routes.incidents import _find
from app.database.models import ApprovalRequest, Incident, RecoveryExecution, RemediationPlan, User
from app.database.session import get_session
from app.safety.approvals import ApprovalError, decide
from app.safety.catalog import CATALOG
from app.safety.runner import PlanRunner
from app.schemas.remediation import (
    ApprovalOut, DecisionRequest, ExecutionOut, PlanOut, PlanStepOut, StepApproval, StepExecution,
)

router = APIRouter(tags=["remediation"])
_STATUS = {"not_found": 404, "conflict": 409, "expired": 409}

_APPROVALS = (
    select(ApprovalRequest, RemediationPlan, Incident, User.username)
    .join(RemediationPlan, ApprovalRequest.plan_id == RemediationPlan.id)
    .join(Incident, RemediationPlan.incident_id == Incident.id)
    .outerjoin(User, ApprovalRequest.decided_by == User.id)
)


def get_runner(request: Request) -> PlanRunner:
    runner = getattr(request.app.state, "runner", None)
    if runner is None:
        raise HTTPException(status_code=503, detail="Remediation runner is not available")
    return runner


def _approval_out(a, plan, incident, username, now) -> ApprovalOut:
    status = "expired" if a.status == "pending" and a.expires_at <= now else a.status
    spec = CATALOG.get(a.action)
    step = plan.steps[a.step_index] if a.step_index < len(plan.steps) else {}
    return ApprovalOut(
        id=a.id, plan_id=plan.id, step_index=a.step_index, incident_id=incident.id,
        incident_public_id=incident.public_id, incident_title=incident.title, service=incident.service.name,
        action=a.action, description=spec.description if spec else "", risk_level=a.risk_level, status=status,
        rationale=step.get("rationale"), requested_at=a.requested_at, expires_at=a.expires_at,
        decided_by=username, decided_at=a.decided_at, reason=a.reason,
    )


async def _one(session: AsyncSession, approval_id: int) -> ApprovalOut:
    row = (
        await session.execute(_APPROVALS.where(ApprovalRequest.id == approval_id)
                              .execution_options(populate_existing=True))
    ).first()
    return _approval_out(*row, datetime.now(timezone.utc))


@router.get("/api/remediation/approvals", response_model=list[ApprovalOut])
async def list_approvals(
    status: Literal["pending", "history"] = "pending",
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_permission("read:approvals")),
    session: AsyncSession = Depends(get_session),
) -> list[ApprovalOut]:
    now = datetime.now(timezone.utc)
    if status == "pending":
        cond = (ApprovalRequest.status == "pending") & (ApprovalRequest.expires_at > now)
        order = ApprovalRequest.requested_at.asc()
    else:
        cond = or_(ApprovalRequest.status != "pending", ApprovalRequest.expires_at <= now)
        order = ApprovalRequest.requested_at.desc()
    rows = (await session.execute(_APPROVALS.where(cond).order_by(order, ApprovalRequest.id).limit(limit))).all()
    return [_approval_out(*r, now) for r in rows]


async def _decide(approval_id, body, user, session, runner, *, approve: bool) -> ApprovalOut:
    try:
        approval = await decide(session, approval_id, user, approve=approve, reason=body.reason if body else None)
    except ApprovalError as exc:
        if exc.plan_id is not None:
            runner.schedule(exc.plan_id)  # lets the runner record the expiry / current state
        raise HTTPException(status_code=_STATUS[exc.kind], detail=str(exc)) from None
    runner.schedule(approval.plan_id)  # approved: execute; rejected: close the plan and escalate
    return await _one(session, approval_id)


@router.post("/api/remediation/approve/{approval_id}", response_model=ApprovalOut)
async def approve(
    approval_id: int, body: DecisionRequest | None = None,
    user: User = Depends(require_permission("approve:remediation")),
    session: AsyncSession = Depends(get_session), runner: PlanRunner = Depends(get_runner),
) -> ApprovalOut:
    return await _decide(approval_id, body, user, session, runner, approve=True)


@router.post("/api/remediation/reject/{approval_id}", response_model=ApprovalOut)
async def reject(
    approval_id: int, body: DecisionRequest | None = None,
    user: User = Depends(require_permission("approve:remediation")),
    session: AsyncSession = Depends(get_session), runner: PlanRunner = Depends(get_runner),
) -> ApprovalOut:
    return await _decide(approval_id, body, user, session, runner, approve=False)


@router.get("/api/remediation/executions", response_model=list[ExecutionOut])
async def list_executions(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_permission("read:approvals")),
    session: AsyncSession = Depends(get_session),
) -> list[ExecutionOut]:
    rows = (
        await session.execute(
            select(RecoveryExecution, Incident)
            .join(RemediationPlan, RecoveryExecution.plan_id == RemediationPlan.id)
            .join(Incident, RemediationPlan.incident_id == Incident.id)
            .order_by(RecoveryExecution.id.desc()).limit(limit)
        )
    ).all()
    return [
        ExecutionOut(
            id=e.id, plan_id=e.plan_id, step_index=e.step_index, incident_id=i.id, incident_public_id=i.public_id,
            service=i.service.name, action=e.action, status=e.status, started_at=e.started_at,
            finished_at=e.finished_at, message=(e.output or {}).get("message"), verification=e.verification,
        )
        for e, i in rows
    ]


@router.get("/api/remediation/plans/{ident}", response_model=list[PlanOut])
async def incident_plans(
    ident: str,
    _: User = Depends(require_permission("read:approvals")),
    session: AsyncSession = Depends(get_session),
) -> list[PlanOut]:
    incident = await _find(session, ident)
    plans = (
        await session.scalars(
            select(RemediationPlan).where(RemediationPlan.incident_id == incident.id).order_by(RemediationPlan.id)
        )
    ).all()
    out = []
    for plan in plans:
        approvals = {a.step_index: a for a in (await session.scalars(
            select(ApprovalRequest).where(ApprovalRequest.plan_id == plan.id))).all()}
        execs = {e.step_index: e for e in (await session.scalars(
            select(RecoveryExecution).where(RecoveryExecution.plan_id == plan.id))).all()}
        steps = []
        for st in plan.steps:
            a, e = approvals.get(st["index"]), execs.get(st["index"])
            steps.append(PlanStepOut(
                index=st["index"], action=st["action"], description=st.get("description", ""), risk=st["risk"],
                requires_approval=st["requires_approval"], read_only=st["read_only"], rationale=st.get("rationale"),
                approval=StepApproval(id=a.id, status=a.status, expires_at=a.expires_at, decided_at=a.decided_at) if a else None,
                execution=StepExecution(status=e.status, started_at=e.started_at, finished_at=e.finished_at,
                                        message=(e.output or {}).get("message"), verification=e.verification) if e else None,
            ))
        out.append(PlanOut(id=plan.id, incident_id=plan.incident_id, status=plan.status, rationale=plan.rationale,
                           created_at=plan.created_at, steps=steps))
    return out