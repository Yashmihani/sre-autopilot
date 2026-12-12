"""Monitored services and their metric samples."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin
from app.database.models.enums import HealthStatus


class Service(Base, TimestampMixin):
    __tablename__ = "services"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)  # e.g. order-service
    service_type: Mapped[str] = mapped_column(String(32))       # api | database | worker
    description: Mapped[str | None] = mapped_column(Text)
    container_name: Mapped[str | None] = mapped_column(String(128), unique=True)
    managed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    desired_state: Mapped[str] = mapped_column(String(16), default="running", server_default="running")


class SystemMetric(Base):
    __tablename__ = "system_metrics"
    __table_args__ = (Index("ix_system_metrics_service_ts", "service_id", "ts"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    cpu_percent: Mapped[float | None] = mapped_column(Float)
    memory_percent: Mapped[float | None] = mapped_column(Float)
    error_rate: Mapped[float | None] = mapped_column(Float)   # 0..1
    p95_ms: Mapped[float | None] = mapped_column(Float)
    request_count: Mapped[int | None] = mapped_column(Integer)
    health: Mapped[str] = mapped_column(String(16), default=HealthStatus.UNKNOWN.value)