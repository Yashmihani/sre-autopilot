"""Service, dashboard and admin schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.auth import UserOut
from app.schemas.incident import IncidentOut


class ServiceOut(BaseModel):
    id: int
    name: str
    service_type: str
    description: str | None
    container_name: str | None
    managed: bool
    desired_state: str
    health: str
    cpu_percent: float | None
    memory_percent: float | None
    error_rate: float | None
    p95_ms: float | None
    last_sample_at: datetime | None


class MetricPoint(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ts: datetime
    cpu_percent: float | None
    memory_percent: float | None
    error_rate: float | None
    p95_ms: float | None
    request_count: int | None
    health: str


class ServiceHealthOut(BaseModel):
    service: ServiceOut
    open_incidents: int
    recent: list[MetricPoint]


class MonitoringMetricsOut(BaseModel):
    generated_at: datetime
    services: list[ServiceOut]
    avg_cpu_percent: float | None
    avg_memory_percent: float | None


class EnvironmentOut(BaseModel):
    infra_mode: str
    simulated_infrastructure: bool
    llm_provider: str
    demo_mode: bool


class OverviewOut(BaseModel):
    total_incidents: int
    active_incidents: int
    resolved_incidents: int
    pending_approvals: int
    monitored_services: int
    active_by_severity: dict[str, int]
    health_overall: str
    health_score: int | None
    health_counts: dict[str, int]
    services: list[ServiceOut]
    recent_incidents: list[IncidentOut]
    environment: EnvironmentOut


class TrendDay(BaseModel):
    date: str
    total: int
    low: int
    medium: int
    high: int
    critical: int


class CategoryCount(BaseModel):
    category: str
    count: int


class DashboardMetricsOut(BaseModel):
    days: int
    trend: list[TrendDay]
    mttr_seconds: float | None
    top_categories: list[CategoryCount]


class AdminUserOut(UserOut):
    last_login_at: datetime | None = None


class RoleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["viewer", "operator", "admin"]


class ActiveChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_active: bool


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ts: datetime
    actor_type: str
    actor_id: str | None
    action: str
    entity_type: str | None
    entity_id: str | None
    details: dict | None


class AuditPage(BaseModel):
    items: list[AuditOut]
    total: int
    limit: int
    offset: int