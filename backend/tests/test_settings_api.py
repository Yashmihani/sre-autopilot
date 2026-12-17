from types import SimpleNamespace

import pytest

from app.main import app


@pytest.fixture
def orch():
    app.state.orchestrator = SimpleNamespace(auto=True)
    yield app.state.orchestrator
    del app.state.orchestrator


async def test_read_requires_auth_and_exposes_no_secrets(client, make_user, orch):
    assert (await client.get("/api/settings")).status_code == 401
    v = await make_user("viewer")
    r = await client.get("/api/settings", headers=v.headers)
    assert r.status_code == 200
    body = r.json()
    assert body["ai"]["auto_investigate"] is True and body["monitoring"]["interval_seconds"] > 0
    text = r.text.lower()
    for secret in ("secret", "password", "jwt", "database_url", "api_key", "access_token", "bearer"):
        assert secret not in text


async def test_only_admin_can_change_auto_investigate_and_it_is_audited(client, make_user, orch):
    op, admin = await make_user("operator"), await make_user("admin")
    body = {"enabled": False}
    assert (await client.put("/api/settings/auto-investigate", json=body, headers=op.headers)).status_code == 403
    assert (await client.put("/api/settings/auto-investigate", json={"enabled": "x"}, headers=admin.headers)).status_code == 422
    r = await client.put("/api/settings/auto-investigate", json=body, headers=admin.headers)
    assert r.status_code == 200 and r.json() == {"auto_investigate": False, "persistent": False}
    assert orch.auto is False
    audit = (await client.get("/api/audit?action=settings.auto_investigate", headers=admin.headers)).json()
    assert audit["total"] == 1 and audit["items"][0]["details"] == {"from": True, "to": False}


async def test_change_without_orchestrator_is_503(client, make_user):
    admin = await make_user("admin")
    r = await client.put("/api/settings/auto-investigate", json={"enabled": True}, headers=admin.headers)
    assert r.status_code == 503