"""Loads incident data, builds and stores RCA reports, and keeps them current."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select

from app.agents.orchestrator import metrics_dict
from app.core.audit import write_audit
from app.core.events import hub
from app.database.models import (
    AgentExecution, ApprovalRequest, AuditLog, Incident, IncidentLog, RcaReport, RecoveryExecution,
    RemediationPlan, SystemMetric, User,
)
from app.database.models.enums import ActorType
from app.rca.builder import TERMINAL_STATUSES, ReportInputs, build_report, render_markdown

logger = logging.getLogger(__name__)
MAX_EVIDENCE_LOGS = 200  # must match the orchestrator so L-ids line up with what the agents saw


async def load_inputs(s, incident_id: int) -> ReportInputs | None:
    inc = await s.get(Incident, incident_id, populate_existing=True)
    if inc is None:
        return None

    metric_row = await s.scalar(
        select(SystemMetric)
        .where(SystemMetric.service_id == inc.service_id,
               SystemMetric.ts <= inc.detected_at + timedelta(seconds=30))
        .order_by(SystemMetric.ts.desc()).limit(1)
    )
    metric = None
    if metric_row is not None:
        metric = {**metrics_dict(metric_row), "ts": metric_row.ts.isoformat()}

    rows = (await s.scalars(
        select(IncidentLog).where(IncidentLog.incident_id == inc.id)
        .order_by(IncidentLog.ts, IncidentLog.id).limit(MAX_EVIDENCE_LOGS))).all()
    logs = [{"id": f"L{i}", "ts": r.ts.isoformat(), "level": r.level, "message": r.message}
            for i, r in enumerate(rows, 1)]

    async def latest(agent: str):
        return await s.scalar(
            select(AgentExecution).where(AgentExecution.incident_id == inc.id,
                                         AgentExecution.agent_name == agent,
                                         AgentExecution.status == "succeeded")
            .order_by(AgentExecution.id.desc()).limit(1))

    triage = mitigation = None
    t = await latest("triage")
    if t and t.output and "result" in t.output:
        triage = {"report": t.output["result"], "model": t.model, "used_fallback": t.used_fallback,
                  "fallback_reason": t.output.get("fallback_reason")}
    m = await latest("mitigation")
    if m and m.output and "result" in m.output:
        mitigation = {**m.output["result"], "model": m.model, "used_fallback": m.used_fallback}

    rec_rows = (await s.execute(
        select(RecoveryExecution, ApprovalRequest, User.username)
        .join(RemediationPlan, RecoveryExecution.plan_id == RemediationPlan.id)
        .outerjoin(ApprovalRequest, RecoveryExecution.approval_id == ApprovalRequest.id)
        .outerjoin(User, ApprovalRequest.decided_by == User.id)
        .where(RemediationPlan.incident_id == inc.id).order_by(RecoveryExecution.id))).all()
    recovery = []
    for rec, appr, who in rec_rows:
        ver = rec.verification or {}
        recovery.append({
            "step_index": rec.step_index, "action": rec.action, "status": rec.status,
            "started_at": rec.started_at.isoformat() if rec.started_at else None,
            "finished_at": rec.finished_at.isoformat() if rec.finished_at else None,
            "message": (rec.output or {}).get("message"),
            "verified_healthy": ver.get("healthy") if ver else None,
            "verification_attempts": ver.get("attempts") if ver else None,
            "approval": {"status": appr.status, "decided_by": who, "reason": appr.reason} if appr else None,
        })

    audit = [{"ts": a.ts.isoformat(), "action": a.action, "details": a.details}
             for a in (await s.scalars(
                 select(AuditLog).where(AuditLog.entity_type == "incident", AuditLog.entity_id == str(inc.id))
                 .order_by(AuditLog.ts, AuditLog.id).limit(80))).all()]
    executions = [{"ts": e.started_at.isoformat(), "agent": e.agent_name, "status": e.status,
                   "used_fallback": e.used_fallback}
                  for e in (await s.scalars(
                      select(AgentExecution).where(AgentExecution.incident_id == inc.id)
                      .order_by(AgentExecution.id))).all()]

    incident = {
        "public_id": inc.public_id, "title": inc.title, "description": inc.description,
        "service": inc.service.name, "severity": inc.severity, "status": inc.status,
        "category": inc.category, "source": inc.source, "detected_at": inc.detected_at.isoformat(),
        "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None,
    }
    return ReportInputs(incident, metric, logs, triage, mitigation, recovery, audit, executions)


class ReportService:
    def __init__(self, session_factory, *, settle_seconds: float = 5.0) -> None:
        self._sessions = session_factory
        self._settle = settle_seconds
        self._lock = asyncio.Lock()

    async def generate(self, incident_id: int) -> int | None:
        """(Re)build the report for a resolved or escalated incident. Returns the report id."""
        async with self._lock:
            async with self._sessions() as s:
                inputs = await load_inputs(s, incident_id)
                if inputs is None or inputs.incident["status"] not in TERMINAL_STATUSES:
                    return None
                data = build_report(inputs, datetime.now(timezone.utc).isoformat(timespec="seconds"))
                markdown = render_markdown(data)
                inv = data["investigation"]
                report = await s.scalar(select(RcaReport).where(RcaReport.incident_id == incident_id))
                created = report is None
                if created:
                    report = RcaReport(incident_id=incident_id)
                    s.add(report)
                else:
                    report.updated_at = func.now()
                report.summary = data["summary"]
                report.evidence = data["evidence"]
                report.hypotheses = data["hypotheses"]
                report.prevention = data["prevention"]
                report.markdown = markdown
                report.data = data
                report.used_fallback = inv["engine"] == "rule_based"
                await s.flush()
                await write_audit(s, actor_type=ActorType.SYSTEM, actor_id="report-service",
                                  action="report.generated", entity_type="incident", entity_id=str(incident_id),
                                  details={"report_id": report.id, "created": created,
                                           "outcome": data["outcome"]["kind"]})
                await s.commit()
                report_id, public_id = report.id, inputs.incident["public_id"]
        await hub.broadcast("report.generated", {"report_id": report_id, "incident_id": incident_id,
                                                 "public_id": public_id})
        return report_id

    async def sweep(self) -> int:
        """Generate reports for terminal incidents that have none, or changed since the last report."""
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=self._settle)
        async with self._sessions() as s:
            ids = (await s.scalars(
                select(Incident.id).outerjoin(RcaReport, RcaReport.incident_id == Incident.id)
                .where(Incident.status.in_(TERMINAL_STATUSES), Incident.updated_at <= cutoff,
                       or_(RcaReport.id.is_(None), RcaReport.updated_at < Incident.updated_at))
                .order_by(Incident.id).limit(20))).all()
        done = 0
        for incident_id in ids:
            try:
                if await self.generate(incident_id) is not None:
                    done += 1
            except Exception:
                logger.exception("Report generation failed", extra={"incident_id": incident_id})
        return done

    async def run_loop(self, interval: float = 15.0) -> None:
        while True:
            try:
                await self.sweep()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Report sweep failed")
            await asyncio.sleep(interval)