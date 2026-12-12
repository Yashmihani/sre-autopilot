import pytest

from app.core.events import hub


async def _service_id(client, headers, name="order-service"):
    r = await client.get("/api/services", headers=headers)
    return next(s["id"] for s in r.json() if s["name"] == name)


async def _create(client, headers, service_id, **kw):
    body = {"title": "Database connection timeout", "service_id": service_id, **kw}
    return await client.post("/api/incidents", json=body, headers=headers)


async def test_auth_and_permissions(client, make_user):
    viewer = await make_user("viewer")
    sid = await _service_id(client, viewer.headers)
    assert (await client.get("/api/incidents")).status_code == 401
    assert (await _create(client, viewer.headers, sid)).status_code == 403
    assert (await client.get("/api/incidents", headers=viewer.headers)).status_code == 200


async def test_create_and_fetch_by_both_ids(client, make_user):
    op = await make_user("operator")
    sid = await _service_id(client, op.headers)
    r = await _create(client, op.headers, sid, severity="high", category="db_connection_timeout")
    assert r.status_code == 201
    inc = r.json()
    assert inc["public_id"] == f"INC-{inc['id']:04d}"
    assert inc["status"] == "open" and inc["source"] == "manual"
    assert inc["service"]["name"] == "order-service"

    by_id = await client.get(f"/api/incidents/{inc['id']}", headers=op.headers)
    by_public = await client.get(f"/api/incidents/{inc['public_id']}", headers=op.headers)
    assert by_id.json() == by_public.json()


async def test_not_found_cases(client, make_user):
    op = await make_user("operator")
    sid = await _service_id(client, op.headers)
    assert (await client.get("/api/incidents/99999", headers=op.headers)).status_code == 404
    assert (await client.get("/api/incidents/INC-9999", headers=op.headers)).status_code == 404
    assert (await client.get("/api/incidents/abc", headers=op.headers)).status_code == 404
    assert (await _create(client, op.headers, 99999)).status_code == 404
    assert sid


async def test_create_validation(client, make_user):
    op = await make_user("operator")
    sid = await _service_id(client, op.headers)
    assert (await _create(client, op.headers, sid, title="x")).status_code == 422
    assert (await _create(client, op.headers, sid, severity="apocalyptic")).status_code == 422
    assert (await _create(client, op.headers, sid, source="simulation")).status_code == 422  # extra field


async def test_list_filters_search_and_pagination(client, make_user):
    op = await make_user("operator")
    s1 = await _service_id(client, op.headers, "order-service")
    s2 = await _service_id(client, op.headers, "shipment-service")
    await _create(client, op.headers, s1, title="Order DB timeout", severity="high")
    await _create(client, op.headers, s1, title="Order CPU spike", severity="low")
    await _create(client, op.headers, s2, title="Shipment failure", severity="critical")

    everything = (await client.get("/api/incidents", headers=op.headers)).json()
    assert everything["total"] == 3
    assert everything["items"][0]["title"] == "Shipment failure"  # newest first

    high = (await client.get("/api/incidents?severity=high", headers=op.headers)).json()
    assert [i["title"] for i in high["items"]] == ["Order DB timeout"]

    by_service = (await client.get(f"/api/incidents?service_id={s2}", headers=op.headers)).json()
    assert by_service["total"] == 1

    found = (await client.get("/api/incidents?q=cpu", headers=op.headers)).json()
    assert found["total"] == 1

    wildcard = (await client.get("/api/incidents?q=%25", headers=op.headers)).json()
    assert wildcard["total"] == 0  # '%' is matched literally, not as a wildcard

    page = (await client.get("/api/incidents?limit=2&offset=2", headers=op.headers)).json()
    assert len(page["items"]) == 1 and page["total"] == 3

    assert (await client.get("/api/incidents?status=bogus", headers=op.headers)).status_code == 422
    assert (await client.get("/api/incidents?limit=1000", headers=op.headers)).status_code == 422


async def test_resolve_and_reopen_sets_resolved_at(client, make_user):
    op = await make_user("operator")
    sid = await _service_id(client, op.headers)
    inc = (await _create(client, op.headers, sid)).json()
    url = f"/api/incidents/{inc['id']}"

    resolved = (await client.patch(url, json={"status": "resolved"}, headers=op.headers)).json()
    assert resolved["status"] == "resolved" and resolved["resolved_at"] is not None

    reopened = (await client.patch(url, json={"status": "open"}, headers=op.headers)).json()
    assert reopened["resolved_at"] is None


async def test_patch_rules(client, make_user):
    op = await make_user("operator")
    viewer = await make_user("viewer")
    sid = await _service_id(client, op.headers)
    inc = (await _create(client, op.headers, sid)).json()
    url = f"/api/incidents/{inc['id']}"

    assert (await client.patch(url, json={"severity": "low"}, headers=viewer.headers)).status_code == 403
    assert (await client.patch(url, json={}, headers=op.headers)).status_code == 422
    assert (await client.patch(url, json={"title": None}, headers=op.headers)).status_code == 422
    forbidden = await client.patch(url, json={"status": "awaiting_approval"}, headers=op.headers)
    assert forbidden.status_code == 422
    ok = await client.patch(url, json={"severity": "low", "title": "Renamed incident"}, headers=op.headers)
    assert ok.json()["severity"] == "low" and ok.json()["title"] == "Renamed incident"


async def test_logs_executions_and_timeline(client, make_user):
    op = await make_user("operator")
    sid = await _service_id(client, op.headers)
    inc = (await _create(client, op.headers, sid)).json()
    base = f"/api/incidents/{inc['id']}"
    await client.patch(base, json={"status": "resolved"}, headers=op.headers)

    assert (await client.get(f"{base}/logs", headers=op.headers)).json() == []
    assert (await client.get(f"{base}/executions", headers=op.headers)).json() == []

    timeline = (await client.get(f"{base}/timeline", headers=op.headers)).json()
    kinds = [e["kind"] for e in timeline]
    titles = [e["title"] for e in timeline]
    assert kinds[0] == "detection" and kinds[-1] == "resolution"
    assert "incident.create" in titles and "incident.update" in titles


class _FakeSocket:
    def __init__(self):
        self.messages = []

    async def send_text(self, text):
        self.messages.append(text)


async def test_create_and_update_broadcast_events(client, make_user):
    import json

    op = await make_user("operator")
    sid = await _service_id(client, op.headers)
    fake = _FakeSocket()
    hub.connect(fake)
    try:
        inc = (await _create(client, op.headers, sid)).json()
        await client.patch(f"/api/incidents/{inc['id']}", json={"severity": "low"}, headers=op.headers)
    finally:
        hub.disconnect(fake)
    types = [json.loads(m)["type"] for m in fake.messages]
    assert types == ["incident.created", "incident.updated"]
    assert json.loads(fake.messages[0])["data"]["public_id"] == inc["public_id"]