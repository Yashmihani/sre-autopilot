import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "simulated-services"), str(ROOT / "backend" / "app" / "simulation")]
os.environ["SERVICE_NAME"] = "order-service"
os.environ["SIM_CONTROL_TOKEN"] = "test-token-0123456789"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import service  # noqa: E402

AUTH = {"X-Control-Token": "test-token-0123456789"}


@pytest.fixture
def client():
    service.sim.apply_action("restart_container")  # fresh state for each test
    return TestClient(service.app)  # not a context manager: the background loop is not started


def tick(n=10):
    for _ in range(n):
        service.sim.tick(now=service.sim._clock() + 0)  # real clock; state changes are what matter


def test_public_endpoints(client):
    assert client.get("/health").status_code == 200
    assert client.get("/stats").json()["service"] == "order-service"
    assert isinstance(client.get("/logs?limit=5").json(), list)
    text = client.get("/metrics").text
    assert 'sre_sim_cpu_percent{service="order-service"}' in text and "# TYPE" in text


def test_control_endpoints_require_token(client):
    assert client.post("/chaos", json={"scenario": "high_cpu"}).status_code == 401
    assert client.post("/chaos", json={"scenario": "high_cpu"}, headers={"X-Control-Token": "wrong"}).status_code == 401
    assert client.get("/chaos").status_code == 401
    assert client.delete("/chaos").status_code == 401
    assert client.post("/actions/trigger_health_check").status_code == 401


def test_chaos_lifecycle_and_unhealthy_status_code(client):
    assert client.post("/chaos", json={"scenario": "db_connection_timeout", "duration_seconds": 120}, headers=AUTH).status_code == 200
    assert client.get("/chaos", headers=AUTH).json()["active"]["scenario"] == "db_connection_timeout"
    for _ in range(15):
        service.sim.tick()
    assert client.get("/health").status_code == 503
    assert "db_connection_timeout" not in client.get("/stats").text
    assert client.delete("/chaos", headers=AUTH).status_code == 200
    assert client.get("/chaos", headers=AUTH).json()["active"] is None


def test_validation(client):
    assert client.post("/chaos", json={"scenario": "nope"}, headers=AUTH).status_code == 400
    assert client.post("/chaos", json={"scenario": "high_cpu", "duration_seconds": 0}, headers=AUTH).status_code == 422
    assert client.post("/chaos", json={"scenario": "high_cpu", "extra": 1}, headers=AUTH).status_code == 422


def test_actions(client):
    client.post("/chaos", json={"scenario": "db_connection_timeout"}, headers=AUTH)
    ok = client.post("/actions/retry_db_connection", headers=AUTH).json()
    assert ok["ok"] and ok["data"]["resolved"] is True
    assert client.post("/actions/restart_container", headers=AUTH).status_code == 400
    assert client.post("/actions/format_disk", headers=AUTH).status_code == 404