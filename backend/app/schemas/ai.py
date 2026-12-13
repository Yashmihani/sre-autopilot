"""AI routes schemas."""

from datetime import datetime

from pydantic import BaseModel


class ModelStatusOut(BaseModel):
    provider: str
    llm_enabled: bool
    breaker_open: bool
    fallback_active: bool          # True: investigations are using the deterministic rule engine
    reachable: bool | None = None
    model: str | None = None
    model_installed: bool | None = None


class AgentOut(BaseModel):
    name: str
    role: str
    status: str                    # running | idle
    total_runs: int
    running: int
    fallback_runs: int
    last_run_at: datetime | None
    last_status: str | None
    last_model: str | None
    last_used_fallback: bool | None
    last_latency_ms: int | None


class ActivityOut(BaseModel):
    id: int
    incident_id: int
    incident_public_id: str | None
    service: str
    agent: str
    status: str
    model: str | None
    used_fallback: bool
    latency_ms: int | None
    started_at: datetime
    finished_at: datetime | None
    error: str | None
    summary: str | None


class InvestigationStarted(BaseModel):
    incident_id: int
    public_id: str | None
    status: str
    message: str