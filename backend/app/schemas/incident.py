"""Incident schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.database.models.enums import Severity, IncidentStatus


class ServiceRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    public_id: str | None
    title: str
    description: str | None
    service: ServiceRef
    severity: str
    status: str
    category: str | None
    source: str
    detected_at: datetime
    resolved_at: datetime | None


class IncidentPage(BaseModel):
    items: list[IncidentOut]
    total: int
    limit: int
    offset: int


class IncidentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    service_id: int
    severity: Severity = Severity.MEDIUM
    category: str | None = Field(default=None, max_length=48)


class IncidentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    severity: Severity | None = None
    status: IncidentStatus | None = None

    @model_validator(mode="after")
    def _at_least_one(self):
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update")
        if self.title is None and "title" in self.model_fields_set:
            raise ValueError("title cannot be null")
        if self.severity is None and "severity" in self.model_fields_set:
            raise ValueError("severity cannot be null")
        if self.status is None and "status" in self.model_fields_set:
            raise ValueError("status cannot be null")
        return self


class IncidentLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ts: datetime
    level: str
    message: str
    service_id: int | None
    raw: dict | None


class AgentMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str | None
    tool_name: str | None
    tool_args: dict | None
    tool_result: dict | None
    ts: datetime


class AgentExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    agent_name: str
    status: str
    model: str | None
    used_fallback: bool
    latency_ms: int | None
    input: dict | None
    output: dict | None
    error: str | None
    started_at: datetime
    finished_at: datetime | None
    messages: list[AgentMessageOut]


class TimelineEntry(BaseModel):
    ts: datetime
    kind: str  # detection | audit | agent | resolution
    title: str
    detail: dict | None = None