import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select, update

from app.config import Settings
from app.core.events import hub
from app.database.models import AuditLog, Incident, IncidentLog, Service, SystemMetric
from app.infra.cloud_sim_adapter import CloudSimAdapter
from app.monitoring.collector import MonitoringService
from app.simulation.model import SCENARIOS, SERVICE_NAMES


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class FakeSocket:
    def __init__(self):
        self.messages = []

    async def send_text(self, text):
        self.messages.append(text)


def build_env(factory, cooldown=0):
    clock = Clock()
    adapter = CloudSimAdapter(seed=5, clock=clock)
    monitor = MonitoringService(adapter, factory, Settings(_env_file=None), cooldown_seconds=cooldown)
    return SimpleNamespace(clock=clock, adapter=adapter, monitor=monitor, factory=factory)


@pytest_asyncio.fixture
async def env(factory):
    return build_env(factory)


async def ticks(env, n, step=10):
    results = []
    for _ in range(n):
        env.clock.t += step
        results.append(await env.monitor.tick())
    return results


async def all_incidents(factory):
    async with factory() as s:
        return list((await s.scalars(select(Incident).order_by(Incident.id))).all())


async def test_healthy_ticks_store_metrics_and_open_nothing(env, client, make_user):
    results = await ticks(env, 3)
    assert all(r.sampled == 5 and not r.incidents_created for r in results)
    async with env.factory() as s:
        assert await s.scalar(select(func.count()).select_from(SystemMetric)) == 15
    v = await make_user("viewer")
    services = (await client.get("/api/services", headers=v.headers)).json()
    assert {x["health"] for x in services} == {"healthy"}


@pytest.mark.parametrize("scenario", sorted(s for s in SCENARIOS if s != "container_crash"))
async def test_scenarios_are_detected_and_classified(env, scenario):
    await env.adapter.inject_chaos("order-service", scenario, 900)
    results = await ticks(env, 8)
    found = await all_incidents(env.factory)
    assert len(found) == 1  # later detections are suppressed by the one-active-incident rule
    inc = found[0]
    assert inc.category == scenario and inc.service.name == "order-service" and inc.status == "open"
    assert inc.public_id == f"INC-{inc.id:04d}" and inc.fingerprint == f"order-service:{scenario}"
    assert inc.source == "simulation"
    assert sum(r.suppressed for r in results) >= 1


async def test_crash_is_detected_via_unreachable_polling(env):
    await env.adapter.inject_chaos("shipment-service", "container_crash")
    await ticks(env, 3)
    found = await all_incidents(env.factory)
    assert [(i.service.name, i.category, i.severity) for i in found] == [
        ("shipment-service", "container_crash", "critical")
    ]
    async with env.factory() as s:
        logs = (await s.scalars(select(IncidentLog))).all()
    assert any("Health polling failed" in entry.message for entry in logs)


async def test_incident_captures_evidence_logs_and_audit(env):
    await env.adapter.inject_chaos("database-service", "db_connection_timeout", 900)
    await ticks(env, 4)
    async with env.factory() as s:
        inc = await s.scalar(select(Incident))
        logs = list((await s.scalars(select(IncidentLog).where(IncidentLog.incident_id == inc.id))).all())
        audit = await s.scalar(select(AuditLog).where(AuditLog.action == "incident.detected"))
    assert logs and any(entry.level == "ERROR" for entry in logs) and len(logs) <= 60
    assert all(entry.service_id == inc.service_id for entry in logs)
    assert audit.actor_type == "system" and audit.entity_id == str(inc.id)
    assert audit.details["category"] == "db_connection_timeout" and audit.details["rule_based"] is True


async def test_cooldown_suppresses_reopen_after_resolution(factory):
    env = build_env(factory, cooldown=300)
    await env.adapter.inject_chaos("order-service", "high_cpu", 900)
    await ticks(env, 3)
    assert len(await all_incidents(factory)) == 1
    async with factory() as s:
        await s.execute(update(Incident).values(status="resolved", resolved_at=datetime.now(timezone.utc)))
        await s.commit()
    await ticks(env, 6)
    assert len(await all_incidents(factory)) == 1


async def test_new_incident_after_resolution_without_cooldown(env):
    await env.adapter.inject_chaos("order-service", "high_cpu", 900)
    await ticks(env, 3)
    async with env.factory() as s:
        await s.execute(update(Incident).values(status="resolved", resolved_at=datetime.now(timezone.utc)))
        await s.commit()
    await ticks(env, 6)
    assert len(await all_incidents(env.factory)) == 2


async def test_listeners_are_notified_with_incident_id(env):
    seen = []

    async def listener(incident_id):
        seen.append(incident_id)

    env.monitor.incident_listeners.append(listener)
    await env.adapter.inject_chaos("order-service", "high_cpu", 900)
    await ticks(env, 3)
    await env.monitor.drain()
    assert seen == [(await all_incidents(env.factory))[0].id]


async def test_failing_listener_does_not_break_detection(env):
    async def broken(incident_id):
        raise RuntimeError("boom")

    env.monitor.incident_listeners.append(broken)
    await env.adapter.inject_chaos("order-service", "high_cpu", 900)
    await ticks(env, 3)
    await env.monitor.drain()
    assert len(await all_incidents(env.factory)) == 1


async def test_events_are_broadcast(env):
    fake = FakeSocket()
    hub.connect(fake)
    try:
        await env.adapter.inject_chaos("order-service", "high_cpu", 900)
        await ticks(env, 3)
    finally:
        hub.disconnect(fake)
    msgs = [json.loads(m) for m in fake.messages]
    types = [m["type"] for m in msgs]
    assert types.count("metrics.tick") == 3 and "incident.created" in types
    tick_msg = next(m for m in msgs if m["type"] == "metrics.tick")
    assert {s["service"] for s in tick_msg["data"]["services"]} == set(SERVICE_NAMES)


async def test_incident_source_reflects_simulation_marker(env):
    env.adapter.simulated = False  # behave like a real (non-simulated) adapter
    await env.adapter.inject_chaos("order-service", "high_cpu", 900)
    await env.adapter.inject_chaos("inventory-service", "high_cpu", 900)
    env.monitor.note_simulation("inventory-service")
    await ticks(env, 3)
    by_service = {i.service.name: i.source for i in await all_incidents(env.factory)}
    assert by_service == {"order-service": "monitor", "inventory-service": "simulation"}


async def test_old_metrics_are_pruned(env):
    await ticks(env, 1)
    async with env.factory() as s:
        sid = await s.scalar(select(Service.id).limit(1))
        s.add(SystemMetric(service_id=sid, ts=datetime.now(timezone.utc) - timedelta(hours=48), health="healthy"))
        await s.commit()
    assert await env.monitor.prune_metrics() == 1
    async with env.factory() as s:
        assert await s.scalar(select(func.count()).select_from(SystemMetric)) == 5