"""Incidents, captured log evidence and RCA reports."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.database.models.enums import IncidentSource, IncidentStatus, Severity
from app.database.models.infra import Service


class Incident(Base, TimestampMixin):
    __tablename__ = "incidents"
    __table_args__ = (
        Index("ix_incidents_status", "status"),
        Index("ix_incidents_fingerprint_detected", "fingerprint", "detected_at"),
        Index("ix_incidents_detected_at", "detected_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Set by the application as f"INC-{id:04d}" right after the first flush.
    public_id: Mapped[str | None] = mapped_column(String(20), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"), index=True)
    severity: Mapped[str] = mapped_column(String(16), default=Severity.MEDIUM.value)
    status: Mapped[str] = mapped_column(String(24), default=IncidentStatus.OPEN.value)
    category: Mapped[str | None] = mapped_column(String(48))     # e.g. db_connection_timeout
    fingerprint: Mapped[str | None] = mapped_column(String(128))  # service + category, for dedup
    source: Mapped[str] = mapped_column(String(16), default=IncidentSource.MONITOR.value)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    service: Mapped[Service] = relationship(lazy="selectin")
    logs: Mapped[list["IncidentLog"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan", passive_deletes=True
    )
    rca_report: Mapped["RcaReport | None"] = relationship(
        back_populates="incident", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )


class IncidentLog(Base):
    __tablename__ = "incident_logs"
    __table_args__ = (Index("ix_incident_logs_incident_ts", "incident_id", "ts"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id", ondelete="SET NULL"))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    level: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    raw: Mapped[dict | None] = mapped_column(JSONB)

    incident: Mapped[Incident] = relationship(back_populates="logs")


class RcaReport(Base, TimestampMixin):
    __tablename__ = "rca_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), unique=True
    )
    summary: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list | None] = mapped_column(JSONB)      # confirmed facts
    hypotheses: Mapped[list | None] = mapped_column(JSONB)    # AI/rule hypotheses, labelled
    prevention: Mapped[list | None] = mapped_column(JSONB)
    markdown: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict | None] = mapped_column(JSONB)          # full structured report snapshot
    used_fallback: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    incident: Mapped[Incident] = relationship(back_populates="rca_report")