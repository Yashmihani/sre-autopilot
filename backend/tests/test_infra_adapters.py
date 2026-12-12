import json

import httpx
import pytest

from app.infra.base import InfraError, UnknownServiceError
from app.infra.cloud_sim_adapter import MAX_CATCHUP_TICKS, CloudSimAdapter
from app.infra.docker_adapter import DockerAdapter


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


# ---------------- CloudSimAdapter ----------------

def make_cloud(seed=5):
    clock = Clock()
    return CloudSimAdapter(seed=seed, clock=clock), clock


async def test_cloud_all_services_healthy_at_start():
    adapter, clock = make_cloud()
    clock.t += 20
    for name in adapter.service_names():
        snap = await adapter.get_snapshot(name)
        assert snap.reachable and snap.health == "healthy" and snap.container_state == "running"


async def test_cloud_chaos_is_visible_in_symptoms_and_logs_not_names():
    adapter, clock = make_cloud()
    clock.t += 5
    await adapter.inject_chaos("order-service", "db_connection_timeout", 600)
    clock.t += 20
    snap = await adapter.get_snapshot("order-service")
    assert snap.health == "unhealthy" and snap.error_rate > 0.3
    logs = await adapter.get_logs("order-service", limit=500)
    assert any(l.level == "ERROR" for l in logs)
    assert "db_connection_timeout" not in " ".join(l.message for l in logs)
    truth = await adapter.get_active_chaos("order-service")
    assert truth["scenario"] == "db_connection_timeout"
    other = await adapter.get_snapshot("inventory-service")
    assert other.health == "healthy"  # faults are isolated per service


async def test_cloud_recovery_via_action():
    adapter, clock = make_cloud()
    clock.t += 5
    await adapter.inject_chaos("database-service", "db_connection_timeout", 600)
    clock.t += 15
    res = await adapter.execute_action("database-service", "retry_db_connection")
    assert res.ok and res.resolved is True
    assert (await adapter.get_snapshot("database-service")).health == "healthy"


async def test_cloud_crash_and_container_restart():
    adapter, clock = make_cloud()
    clock.t += 5
    await adapter.inject_chaos("shipment-service", "container_crash")
    clock.t += 10
    snap = await adapter.get_snapshot("shipment-service")
    assert not snap.reachable and snap.container_state == "exited"
    assert not (await adapter.execute_action("shipment-service", "restart_simulated_service")).ok
    assert (await adapter.execute_action("shipment-service", "restart_container")).ok
    clock.t += 10
    assert (await adapter.get_snapshot("shipment-service")).reachable


async def test_cloud_catchup_is_capped():
    adapter, clock = make_cloud()
    clock.t += 100_000  # host slept for a day
    await adapter.get_snapshot("order-service")
    sim_ticks = adapter._sims["order-service"].total_requests
    assert 0 < sim_ticks <= MAX_CATCHUP_TICKS * 20


async def test_cloud_unknown_service_and_bad_input():
    adapter, _ = make_cloud()
    with pytest.raises(UnknownServiceError):
        await adapter.get_snapshot("billing-service")
    with pytest.raises(ValueError):
        await adapter.inject_chaos("order-service", "nope")
    res = await adapter.execute_action("order-service", "rm_rf")
    assert not res.ok


# ---------------- DockerAdapter (HTTP mocked) ----------------

def make_docker(handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return DockerAdapter(
        host="127.0.0.1", base_port=9101, control_token="tok",
        executor_url="http://executor:8100", executor_secret="sec", client=client,
    )


async def test_docker_snapshot_uses_per_service_port():
    seen = {}

    def handler(request):
        seen["port"] = request.url.port
        return httpx.Response(200, json={
            "health": "degraded", "cpu_percent": 90.0, "memory_percent": 40.0,
            "error_rate": 0.05, "p95_ms": 900.0, "request_count": 120,
        })

    snap = await make_docker(handler).get_snapshot("inventory-service")
    assert seen["port"] == 9102
    assert snap.reachable and snap.health == "degraded" and snap.cpu_percent == 90.0


async def test_docker_unreachable_service_is_reported_unhealthy():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    snap = await make_docker(handler).get_snapshot("order-service")
    assert not snap.reachable and snap.health == "unhealthy" and snap.container_state == "unreachable"


async def test_docker_logs_parse_and_failures_return_empty():
    entry = {"id": 4, "ts": "2026-01-01T00:00:00+00:00", "level": "ERROR", "message": "boom", "service": "order-service"}
    ok = await make_docker(lambda r: httpx.Response(200, json=[entry])).get_logs("order-service")
    assert ok[0].id == 4 and ok[0].level == "ERROR"

    def broken(request):
        raise httpx.ReadTimeout("slow", request=request)

    assert await make_docker(broken).get_logs("order-service") == []


async def test_docker_chaos_sends_token_and_body():
    captured = {}

    def handler(request):
        captured["token"] = request.headers.get("x-control-token")
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True})

    await make_docker(handler).inject_chaos("order-service", "high_cpu", 60)
    assert captured["token"] == "tok"
    assert captured["body"] == {"scenario": "high_cpu", "duration_seconds": 60}

    with pytest.raises(InfraError):
        await make_docker(lambda r: httpx.Response(401, json={"detail": "no"})).inject_chaos("order-service", "high_cpu")


async def test_docker_actions_go_to_executor_not_docker():
    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["secret"] = request.headers.get("x-executor-secret")
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "message": "done", "data": {"resolved": True}})

    res = await make_docker(handler).execute_action("order-service", "restart_container", {"x": 1})
    assert captured["url"] == "http://executor:8100/v1/actions"
    assert captured["secret"] == "sec"
    assert captured["body"] == {"service": "order-service", "action": "restart_container", "params": {"x": 1}}
    assert res.ok and res.resolved is True


async def test_docker_executor_failures_become_failed_results():
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    assert not (await make_docker(down).execute_action("order-service", "restart_container")).ok
    denied = await make_docker(lambda r: httpx.Response(403, json={"error": "nope"})).execute_action(
        "order-service", "restart_container"
    )
    assert not denied.ok and "403" in denied.message


async def test_docker_unknown_service():
    adapter = make_docker(lambda r: httpx.Response(200, json={}))
    with pytest.raises(UnknownServiceError):
        await adapter.get_snapshot("billing-service")
    with pytest.raises(UnknownServiceError):
        await adapter.execute_action("billing-service", "restart_container")