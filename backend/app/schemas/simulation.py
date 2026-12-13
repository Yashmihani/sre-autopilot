"""Simulation and monitoring-tick schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ScenarioOut(BaseModel):
    id: str
    category: str
    description: str
    default_service: str
    default_duration_seconds: int


class TriggerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: str = Field(min_length=1, max_length=64)
    scenario: str = Field(min_length=1, max_length=64)
    duration_seconds: int = Field(default=300, ge=1, le=3600)


class TriggerResponse(BaseModel):
    service: str
    scenario: str
    duration_seconds: int
    triggered_at: datetime
    message: str


class ClearResponse(BaseModel):
    service: str
    cleared: bool


class TickOut(BaseModel):
    sampled: int
    incidents_created: list[str]
    suppressed: int
