import pytest
from sqlalchemy import select

from app.config import Settings
from app.database.models import AuditLog, Incident
from app.infra.cloud_sim_adapter import CloudSimAdapter
from app.monitoring import collector as collector_mod
from app.monitoring.collector import MonitoringService


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def env(factory, monkeypatch):
    clock, mono = Clock(), Clock()
    adapter = CloudSimAdapter(seed=5, clock=clock)
    monkeypatch.setattr(collector_mod.time, "monotonic", mono)
    monitor = MonitoringService(adapter, factory, Settings(_env_file=None), cooldown_seconds=0)
    return clock, mono, adapter, monitor, factory


async def tick(env, step=10):
    clock, mono, _, monitor, _ = env
    clock.t += step
    mono.t += step
    return await monitor.tick()


async def incidents(factory):
    async with factory() as s:
        return list((await s.scalars(select(Incident))).all())


async def audits(factory, action):
    async with factory() as s:
        return list((await s.scalars(select(AuditLog).where(AuditLog.action == action))).all())


async def test_all_services_unreachable_is_not_five_crashes(env):
    clock, mono, adapter, monitor, factory = env
    await tick(env)

    async def down(name):
        from app.infra.base import unreachable_snapshot
        return unreachable_snapshot(name, "network down")

    adapter.get_snapshot = down
    results = [await tick(env) for _ in range(5)]
    assert all(r.skipped == "connectivity" for r in results)
    assert await incidents(factory) == []
    assert len(await audits(factory, "monitoring.connectivity_lost")) == 5


async def test_one_service_crash_is_still_detected(env):
    clock, mono, adapter, monitor, factory = env
    await tick(env)
    await adapter.inject_chaos("shipment-service", "container_crash")
    for _ in range(5):
        await tick(env)
    found = await incidents(factory)
    assert [(i.service.name, i.category) for i in found] == [("shipment-service", "container_crash")]


async def test_long_gap_skips_detection_and_resets_streaks(env):
    clock, mono, adapter, monitor, factory = env
    await adapter.inject_chaos("order-service", "high_cpu", 900)
    await tick(env)
    await tick(env)                       # two breaching samples: one short of firing
    skipped = await tick(env, step=600)   # laptop slept for 10 minutes
    assert skipped.skipped == "gap" and await incidents(factory) == []
    await tick(env)
    await tick(env)                       # streak restarted: still not enough
    assert await incidents(factory) == []
    await tick(env)
    assert len(await incidents(factory)) == 1


async def test_normal_cadence_is_never_skipped(env):
    results = [await tick(env) for _ in range(5)]
    assert all(r.skipped is None for r in results)