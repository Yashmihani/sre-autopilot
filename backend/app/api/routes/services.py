"""Service and monitoring routes."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.database.models import Incident, Service, SystemMetric, User
from app.database.models.enums import IncidentStatus
from app.database.session import get_session
from app.monitoring.queries import effective_health, latest_metrics
from app.schemas.monitoring import (
    MetricPoint,
    MonitoringMetricsOut,
    ServiceHealthOut,
    ServiceOut,
)

router = APIRouter(tags=["monitoring"])


def to_service_out(service: Service, metric: SystemMetric | None, now: datetime | None = None) -> ServiceOut:
    return ServiceOut(
        id=service.id,
        name=service.name,
        service_type=service.service_type,
        description=service.description,
        container_name=service.container_name,
        managed=service.managed,
        desired_state=service.desired_state,
        health=effective_health(metric, now),
        cpu_percent=metric.cpu_percent if metric else None,
        memory_percent=metric.memory_percent if metric else None,
        error_rate=metric.error_rate if metric else None,
        p95_ms=metric.p95_ms if metric else None,
        last_sample_at=metric.ts if metric else None,
    )


async def all_service_outs(session: AsyncSession) -> list[ServiceOut]:
    services = (await session.scalars(select(Service).order_by(Service.name))).all()
    metrics = await latest_metrics(session)
    now = datetime.now(timezone.utc)
    return [to_service_out(s, metrics.get(s.id), now) for s in services]


async def _service_or_404(session: AsyncSession, service_id: int) -> Service:
    service = await session.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Service not found")
    return service


@router.get("/api/services", response_model=list[ServiceOut])
async def list_services(
    _: User = Depends(require_permission("read:monitoring")),
    session: AsyncSession = Depends(get_session),
) -> list[ServiceOut]:
    return await all_service_outs(session)


@router.get("/api/services/{service_id}/health", response_model=ServiceHealthOut)
async def service_health(
    service_id: int,
    _: User = Depends(require_permission("read:monitoring")),
    session: AsyncSession = Depends(get_session),
) -> ServiceHealthOut:
    service = await _service_or_404(session, service_id)
    recent = (
        await session.scalars(
            select(SystemMetric)
            .where(SystemMetric.service_id == service.id)
            .order_by(SystemMetric.ts.desc())
            .limit(20)
        )
    ).all()
    open_incidents = await session.scalar(
        select(func.count())
        .select_from(Incident)
        .where(Incident.service_id == service.id, Incident.status != IncidentStatus.RESOLVED.value)
    )
    latest = recent[0] if recent else None
    return ServiceHealthOut(
        service=to_service_out(service, latest),
        open_incidents=open_incidents or 0,
        recent=[MetricPoint.model_validate(m) for m in reversed(recent)],
    )


@router.get("/api/services/{service_id}/metrics", response_model=list[MetricPoint])
async def service_metrics(
    service_id: int,
    window: Annotated[str, Query(alias="range", pattern="^(1h|6h|24h)$")] = "1h",
    _: User = Depends(require_permission("read:monitoring")),
    session: AsyncSession = Depends(get_session),
) -> list[MetricPoint]:
    service = await _service_or_404(session, service_id)
    hours = {"1h": 1, "6h": 6, "24h": 24}[window]
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    rows = (
        await session.scalars(
            select(SystemMetric)
            .where(SystemMetric.service_id == service.id, SystemMetric.ts >= since)
            .order_by(SystemMetric.ts.desc())
            .limit(2000)
        )
    ).all()
    return [MetricPoint.model_validate(r) for r in reversed(rows)]  # newest 2000, returned oldest first


@router.get("/api/monitoring/metrics", response_model=MonitoringMetricsOut)
async def monitoring_metrics(
    _: User = Depends(require_permission("read:monitoring")),
    session: AsyncSession = Depends(get_session),
) -> MonitoringMetricsOut:
    services = await all_service_outs(session)
    live = [s for s in services if s.health != "unknown"]

    def avg(values: list[float | None]) -> float | None:
        vals = [v for v in values if v is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    return MonitoringMetricsOut(
        generated_at=datetime.now(timezone.utc),
        services=services,
        avg_cpu_percent=avg([s.cpu_percent for s in live]),
        avg_memory_percent=avg([s.memory_percent for s in live]),
    )