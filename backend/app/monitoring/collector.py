"""Monitoring collector: samples every service, stores metrics, runs the detector, opens incidents."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from app.config import Settings
from app.core.audit import write_audit
from app.core.events import hub
from app.database.models import Incident, IncidentLog, Service, SystemMetric
from app.database.models.enums import ActorType, IncidentSource, IncidentStatus
from app.infra.base import InfrastructureAdapter, LogEntry, ServiceSnapshot
from app.monitoring.rules import Detection, Detector, Thresholds
from app.schemas.incident import IncidentOut

logger = logging.getLogger(__name__)

SIMULATION_WINDOW_SECONDS = 900
PRUNE_EVERY_TICKS = 60


@dataclass
class TickResult:
    sampled: int = 0
    incidents_created: list[str] = field(default_factory=list)
    suppressed: int = 0
    skipped: str | None = None   # "gap" or "connectivity" when detection was skipped


class MonitoringService:
    def __init__(self, adapter: InfrastructureAdapter, session_factory, settings: Settings,
                 *, cooldown_seconds: int | None = None) -> None:
        self._adapter = adapter
        self._sessions = session_factory
        self._interval = settings.monitor_interval_seconds
        self._retention_hours = settings.metrics_retention_hours
        self._cooldown = settings.incident_cooldown_seconds if cooldown_seconds is None else cooldown_seconds
        self._detector = Detector(
            Thresholds(
                cpu=settings.detection_cpu_threshold,
                memory=settings.detection_memory_threshold,
                error_rate=settings.detection_error_rate_threshold,
                p95_ms=settings.detection_latency_p95_ms,
                consecutive=settings.detection_consecutive_failures,
            )
        )
        self._cursors: dict[str, int] = {}
        self._was_unreachable: dict[str, bool] = {}
        self._sim_marks: dict[str, float] = {}
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._ticks = 0
        self._last_tick_at: float | None = None
        # Step 11's orchestrator subscribes here: async callable(incident_id: int)
        self.incident_listeners: list[Callable[[int], Awaitable[None]]] = []

    # ---------------- public API ----------------
    def note_simulation(self, service: str) -> None:
        """Called by the simulation API so incidents on this service are labelled as drills."""
        self._sim_marks[service] = time.monotonic()

    def reset_cursor(self, service: str) -> None:
        """Call after a container restart: its log ids start over."""
        self._cursors[service] = 0

    async def tick(self) -> TickResult:
        async with self._lock:  # a manual tick never overlaps the background loop
            return await self._tick_locked()

    async def run_forever(self) -> None:
        logger.info("Monitoring loop started", extra={"interval_seconds": self._interval})
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Monitoring tick failed")
            await asyncio.sleep(self._interval)

    async def drain(self) -> None:
        """Wait for in-flight listener tasks (used by tests and shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def prune_metrics(self) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self._retention_hours)
        async with self._sessions() as session:
            result = await session.execute(delete(SystemMetric).where(SystemMetric.ts < cutoff))
            await session.commit()
            return result.rowcount or 0

    # ---------------- internals ----------------
    async def _sample(self, name: str) -> tuple[ServiceSnapshot, list[LogEntry]]:
        snap = await self._adapter.get_snapshot(name)
        if snap.reachable and self._was_unreachable.get(name):
            self._cursors[name] = 0  # the process came back; log ids start over
        self._was_unreachable[name] = not snap.reachable
        logs: list[LogEntry] = []
        if snap.reachable:
            logs = await self._adapter.get_logs(name, since_id=self._cursors.get(name, 0), limit=500)
            if logs:
                self._cursors[name] = max(entry.id for entry in logs)
        return snap, logs

    async def _tick_locked(self) -> TickResult:
        result = TickResult()
        now_mono = time.monotonic()
        gap = None if self._last_tick_at is None else now_mono - self._last_tick_at
        self._last_tick_at = now_mono
        # A long gap between ticks means the process slept or stalled: rules must not judge that tick.
        slept = gap is not None and gap > max(30.0, 4 * self._interval)

        names = self._adapter.service_names()
        samples = await asyncio.gather(*(self._sample(n) for n in names), return_exceptions=True)

        async with self._sessions() as session:
            services = {s.name: s for s in (await session.scalars(select(Service))).all()}
            payload, detections = [], []
            for name, sample in zip(names, samples):
                if isinstance(sample, BaseException):
                    logger.warning("Sampling failed", extra={"service": name, "error": repr(sample)})
                    continue
                service = services.get(name)
                if service is None:
                    continue
                snap, logs = sample
                result.sampled += 1
                session.add(
                    SystemMetric(
                        service_id=service.id, ts=snap.ts, cpu_percent=snap.cpu_percent,
                        memory_percent=snap.memory_percent, error_rate=snap.error_rate,
                        p95_ms=snap.p95_ms, request_count=snap.request_count, health=snap.health,
                    )
                )
                payload.append(
                    {"service": name, "health": snap.health, "cpu_percent": snap.cpu_percent,
                     "memory_percent": snap.memory_percent, "error_rate": snap.error_rate, "p95_ms": snap.p95_ms}
                )
                if slept:
                    continue  # the metric is still stored; rules are not evaluated
                detection = self._detector.evaluate(snap, logs)
                if detection:
                    detections.append((service, detection))

            # Every service vanishing at once is a monitoring/network problem, not five crashes.
            reachable_flags = [s[0].reachable for s in samples if not isinstance(s, BaseException)]
            all_down = len(reachable_flags) > 1 and not any(reachable_flags)
            if slept or all_down:
                reason = "gap" if slept else "connectivity"
                self._detector.reset_all()
                detections = []
                result.skipped = reason
                await write_audit(
                    session,
                    actor_type=ActorType.SYSTEM,
                    actor_id=None,
                    action="monitoring.tick_skipped" if slept else "monitoring.connectivity_lost",
                    entity_type="monitor",
                    entity_id="collector",
                    details={
                        "reason": reason,
                        "gap_seconds": None if gap is None else round(gap, 1),
                        "services_unreachable": len(reachable_flags) - sum(reachable_flags),
                    },
                )
            await session.commit()

            for service, detection in detections:
                incident = await self._open_incident(session, service, detection)
                if incident is None:
                    result.suppressed += 1
                else:
                    result.incidents_created.append(incident.public_id)

        if result.skipped:
            logger.warning("Detection skipped for this tick", extra={"reason": result.skipped})
            await hub.broadcast("monitor.connectivity", {"reason": result.skipped})
        await hub.broadcast("metrics.tick", {"services": payload})
        self._ticks += 1
        if self._ticks % PRUNE_EVERY_TICKS == 0:
            try:
                await self.prune_metrics()
            except Exception:
                logger.exception("Metric pruning failed")
        return result

    def _source_for(self, service: str) -> str:
        if self._adapter.simulated:
            return IncidentSource.SIMULATION.value
        mark = self._sim_marks.get(service)
        if mark is not None and time.monotonic() - mark < SIMULATION_WINDOW_SECONDS:
            return IncidentSource.SIMULATION.value
        return IncidentSource.MONITOR.value

    async def _open_incident(self, session, service: Service, d: Detection) -> Incident | None:
        active = await session.scalar(
            select(Incident.id)
            .where(Incident.service_id == service.id, Incident.status != IncidentStatus.RESOLVED.value)
            .limit(1)
        )
        if active is not None:
            return None  # one active incident per service
        if self._cooldown > 0:
            since = datetime.now(timezone.utc) - timedelta(seconds=self._cooldown)
            recently = await session.scalar(
                select(Incident.id).where(Incident.service_id == service.id, Incident.resolved_at >= since).limit(1)
            )
            if recently is not None:
                return None

        incident = Incident(
            title=d.title,
            description=d.description,
            service=service,
            severity=d.severity.value,
            status=IncidentStatus.OPEN.value,
            category=d.category,
            fingerprint=d.fingerprint,
            source=self._source_for(service.name),
        )
        session.add(incident)
        await session.flush()
        incident.public_id = f"INC-{incident.id:04d}"

        for entry in d.evidence_logs:
            session.add(
                IncidentLog(
                    incident_id=incident.id, service_id=service.id, ts=entry.ts, level=entry.level,
                    message=entry.message, raw={"log_id": entry.id, "source": "service"},
                )
            )
        if not d.snapshot.reachable:  # a fact the monitor observed itself
            session.add(
                IncidentLog(
                    incident_id=incident.id, service_id=service.id, ts=d.snapshot.ts, level="ERROR",
                    message=(
                        f"Health polling failed: {d.snapshot.error or 'no response'} "
                        f"(container state: {d.snapshot.container_state})"
                    ),
                    raw={"source": "monitor"},
                )
            )
        await write_audit(
            session,
            actor_type=ActorType.SYSTEM,
            actor_id=None,
            action="incident.detected",
            entity_type="incident",
            entity_id=str(incident.id),
            details={
                "category": d.category, "severity": d.severity.value, "reasons": list(d.reasons),
                "fingerprint": d.fingerprint, "rule_based": True,
            },
        )
        await session.commit()

        fresh = await session.scalar(
            select(Incident).where(Incident.id == incident.id).execution_options(populate_existing=True)
        )
        logger.info("Incident detected", extra={"public_id": fresh.public_id, "category": d.category})
        await hub.broadcast("incident.created", IncidentOut.model_validate(fresh).model_dump(mode="json"))
        self._notify(fresh.id)
        return fresh

    def _notify(self, incident_id: int) -> None:
        for listener in self.incident_listeners:
            task = asyncio.create_task(self._safe(listener, incident_id))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    @staticmethod
    async def _safe(listener, incident_id: int) -> None:
        try:
            await listener(incident_id)
        except Exception:
            logger.exception("Incident listener failed", extra={"incident_id": incident_id})