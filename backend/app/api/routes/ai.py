"""AI routes: agent status, activity, model status, and starting investigations / re-planning."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import Orchestrator, OrchestratorError
from app.ai.gateway import AIGateway
from app.api.deps import require_permission
from app.api.routes.incidents import _find
from app.database.models import AgentExecution, Incident, User
from app.database.session import get_session
from app.schemas.ai import ActivityOut, AgentOut, InvestigationStarted, ModelStatusOut

router = APIRouter(tags=["ai"])

AGENT_ROLES = {
    "orchestrator": "Coordinates the workflow: evidence, triage, mitigation, safety validation, execution",
    "triage": "Investigates incidents: classifies, finds probable causes and cites evidence",
    "mitigation": "Proposes recovery actions; the safety layer validates every one",
}


def get_orchestrator(request: Request) -> Orchestrator:
    orch = getattr(request.app.state, "orchestrator", None)
    if orch is None:
        raise HTTPException(status_code=503, detail="Orchestrator is not available")
    return orch


def get_ai_gateway(request: Request) -> AIGateway:
    gateway = getattr(request.app.state, "gateway", None)
    if gateway is None:
        raise HTTPException(status_code=503, detail="AI gateway is not available")
    return gateway


@router.get("/api/ai/models/status", response_model=ModelStatusOut)
async def model_status(
    _: User = Depends(require_permission("read:agents")), gateway: AIGateway = Depends(get_ai_gateway)
) -> ModelStatusOut:
    return ModelStatusOut.model_validate(await gateway.status())


@router.get("/api/ai/agents", response_model=list[AgentOut])
async def agents(
    _: User = Depends(require_permission("read:agents")), session: AsyncSession = Depends(get_session)
) -> list[AgentOut]:
    out = []
    for name, role in AGENT_ROLES.items():
        total, running, fallback = (
            await session.execute(
                select(
                    func.count(),
                    func.count().filter(AgentExecution.status == "running"),
                    func.count().filter(AgentExecution.used_fallback.is_(True)),
                ).where(AgentExecution.agent_name == name)
            )
        ).one()
        last = await session.scalar(
            select(AgentExecution).where(AgentExecution.agent_name == name).order_by(AgentExecution.id.desc()).limit(1)
        )
        out.append(AgentOut(
            name=name, role=role, status="running" if running else "idle", total_runs=total, running=running,
            fallback_runs=fallback, last_run_at=last.started_at if last else None,
            last_status=last.status if last else None, last_model=last.model if last else None,
            last_used_fallback=last.used_fallback if last else None,
            last_latency_ms=last.latency_ms if last else None,
        ))
    return out


def _summary(e: AgentExecution) -> str | None:
    out = e.output or {}
    result = out.get("result")
    if isinstance(result, dict):
        return result.get("summary")
    return out.get("outcome")


@router.get("/api/ai/activity", response_model=list[ActivityOut])
async def activity(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_permission("read:agents")),
    session: AsyncSession = Depends(get_session),
) -> list[ActivityOut]:
    rows = (
        await session.execute(
            select(AgentExecution, Incident)
            .join(Incident, AgentExecution.incident_id == Incident.id)
            .order_by(AgentExecution.id.desc()).limit(limit)
        )
    ).all()
    return [
        ActivityOut(
            id=e.id, incident_id=i.id, incident_public_id=i.public_id, service=i.service.name, agent=e.agent_name,
            status=e.status, model=e.model, used_fallback=e.used_fallback, latency_ms=e.latency_ms,
            started_at=e.started_at, finished_at=e.finished_at, error=e.error, summary=_summary(e),
        )
        for e, i in rows
    ]


_STATUS = {"conflict": 409}


@router.post("/api/ai/investigate/{ident}", response_model=InvestigationStarted, status_code=202)
async def investigate(
    ident: str,
    user: User = Depends(require_permission("run:investigation")),
    session: AsyncSession = Depends(get_session),
    orchestrator: Orchestrator = Depends(get_orchestrator),
) -> InvestigationStarted:
    incident = await _find(session, ident)
    try:
        await orchestrator.start_manual(incident.id, user.id)
    except OrchestratorError as exc:
        raise HTTPException(status_code=_STATUS[exc.kind], detail=str(exc)) from None
    return InvestigationStarted(
        incident_id=incident.id, public_id=incident.public_id, status="investigating",
        message="Investigation started. Follow progress via /api/ai/activity or the live agent events.",
    )


@router.post("/api/remediation/plan/{ident}", response_model=InvestigationStarted, status_code=202)
async def replan(
    ident: str,
    user: User = Depends(require_permission("run:investigation")),
    session: AsyncSession = Depends(get_session),
    orchestrator: Orchestrator = Depends(get_orchestrator),
) -> InvestigationStarted:
    incident = await _find(session, ident)
    try:
        await orchestrator.start_replan(incident.id, user.id)
    except OrchestratorError as exc:
        raise HTTPException(status_code=_STATUS[exc.kind], detail=str(exc)) from None
    return InvestigationStarted(
        incident_id=incident.id, public_id=incident.public_id, status="investigating",
        message="New remediation plan requested from the stored triage report.",
    )