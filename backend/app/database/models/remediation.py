"""Remediation plans, human approvals and recovery executions."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.database.models.enums import ApprovalStatus, PlanStatus, RecoveryStatus, RiskLevel


class RemediationPlan(Base, TimestampMixin):
    __tablename__ = "remediation_plans"
    __table_args__ = (Index("ix_remediation_plans_incident", "incident_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    execution_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_executions.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(24), default=PlanStatus.DRAFT.value)
    rationale: Mapped[str | None] = mapped_column(Text)
    # [{action_id, params, risk, requires_approval, target}, ...] after validation
    steps: Mapped[list] = mapped_column(JSONB, default=list)

    approvals: Mapped[list["ApprovalRequest"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", passive_deletes=True
    )
    executions: Mapped[list["RecoveryExecution"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", passive_deletes=True
    )


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("plan_id", "step_index", name="uq_approval_plan_step"),
        Index("ix_approval_requests_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("remediation_plans.id", ondelete="CASCADE"))
    step_index: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(64))
    risk_level: Mapped[str] = mapped_column(String(16), default=RiskLevel.MEDIUM.value)
    status: Mapped[str] = mapped_column(String(16), default=ApprovalStatus.PENDING.value)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)

    plan: Mapped[RemediationPlan] = relationship(back_populates="approvals")


class RecoveryExecution(Base):
    __tablename__ = "recovery_executions"
    __table_args__ = (UniqueConstraint("plan_id", "step_index", name="uq_recovery_plan_step"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("remediation_plans.id", ondelete="CASCADE"))
    step_index: Mapped[int] = mapped_column(Integer)
    approval_id: Mapped[int | None] = mapped_column(
        ForeignKey("approval_requests.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default=RecoveryStatus.PENDING.value)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    output: Mapped[dict | None] = mapped_column(JSONB)
    verification: Mapped[dict | None] = mapped_column(JSONB)

    plan: Mapped[RemediationPlan] = relationship(back_populates="executions")