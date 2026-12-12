import random

import pytest

from app.simulation.model import ACTIONS, SCENARIOS, SERVICE_NAMES, ServiceSimulator


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def build(name="order-service", seed=7):
    clock = Clock()
    return ServiceSimulator(name, rng=random.Random(seed), clock=clock), clock


def run(sim, clock, ticks):
    for _ in range(ticks):
        clock.t += 1
        sim.tick()


def test_baseline_is_healthy():
    sim, clock = build()
    run(sim, clock, 20)
    snap = sim.snapshot()
    assert snap["health"] == "healthy"
    assert snap["error_rate"] < 0.1 and snap["request_count"] > 0


@pytest.mark.parametrize("scenario", sorted(s for s in SCENARIOS if s != "container_crash"))
def test_each_scenario_degrades_service(scenario):
    sim, clock = build(seed=11)
    sim.inject(scenario, 600)
    run(sim, clock, 30)
    assert sim.snapshot()["health"] != "healthy", scenario


def test_memory_leak_grows_then_caps():
    sim, clock = build()
    sim.inject("memory_exhaustion", 600)
    run(sim, clock, 10)
    mid = sim.snapshot()["memory_percent"]
    run(sim, clock, 40)
    end = sim.snapshot()["memory_percent"]
    assert end > mid and end <= 99.0
    assert sim.snapshot()["health"] == "unhealthy"


def test_logs_and_snapshots_never_leak_scenario_names():
    for scenario in SCENARIOS:
        sim, clock = build(seed=3)
        sim.inject(scenario, 600)
        run(sim, clock, 30)
        text = " ".join(e["message"] for e in sim.logs(limit=500)).lower()
        assert scenario not in text
        assert "chaos" not in sim.snapshot() and "scenario" not in sim.snapshot()


def test_log_ids_increase_and_since_id_filters():
    sim, clock = build()
    sim.inject("api_timeout", 600)
    run(sim, clock, 10)
    ids = [e["id"] for e in sim.logs(limit=500)]
    assert ids == sorted(set(ids))
    cut = ids[len(ids) // 2]
    assert all(e["id"] > cut for e in sim.logs(since_id=cut, limit=500))
    assert len(sim.logs(limit=3)) == 3


def test_chaos_expires_and_service_recovers():
    sim, clock = build()
    sim.inject("db_connection_timeout", 5)
    run(sim, clock, 6)
    assert sim.describe_chaos() is None
    run(sim, clock, 20)
    assert sim.snapshot()["health"] == "healthy"


def test_right_action_resolves_immediately():
    sim, clock = build()
    sim.inject("db_connection_timeout", 600)
    run(sim, clock, 10)
    res = sim.apply_action("retry_db_connection")
    assert res.ok and res.resolved
    assert sim.describe_chaos() is None
    assert sim.snapshot()["health"] == "healthy"


def test_wrong_action_does_not_resolve():
    sim, clock = build()
    sim.inject("high_cpu", 600)
    run(sim, clock, 10)
    res = sim.apply_action("retry_db_connection")
    assert res.ok and not res.resolved
    assert sim.describe_chaos() is not None


def test_cache_clear_resolves_memory_exhaustion():
    sim, clock = build()
    sim.inject("memory_exhaustion", 600)
    run(sim, clock, 25)
    assert sim.apply_action("clear_test_cache").resolved
    assert sim.snapshot()["memory_percent"] < 50


def test_diagnostics_and_health_check_are_read_only():
    sim, clock = build()
    sim.inject("repeated_exceptions", 600)
    run(sim, clock, 8)
    diag = sim.apply_action("collect_diagnostics")
    assert diag.ok and not diag.resolved and diag.data["recent_logs"]
    assert sim.apply_action("trigger_health_check").ok
    assert sim.describe_chaos() is not None


def test_container_crash_requires_container_restart():
    sim, clock = build()
    sim.inject("container_crash")
    run(sim, clock, 2)
    assert not sim.crashed
    run(sim, clock, 4)
    assert sim.crashed
    assert any(e["level"] == "FATAL" for e in sim.logs(limit=500))

    blocked = sim.apply_action("restart_simulated_service")
    assert not blocked.ok and sim.crashed

    res = sim.apply_action("restart_container")
    assert res.ok and res.resolved and not sim.crashed
    run(sim, clock, 20)
    assert sim.snapshot()["health"] == "healthy"


def test_validation_errors():
    sim, _ = build()
    with pytest.raises(ValueError):
        sim.inject("no_such_scenario")
    with pytest.raises(ValueError):
        sim.inject("high_cpu", 0)
    with pytest.raises(ValueError):
        sim.inject("high_cpu", 99999)
    with pytest.raises(ValueError):
        sim.apply_action("rm_rf")
    with pytest.raises(ValueError):
        ServiceSimulator("billing-service")


def test_action_names_match_the_planned_safety_catalog():
    assert ACTIONS == {
        "collect_diagnostics", "trigger_health_check", "clear_test_cache",
        "retry_db_connection", "restart_simulated_service", "restart_container",
    }
    assert len(SERVICE_NAMES) == 5