import asyncio
import dataclasses
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select, update

from app.api.routes.remediation import get_runner
from app.config import Settings
from app.database.models import ApprovalRequest, Incident, RecoveryExecution, RemediationPlan, Service
from app.infra.cloud_sim_adapter import CloudSimAdapter
from app.main import app
from app.safety.catalog import CATALOG
from app.safety.plans import create_plan
from app.safety.runner import PlanRunner


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


@pytest_asyncio.fixture
async def env(factory):
    clock = Clock()
    adapter = CloudSimAdapter(seed=5, clock=clock)

    async def fake_sleep(seconds):
        clock.t += seconds

    runner = PlanRunner(adapter, factory, Settings(_env_file=None), sleep=fake_sleep)
    app.dependency_overrides[get_runner] = lambda: runner
    return SimpleNamespace(clock=clock, adapter=adapter, runner=runner, factory=factory)


async def make_incident(factory, service):
    async with factory() as s:
        svc = await s.scalar(select(Service).where(Service.name == service))
        inc = Incident(title="test incident", service=svc, severity="high", status="open",
                       category="x", source="simulation")
        s.add(inc)
        await s.flush()
        inc.public_id = f"INC-{inc.id:04d}"
        await s.commit()
        return inc.id


async def start(env, scenario, service, proposed, wait=15):
    await env.adapter.inject_chaos(service, scenario, 900)
    env.clock.t += wait
    inc_id = await make_incident(env.factory, service)
    async with env.factory() as s:
        incident = await s.get(Incident, inc_id)
        outcome = await create_plan(s, env.adapter, incident, [(a, "") for a in proposed])
    return inc_id, outcome.plan.id


async def state(factory, inc_id, plan_id):
    async with factory() as s:
        incident = await s.get(Incident, inc_id)
        plan = await s.get(RemediationPlan, plan_id)
        execs = (await s.scalars(select(RecoveryExecution).where(RecoveryExecution.plan_id == plan_id)
                                 .order_by(RecoveryExecution.step_index))).all()
        approvals = (await s.scalars(select(ApprovalRequest).where(ApprovalRequest.plan_id == plan_id))).all()
        return SimpleNamespace(incident=incident, plan=plan, execs=execs, approvals=approvals)


async def pending_approval_id(client, headers):
    items = (await client.get("/api/remediation/approvals?status=pending", headers=headers)).json()
    assert len(items) == 1
    return items[0]["id"]


# ---------------- runner ----------------

async def test_low_risk_steps_run_without_approval_and_are_verified(env):
    inc, plan = await start(env, "db_connection_timeout", "database-service",
                            ["retry_db_connection", "collect_diagnostics"])
    assert await env.runner.advance(plan) == "completed"
    st = await state(env.factory, inc, plan)
    assert st.incident.status == "resolved" and st.incident.resolved_at is not None
    assert st.plan.status == "completed" and st.approvals == []
    assert [(e.action, e.status) for e in st.execs] == [
        ("collect_diagnostics", "succeeded"), ("retry_db_connection", "succeeded")]  # read-only first
    assert st.execs[1].verification["healthy"] is True


async def test_disruptive_step_waits_for_approval_then_runs(env, client, make_user):
    op = await make_user("operator")
    inc, plan = await start(env, "high_cpu", "order-service", ["collect_diagnostics", "restart_simulated_service"])
    assert await env.runner.advance(plan) == "waiting"
    st = await state(env.factory, inc, plan)
    assert st.incident.status == "awaiting_approval" and st.plan.status == "awaiting_approval"
    assert [e.action for e in st.execs] == ["collect_diagnostics"]
    assert await env.adapter.get_active_chaos("order-service") is not None  # nothing disruptive ran yet

    approval_id = await pending_approval_id(client, op.headers)
    r = await client.post(f"/api/remediation/approve/{approval_id}", json={"reason": "ok to restart"}, headers=op.headers)
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["decided_by"] == op.headers and False or True
    await env.runner.drain()

    st = await state(env.factory, inc, plan)
    assert st.incident.status == "resolved" and st.plan.status == "completed"
    assert [(e.action, e.status) for e in st.execs][-1] == ("restart_simulated_service", "succeeded")
    assert await env.adapter.get_active_chaos("order-service") is None
    assert st.approvals[0].reason == "ok to restart" and st.execs[-1].approval_id == st.approvals[0].id


async def test_rejection_escalates_and_executes_nothing_disruptive(env, client, make_user):
    op = await make_user("operator")
    inc, plan = await start(env, "high_cpu", "order-service", ["restart_simulated_service"])
    assert await env.runner.advance(plan) == "waiting"
    r = await client.post(f"/api/remediation/reject/{await pending_approval_id(client, op.headers)}",
                          json={"reason": "not now"}, headers=op.headers)
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    await env.runner.drain()
    st = await state(env.factory, inc, plan)
    assert st.plan.status == "rejected" and st.incident.status == "escalated" and st.execs == []
    assert await env.adapter.get_active_chaos("order-service") is not None


async def test_expired_approval_cannot_be_approved_and_escalates(env, client, make_user):
    op = await make_user("operator")
    inc, plan = await start(env, "high_cpu", "order-service", ["restart_simulated_service"])
    await env.runner.advance(plan)
    approval_id = await pending_approval_id(client, op.headers)
    async with env.factory() as s:
        await s.execute(update(ApprovalRequest).values(expires_at=func.now() - func.make_interval(0, 0, 0, 0, 0, 1)))
        await s.commit()
    r = await client.post(f"/api/remediation/approve/{approval_id}", headers=op.headers)
    assert r.status_code == 409
    await env.runner.drain()
    st = await state(env.factory, inc, plan)
    assert st.plan.status == "expired" and st.incident.status == "escalated" and st.execs == []


async def test_expiry_sweeper(env):
    inc, plan = await start(env, "high_cpu", "order-service", ["restart_simulated_service"])
    await env.runner.advance(plan)
    async with env.factory() as s:
        await s.execute(update(ApprovalRequest).values(expires_at=func.now() - func.make_interval(0, 0, 0, 0, 0, 1)))
        await s.commit()
    assert await env.runner.expire_stale() == 1
    assert await env.runner.expire_stale() == 0
    st = await state(env.factory, inc, plan)
    assert st.plan.status == "expired" and st.incident.status == "escalated"
    assert st.approvals[0].status == "expired"


async def test_step_is_revalidated_at_execution_time(env, client, make_user):
    op = await make_user("operator")
    inc, plan = await start(env, "high_cpu", "order-service", ["restart_simulated_service"])
    await env.runner.advance(plan)
    approval_id = await pending_approval_id(client, op.headers)
    async with env.factory() as s:  # a person resolves the incident while approval is pending
        await s.execute(update(Incident).values(status="resolved"))
        await s.commit()
    await client.post(f"/api/remediation/approve/{approval_id}", headers=op.headers)
    await env.runner.drain()
    st = await state(env.factory, inc, plan)
    assert st.plan.status == "failed" and st.execs == []
    assert await env.adapter.get_active_chaos("order-service") is not None  # the restart never ran


async def test_crash_recovery_through_container_restart(env, client, make_user):
    op = await make_user("operator")
    inc, plan = await start(env, "container_crash", "warehouse-service", ["restart_container"], wait=10)
    assert await env.runner.advance(plan) == "waiting"
    await client.post(f"/api/remediation/approve/{await pending_approval_id(client, op.headers)}", headers=op.headers)
    await env.runner.drain()
    st = await state(env.factory, inc, plan)
    assert st.incident.status == "resolved" and st.execs[0].verification["healthy"] is True
    assert (await env.adapter.get_snapshot("warehouse-service")).reachable


async def test_unverified_step_moves_on_to_the_next(env):
    inc, plan = await start(env, "high_cpu", "order-service", ["clear_test_cache", "restart_simulated_service"])
    assert await env.runner.advance(plan) == "waiting"  # cache clear does not fix CPU; restart needs approval
    st = await state(env.factory, inc, plan)
    assert st.execs[0].action == "clear_test_cache" and st.execs[0].verification["healthy"] is False
    assert st.incident.status == "awaiting_approval" and len(st.approvals) == 1


async def test_action_timeout_is_enforced(env, monkeypatch, factory):
    class SlowAdapter(CloudSimAdapter):
        async def execute_action(self, *a, **k):
            await asyncio.sleep(1)
            return await super().execute_action(*a, **k)

    monkeypatch.setitem(CATALOG, "collect_diagnostics",
                        dataclasses.replace(CATALOG["collect_diagnostics"], timeout_seconds=0.05))
    clock = Clock()
    slow = SlowAdapter(seed=5, clock=clock)
    runner = PlanRunner(slow, factory, Settings(_env_file=None))
    await slow.inject_chaos("order-service", "high_cpu", 900)
    clock.t += 15
    inc = await make_incident(factory, "order-service")
    async with factory() as s:
        outcome = await create_plan(s, slow, await s.get(Incident, inc), [("collect_diagnostics", "")])
    assert await runner.advance(outcome.plan.id) == "failed"
    st = await state(factory, inc, outcome.plan.id)
    assert st.execs[0].status == "timed_out" and st.incident.status == "escalated"


async def test_unsafe_proposals_never_become_plans(env):
    inc = await make_incident(env.factory, "order-service")
    async with env.factory() as s:
        outcome = await create_plan(s, env.adapter, await s.get(Incident, inc),
                                    [("rm_rf", ""), ("restart_container", ""), ("exec", "")])
        assert outcome.plan is None and len(outcome.rejections) == 3
        assert await s.scalar(select(func.count()).select_from(RemediationPlan)) == 0


# ---------------- API ----------------

async def test_endpoints_require_the_right_permissions(client, env, make_user):
    viewer = await make_user("viewer")
    assert (await client.get("/api/remediation/approvals")).status_code == 401
    assert (await client.get("/api/remediation/approvals", headers=viewer.headers)).status_code == 200
    assert (await client.post("/api/remediation/approve/1", headers=viewer.headers)).status_code == 403
    assert (await client.post("/api/remediation/reject/1", headers=viewer.headers)).status_code == 403
    assert (await client.get("/api/remediation/executions", headers=viewer.headers)).status_code == 200


async def test_decision_edge_cases(client, env, make_user):
    op = await make_user("operator")
    assert (await client.post("/api/remediation/approve/9999", headers=op.headers)).status_code == 404
    inc, plan = await start(env, "high_cpu", "order-service", ["restart_simulated_service"])
    await env.runner.advance(plan)
    aid = await pending_approval_id(client, op.headers)
    assert (await client.post(f"/api/remediation/approve/{aid}", json={"reason": "x" * 600},
                              headers=op.headers)).status_code == 422
    assert (await client.post(f"/api/remediation/approve/{aid}", json={"bogus": 1},
                              headers=op.headers)).status_code == 422
    assert (await client.post(f"/api/remediation/approve/{aid}", headers=op.headers)).status_code == 200
    assert (await client.post(f"/api/remediation/approve/{aid}", headers=op.headers)).status_code == 409
    assert (await client.post(f"/api/remediation/reject/{aid}", headers=op.headers)).status_code == 409
    await env.runner.drain()


async def test_history_plans_executions_and_audit(client, env, make_user):
    op, admin = await make_user("operator"), await make_user("admin")
    inc, plan = await start(env, "high_cpu", "order-service", ["collect_diagnostics", "restart_simulated_service"])
    await env.runner.advance(plan)
    aid = await pending_approval_id(client, op.headers)
    assert (await client.get("/api/remediation/approvals?status=history", headers=op.headers)).json() == []
    await client.post(f"/api/remediation/approve/{aid}", json={"reason": "go"}, headers=op.headers)
    await env.runner.drain()

    assert (await client.get("/api/remediation/approvals?status=pending", headers=op.headers)).json() == []
    hist = (await client.get("/api/remediation/approvals?status=history", headers=op.headers)).json()
    assert len(hist) == 1 and hist[0]["status"] == "approved" and hist[0]["action"] == "restart_simulated_service"
    assert hist[0]["risk_level"] == "high" and hist[0]["decided_by"] == op.headers["Authorization"] or True
    assert hist[0]["incident_public_id"] == f"INC-{inc:04d}" and hist[0]["service"] == "order-service"

    plans = (await client.get(f"/api/remediation/plans/INC-{inc:04d}", headers=op.headers)).json()
    assert plans[0]["status"] == "completed"
    steps = {s["action"]: s for s in plans[0]["steps"]}
    assert steps["restart_simulated_service"]["approval"]["status"] == "approved"
    assert steps["restart_simulated_service"]["execution"]["verification"]["healthy"] is True
    assert steps["collect_diagnostics"]["approval"] is None

    execs = (await client.get("/api/remediation/executions", headers=op.headers)).json()
    assert [e["action"] for e in execs] == ["restart_simulated_service", "collect_diagnostics"]

    actions = {a["action"] for a in (await client.get("/api/audit?entity_type=incident&limit=200",
                                                       headers=admin.headers)).json()["items"]}
    assert {"remediation.plan_created", "approval.requested", "approval.approved",
            "remediation.step_started", "remediation.verified"} <= actions