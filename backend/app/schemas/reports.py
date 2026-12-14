"""Report schemas."""

from datetime import datetime

from pydantic import BaseModel


class ReportSummaryOut(BaseModel):
    id: int
    incident_id: int
    incident_public_id: str | None
    title: str
    service: str
    severity: str
    incident_status: str
    category: str | None
    outcome: str | None            # auto_remediated | manual | escalated
    generated_at: datetime
    used_fallback: bool
    time_to_resolve_seconds: float | None


class ReportOut(ReportSummaryOut):
    summary: str
    created_at: datetime
    data: dict
    markdown: str | None