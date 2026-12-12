import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api import ws as ws_module
from app.core.events import ConnectionHub
from app.database.session import get_session
from app.main import app


class _Socket:
    def __init__(self, fail=False):
        self.fail = fail
        self.messages = []

    async def send_text(self, text):
        if self.fail:
            raise RuntimeError("connection closed")
        self.messages.append(text)


async def test_hub_broadcast_envelope():
    hub = ConnectionHub()
    a, b = _Socket(), _Socket()
    hub.connect(a)
    hub.connect(b)
    await hub.broadcast("incident.created", {"id": 1})
    for sock in (a, b):
        msg = json.loads(sock.messages[0])
        assert msg["type"] == "incident.created" and msg["data"] == {"id": 1} and "ts" in msg


async def test_hub_drops_dead_connections_without_raising():
    hub = ConnectionHub()
    good, dead = _Socket(), _Socket(fail=True)
    hub.connect(good)
    hub.connect(dead)
    await hub.broadcast("agent.status", {})
    assert hub.count == 1 and len(good.messages) == 1
    await hub.broadcast("agent.status", {})
    assert len(good.messages) == 2


async def test_hub_broadcast_with_no_connections_is_a_noop():
    await ConnectionHub().broadcast("x", {})


# ---------- endpoint tests (sync TestClient) ----------

@pytest.fixture
def ws_client(factory):
    async def _override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = _override
    yield TestClient(app)  # not used as a context manager, so the lifespan/seed does not run
    app.dependency_overrides.clear()


@pytest.fixture
async def viewer(make_user):
    return await make_user("viewer")


def test_valid_token_authenticates_and_pings(ws_client, viewer):
    with ws_client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "token": viewer.token})
        ok = ws.receive_json()
        assert ok["type"] == "auth.ok" and ok["data"]["role"] == "viewer"
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def _expect_close(ws_client, first_message=None, send_raw=None):
    with pytest.raises(WebSocketDisconnect) as exc:
        with ws_client.websocket_connect("/ws") as ws:
            if first_message is not None:
                ws.send_json(first_message)
            if send_raw is not None:
                ws.send_text(send_raw)
            ws.receive_json()
    return exc.value.code


def test_bad_token_is_rejected(ws_client):
    assert _expect_close(ws_client, {"type": "auth", "token": "garbage"}) == 4401


def test_wrong_message_type_is_rejected(ws_client, viewer):
    assert _expect_close(ws_client, {"type": "hello", "token": viewer.token}) == 4401


def test_malformed_first_message_is_rejected(ws_client):
    assert _expect_close(ws_client, send_raw="not json") == 4401


def test_missing_token_field_is_rejected(ws_client):
    assert _expect_close(ws_client, {"type": "auth"}) == 4401


def test_silence_times_out(ws_client, monkeypatch):
    monkeypatch.setattr(ws_module, "AUTH_TIMEOUT_SECONDS", 0.3)
    assert _expect_close(ws_client) == 4401


def test_token_in_query_string_is_not_accepted(ws_client, viewer):
    # The token must come in the first message; a query-string token alone authenticates nothing.
    assert _expect_close(ws_client_with_query(ws_client, viewer.token)) == 4401


def ws_client_with_query(client, token):
    class _Wrapper:
        def websocket_connect(self, path):
            return client.websocket_connect(f"{path}?token={token}")

    return _Wrapper()