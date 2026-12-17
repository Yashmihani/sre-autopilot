"""Evaluation harness: runs the real pipeline against injected faults on a simulated clock."""

import logging
from datetime import datetime, timezone

from sqlalchemy import select, text

from app.agents.factory import build_agents
from app.agents.orchestrator import Orchestrator
from app.ai.gateway import AIGateway
from app.config import Settings
from app.database.models import AgentExecution, ApprovalRequest, Incident, RecoveryExecution, RemediationPlan
from app.evaluation.metrics import CleanResult, TrialResult
from app.infra.cloud_sim_adapter import CloudSimAdapter
from app.monitoring.collector import MonitoringService
from app.safety.runner import PlanRunner
from app.simulation.engine import DEFAULT_SERVICE

logger = logging.getLogger(__name__)

MAX_DETECT_TICKS = 12
MAX_APPROVAL_ROUNDS = 4
WARMUP_TICKS = 2
_TRUNCATE = (
    "TRUNCATE incidents, incident_logs, agent_executions, agent_messages, remediation_plans, "
    "approval_requests, recovery_executions, rca_reports, audit_logs, system_metrics RESTART IDENTITY CASCADE"
)


class _Clock:
    t = 1_000_000.0

    def __call__(self):
        return self.t


class Evaluator:
    def __init__(self, factory, gateway: AIGateway, *, mode: str, settings: Settings | None = None,
                 engine: str = "direct") -> None:
        self._factory = factory
        self._gateway = gateway
        self.mode = mode
        self._settings = settings or Settings(_env_file=None)
        self._engine = engine
        self._step = float(self._settings.monitor_interval_seconds)

    async def _reset(self) -> None:
        async with self._factory() as s:
            await s.execute(text(_TRUNCATE))
            await s.commit()

    def _build(self, seed: int, *, with_agents: bool):
        clock = _Clock()
        adapter = CloudSimAdapter(seed=seed, clock=clock)

        async def fake_sleep(seconds):
            clock.t += seconds

        monitor = MonitoringService(adapter, self._factory, self._settings, cooldown_seconds=0)
        runner = PlanRunner(adapter, self._factory, self._settings, monitor=monitor, sleep=fake_sleep,
                            verify_attempts=10)
        orch = None
        if with_agents:
            triage, mitigation = build_agents(self._gateway, self._engine)
            orch = Orchestrator(adapter, self._factory, self._gateway, runner, auto=True,
                                triage=triage, mitigation=mitigation)
            monitor.incident_listeners.append(orch.on_incident)
        return clock, adapter, monitor, runner, orch

    async def _approve_pending(self, incident_id: int) -> int | None:
        """Harness approval of the oldest pending request. Returns the plan id to resume."""
        async with self._factory() as s:
            row = (await s.execute(
                select(ApprovalRequest)
                .join(RemediationPlan, ApprovalRequest.plan_id == RemediationPlan.id)
                .where(RemediationPlan.incident_id == incident_id, ApprovalRequest.status == "pending")
                .order_by(ApprovalRequest.id).limit(1)
            )).scalar_one_or_none()
            if row is None:
                return None
            row.status = "approved"
            row.decided_at = datetime.now(timezone.utc)
            row.reason = "auto-approved by the evaluation harness"
            plan_id = row.plan_id
            await s.commit()
            return plan_id

    # ---------------- one fault trial ----------------
    async def run_fault_trial(self, scenario: str, seed: int) -> TrialResult:
        service = DEFAULT_SERVICE[scenario]
        res = TrialResult(self.mode, scenario, service, seed)
        await self._reset()
        clock, adapter, monitor, runner, orch = self._build(seed, with_agents=True)
        try:
            for _ in range(WARMUP_TICKS):
                clock.t += self._step
                await monitor.tick()
            await adapter.inject_chaos(service, scenario, 900)
            t_inject = clock.t
            t_detect = None
            for _ in range(MAX_DETECT_TICKS):
                clock.t += self._step
                r = await monitor.tick()
                if r.incidents_created:
                    t_detect = clock.t
                    break
            await monitor.drain()  # waits for the orchestrator task started by the monitor

            async with self._factory() as s:
                incidents = list((await s.scalars(select(Incident).order_by(Incident.id))).all())
            target = next((i for i in incidents if i.service.name == service), None)
            res.collateral_incidents = sum(1 for i in incidents if i.service.name != service)
            if target is None or t_detect is None:
                return res
            res.detected = True
            res.mttd_s = round(t_detect - t_inject, 1)
            res.monitor_category = target.category
            res.severity = target.severity

            for _ in range(MAX_APPROVAL_ROUNDS):
                async with self._factory() as s:
                    status = (await s.get(Incident, target.id, populate_existing=True)).status
                if status != "awaiting_approval":
                    break
                plan_id = await self._approve_pending(target.id)
                if plan_id is None:
                    break
                await runner.advance(plan_id)
            t_end = clock.t
            await self._collect(res, target.id, t_inject, t_end)
        except Exception as exc:  # one bad trial must not stop the run
            logger.exception("Trial failed")
            res.error = f"{exc.__class__.__name__}: {str(exc)[:200]}"
        finally:
            await monitor.drain()
            await orch.drain()
            await runner.drain()
        return res

    async def _collect(self, res: TrialResult, incident_id: int, t_inject: float, t_end: float) -> None:
        async with self._factory() as s:
            incident = await s.get(Incident, incident_id, populate_existing=True)
            res.final_status = incident.status

            async def latest(agent: str):
                return await s.scalar(
                    select(AgentExecution).where(AgentExecution.incident_id == incident_id,
                                                 AgentExecution.agent_name == agent,
                                                 AgentExecution.status == "succeeded")
                    .order_by(AgentExecution.id.desc()).limit(1))

            triage, mitigation = await latest("triage"), await latest("mitigation")
            if triage is not None:
                result = (triage.output or {}).get("result") or {}
                res.triage_category = result.get("category")
                res.triage_used_fallback = triage.used_fallback
                res.triage_latency_ms = triage.latency_ms
            if mitigation is not None:
                res.mitigation_latency_ms = mitigation.latency_ms

            recs = (await s.scalars(
                select(RecoveryExecution)
                .join(RemediationPlan, RecoveryExecution.plan_id == RemediationPlan.id)
                .where(RemediationPlan.incident_id == incident_id).order_by(RecoveryExecution.id))).all()
            res.actions = [r.action for r in recs]
            verified = any((r.verification or {}).get("healthy") is True for r in recs)
            res.recovered = incident.status == "resolved" and verified
            if res.recovered:
                res.mttr_s = round(t_end - t_inject, 1)

    # ---------------- one clean trial ----------------
    async def run_clean_trial(self, seed: int, ticks: int = 30) -> CleanResult:
        await self._reset()
        clock, adapter, monitor, runner, _ = self._build(seed, with_agents=False)
        for _ in range(ticks):
            clock.t += self._step
            await monitor.tick()
        async with self._factory() as s:
            count = len((await s.scalars(select(Incident.id))).all())
        return CleanResult(seed=seed, ticks=ticks, service_ticks=ticks * len(adapter.service_names()), incidents=count)

    async def run_all(self, scenarios: list[str], repeats: int, base_seed: int = 100, progress=None) -> list[TrialResult]:
        out = []
        for rep in range(repeats):
            for i, scenario in enumerate(scenarios):
                trial = await self.run_fault_trial(scenario, base_seed + rep * 100 + i)
                out.append(trial)
                if progress:
                    progress(trial)
        return out