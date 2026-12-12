from sqlalchemy import update

from app.config import get_settings
from app.database.models import User
from app.database.seed import seed_admin

ALICE = {"email": "alice@example.com", "username": "alice", "password": "Sup3rSecret!"}


async def _login(client, email=ALICE["email"], password=ALICE["password"]):
    return await client.post("/api/auth/login", json={"email": email, "password": password})


async def test_register_creates_viewer_only(client):
    r = await client.post("/api/auth/register", json=ALICE)
    assert r.status_code == 201
    body = r.json()
    assert body["role"] == "viewer"
    assert "approve:remediation" not in body["permissions"]
    assert "password" not in r.text and "password_hash" not in r.text


async def test_register_cannot_choose_role(client):
    r = await client.post("/api/auth/register", json={**ALICE, "role": "admin"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


async def test_register_weak_password_rejected(client):
    r = await client.post("/api/auth/register", json={**ALICE, "password": "onlyletters"})
    assert r.status_code == 422


async def test_duplicate_email_and_username_conflict(client):
    assert (await client.post("/api/auth/register", json=ALICE)).status_code == 201
    dup_email = {**ALICE, "email": "ALICE@example.com", "username": "alice2"}
    assert (await client.post("/api/auth/register", json=dup_email)).status_code == 409
    dup_name = {**ALICE, "email": "other@example.com", "username": "ALICE"}
    assert (await client.post("/api/auth/register", json=dup_name)).status_code == 409


async def test_login_and_me(client):
    await client.post("/api/auth/register", json=ALICE)
    r = await _login(client)
    assert r.status_code == 200
    token = r.json()["access_token"]
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == ALICE["email"]


async def test_login_errors_are_generic(client):
    await client.post("/api/auth/register", json=ALICE)
    wrong_pw = await _login(client, password="Wrong1Password")
    no_user = await _login(client, email="nobody@example.com")
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json()["error"]["message"] == no_user.json()["error"]["message"]


async def test_me_requires_valid_token(client):
    assert (await client.get("/api/auth/me")).status_code == 401
    bad = await client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "unauthorized"


async def test_inactive_user_loses_access(client, factory):
    await client.post("/api/auth/register", json=ALICE)
    token = (await _login(client)).json()["access_token"]
    async with factory() as s:
        await s.execute(update(User).where(User.email == ALICE["email"]).values(is_active=False))
        await s.commit()
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 401
    assert (await _login(client)).status_code == 401


async def test_login_rate_limit(client):
    await client.post("/api/auth/register", json=ALICE)
    for _ in range(5):
        assert (await _login(client, password="Wrong1Password")).status_code == 401
    blocked = await _login(client)  # correct password, but the key is locked out
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


async def test_seeded_admin_has_all_permissions_and_seed_is_idempotent(client, factory):
    async with factory() as s:
        created = await seed_admin(s, email="root@example.com", username="root", password="Adm1nPassword!")
        await s.commit()
    assert created
    async with factory() as s:
        assert not await seed_admin(s, email="root@example.com", username="root", password="Adm1nPassword!")

    r = await _login(client, email="root@example.com", password="Adm1nPassword!")
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "admin"
    assert "manage:users" in r.json()["user"]["permissions"]


async def test_health_endpoint(client):
    r = await client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["infra_mode"] == get_settings().infra_mode