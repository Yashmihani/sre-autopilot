import asyncio
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.agents.orchestrator import Orchestrator, metrics_dict
from app.ai.gateway import AIGateway
from app.ai.llm_client import LLMResult
from app.ai.schemas import Hypothesis, MitigationProposal, ProposedAction, TriageReport
from app.api.routes.ai import get_ai_gateway, get_orchestrator
from app.api.routes.remediation import get_runner
from app.config import Settings
from app.database.models import AgentExecution, Incident, RecoveryExecution, RemediationPlan, Service, SystemMetric
from app.infra.cloud_sim_adapter import CloudSimAdapter
from app.main import app
from app.monitoring.collector import MonitoringService
from app.safety.runner import PlanRunner


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class FakeClient:
    model = "fake-model"

    def __init__(self, triage, proposal):
        self.triage, self.proposal = triage, proposal

    async def generate(self, schema, system, user, *, max_tokens=700):
        out = self.triage if schema is TriageReport else self.proposal
        return LLMResult(output=out, model=self.model, latency_ms=7, attempts=1, tokens=3)

    async def status(self):
        return {"reachable": True, "model": self.model, "model_installed": True}

    async def close(self):
        pass


def triage(evidence_ids=("M1",), category="db_connection_timeout"):
    return TriageReport(
        category=category, severity="critical", summary="Connection pool exhausted",
        hypotheses=[Hypothesis(cause="Pool exhaustion", confidence=0.8, evidence_ids=list(evidence_ids))],
    )


def proposal(*actions):
    return MitigationProposal(summary="LLM plan", actions=[ProposedAction(action=a, rationale="r") for a in actions])


def build(factory, gateway=None):
    clock = Clock()
    adapter = CloudSimAdapter(seed=5, clock=clock)

    async def fake_sleep(seconds):
        clock.t += seconds

    runner = PlanRunner(adapter, factory, Settings(_env_file=None), sleep=fake_sleep)
    gateway = gateway or AIGateway(None, provider="fallback")
    orch = Orchestrator(adapter, factory, gateway, runner)
    monitor = MonitoringService(adapter, factory, Settings(_env_file=None), cooldown_seconds=0)
    monitor.incident_listeners.append(orch.on_incident)
    app.dependency_overrides[get_runner] = lambda: runner
    app.dependency_overrides[get_orchestrator] = lambda: orch
    app.dependency_overrides[get_ai_gateway] = lambda: gateway
    return SimpleNamespace(clock=clock, adapter=adapter, runner=runner, orch=orch, monitor=monitor,
                           gateway=gateway, factory=factory)


@pytest_asyncio.fixture
async def env(factory):
    return build(factory)


async def detect(env, service, scenario, max_ticks=8):
    await env.adapter.inject_chaos(service, scenario, 900)
    for _ in range(max_ticks):
        env.clock.t += 10
        await env.monitor.tick()
        async with env.factory() as s:
            if await s.scalar(select(Incident.id).limit(1)) is not None:
                break
    await env.monitor.drain()  # waits for the orchestrator task started by the monitor listener
    async with env.factory() as s:
        return await s.scalar(select(Incident).order_by(Incident.id).limit(1))


async def make_incident(factory, service="order-service", category="high_latency"):
    async with factory() as s:
        svc = await s.scalar(select(Service).where(Service.name == service))
        inc = Incident(title="manual test incident", service=svc, severity="low", status="open",
                       category=category, source="manual")
        s.add(inc)
        await s.flush()
        inc.public_id = f"INC-{inc.id:04d}"
        await s.commit()
        return inc.id


async def snapshot(factory, inc_id):
    async with factory() as s:
        incident = await s.get(Incident, inc_id)
        execs = (await s.scalars(select(AgentExecution).where(AgentExecution.incident_id == inc_id)
                                 .order_by(AgentExecution.id))).all()
        plans = (await s.scalars(select(RemediationPlan).where(RemediationPlan.incident_id == inc_id)
                                 .order_by(RemediationPlan.id))).all()
        recs = (await s.scalars(
            select(RecoveryExecution).join(RemediationPlan, RecoveryExecution.plan_id == RemediationPlan.id)
            .where(RemediationPlan.incident_id == inc_id).order_by(RecoveryExecution.id))).all()
    return SimpleNamespace(incident=incident, execs={e.agent_name: e for e in execs}, exec_count=len(execs),
                           plans=list(plans), actions=[r.action for r in recs])


def test_metrics_dict():
    assert metrics_dict(None) == {"health": "unknown"}
    down = SystemMetric(service_id=1, health="unhealthy")
    assert metrics_dict(down) == {"health": "unhealthy", "reachable": False}
    up = SystemMetric(service_id=1, health="healthy", cpu_percent=12.345, error_rate=0.0)
    assert metrics_dict(up) == {"health": "healthy", "cpu_percent": 12.35, "error_rate": 0.0}


async def test_pipeline_detects_triages_plans_and_resolves(env):
    async def boom(*a, **k):
        raise AssertionError("agents must never read ground truth")

    env.adapter.get_active_chaos = boom
    inc = await detect(env, "database-service", "db_connection_timeout")
    st = await snapshot(env.factory, inc.id)
    assert st.incident.status == "resolved" and st.incident.resolved_at is not None
    assert set(st.execs) == {"orchestrator", "triage", "mitigation"}
    assert all(e.status == "succeeded" for e in st.execs.values())
    assert st.execs["triage"].used_fallback and st.execs["mitigation"].used_fallback
    assert st.execs["triage"].output["fallback_reason"] == "llm_disabled"
    assert st.execs["triage"].output["result"]["category"] == "db_connection_timeout"
    assert st.actions == ["collect_diagnostics", "retry_db_connection"]  # least disruptive fix; no restart
    assert st.plans[0].status == "completed" and st.plans[0].execution_id == st.execs["mitigation"].id
    assert st.execs["orchestrator"].output["outcome"] == "completed"


async def test_disruptive_plan_pauses_for_approval_then_resolves(env, client, make_user):
    op = await make_user("operator")
    inc = await detect(env, "order-service", "high_cpu")
    st = await snapshot(env.factory, inc.id)
    assert st.incident.status == "awaiting_approval" and st.actions == ["collect_diagnostics"]
    assert st.execs["orchestrator"].status == "succeeded"

    pending = (await client.get("/api/remediation/approvals?status=pending", headers=op.headers)).json()
    assert len(pending) == 1 and pending[0]["action"] == "restart_simulated_service"
    r = await client.post(f"/api/remediation/approve/{pending[0]['id']}", headers=op.headers)
    assert r.status_code == 200
    await env.runner.drain()
    st = await snapshot(env.factory, inc.id)
    assert st.incident.status == "resolved" and st.actions[-1] == "restart_simulated_service"


async def test_llm_output_is_used_when_grounded(factory):
    env = build(factory, AIGateway(FakeClient(triage(), proposal("retry_db_connection"))))
    inc = await detect(env, "database-service", "db_connection_timeout")
    st = await snapshot(factory, inc.id)
    for name in ("triage", "mitigation"):
        assert not st.execs[name].used_fallback and st.execs[name].model == "fake-model"
        assert st.execs[name].output["fallback_reason"] is None
    assert st.actions == ["retry_db_connection"] and st.incident.status == "resolved"


async def test_ungrounded_triage_falls_back_but_mitigation_keeps_llm(factory):
    env = build(factory, AIGateway(FakeClient(triage(evidence_ids=("L999",)), proposal("retry_db_connection"))))
    inc = await detect(env, "database-service", "db_connection_timeout")
    st = await snapshot(factory, inc.id)
    assert st.execs["triage"].used_fallback
    assert st.execs["triage"].output["fallback_reason"].startswith("failed_validation")
    assert not st.execs["mitigation"].used_fallback


async def test_unsafe_llm_step_is_rejected_but_floor_keeps_a_safe_path(factory, client, make_user):
    admin = await make_user("admin")
    env = build(factory, AIGateway(FakeClient(triage(), proposal("restart_container"))))  # service is up
    inc = await detect(env, "database-service", "db_connection_timeout")
    st = await snapshot(factory, inc.id)
    steps = [s["action"] for s in st.plans[0].steps]
    assert steps == ["restart_simulated_service"]            # restart_container was refused; the floor step remains
    assert st.incident.status == "awaiting_approval" and st.actions == []   # nothing ran without approval
    audit = (await client.get("/api/audit?entity_type=incident&limit=200", headers=admin.headers)).json()
    assert "remediation.plan_created" in {a["action"] for a in audit["items"]}
    created = next(a for a in audit["items"] if a["action"] == "remediation.plan_created")
    assert any(r["action"] == "restart_container" for r in created["details"]["rejections"])


async def test_failure_escalates_and_marks_executions_failed(env):
    async def broken(plan_id):
        raise RuntimeError("runner exploded")

    env.runner.advance = broken
    inc = await detect(env, "database-service", "db_connection_timeout")
    st = await snapshot(env.factory, inc.id)
    assert st.incident.status == "escalated"
    assert st.execs["orchestrator"].status == "failed" and "runner exploded" in st.execs["orchestrator"].error
    assert st.execs["mitigation"].status == "succeeded"


async def test_duplicate_triggers_start_exactly_one_investigation(env):
    inc_id = await make_incident(env.factory)
    await asyncio.gather(env.orch.on_incident(inc_id), env.orch.on_incident(inc_id))
    st = await snapshot(env.factory, inc_id)
    assert st.exec_count == 3  # orchestrator + triage + mitigation, once


async def test_auto_mode_can_be_disabled(env):
    env.orch.auto = False
    inc_id = await make_incident(env.factory)
    await env.orch.on_incident(inc_id)
    st = await snapshot(env.factory, inc_id)
    assert st.exec_count == 0 and st.incident.status == "open"


async def test_manual_investigation_api(env, client, make_user):
    op, viewer = await make_user("operator"), await make_user("viewer")
    sid = next(s["id"] for s in (await client.get("/api/services", headers=op.headers)).json()
               if s["name"] == "order-service")
    inc = (await client.post("/api/incidents", headers=op.headers,
                             json={"title": "Manual check", "service_id": sid, "severity": "low",
                                   "category": "high_latency"})).json()
    url = f"/api/ai/investigate/{inc['public_id']}"
    assert (await client.post(url)).status_code == 401
    assert (await client.post(url, headers=viewer.headers)).status_code == 403
    assert (await client.post("/api/ai/investigate/INC-9999", headers=op.headers)).status_code == 404

    r = await client.post(url, headers=op.headers)
    assert r.status_code == 202 and r.json()["status"] == "investigating"
    await env.orch.drain()
    # high_latency has only read-only steps, so nothing can fix it: the incident goes to a human.
    assert (await client.get(f"/api/incidents/{inc['id']}", headers=op.headers)).json()["status"] == "escalated"
    execs = (await client.get(f"/api/incidents/{inc['id']}/executions", headers=op.headers)).json()
    assert {e["agent_name"] for e in execs} == {"orchestrator", "triage", "mitigation"}
    triage_exec = next(e for e in execs if e["agent_name"] == "triage")
    assert any(m["role"] == "user" for m in triage_exec["messages"])
    orch_exec = next(e for e in execs if e["agent_name"] == "orchestrator")
    assert {"collect_evidence", "create_plan", "run_plan"} <= {m["tool_name"] for m in orch_exec["messages"] if m["tool_name"]}

    await client.patch(f"/api/incidents/{inc['id']}", json={"status": "resolved"}, headers=op.headers)
    assert (await client.post(url, headers=op.headers)).status_code == 409  # resolved incidents are not re-investigated


async def test_agents_activity_and_model_status_endpoints(env, client, make_user):
    viewer = await make_user("viewer")
    await detect(env, "database-service", "db_connection_timeout")

    agents = {a["name"]: a for a in (await client.get("/api/ai/agents", headers=viewer.headers)).json()}
    assert set(agents) == {"orchestrator", "triage", "mitigation"}
    assert agents["triage"]["total_runs"] == 1 and agents["triage"]["fallback_runs"] == 1
    assert agents["triage"]["status"] == "idle" and agents["orchestrator"]["last_status"] == "succeeded"

    items = (await client.get("/api/ai/activity", headers=viewer.headers)).json()
    assert [i["agent"] for i in items] == ["mitigation", "triage", "orchestrator"]
    assert items[0]["service"] == "database-service" and items[1]["summary"]

    status = (await client.get("/api/ai/models/status", headers=viewer.headers)).json()
    assert status["fallback_active"] is True and status["llm_enabled"] is False and status["provider"] == "fallback"
    assert (await client.get("/api/ai/agents")).status_code == 401


async def test_reject_then_replan(env, client, make_user):
    op = await make_user("operator")
    inc = await detect(env, "order-service", "high_cpu")
    pending = (await client.get("/api/remediation/approvals?status=pending", headers=op.headers)).json()
    await client.post(f"/api/remediation/reject/{pending[0]['id']}", json={"reason": "not now"}, headers=op.headers)
    await env.runner.drain()
    assert (await snapshot(env.factory, inc.id)).incident.status == "escalated"

    url = f"/api/remediation/plan/{inc.public_id}"
    assert (await client.post(url, headers=(await make_user("viewer")).headers)).status_code == 403
    assert (await client.post(url, headers=op.headers)).status_code == 202
    await env.orch.drain()
    st = await snapshot(env.factory, inc.id)
    assert len(st.plans) == 2 and st.incident.status == "awaiting_approval"
    assert len((await client.get("/api/remediation/approvals?status=pending", headers=op.headers)).json()) == 1

    # No triage report yet: a plan cannot be requested; unknown incidents are 404.
    fresh = await make_incident(env.factory)
    assert (await client.post(f"/api/remediation/plan/{fresh}", headers=op.headers)).status_code == 409
    assert (await client.post("/api/remediation/plan/INC-9999", headers=op.headers)).status_code == 404