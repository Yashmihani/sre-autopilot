async def test_viewer_and_operator_cannot_manage_users(client, make_user):
    for role in ("viewer", "operator"):
        u = await make_user(role)
        assert (await client.get("/api/admin/users", headers=u.headers)).status_code == 403
        assert (await client.get("/api/audit", headers=u.headers)).status_code == 403


async def test_admin_lists_users(client, make_user):
    admin = await make_user("admin")
    await make_user("viewer")
    users = (await client.get("/api/admin/users", headers=admin.headers)).json()
    assert len(users) == 2
    assert all("password" not in u and "password_hash" not in u for u in users)


async def test_role_change_takes_effect_immediately(client, make_user):
    admin = await make_user("admin")
    target = await make_user("viewer")
    sid = (await client.get("/api/services", headers=target.headers)).json()[0]["id"]
    body = {"title": "Needs operator", "service_id": sid}
    assert (await client.post("/api/incidents", json=body, headers=target.headers)).status_code == 403

    r = await client.patch(f"/api/admin/users/{target.id}/role", json={"role": "operator"}, headers=admin.headers)
    assert r.status_code == 200 and r.json()["role"] == "operator"

    # Same token, new permissions: authorisation is read from the DB per request.
    assert (await client.post("/api/incidents", json=body, headers=target.headers)).status_code == 201


async def test_role_change_validation_and_self_protection(client, make_user):
    admin = await make_user("admin")
    target = await make_user("viewer")
    url = f"/api/admin/users/{target.id}/role"
    assert (await client.patch(url, json={"role": "superuser"}, headers=admin.headers)).status_code == 422
    assert (await client.patch(url, json={"role": "admin", "extra": 1}, headers=admin.headers)).status_code == 422
    own = await client.patch(f"/api/admin/users/{admin.id}/role", json={"role": "viewer"}, headers=admin.headers)
    assert own.status_code == 400
    own_active = await client.patch(
        f"/api/admin/users/{admin.id}/active", json={"is_active": False}, headers=admin.headers
    )
    assert own_active.status_code == 400
    assert (await client.patch("/api/admin/users/99999/role", json={"role": "viewer"},
                               headers=admin.headers)).status_code == 404


async def test_deactivated_user_is_locked_out(client, make_user):
    admin = await make_user("admin")
    target = await make_user("operator")
    assert (await client.get("/api/auth/me", headers=target.headers)).status_code == 200

    r = await client.patch(f"/api/admin/users/{target.id}/active", json={"is_active": False}, headers=admin.headers)
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert (await client.get("/api/auth/me", headers=target.headers)).status_code == 401

    await client.patch(f"/api/admin/users/{target.id}/active", json={"is_active": True}, headers=admin.headers)
    assert (await client.get("/api/auth/me", headers=target.headers)).status_code == 200


async def test_audit_log_records_admin_actions_and_filters(client, make_user):
    admin = await make_user("admin")
    target = await make_user("viewer")
    await client.patch(f"/api/admin/users/{target.id}/role", json={"role": "operator"}, headers=admin.headers)

    page = (await client.get("/api/audit?action=user.role_change", headers=admin.headers)).json()
    assert page["total"] == 1
    entry = page["items"][0]
    assert entry["actor_id"] == str(admin.id)
    assert entry["details"] == {"from": "viewer", "to": "operator"}

    assert (await client.get("/api/audit?limit=500", headers=admin.headers)).status_code == 422