import json
from types import SimpleNamespace

import pytest_asyncio

from app.api.routes.simulation import get_infra, get_monitor
from app.config import Settings
from app.infra.cloud_sim_adapter import CloudSimAdapter
from app.main import app
from app.monitoring.collector import MonitoringService
from app.core.events import hub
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


@pytest_asyncio.fixture
async def sim(factory):
    clock = Clock()
    adapter = CloudSimAdapter(seed=5, clock=clock)
    monitor = MonitoringService(adapter, factory, Settings(_env_file=None), cooldown_seconds=0)
    app.dependency_overrides[get_infra] = lambda: adapter
    app.dependency_overrides[get_monitor] = lambda: monitor
    return SimpleNamespace(clock=clock, adapter=adapter, monitor=monitor)


def trigger_body(**kw):
    return {"service": "order-service", "scenario": "high_cpu", **kw}


async def test_requires_auth_and_permission(client, sim, make_user):
    v = await make_user("viewer")
    calls = [
        ("GET", "/api/simulation/scenarios", None),
        ("POST", "/api/simulation/trigger", trigger_body()),
        ("POST", "/api/simulation/clear/order-service", None),
        ("POST", "/api/monitoring/tick", None),
    ]
    for method, path, body in calls:
        assert (await client.request(method, path, json=body)).status_code == 401
        assert (await client.request(method, path, json=body, headers=v.headers)).status_code == 403


async def test_scenario_catalogue(client, sim, make_user):
    op = await make_user("operator")
    items = (await client.get("/api/simulation/scenarios", headers=op.headers)).json()
    assert {i["id"] for i in items} == set(SCENARIOS) and len(items) == 8
    assert all("resolved_by" not in i for i in items)
    assert all(i["default_service"] in SERVICE_NAMES for i in items)


async def test_trigger_injects_audits_and_broadcasts_without_scenario(client, sim, make_user):
    op, admin = await make_user("operator"), await make_user("admin")
    fake = FakeSocket()
    hub.connect(fake)
    try:
        r = await client.post(
            "/api/simulation/trigger",
            json=trigger_body(service="order-service", scenario="db_connection_timeout", duration_seconds=120),
            headers=op.headers,
        )
    finally:
        hub.disconnect(fake)
    assert r.status_code == 200 and r.json()["service"] == "order-service"
    assert (await sim.adapter.get_active_chaos("order-service"))["scenario"] == "db_connection_timeout"

    audit = (await client.get("/api/audit?action=simulation.trigger", headers=admin.headers)).json()
    assert audit["total"] == 1 and audit["items"][0]["details"]["scenario"] == "db_connection_timeout"

    events = [m for m in map(json.loads, fake.messages) if m["type"] == "simulation.triggered"]
    assert len(events) == 1 and "scenario" not in events[0]["data"]


async def test_trigger_validation(client, sim, make_user):
    op = await make_user("operator")
    cases = [
        (trigger_body(service="billing-service"), 404),
        (trigger_body(scenario="nope"), 422),
        (trigger_body(duration_seconds=0), 422),
        (trigger_body(duration_seconds=99999), 422),
        (trigger_body(extra=1), 422),
    ]
    for body, status in cases:
        r = await client.post("/api/simulation/trigger", json=body, headers=op.headers)
        assert r.status_code == status, body


async def test_trigger_on_a_downed_service_conflicts(client, sim, make_user):
    op = await make_user("operator")
    await sim.adapter.inject_chaos("warehouse-service", "container_crash")
    sim.clock.t += 10
    await sim.adapter.get_snapshot("warehouse-service")  # advance time so the process dies
    r = await client.post("/api/simulation/trigger", json=trigger_body(service="warehouse-service"), headers=op.headers)
    assert r.status_code == 409


async def test_clear_stops_the_scenario(client, sim, make_user):
    op, admin = await make_user("operator"), await make_user("admin")
    await client.post("/api/simulation/trigger", json=trigger_body(), headers=op.headers)
    r = await client.post("/api/simulation/clear/order-service", headers=op.headers)
    assert r.status_code == 200 and r.json() == {"service": "order-service", "cleared": True}
    assert await sim.adapter.get_active_chaos("order-service") is None
    assert (await client.post("/api/simulation/clear/billing-service", headers=op.headers)).status_code == 404
    audit = (await client.get("/api/audit?action=simulation.clear", headers=admin.headers)).json()
    assert audit["total"] == 1


async def test_end_to_end_detection_through_the_api(client, sim, make_user):
    op = await make_user("operator")
    r = await client.post(
        "/api/simulation/trigger",
        json=trigger_body(service="order-service", scenario="db_connection_timeout", duration_seconds=600),
        headers=op.headers,
    )
    assert r.status_code == 200
    for _ in range(4):
        sim.clock.t += 10
        t = await client.post("/api/monitoring/tick", headers=op.headers)
        assert t.status_code == 200 and t.json()["sampled"] == 5

    page = (await client.get("/api/incidents", headers=op.headers)).json()
    assert page["total"] == 1
    inc = page["items"][0]
    assert inc["category"] == "db_connection_timeout" and inc["service"]["name"] == "order-service"

    services = {s["name"]: s["health"] for s in (await client.get("/api/services", headers=op.headers)).json()}
    assert services["order-service"] == "unhealthy" and services["inventory-service"] == "healthy"
    overview = (await client.get("/api/dashboard/overview", headers=op.headers)).json()
    assert overview["active_incidents"] == 1 and overview["health_overall"] == "unhealthy"