"""Shared monitoring queries."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database.models import SystemMetric
from app.database.models.enums import HealthStatus


def stale_after_seconds() -> int:
    return max(120, get_settings().monitor_interval_seconds * 6)


async def latest_metrics(session: AsyncSession) -> dict[int, SystemMetric]:
    """Most recent sample per service (one DISTINCT ON query)."""
    stmt = (
        select(SystemMetric)
        .distinct(SystemMetric.service_id)
        .order_by(SystemMetric.service_id, SystemMetric.ts.desc())
    )
    return {m.service_id: m for m in (await session.scalars(stmt)).all()}


def effective_health(metric: SystemMetric | None, now: datetime | None = None) -> str:
    """Health from the latest sample; no sample or a stale one means 'unknown'."""
    if metric is None:
        return HealthStatus.UNKNOWN.value
    now = now or datetime.now(timezone.utc)
    if now - metric.ts > timedelta(seconds=stale_after_seconds()):
        return HealthStatus.UNKNOWN.value
    return metric.health