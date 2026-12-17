"""Shared fixtures: an isolated test database, an HTTP client and user factories."""

import os

os.environ.setdefault("APP_ENV", "test")

from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import app.database.models  # noqa: F401
from app.config import get_settings
from app.core.ratelimit import login_limiter
from app.core.security import create_access_token
from app.database.base import Base
from app.database.models import Role, User
from app.database.seed import seed_rbac, seed_services
from app.database.session import get_session
from app.main import app


def _test_db_url():
    url = make_url(get_settings().database_url)
    return url.set(database=f"{url.database}_test")


@pytest.fixture(autouse=True)
def _reset_limiter():
    login_limiter.reset()
    yield
    login_limiter.reset()


@pytest_asyncio.fixture
async def engine():
    eng = create_async_engine(_test_db_url(), poolclass=NullPool)
    try:
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:
        await eng.dispose()
        pytest.fail(
            "Cannot use the test database. Create it once with:\n"
            '  docker exec sre-postgres psql -U sre -d postgres -c "CREATE DATABASE sre_autopilot_test"\n'
            f"Underlying error: {exc!r}"
        )
    yield eng
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await eng.dispose()


@pytest_asyncio.fixture
async def factory(engine):
    f = async_sessionmaker(engine, expire_on_commit=False)
    async with f() as session:
        await seed_rbac(session)
        await seed_services(session)
        await session.commit()
    return f


@pytest_asyncio.fixture
async def client(factory):
    async def _override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = _override
    transport = ASGITransport(app=app)  # lifespan is not run, so the dev DB is never seeded
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def make_user(factory):
    """Create a user with a role directly in the DB. Returns (id, headers, role)."""
    counter = 0

    async def _make(role: str = "viewer"):
        nonlocal counter
        counter += 1
        async with factory() as s:
            role_row = await s.scalar(select(Role).where(Role.name == role))
            user = User(
                email=f"{role}{counter}@example.com",
                username=f"{role}{counter}",
                password_hash="x",  # these users never log in with a password
                role=role_row,
            )
            s.add(user)
            await s.commit()
            uid = user.id
        token, _ = create_access_token(uid, role)
        return SimpleNamespace(id=uid, role=role, token=token, headers={"Authorization": f"Bearer {token}"})

    return _make