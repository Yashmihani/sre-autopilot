"""Incident routes."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_permission
from app.core.audit import write_audit
from app.core.events import hub
from app.database.models import AgentExecution, AuditLog, Incident, IncidentLog, Service, User
from app.database.models.enums import (
    ActorType,
    IncidentSource,
    IncidentStatus,
    Severity,
)
from app.database.session import get_session
from app.schemas.incident import (
    AgentExecutionOut,
    IncidentCreate,
    IncidentLogOut,
    IncidentOut,
    IncidentPage,
    IncidentUpdate,
    TimelineEntry,
)

router = APIRouter(prefix="/api/incidents", tags=["incidents"])

# Statuses a human may set directly. The rest are driven by the orchestrator.
MANUAL_STATUSES = {
    IncidentStatus.OPEN,
    IncidentStatus.INVESTIGATING,
    IncidentStatus.RESOLVED,
    IncidentStatus.ESCALATED,
}


async def _find(session: AsyncSession, ident: str) -> Incident:
    ident = ident.strip()
    if ident.upper().startswith("INC-") and len(ident) <= 20:
        stmt = select(Incident).where(Incident.public_id == ident.upper())
    elif ident.isdigit() and len(ident) <= 9:
        stmt = select(Incident).where(Incident.id == int(ident))
    else:
        raise HTTPException(status_code=404, detail="Incident not found")
    incident = await session.scalar(stmt)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident


async def _reload(session: AsyncSession, incident_id: int) -> Incident:
    return await session.scalar(
        select(Incident).where(Incident.id == incident_id).execution_options(populate_existing=True)
    )


def _like(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("", response_model=IncidentPage)
async def list_incidents(
    status: IncidentStatus | None = None,
    severity: Severity | None = None,
    service_id: int | None = None,
    source: IncidentSource | None = None,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_permission("read:incidents")),
    session: AsyncSession = Depends(get_session),
) -> IncidentPage:
    conds = []
    if status:
        conds.append(Incident.status == status.value)
    if severity:
        conds.append(Incident.severity == severity.value)
    if service_id:
        conds.append(Incident.service_id == service_id)
    if source:
        conds.append(Incident.source == source.value)
    if q and q.strip():
        pattern = _like(q.strip())
        conds.append(
            Incident.title.ilike(pattern, escape="\\")
            | Incident.public_id.ilike(pattern, escape="\\")
            | Incident.category.ilike(pattern, escape="\\")
        )

    total = await session.scalar(select(func.count()).select_from(Incident).where(*conds))
    rows = (
        await session.scalars(
            select(Incident)
            .where(*conds)
            .order_by(Incident.detected_at.desc(), Incident.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return IncidentPage(
        items=[IncidentOut.model_validate(r) for r in rows], total=total or 0, limit=limit, offset=offset
    )


@router.post("", response_model=IncidentOut, status_code=201)
async def create_incident(
    body: IncidentCreate,
    user: User = Depends(require_permission("write:incidents")),
    session: AsyncSession = Depends(get_session),
) -> IncidentOut:
    service = await session.get(Service, body.service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Service not found")

    incident = Incident(
        title=body.title.strip(),
        description=body.description,
        service=service,
        severity=body.severity.value,
        status=IncidentStatus.OPEN.value,
        category=body.category,
        source=IncidentSource.MANUAL.value,
    )
    session.add(incident)
    await session.flush()
    incident.public_id = f"INC-{incident.id:04d}"
    await write_audit(
        session,
        actor_type=ActorType.USER,
        actor_id=str(user.id),
        action="incident.create",
        entity_type="incident",
        entity_id=str(incident.id),
        details={"public_id": incident.public_id, "service": service.name, "severity": incident.severity},
    )
    await session.commit()

    out = IncidentOut.model_validate(await _reload(session, incident.id))
    await hub.broadcast("incident.created", out.model_dump(mode="json"))
    return out


@router.get("/{ident}", response_model=IncidentOut)
async def get_incident(
    ident: str,
    _: User = Depends(require_permission("read:incidents")),
    session: AsyncSession = Depends(get_session),
) -> IncidentOut:
    return IncidentOut.model_validate(await _find(session, ident))


@router.patch("/{ident}", response_model=IncidentOut)
async def update_incident(
    ident: str,
    body: IncidentUpdate,
    user: User = Depends(require_permission("write:incidents")),
    session: AsyncSession = Depends(get_session),
) -> IncidentOut:
    incident = await _find(session, ident)
    changes = body.model_dump(exclude_unset=True)

    if "status" in changes and changes["status"] not in MANUAL_STATUSES:
        raise HTTPException(
            status_code=422,
            detail="This status is managed by the remediation workflow and cannot be set manually",
        )

    diff: dict[str, dict] = {}
    for field, new in changes.items():
        new_value = new.value if hasattr(new, "value") else new
        old_value = getattr(incident, field)
        if old_value != new_value:
            diff[field] = {"from": old_value, "to": new_value}
            setattr(incident, field, new_value)

    if not diff:
        return IncidentOut.model_validate(incident)

    if "status" in diff:
        if diff["status"]["to"] == IncidentStatus.RESOLVED.value:
            incident.resolved_at = datetime.now(timezone.utc)
        elif diff["status"]["from"] == IncidentStatus.RESOLVED.value:
            incident.resolved_at = None

    await write_audit(
        session,
        actor_type=ActorType.USER,
        actor_id=str(user.id),
        action="incident.update",
        entity_type="incident",
        entity_id=str(incident.id),
        details={"changes": diff},
    )
    await session.commit()

    out = IncidentOut.model_validate(await _reload(session, incident.id))
    await hub.broadcast("incident.updated", out.model_dump(mode="json"))
    return out


@router.get("/{ident}/logs", response_model=list[IncidentLogOut])
async def incident_logs(
    ident: str,
    limit: int = Query(default=200, ge=1, le=1000),
    _: User = Depends(require_permission("read:incidents")),
    session: AsyncSession = Depends(get_session),
) -> list[IncidentLog]:
    incident = await _find(session, ident)
    return list(
        (
            await session.scalars(
                select(IncidentLog)
                .where(IncidentLog.incident_id == incident.id)
                .order_by(IncidentLog.ts.asc(), IncidentLog.id.asc())
                .limit(limit)
            )
        ).all()
    )


@router.get("/{ident}/executions", response_model=list[AgentExecutionOut])
async def incident_executions(
    ident: str,
    _: User = Depends(require_permission("read:agents")),
    session: AsyncSession = Depends(get_session),
) -> list[AgentExecutionOut]:
    incident = await _find(session, ident)
    rows = (
        await session.scalars(
            select(AgentExecution)
            .where(AgentExecution.incident_id == incident.id)
            .options(selectinload(AgentExecution.messages))
            .order_by(AgentExecution.started_at.asc(), AgentExecution.id.asc())
        )
    ).all()
    out = [AgentExecutionOut.model_validate(r) for r in rows]
    for e in out:
        e.messages.sort(key=lambda m: (m.ts, m.id))
    return out


@router.get("/{ident}/timeline", response_model=list[TimelineEntry])
async def incident_timeline(
    ident: str,
    _: User = Depends(require_permission("read:incidents")),
    session: AsyncSession = Depends(get_session),
) -> list[TimelineEntry]:
    incident = await _find(session, ident)
    entries = [
        TimelineEntry(
            ts=incident.detected_at,
            kind="detection",
            title=f"Incident detected ({incident.source})",
            detail={"severity": incident.severity, "category": incident.category},
        )
    ]

    audits = (
        await session.scalars(
            select(AuditLog).where(
                AuditLog.entity_type == "incident", AuditLog.entity_id == str(incident.id)
            )
        )
    ).all()
    entries += [
        TimelineEntry(ts=a.ts, kind="audit", title=a.action, detail=a.details) for a in audits
    ]

    execs = (
        await session.scalars(select(AgentExecution).where(AgentExecution.incident_id == incident.id))
    ).all()
    entries += [
        TimelineEntry(
            ts=e.started_at,
            kind="agent",
            title=f"{e.agent_name} agent {e.status}",
            detail={"used_fallback": e.used_fallback, "latency_ms": e.latency_ms, "model": e.model},
        )
        for e in execs
    ]

    if incident.resolved_at:
        entries.append(TimelineEntry(ts=incident.resolved_at, kind="resolution", title="Incident resolved"))

    entries.sort(key=lambda e: e.ts)
    return entries