import docker.errors
import httpx
from fastapi.testclient import TestClient

from executor import docker_ops
from executor.allowlist import ALLOWED_ACTIONS, DOCKER_ACTIONS, SERVICE_ACTIONS
from executor.config import ExecutorSettings
from executor.main import create_app

SECRET = "test-secret-123456"
H = {"X-Executor-Secret": SECRET}
LABEL = ("sre-autopilot.managed", "true")


class FakeContainer:
    def __init__(self, name, labels, status="running"):
        self.name, self.labels, self.status = name, labels, status
        self.restarts = 0

    def restart(self, timeout=10):
        self.restarts += 1

    def reload(self):
        pass


class FakeClient:
    def __init__(self, containers):
        self._c = containers
        self.containers = self

    def get(self, name):
        if name not in self._c:
            raise docker.errors.NotFound("no such container")
        return self._c[name]

    def ping(self):
        return True


def build(containers=None, handler=None):
    containers = containers if containers is not None else {
        "sre-order-service": FakeContainer("sre-order-service", {"sre-autopilot.managed": "true"}),
    }
    cfg = ExecutorSettings(_env_file=None, executor_shared_secret=SECRET, sim_control_token="tok-12345678")
    ops = docker_ops.DockerOps(lambda: FakeClient(containers), LABEL)
    http = httpx.Client(transport=httpx.MockTransport(handler or (lambda r: httpx.Response(200, json={"ok": True}))))
    return TestClient(create_app(cfg, ops, http)), containers


def post(client, service="order-service", action="restart_container", headers=H, **extra):
    return client.post("/v1/actions", json={"service": service, "action": action, **extra}, headers=headers)


def test_allowlist_shape():
    assert DOCKER_ACTIONS == {"restart_container"}  # restart is the ONLY docker operation
    assert len(SERVICE_ACTIONS) == 5 and ALLOWED_ACTIONS == DOCKER_ACTIONS | SERVICE_ACTIONS


def test_secret_required():
    client, containers = build()
    assert client.post("/v1/actions", json={"service": "order-service", "action": "restart_container"}).status_code == 401
    assert post(client, headers={"X-Executor-Secret": "wrong"}).status_code == 401
    assert containers["sre-order-service"].restarts == 0


def test_unknown_service_and_action_are_denied():
    client, containers = build()
    assert post(client, service="billing-service").status_code == 403
    assert post(client, service="../etc/passwd").status_code == 403
    for bad in ("exec", "rm_rf", "docker_stop", "RESTART_CONTAINER", "restart_container; id"):
        assert post(client, action=bad).status_code == 403, bad
    assert containers["sre-order-service"].restarts == 0


def test_params_and_extra_fields_rejected():
    client, containers = build()
    assert post(client, params={"container": "sre-postgres"}).status_code == 400
    assert post(client, container="sre-postgres").status_code == 422
    assert containers["sre-order-service"].restarts == 0


def test_restart_happy_path():
    client, containers = build()
    r = post(client)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] and body["data"]["container"] == "sre-order-service" and body["data"]["resolved"] is None
    assert containers["sre-order-service"].restarts == 1


def test_container_without_label_is_refused():
    client, containers = build({"sre-order-service": FakeContainer("sre-order-service", {})})
    assert post(client).status_code == 403
    assert containers["sre-order-service"].restarts == 0
    wrong = {"sre-order-service": FakeContainer("sre-order-service", {"sre-autopilot.managed": "false"})}
    client, containers = build(wrong)
    assert post(client).status_code == 403 and containers["sre-order-service"].restarts == 0


def test_missing_container_and_not_running_after_restart():
    client, _ = build({})
    assert post(client).status_code == 404
    dead = {"sre-order-service": FakeContainer("sre-order-service", {"sre-autopilot.managed": "true"}, status="exited")}
    client, _ = build(dead)
    assert post(client).status_code == 502


def test_service_actions_forwarded_with_token_to_right_port():
    seen = {}

    def handler(request):
        seen["url"], seen["token"] = str(request.url), request.headers.get("x-control-token")
        return httpx.Response(200, json={"ok": True, "message": "done", "data": {"resolved": True}})

    client, _ = build(handler=handler)
    r = post(client, service="warehouse-service", action="retry_db_connection")
    assert r.status_code == 200 and r.json()["data"]["resolved"] is True
    assert seen["url"] == "http://127.0.0.1:9103/actions/retry_db_connection"
    assert seen["token"] == "tok-12345678"


def test_service_failures_become_502():
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    client, _ = build(handler=down)
    assert post(client, action="collect_diagnostics").status_code == 502
    client, _ = build(handler=lambda r: httpx.Response(500, json={}))
    assert post(client, action="collect_diagnostics").status_code == 502


def test_one_action_at_a_time_per_service():
    client, containers = build()
    lock = client.app.state.locks["order-service"]
    lock.acquire()
    try:
        assert post(client).status_code == 409
    finally:
        lock.release()
    assert post(client).status_code == 200


def test_health_reports_docker_state():
    client, _ = build()
    assert client.get("/health").json() == {"status": "ok", "docker": True}