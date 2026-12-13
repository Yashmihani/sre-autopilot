"""Plan runner: executes validated steps with approvals, re-validation, timeouts and verification."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.config import Settings
from app.core.audit import write_audit
from app.core.events import hub
from app.database.models import ApprovalRequest, Incident, RecoveryExecution, RemediationPlan
from app.database.models.enums import (
    ActorType, ApprovalStatus, IncidentStatus, PlanStatus, RecoveryStatus,
)
from app.infra.base import InfrastructureAdapter
from app.safety.catalog import CATALOG
from app.safety.plans import build_context
from app.safety.validator import check_step
from app.schemas.incident import IncidentOut

logger = logging.getLogger(__name__)

TERMINAL_PLAN = {PlanStatus.COMPLETED.value, PlanStatus.FAILED.value, PlanStatus.REJECTED.value, PlanStatus.EXPIRED.value}
ACTOR = "remediation-runner"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _compact(data: dict) -> dict:
    out = dict(data or {})
    logs = out.get("recent_logs")
    if isinstance(logs, list):
        out["recent_logs"] = [{"level": e.get("level"), "message": e.get("message")} for e in logs[-10:]]
    return out


class PlanRunner:
    def __init__(self, adapter: InfrastructureAdapter, session_factory, settings: Settings, *, monitor=None,
                 sleep=asyncio.sleep, verify_attempts: int = 6, verify_interval: float = 2.0,
                 verify_required: int = 2) -> None:
        self._adapter = adapter
        self._sessions = session_factory
        self._ttl = timedelta(minutes=settings.approval_ttl_minutes)
        self._monitor = monitor
        self._sleep = sleep
        self._attempts, self._interval, self._required = verify_attempts, verify_interval, verify_required
        self._locks: dict[int, asyncio.Lock] = {}
        self._tasks: set[asyncio.Task] = set()

    # ---------------- scheduling ----------------
    def schedule(self, plan_id: int) -> None:
        task = asyncio.create_task(self._safe(plan_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _safe(self, plan_id: int) -> None:
        try:
            await self.advance(plan_id)
        except Exception:
            logger.exception("Plan advance failed", extra={"plan_id": plan_id})

    async def drain(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def advance(self, plan_id: int) -> str:
        """Run steps until the plan waits, finishes or fails. Returns the outcome."""
        lock = self._locks.setdefault(plan_id, asyncio.Lock())
        async with lock:
            while True:
                outcome = await self._step(plan_id)
                if outcome != "continue":
                    return outcome

    # ---------------- helpers ----------------
    async def _emit(self, plan: RemediationPlan, incident: Incident) -> None:
        await hub.broadcast("incident.updated", IncidentOut.model_validate(incident).model_dump(mode="json"))
        await hub.broadcast("plan.updated", {"plan_id": plan.id, "incident_id": incident.id, "status": plan.status})

    async def _finish(self, s, plan, incident, plan_status, incident_status, action, details, *, resolved=False):
        plan.status = plan_status.value
        incident.status = incident_status.value
        if resolved:
            incident.resolved_at = _now()
        await write_audit(
            s, actor_type=ActorType.SYSTEM, actor_id=ACTOR, action=action, entity_type="incident",
            entity_id=str(incident.id), details={"plan_id": plan.id, **details},
        )
        await s.commit()
        await self._emit(plan, incident)

    async def _close_pending(self, s, plan, reason: str) -> None:
        pending = (
            await s.scalars(
                select(ApprovalRequest).where(
                    ApprovalRequest.plan_id == plan.id, ApprovalRequest.status == ApprovalStatus.PENDING.value
                )
            )
        ).all()
        for a in pending:
            a.status = ApprovalStatus.EXPIRED.value
            a.reason = reason

    async def _verify(self, service: str) -> dict:
        samples, streak = [], 0
        for attempt in range(self._attempts):
            if attempt:
                await self._sleep(self._interval)
            snap = await self._adapter.get_snapshot(service)
            samples.append({"health": snap.health, "reachable": snap.reachable, "error_rate": snap.error_rate})
            streak = streak + 1 if snap.reachable and snap.health == "healthy" else 0
            if streak >= self._required:
                return {"healthy": True, "attempts": attempt + 1, "samples": samples}
        return {"healthy": False, "attempts": self._attempts, "samples": samples}

    # ---------------- one step ----------------
    async def _step(self, plan_id: int) -> str:
        async with self._sessions() as s:
            plan = await s.get(RemediationPlan, plan_id, populate_existing=True)
            if plan is None or plan.status in TERMINAL_PLAN:
                return "noop"
            incident = await s.get(Incident, plan.incident_id, populate_existing=True)
            now = _now()

            if incident.status == IncidentStatus.RESOLVED.value:
                await self._close_pending(s, plan, "incident resolved before this step")
                await self._finish(s, plan, incident, PlanStatus.FAILED, IncidentStatus.RESOLVED,
                                   "remediation.cancelled", {"reason": "incident already resolved"})
                return "failed"

            rows = (await s.scalars(select(RecoveryExecution).where(RecoveryExecution.plan_id == plan.id))).all()
            for r in rows:  # left over from a crash mid-run
                if r.status in (RecoveryStatus.PENDING.value, RecoveryStatus.RUNNING.value):
                    r.status, r.finished_at = RecoveryStatus.FAILED.value, now
                    r.output = {"message": "interrupted before completion"}
            done = {r.step_index for r in rows}
            idx = next((i for i in range(len(plan.steps)) if i not in done), None)
            if idx is None:
                await self._finish(s, plan, incident, PlanStatus.FAILED, IncidentStatus.ESCALATED,
                                   "remediation.exhausted", {"steps": len(plan.steps)})
                return "failed"

            step = plan.steps[idx]
            action, service = step["action"], incident.service.name
            spec = CATALOG.get(action)

            # ---- execution-time re-validation against live state ----
            ctx = await build_context(s, self._adapter, incident, now)
            blocked = "action is not in the allowlisted catalog" if spec is None else check_step(action, ctx)
            if blocked:
                s.add(RecoveryExecution(plan_id=plan.id, step_index=idx, action=str(action)[:64], params={},
                                        status=RecoveryStatus.FAILED.value, started_at=now, finished_at=now,
                                        output={"message": f"blocked: {blocked}"}))
                await self._finish(s, plan, incident, PlanStatus.FAILED, IncidentStatus.ESCALATED,
                                   "remediation.blocked", {"step": idx, "action": action, "reason": blocked})
                return "failed"

            # ---- approval gate ----
            approval_id = None
            if spec.requires_approval:
                approval = await s.scalar(
                    select(ApprovalRequest).where(ApprovalRequest.plan_id == plan.id, ApprovalRequest.step_index == idx)
                )
                if approval is None:
                    approval = ApprovalRequest(plan_id=plan.id, step_index=idx, action=action, risk_level=spec.risk,
                                               status=ApprovalStatus.PENDING.value, expires_at=now + self._ttl)
                    s.add(approval)
                    plan.status = PlanStatus.AWAITING_APPROVAL.value
                    incident.status = IncidentStatus.AWAITING_APPROVAL.value
                    await s.flush()
                    await write_audit(s, actor_type=ActorType.SYSTEM, actor_id=ACTOR, action="approval.requested",
                                      entity_type="incident", entity_id=str(incident.id),
                                      details={"plan_id": plan.id, "approval_id": approval.id, "action": action,
                                               "risk": spec.risk, "expires_at": approval.expires_at.isoformat()})
                    await s.commit()
                    await hub.broadcast("approval.requested", {"approval_id": approval.id, "plan_id": plan.id,
                                                                "incident_id": incident.id, "action": action,
                                                                "risk_level": spec.risk})
                    await self._emit(plan, incident)
                    return "waiting"
                if approval.status == ApprovalStatus.PENDING.value:
                    if approval.expires_at > now:
                        return "waiting"
                    approval.status, approval.reason = ApprovalStatus.EXPIRED.value, "expired without a decision"
                if approval.status == ApprovalStatus.REJECTED.value:
                    await self._finish(s, plan, incident, PlanStatus.REJECTED, IncidentStatus.ESCALATED,
                                       "remediation.rejected", {"step": idx, "action": action})
                    return "rejected"
                if approval.status == ApprovalStatus.EXPIRED.value:
                    await self._finish(s, plan, incident, PlanStatus.EXPIRED, IncidentStatus.ESCALATED,
                                       "remediation.expired", {"step": idx, "action": action})
                    return "expired"
                approval_id = approval.id  # approved

            # ---- execute ----
            plan.status = PlanStatus.EXECUTING.value
            incident.status = IncidentStatus.REMEDIATING.value
            rec = RecoveryExecution(plan_id=plan.id, step_index=idx, approval_id=approval_id, action=action,
                                    params={}, status=RecoveryStatus.RUNNING.value, started_at=now)
            s.add(rec)
            await write_audit(s, actor_type=ActorType.SYSTEM, actor_id=ACTOR, action="remediation.step_started",
                              entity_type="incident", entity_id=str(incident.id),
                              details={"plan_id": plan.id, "step": idx, "action": action, "approval_id": approval_id})
            await s.commit()
            await self._emit(plan, incident)

            resolved_flag = None
            data: dict = {}
            try:
                res = await asyncio.wait_for(self._adapter.execute_action(service, action, {}),
                                             timeout=spec.timeout_seconds)
                status = RecoveryStatus.SUCCEEDED if res.ok else RecoveryStatus.FAILED
                message, resolved_flag, data = res.message, res.resolved, _compact(res.data)
            except TimeoutError:
                status, message = RecoveryStatus.TIMED_OUT, f"timed out after {spec.timeout_seconds}s"
            except Exception as exc:
                status, message = RecoveryStatus.FAILED, f"{exc.__class__.__name__}: {str(exc)[:150]}"

            if action.startswith("restart") and self._monitor is not None:
                self._monitor.reset_cursor(service)  # log ids start over after a restart

            rec.status = status.value
            rec.finished_at = _now()
            rec.output = {"message": message, "resolved": resolved_flag, "data": data}

            if status is RecoveryStatus.SUCCEEDED and not spec.read_only:
                incident.status = IncidentStatus.VERIFYING.value
                await s.commit()
                await self._emit(plan, incident)
                rec.verification = await self._verify(service)
                if rec.verification["healthy"]:
                    await self._finish(s, plan, incident, PlanStatus.COMPLETED, IncidentStatus.RESOLVED,
                                       "remediation.verified", {"step": idx, "action": action}, resolved=True)
                    return "completed"
            elif status is not RecoveryStatus.SUCCEEDED and not spec.read_only:
                await self._finish(s, plan, incident, PlanStatus.FAILED, IncidentStatus.ESCALATED,
                                   "remediation.step_failed", {"step": idx, "action": action, "message": message})
                return "failed"

            incident.status = IncidentStatus.REMEDIATING.value
            await write_audit(s, actor_type=ActorType.SYSTEM, actor_id=ACTOR, action="remediation.step_completed",
                              entity_type="incident", entity_id=str(incident.id),
                              details={"plan_id": plan.id, "step": idx, "action": action, "status": status.value,
                                       "verified_healthy": (rec.verification or {}).get("healthy")})
            await s.commit()
            return "continue"

    # ---------------- expiry ----------------
    async def expire_stale(self) -> int:
        now = _now()
        count = 0
        async with self._sessions() as s:
            stale = (
                await s.scalars(
                    select(ApprovalRequest).where(
                        ApprovalRequest.status == ApprovalStatus.PENDING.value, ApprovalRequest.expires_at <= now
                    )
                )
            ).all()
            for a in stale:
                a.status, a.reason = ApprovalStatus.EXPIRED.value, "expired without a decision"
                plan = await s.get(RemediationPlan, a.plan_id)
                incident = await s.get(Incident, plan.incident_id)
                if plan.status not in TERMINAL_PLAN:
                    plan.status = PlanStatus.EXPIRED.value
                    if incident.status != IncidentStatus.RESOLVED.value:
                        incident.status = IncidentStatus.ESCALATED.value
                await write_audit(s, actor_type=ActorType.SYSTEM, actor_id=ACTOR, action="approval.expired",
                                  entity_type="incident", entity_id=str(incident.id),
                                  details={"approval_id": a.id, "plan_id": plan.id, "action": a.action})
                count += 1
            await s.commit()
            for a in stale:
                plan = await s.get(RemediationPlan, a.plan_id)
                incident = await s.get(Incident, plan.incident_id)
                await self._emit(plan, incident)
        return count

    async def run_expiry_loop(self, interval: float = 30.0) -> None:
        while True:
            try:
                await self.expire_stale()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Approval expiry sweep failed")
            await asyncio.sleep(interval)