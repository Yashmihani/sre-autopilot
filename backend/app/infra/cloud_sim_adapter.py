"""Cloud mode: virtual services in memory, no Docker or network required."""

import random
import time

from app.infra.base import (
    ActionResult,
    InfrastructureAdapter,
    LogEntry,
    ServiceSnapshot,
    UnknownServiceError,
    log_from_dict,
    snapshot_from_dict,
    unreachable_snapshot,
)
from app.simulation.model import SERVICE_NAMES, ServiceSimulator

MAX_CATCHUP_TICKS = 60  # hosts such as Render sleep when idle; cap the catch-up work


class CloudSimAdapter(InfrastructureAdapter):
    mode = "cloud_sim"
    simulated = True

    def __init__(self, *, seed: int | None = None, clock=time.time) -> None:
        self._clock = clock
        self._sims = {
            name: ServiceSimulator(
                name,
                rng=random.Random(None if seed is None else f"{seed}:{name}"),
                clock=clock,
            )
            for name in SERVICE_NAMES
        }
        self._last = clock()

    def _advance(self) -> float:
        now = self._clock()
        if now - self._last > MAX_CATCHUP_TICKS:
            self._last = now - MAX_CATCHUP_TICKS
        steps = int(now - self._last)
        for i in range(1, steps + 1):
            t = self._last + i
            for sim in self._sims.values():
                sim.tick(now=t)
        if steps > 0:
            self._last += steps
        return now

    def _sim(self, name: str) -> ServiceSimulator:
        sim = self._sims.get(name)
        if sim is None:
            raise UnknownServiceError(f"Unknown service: {name}")
        return sim

    async def get_snapshot(self, name: str) -> ServiceSnapshot:
        sim = self._sim(name)
        now = self._advance()
        if sim.crashed:
            return unreachable_snapshot(name, "process exited", container_state="exited")
        return snapshot_from_dict(name, sim.snapshot(now))

    async def get_logs(self, name: str, since_id: int = 0, limit: int = 200) -> list[LogEntry]:
        sim = self._sim(name)
        self._advance()
        return [log_from_dict(d) for d in sim.logs(since_id, limit)]

    async def inject_chaos(self, name: str, scenario: str, duration_seconds: int = 300) -> None:
        sim = self._sim(name)
        now = self._advance()
        sim.inject(scenario, duration_seconds, now=now)

    async def clear_chaos(self, name: str) -> None:
        self._sim(name).clear()

    async def get_active_chaos(self, name: str) -> dict | None:
        return self._sim(name).describe_chaos()

    async def execute_action(self, name: str, action: str, params: dict | None = None) -> ActionResult:
        sim = self._sim(name)
        now = self._advance()
        try:
            res = sim.apply_action(action, now=now)
        except ValueError as exc:
            return ActionResult(False, None, str(exc))
        data = dict(res.data)
        data["resolved"] = res.resolved
        return ActionResult(res.ok, res.resolved, res.message, data)