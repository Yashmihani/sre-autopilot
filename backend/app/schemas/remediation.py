"""Remediation schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=500)


class ApprovalOut(BaseModel):
    id: int
    plan_id: int
    step_index: int
    incident_id: int
    incident_public_id: str | None
    incident_title: str
    service: str
    action: str
    description: str
    risk_level: str
    status: str
    rationale: str | None
    requested_at: datetime
    expires_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    reason: str | None


class StepApproval(BaseModel):
    id: int
    status: str
    expires_at: datetime
    decided_at: datetime | None


class StepExecution(BaseModel):
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    message: str | None
    verification: dict | None


class PlanStepOut(BaseModel):
    index: int
    action: str
    description: str
    risk: str
    requires_approval: bool
    read_only: bool
    rationale: str | None
    approval: StepApproval | None
    execution: StepExecution | None


class PlanOut(BaseModel):
    id: int
    incident_id: int
    status: str
    rationale: str | None
    created_at: datetime
    steps: list[PlanStepOut]


class ExecutionOut(BaseModel):
    id: int
    plan_id: int
    step_index: int
    incident_id: int
    incident_public_id: str | None
    service: str
    action: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    message: str | None
    verification: dict | None