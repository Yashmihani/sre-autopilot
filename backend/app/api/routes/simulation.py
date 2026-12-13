"""Simulation trigger and on-demand monitoring tick."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.core.audit import write_audit
from app.core.events import hub
from app.database.models import User
from app.database.models.enums import ActorType
from app.database.session import get_session
from app.infra.base import InfraError, InfrastructureAdapter, UnknownServiceError
from app.infra.factory import get_adapter
from app.monitoring.collector import MonitoringService
from app.schemas.simulation import ClearResponse, ScenarioOut, TickOut, TriggerRequest, TriggerResponse
from app.simulation.engine import SimulationError, list_scenarios, trigger_scenario

router = APIRouter(tags=["simulation"])

_STATUS = {"unknown_service": 404, "unknown_scenario": 422, "conflict": 409, "infra": 502}


def get_infra() -> InfrastructureAdapter:
    return get_adapter()


def get_monitor(request: Request) -> MonitoringService:
    monitor = getattr(request.app.state, "monitor", None)
    if monitor is None:
        raise HTTPException(status_code=503, detail="Monitoring is not running")
    return monitor


@router.get("/api/simulation/scenarios", response_model=list[ScenarioOut])
async def scenarios(_: User = Depends(require_permission("simulate:trigger"))) -> list[ScenarioOut]:
    return [ScenarioOut(**s.__dict__) for s in list_scenarios()]


@router.post("/api/simulation/trigger", response_model=TriggerResponse)
async def trigger(
    body: TriggerRequest,
    user: User = Depends(require_permission("simulate:trigger")),
    adapter: InfrastructureAdapter = Depends(get_infra),
    monitor: MonitoringService = Depends(get_monitor),
    session: AsyncSession = Depends(get_session),
) -> TriggerResponse:
    try:
        await trigger_scenario(adapter, body.service, body.scenario, body.duration_seconds)
    except SimulationError as exc:
        raise HTTPException(status_code=_STATUS[exc.kind], detail=str(exc)) from None

    monitor.note_simulation(body.service)
    now = datetime.now(timezone.utc)
    # The scenario name is recorded here as ground truth for evaluation (admin-only audit log).
    await write_audit(
        session,
        actor_type=ActorType.USER,
        actor_id=str(user.id),
        action="simulation.trigger",
        entity_type="service",
        entity_id=body.service,
        details={"scenario": body.scenario, "duration_seconds": body.duration_seconds},
    )
    await session.commit()
    # Live event deliberately omits the scenario so the investigation is not spoiled.
    await hub.broadcast(
        "simulation.triggered", {"service": body.service, "duration_seconds": body.duration_seconds}
    )
    return TriggerResponse(
        service=body.service,
        scenario=body.scenario,
        duration_seconds=body.duration_seconds,
        triggered_at=now,
        message="Scenario injected. Detection takes a few monitoring intervals.",
    )


@router.post("/api/simulation/clear/{service}", response_model=ClearResponse)
async def clear(
    service: str,
    user: User = Depends(require_permission("simulate:trigger")),
    adapter: InfrastructureAdapter = Depends(get_infra),
    session: AsyncSession = Depends(get_session),
) -> ClearResponse:
    try:
        await adapter.clear_chaos(service)
    except UnknownServiceError:
        raise HTTPException(status_code=404, detail=f"Unknown service: {service[:64]}") from None
    except InfraError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    await write_audit(
        session,
        actor_type=ActorType.USER,
        actor_id=str(user.id),
        action="simulation.clear",
        entity_type="service",
        entity_id=service,
    )
    await session.commit()
    return ClearResponse(service=service, cleared=True)


@router.post("/api/monitoring/tick", response_model=TickOut)
async def tick(
    _: User = Depends(require_permission("simulate:trigger")),
    monitor: MonitoringService = Depends(get_monitor),
) -> TickOut:
    r = await monitor.tick()
    return TickOut(sampled=r.sampled, incidents_created=r.incidents_created, suppressed=r.suppressed)