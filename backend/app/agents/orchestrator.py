"""Deterministic orchestrator.

evidence -> Triage Agent -> Mitigation Agent -> safety validation -> plan runner

Control flow is plain Python; the LLM never decides what happens next. Every LLM call goes through
the gateway (timeouts, repair retry, deterministic fallback). Ground truth (the injected scenario)
is never read here: agents reason from logs and metrics only.
"""

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import func, select, update

from app.agents.mitigation import MitigationAgent
from app.agents.triage import TriageAgent
from app.ai.evidence import EvidenceBundle
from app.ai.gateway import AIGateway
from app.ai.schemas import TriageReport
from app.core.audit import write_audit
from app.core.events import hub
from app.database.models import AgentExecution, AgentMessage, Incident, IncidentLog, SystemMetric
from app.database.models.enums import ActorType, AgentName, ExecutionStatus, IncidentStatus
from app.infra.base import InfrastructureAdapter
from app.safety.plans import create_plan
from app.safety.runner import PlanRunner
from app.schemas.incident import IncidentOut
from app.safety.floor import apply_playbook_floor

logger = logging.getLogger(__name__)

MAX_EVIDENCE_LOGS = 200
MESSAGE_CHARS = 6000
ACTOR = "orchestrator"


class OrchestratorError(Exception):
    """kind: conflict"""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def metrics_dict(metric: SystemMetric | None) -> dict:
    """Latest stored sample as evidence. Missing values are omitted rather than guessed."""
    if metric is None:
        return {"health": "unknown"}
    out = {"health": metric.health}
    for key in ("cpu_percent", "memory_percent", "error_rate", "p95_ms"):
        value = getattr(metric, key)
        if value is not None:
            out[key] = round(float(value), 2)
    if len(out) == 1:  # no numbers at all: the monitor could not reach the service
        out["reachable"] = False
    return out


class Orchestrator:
    def __init__(self, adapter: InfrastructureAdapter, session_factory, gateway: AIGateway,
                 runner: PlanRunner, *, auto: bool = True, triage=None, mitigation=None) -> None:
        self._adapter = adapter
        self._sessions = session_factory
        self._runner = runner
        self._triage = triage or TriageAgent(gateway)
        self._mitigation = mitigation or MitigationAgent(gateway)
        self.auto = auto
        self._llm_gate = asyncio.Semaphore(1)  # one LLM workload at a time (8 GB RAM)
        self._tasks: set[asyncio.Task] = set()

    # ---------------- entry points ----------------
    async def on_incident(self, incident_id: int) -> None:
        """Monitor listener: investigate newly detected incidents automatically."""
        if not self.auto:
            return
        if await self._claim(incident_id, {IncidentStatus.OPEN}, ActorType.AGENT, ACTOR, {"trigger": "monitor"}):
            await self.run_claimed(incident_id)

    async def start_manual(self, incident_id: int, user_id: int) -> None:
        claimed = await self._claim(
            incident_id, {IncidentStatus.OPEN, IncidentStatus.ESCALATED},
            ActorType.USER, str(user_id), {"trigger": "manual"},
        )
        if not claimed:
            raise OrchestratorError("conflict", "Incident is not in a state that can be investigated")
        self._spawn(self.run_claimed(incident_id))

    async def start_replan(self, incident_id: int, user_id: int) -> None:
        async with self._sessions() as s:
            has_triage = await s.scalar(
                select(AgentExecution.id).where(
                    AgentExecution.incident_id == incident_id,
                    AgentExecution.agent_name == AgentName.TRIAGE.value,
                    AgentExecution.status == ExecutionStatus.SUCCEEDED.value,
                ).limit(1)
            )
        if has_triage is None:
            raise OrchestratorError("conflict", "Run an investigation first: this incident has no completed triage report")
        claimed = await self._claim(
            incident_id, {IncidentStatus.ESCALATED}, ActorType.USER, str(user_id), {"trigger": "replan"}
        )
        if not claimed:
            raise OrchestratorError("conflict", "Only escalated incidents can be re-planned")
        self._spawn(self._execute(incident_id, "replan", lambda eid: self._replan(incident_id, eid)))

    async def run_claimed(self, incident_id: int) -> str:
        return await self._execute(incident_id, "investigate", lambda eid: self._investigate(incident_id, eid))

    async def drain(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    # ---------------- workflows ----------------
    async def _investigate(self, incident_id: int, eid: int) -> tuple[str, str]:
        bundle = await self._collect(incident_id, eid)
        report = await self._run_triage(incident_id, bundle)
        outcome = await self._plan_phase(incident_id, eid, bundle, report)
        return outcome, report.category

    async def _replan(self, incident_id: int, eid: int) -> tuple[str, str]:
        report = await self._latest_triage(incident_id)
        bundle = await self._collect(incident_id, eid)
        outcome = await self._plan_phase(incident_id, eid, bundle, report)
        return outcome, report.category

    async def _execute(self, incident_id: int, workflow: str, work) -> str:
        eid = await self._begin(incident_id, AgentName.ORCHESTRATOR, {"workflow": workflow})
        try:
            outcome, category = await work(eid)
            await self._end(eid, ExecutionStatus.SUCCEEDED, output={"outcome": outcome, "category": category})
            return outcome
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Orchestration failed", extra={"incident_id": incident_id, "workflow": workflow})
            try:
                await self._fail(incident_id, exc)
            except Exception:
                logger.exception("Could not record the orchestration failure")
            return "failed"

    async def _collect(self, incident_id: int, orch_eid: int) -> EvidenceBundle:
        async with self._sessions() as s:
            incident = await s.get(Incident, incident_id, populate_existing=True)
            if incident is None:
                raise LookupError(f"incident {incident_id} not found")
            rows = (
                await s.scalars(
                    select(IncidentLog).where(IncidentLog.incident_id == incident_id)
                    .order_by(IncidentLog.ts, IncidentLog.id).limit(MAX_EVIDENCE_LOGS)
                )
            ).all()
            metric = await s.scalar(
                select(SystemMetric).where(SystemMetric.service_id == incident.service_id)
                .order_by(SystemMetric.ts.desc()).limit(1)
            )
            bundle = EvidenceBundle.from_parts(
                incident_ref=incident.public_id or f"INC-{incident.id}",
                service=incident.service.name,
                detected_category=incident.category,  # the monitor's rule-based hint, not a fact
                severity_hint=incident.severity,
                metrics=metrics_dict(metric),
                logs=[(r.ts.isoformat(), r.level, r.message) for r in rows],
            )
        await self._message(
            orch_eid, incident_id, "tool", tool_name="collect_evidence", tool_args={"incident_id": incident_id},
            tool_result={"log_lines": len(bundle.logs), "metrics": bundle.metrics,
                         "monitor_category_hint": bundle.detected_category},
        )
        return bundle

    async def _run_triage(self, incident_id: int, bundle: EvidenceBundle) -> TriageReport:
        eid = await self._begin(incident_id, AgentName.TRIAGE,
                                {"evidence": bundle.render()[:4000], "monitor_category_hint": bundle.detected_category})
        await self._message(eid, incident_id, "user", self._triage.prompt(bundle))
        async with self._llm_gate:
            res = await self._triage.investigate(bundle)
        await self._message(eid, incident_id, "assistant", res.output.model_dump_json())
        await self._end(
            eid, ExecutionStatus.SUCCEEDED,
            output={"result": res.output.model_dump(mode="json"), "fallback_reason": res.fallback_reason,
                    "attempts": res.attempts},
            model=res.model, used_fallback=res.used_fallback, latency_ms=res.latency_ms,
        )
        return res.output

    async def _latest_triage(self, incident_id: int) -> TriageReport:
        async with self._sessions() as s:
            ex = await s.scalar(
                select(AgentExecution).where(
                    AgentExecution.incident_id == incident_id,
                    AgentExecution.agent_name == AgentName.TRIAGE.value,
                    AgentExecution.status == ExecutionStatus.SUCCEEDED.value,
                ).order_by(AgentExecution.id.desc()).limit(1)
            )
        if ex is None or not ex.output or "result" not in ex.output:
            raise LookupError("no completed triage report")
        return TriageReport.model_validate(ex.output["result"])

    async def _plan_phase(self, incident_id: int, orch_eid: int, bundle: EvidenceBundle, report: TriageReport) -> str:
        eid = await self._begin(incident_id, AgentName.MITIGATION, {"category": report.category})
        await self._message(eid, incident_id, "user", self._mitigation.prompt(report, bundle))
        async with self._llm_gate:
            res = await self._mitigation.propose(report, bundle)
        proposal = res.output
        await self._message(eid, incident_id, "assistant", proposal.model_dump_json())
        await self._end(
            eid, ExecutionStatus.SUCCEEDED,
            output={"result": proposal.model_dump(mode="json"), "fallback_reason": res.fallback_reason,
                    "attempts": res.attempts},
            model=res.model, used_fallback=res.used_fallback, latency_ms=res.latency_ms,
        )

               # The proposal is only a proposal. For model-written plans, a deterministic floor guarantees a
        # path to the category's escalation step; the safety layer then validates everything independently.
        proposed = [(a.action, a.rationale) for a in proposal.actions]
        floor_added: list[str] = []
        if not res.used_fallback:
            proposed, floor_added = apply_playbook_floor(report.category, proposed)
        plan_rationale = proposal.summary
        if floor_added:
            plan_rationale += f" [Playbook floor added: {', '.join(floor_added)}]"
        async with self._sessions() as s:
            incident = await s.get(Incident, incident_id, populate_existing=True)
            outcome = await create_plan(
                s, self._adapter, incident, proposed, execution_id=eid, rationale=plan_rationale,
            )
        rejected = [{"action": r.action, "reason": r.reason} for r in outcome.rejections]
        if floor_added:
            await self._message(
                orch_eid, incident_id, "tool", tool_name="playbook_floor", tool_args={"category": report.category},
                tool_result={"added": floor_added, "reason": "model plan had no path to the escalation step"},
            )
        if outcome.plan is None:
            await self._message(orch_eid, incident_id, "tool", tool_name="create_plan",
                                tool_result={"plan_id": None, "rejections": rejected})
            await self._escalate(incident_id, "remediation.no_valid_plan", {"rejections": rejected})
            return "no_valid_plan"

        plan_id = outcome.plan.id
        await self._message(orch_eid, incident_id, "tool", tool_name="create_plan",
                            tool_result={"plan_id": plan_id, "steps": [s["action"] for s in outcome.plan.steps],
                                         "rejections": rejected})
        result = await self._runner.advance(plan_id)
        await self._message(orch_eid, incident_id, "tool", tool_name="run_plan",
                            tool_args={"plan_id": plan_id}, tool_result={"outcome": result})
        return result

    # ---------------- persistence helpers ----------------
    async def _claim(self, incident_id: int, allowed: set[IncidentStatus], actor_type: ActorType,
                     actor_id: str, details: dict) -> bool:
        """Atomically move an incident to 'investigating'. Exactly one caller can win."""
        async with self._sessions() as s:
            res = await s.execute(
                update(Incident)
                .where(Incident.id == incident_id, Incident.status.in_([a.value for a in allowed]))
                .values(status=IncidentStatus.INVESTIGATING.value)
                .returning(Incident.id)
                .execution_options(synchronize_session=False)
            )
            if res.scalar_one_or_none() is None:
                await s.rollback()
                return False
            await write_audit(s, actor_type=actor_type, actor_id=actor_id, action="investigation.started",
                              entity_type="incident", entity_id=str(incident_id), details=details)
            await s.commit()
        await self._broadcast_incident(incident_id)
        return True

    async def _broadcast_incident(self, incident_id: int) -> None:
        async with self._sessions() as s:
            incident = await s.get(Incident, incident_id, populate_existing=True)
            if incident is not None:
                await hub.broadcast("incident.updated", IncidentOut.model_validate(incident).model_dump(mode="json"))

    async def _begin(self, incident_id: int, agent: AgentName, input_: dict | None = None) -> int:
        async with self._sessions() as s:
            ex = AgentExecution(incident_id=incident_id, agent_name=agent.value,
                                status=ExecutionStatus.RUNNING.value, input=input_)
            s.add(ex)
            await s.commit()
            eid = ex.id
        await hub.broadcast("agent.status", {"execution_id": eid, "incident_id": incident_id,
                                             "agent": agent.value, "status": "running"})
        return eid

    async def _end(self, eid: int, status: ExecutionStatus, *, output: dict | None = None,
                   error: str | None = None, model: str | None = None, used_fallback: bool = False,
                   latency_ms: int | None = None) -> None:
        async with self._sessions() as s:
            ex = await s.get(AgentExecution, eid)
            now = datetime.now(timezone.utc)
            ex.status = status.value
            ex.finished_at = now
            ex.output, ex.error, ex.model, ex.used_fallback = output, error, model, used_fallback
            ex.latency_ms = latency_ms if latency_ms is not None else int((now - ex.started_at).total_seconds() * 1000)
            incident_id, agent = ex.incident_id, ex.agent_name
            await s.commit()
        await hub.broadcast("agent.status", {"execution_id": eid, "incident_id": incident_id, "agent": agent,
                                             "status": status.value, "used_fallback": used_fallback})

    async def _message(self, eid: int, incident_id: int, role: str, content: str | None = None, *,
                       tool_name: str | None = None, tool_args: dict | None = None,
                       tool_result: dict | None = None) -> None:
        async with self._sessions() as s:
            s.add(AgentMessage(execution_id=eid, role=role, content=content[:MESSAGE_CHARS] if content else None,
                               tool_name=tool_name, tool_args=tool_args, tool_result=tool_result))
            await s.commit()
        await hub.broadcast("agent.message", {"execution_id": eid, "incident_id": incident_id,
                                              "role": role, "tool_name": tool_name})

    async def _escalate(self, incident_id: int, action: str, details: dict) -> None:
        async with self._sessions() as s:
            await s.execute(
                update(Incident)
                .where(Incident.id == incident_id,
                       Incident.status.in_([IncidentStatus.INVESTIGATING.value, IncidentStatus.OPEN.value]))
                .values(status=IncidentStatus.ESCALATED.value)
                .execution_options(synchronize_session=False)
            )
            await write_audit(s, actor_type=ActorType.AGENT, actor_id=ACTOR, action=action,
                              entity_type="incident", entity_id=str(incident_id), details=details)
            await s.commit()
        await self._broadcast_incident(incident_id)

    async def _fail(self, incident_id: int, exc: Exception) -> None:
        message = f"{exc.__class__.__name__}: {str(exc)[:300]}"
        async with self._sessions() as s:
            await s.execute(
                update(AgentExecution)
                .where(AgentExecution.incident_id == incident_id,
                       AgentExecution.status == ExecutionStatus.RUNNING.value)
                .values(status=ExecutionStatus.FAILED.value, error=message, finished_at=func.now())
                .execution_options(synchronize_session=False)
            )
            await s.commit()
        await self._escalate(incident_id, "orchestrator.failed", {"error": message})
        await hub.broadcast("agent.status", {"incident_id": incident_id, "agent": "orchestrator", "status": "failed"})

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)