"""Dashboard routes."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.api.routes.services import all_service_outs
from app.config import get_settings
from app.database.models import ApprovalRequest, Incident, User
from app.database.models.enums import ApprovalStatus, IncidentStatus
from app.database.session import get_session
from app.schemas.incident import IncidentOut
from app.schemas.monitoring import (
    CategoryCount,
    DashboardMetricsOut,
    EnvironmentOut,
    OverviewOut,
    TrendDay,
)

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

_RESOLVED = IncidentStatus.RESOLVED.value


def _overall_health(counts: dict[str, int]) -> tuple[str, int | None]:
    known = counts["healthy"] + counts["degraded"] + counts["unhealthy"]
    if known == 0:
        return "unknown", None
    score = round(100 * (counts["healthy"] + 0.5 * counts["degraded"]) / known)
    if counts["unhealthy"]:
        return "unhealthy", score
    if counts["degraded"]:
        return "degraded", score
    return "healthy", score


@router.get("/overview", response_model=OverviewOut)
async def overview(
    _: User = Depends(require_permission("read:dashboard")),
    session: AsyncSession = Depends(get_session),
) -> OverviewOut:
    status_rows = (
        await session.execute(select(Incident.status, func.count()).group_by(Incident.status))
    ).all()
    by_status = {s: c for s, c in status_rows}
    total = sum(by_status.values())
    resolved = by_status.get(_RESOLVED, 0)

    sev_rows = (
        await session.execute(
            select(Incident.severity, func.count())
            .where(Incident.status != _RESOLVED)
            .group_by(Incident.severity)
        )
    ).all()
    active_by_severity = {"low": 0, "medium": 0, "high": 0, "critical": 0}
    active_by_severity.update({s: c for s, c in sev_rows})

    pending = await session.scalar(
        select(func.count())
        .select_from(ApprovalRequest)
        .where(ApprovalRequest.status == ApprovalStatus.PENDING.value)
    )

    services = await all_service_outs(session)
    counts = {"healthy": 0, "degraded": 0, "unhealthy": 0, "unknown": 0}
    for s in services:
        counts[s.health] = counts.get(s.health, 0) + 1
    health, score = _overall_health(counts)

    recent = (
        await session.scalars(select(Incident).order_by(Incident.detected_at.desc(), Incident.id.desc()).limit(5))
    ).all()

    settings = get_settings()
    return OverviewOut(
        total_incidents=total,
        active_incidents=total - resolved,
        resolved_incidents=resolved,
        pending_approvals=pending or 0,
        monitored_services=len(services),
        active_by_severity=active_by_severity,
        health_overall=health,
        health_score=score,
        health_counts=counts,
        services=services,
        recent_incidents=[IncidentOut.model_validate(i) for i in recent],
        environment=EnvironmentOut(
            infra_mode=settings.infra_mode,
            simulated_infrastructure=settings.infra_mode == "cloud_sim",
            llm_provider=settings.llm_provider,
            demo_mode=settings.demo_mode,
        ),
    )


@router.get("/metrics", response_model=DashboardMetricsOut)
async def dashboard_metrics(
    days: int = Query(default=7, ge=1, le=90),
    _: User = Depends(require_permission("read:dashboard")),
    session: AsyncSession = Depends(get_session),
) -> DashboardMetricsOut:
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)

    # Bucket by UTC calendar day so results do not depend on the DB session timezone.
    day_col = func.date_trunc("day", func.timezone("UTC", Incident.detected_at))
    rows = (
        await session.execute(
            select(day_col, Incident.severity, func.count())
            .where(Incident.detected_at >= since)
            .group_by(day_col, Incident.severity)
        )
    ).all()

    buckets = {}
    for i in range(days):
        d = (since + timedelta(days=i)).date()
        buckets[d] = {"total": 0, "low": 0, "medium": 0, "high": 0, "critical": 0}
    for day, severity, count in rows:
        bucket = buckets.get(day.date())
        if bucket is not None:
            bucket["total"] += count
            if severity in bucket:
                bucket[severity] += count

    mttr = await session.scalar(
        select(func.avg(func.extract("epoch", Incident.resolved_at - Incident.detected_at))).where(
            Incident.resolved_at.is_not(None), Incident.detected_at >= since
        )
    )
    cats = (
        await session.execute(
            select(Incident.category, func.count().label("n"))
            .where(Incident.category.is_not(None), Incident.detected_at >= since)
            .group_by(Incident.category)
            .order_by(func.count().desc())
            .limit(5)
        )
    ).all()

    return DashboardMetricsOut(
        days=days,
        trend=[TrendDay(date=d.isoformat(), **v) for d, v in buckets.items()],
        mttr_seconds=float(mttr) if mttr is not None else None,
        top_categories=[CategoryCount(category=c, count=n) for c, n in cats],
    )