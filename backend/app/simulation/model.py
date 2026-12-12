"""Simulation core for one logistics service (stdlib only).

Shared by the simulated-service container (simulated-services/service.py) and the
in-process CloudSimAdapter, so both modes behave identically.

Design rule: nothing here ever writes the scenario name into logs or snapshots.
Agents must infer causes from symptoms; ground truth is exposed only via
describe_chaos(), which only authenticated control paths and evaluation use.
"""

from __future__ import annotations

import random
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

SERVICE_NAMES = (
    "order-service",
    "inventory-service",
    "warehouse-service",
    "database-service",
    "shipment-service",
)

ACTIONS = frozenset(
    {
        "collect_diagnostics",
        "trigger_health_check",
        "clear_test_cache",
        "retry_db_connection",
        "restart_simulated_service",
        "restart_container",
    }
)

BASE_LATENCY_MS = 80.0
BASE_ERROR_RATE = 0.01
BASE_CPU = 18.0
BASE_MEM = 35.0
WINDOW_SECONDS = 15
LOG_BUFFER = 500
MAX_LEAK = 62.0
CRASH_GRACE_SECONDS = 3.0

_ENDPOINTS = {
    "order-service": ("/orders", "/orders/{id}", "/orders/{id}/status"),
    "inventory-service": ("/stock", "/stock/{sku}", "/stock/sync"),
    "warehouse-service": ("/receipts", "/putaway", "/bins/{id}"),
    "database-service": ("/query", "/replication/status", "/pool"),
    "shipment-service": ("/shipments", "/shipments/{id}", "/carriers/rates"),
}

_RESTARTS = frozenset({"restart_simulated_service", "restart_container"})


@dataclass(frozen=True)
class Scenario:
    id: str
    category: str
    description: str
    error_rate: float          # added to the base error probability
    latency_ms: float          # added to mean latency
    cpu: float                 # added to CPU %
    leak_per_tick: float       # memory growth per second
    resolved_by: frozenset
    error_logs: tuple
    warn_logs: tuple = ()


SCENARIOS: dict[str, Scenario] = {
    s.id: s
    for s in (
        Scenario(
            "db_connection_timeout", "database", "Database connection timeouts",
            error_rate=0.60, latency_ms=1800, cpu=5, leak_per_tick=0,
            resolved_by=frozenset({"retry_db_connection"}) | _RESTARTS,
            error_logs=(
                "Database connection timeout after {ms}ms (host=db-primary, pool=exhausted)",
                "Connection pool exhausted: 20/20 connections in use, 14 waiters queued",
                "Query failed: could not connect to server: Connection timed out",
            ),
            warn_logs=("Retrying database connection (attempt 3/3)",),
        ),
        Scenario(
            "high_cpu", "resource", "Sustained high CPU utilisation",
            error_rate=0.05, latency_ms=900, cpu=72, leak_per_tick=0,
            resolved_by=_RESTARTS,
            error_logs=(
                "Slow request: handler exceeded {ms}ms budget",
                "Request rejected: worker queue depth 240 exceeds limit 200",
            ),
            warn_logs=("CPU saturation: worker threads busy at {pct}%",),
        ),
        Scenario(
            "memory_exhaustion", "resource", "Memory leak leading to exhaustion",
            error_rate=0.0, latency_ms=250, cpu=6, leak_per_tick=3.0,
            resolved_by=frozenset({"clear_test_cache"}) | _RESTARTS,
            error_logs=(
                "MemoryError: unable to allocate buffer (heap {pct}% used)",
                "GC overhead limit exceeded: pause {ms}ms",
            ),
            warn_logs=("Heap usage at {pct}%, cache entries growing without eviction",),
        ),
        Scenario(
            "api_timeout", "network", "Upstream API timeouts",
            error_rate=0.45, latency_ms=3500, cpu=3, leak_per_tick=0,
            resolved_by=_RESTARTS,
            error_logs=(
                "Upstream request timed out after 3000ms (GET /stock)",
                "504 Gateway Timeout from upstream dependency",
            ),
            warn_logs=("Circuit breaker half-open for upstream dependency",),
        ),
        Scenario(
            "failed_shipment_processing", "application", "Shipment processing failures",
            error_rate=0.50, latency_ms=300, cpu=4, leak_per_tick=0,
            resolved_by=_RESTARTS,
            error_logs=(
                "ShipmentProcessingError: carrier API returned 502 for {shipment}",
                "Failed to process shipment manifest {shipment}: ASN validation error",
            ),
            warn_logs=("Shipment {shipment} moved to dead-letter queue",),
        ),
        Scenario(
            "inventory_sync_failure", "data", "Inventory synchronisation failures",
            error_rate=0.40, latency_ms=400, cpu=4, leak_per_tick=0,
            resolved_by=frozenset({"clear_test_cache"}) | _RESTARTS,
            error_logs=(
                "Inventory sync failed: version conflict on {sku}",
                "Sync job aborted: stale snapshot received from warehouse feed",
            ),
            warn_logs=("Sync lag increasing: {ms}ms behind source of truth",),
        ),
        Scenario(
            "repeated_exceptions", "application", "Repeated unhandled application exceptions",
            error_rate=0.35, latency_ms=150, cpu=4, leak_per_tick=0,
            resolved_by=_RESTARTS,
            error_logs=(
                "Unhandled exception in request handler: KeyError: 'order_id'",
                "NullReferenceError in mapper while serialising {order}",
            ),
        ),
        Scenario(
            "container_crash", "runtime", "Process crash (container exits)",
            error_rate=0.90, latency_ms=0, cpu=0, leak_per_tick=0,
            resolved_by=frozenset({"restart_container"}),
            error_logs=(
                "Worker process exited unexpectedly (signal 11)",
                "FATAL: unrecoverable error in event loop, shutting down",
            ),
        ),
    )
}


@dataclass
class ActiveChaos:
    scenario_id: str
    started_at: float
    expires_at: float


@dataclass
class ActionResult:
    ok: bool
    resolved: bool
    message: str
    data: dict = field(default_factory=dict)


def classify_health(cpu: float, memory: float, error_rate: float, p95_ms: float) -> str:
    if error_rate >= 0.4 or cpu >= 95 or memory >= 95:
        return "unhealthy"
    if error_rate >= 0.1 or cpu >= 85 or memory >= 90 or p95_ms >= 1500:
        return "degraded"
    return "healthy"


class ServiceSimulator:
    def __init__(self, name: str, rng: random.Random | None = None, clock=time.time) -> None:
        if name not in SERVICE_NAMES:
            raise ValueError(f"Unknown service: {name}")
        self.name = name
        self._rng = rng or random.Random()
        self._clock = clock
        self._chaos: ActiveChaos | None = None
        self._exit_at: float | None = None
        self.crashed = False
        self._leak = 0.0
        self._cpu = BASE_CPU
        self._mem = BASE_MEM
        self._window: deque = deque()  # (ts, latencies, errors)
        self._logs: deque = deque(maxlen=LOG_BUFFER)
        self._next_id = 1
        self.total_requests = 0
        self.total_errors = 0
        self._log("INFO", f"{name} started", self._clock())

    # ---------------- logging ----------------
    def _log(self, level: str, message: str, now: float) -> None:
        self._logs.append(
            {
                "id": self._next_id,
                "ts": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
                "level": level,
                "message": message,
                "service": self.name,
            }
        )
        self._next_id += 1

    def _fmt(self, template: str) -> str:
        r = self._rng
        return template.format(
            sku=f"SKU-{r.randint(1000, 9999)}",
            shipment=f"SHP-{r.randint(10000, 99999)}",
            order=f"ORD-{r.randint(10000, 99999)}",
            ms=r.randint(2000, 30000),
            pct=r.randint(92, 99),
        )

    def logs(self, since_id: int = 0, limit: int = 200) -> list[dict]:
        """Entries with id > since_id, oldest first, at most `limit`."""
        return [e for e in self._logs if e["id"] > since_id][:limit]

    def recent_logs(self, n: int = 20) -> list[dict]:
        return list(self._logs)[-n:]

    # ---------------- simulation ----------------
    def _scenario(self) -> Scenario | None:
        return SCENARIOS[self._chaos.scenario_id] if self._chaos else None

    def tick(self, now: float | None = None) -> None:
        now = self._clock() if now is None else now
        if self._chaos and now >= self._chaos.expires_at:
            self._chaos = None
            self._log("INFO", "Abnormal condition subsided", now)
        if self.crashed:
            return

        sc = self._scenario()
        r = self._rng

        if sc and sc.leak_per_tick:
            self._leak = min(self._leak + sc.leak_per_tick, MAX_LEAK)
        else:
            self._leak = max(0.0, self._leak - 4.0)
        self._mem = min(99.0, BASE_MEM + r.uniform(-2, 2) + self._leak)

        cpu = BASE_CPU + r.uniform(-4, 6) + (sc.cpu if sc else 0.0)
        if self._mem > 90:
            cpu += 12
        self._cpu = max(0.0, min(100.0, cpu))

        err_p = BASE_ERROR_RATE + (sc.error_rate if sc else 0.0) + (0.3 if self._mem > 90 else 0.0)
        err_p = min(1.0, err_p)
        mean = BASE_LATENCY_MS + (sc.latency_ms if sc else 0.0)
        n = r.randint(8, 20)
        lats, errs = [], 0
        for _ in range(n):
            if r.random() < err_p:
                errs += 1
            lats.append(max(5.0, r.gauss(mean, mean * 0.2)))
        self._window.append((now, lats, errs))
        while self._window and now - self._window[0][0] >= WINDOW_SECONDS:
            self._window.popleft()
        self.total_requests += n
        self.total_errors += errs

        if errs:
            pool = sc.error_logs if sc else ("Request failed: transient upstream error, retrying",)
            for _ in range(min(errs, 3)):
                self._log("ERROR" if sc else "WARN", self._fmt(r.choice(pool)), now)
            if sc and sc.warn_logs and r.random() < 0.5:
                self._log("WARN", self._fmt(r.choice(sc.warn_logs)), now)
        elif r.random() < 0.25:
            endpoint = r.choice(_ENDPOINTS[self.name])
            self._log("INFO", f"GET {endpoint} 200 {int(lats[0])}ms", now)

        if self._exit_at is not None and now >= self._exit_at:
            self.crashed = True
            self._log("FATAL", "Container process terminated unexpectedly (exit code 137)", now)

    def snapshot(self, now: float | None = None) -> dict:
        """Symptoms only. Never includes the injected scenario."""
        n = sum(len(w[1]) for w in self._window)
        errs = sum(w[2] for w in self._window)
        lats = sorted(x for w in self._window for x in w[1])
        p95 = lats[min(len(lats) - 1, int(0.95 * len(lats)))] if lats else 0.0
        error_rate = errs / n if n else 0.0
        return {
            "service": self.name,
            "health": classify_health(self._cpu, self._mem, error_rate, p95),
            "cpu_percent": round(self._cpu, 1),
            "memory_percent": round(self._mem, 1),
            "error_rate": round(error_rate, 4),
            "p95_ms": round(p95, 1),
            "request_count": n,
            "total_requests": self.total_requests,
            "total_errors": self.total_errors,
        }

    # ---------------- chaos control ----------------
    def inject(self, scenario_id: str, duration_seconds: int = 300, now: float | None = None) -> None:
        if scenario_id not in SCENARIOS:
            raise ValueError(f"Unknown scenario: {scenario_id}")
        if not 1 <= duration_seconds <= 3600:
            raise ValueError("duration_seconds must be between 1 and 3600")
        if self.crashed:
            raise ValueError("Service is down; restart the container first")
        now = self._clock() if now is None else now
        crash = scenario_id == "container_crash"
        self._chaos = ActiveChaos(
            scenario_id, now, float("inf") if crash else now + duration_seconds
        )
        self._exit_at = now + CRASH_GRACE_SECONDS if crash else None

    def clear(self) -> None:
        self._chaos = None
        self._exit_at = None

    def describe_chaos(self) -> dict | None:
        """GROUND TRUTH: for control paths and evaluation only, never for agents."""
        if not self._chaos:
            return None
        sc = SCENARIOS[self._chaos.scenario_id]
        return {
            "scenario": sc.id,
            "category": sc.category,
            "started_at": self._chaos.started_at,
            "expires_at": None if self._chaos.expires_at == float("inf") else self._chaos.expires_at,
        }

    # ---------------- actions ----------------
    def _reset_state(self, now: float) -> None:
        self._leak = 0.0
        self._cpu, self._mem = BASE_CPU, BASE_MEM
        self._window.clear()  # fresh metrics after recovery
        self._chaos = None
        self._exit_at = None

    def apply_action(self, action: str, now: float | None = None) -> ActionResult:
        if action not in ACTIONS:
            raise ValueError(f"Unknown action: {action}")
        now = self._clock() if now is None else now

        if action == "restart_container":
            resolved = self._chaos is not None or self.crashed
            self.crashed = False
            self._reset_state(now)
            self._log("INFO", f"{self.name} started", now)
            return ActionResult(True, resolved, "Container restarted")

        if self.crashed:
            return ActionResult(False, False, "Service process is down; a container restart is required")

        if action == "collect_diagnostics":
            return ActionResult(
                True, False, "Diagnostics collected",
                {"snapshot": self.snapshot(now), "recent_logs": self.recent_logs(20)},
            )
        if action == "trigger_health_check":
            snap = self.snapshot(now)
            return ActionResult(True, False, f"Health check result: {snap['health']}", {"snapshot": snap})

        sc = self._scenario()
        if sc is None:
            return ActionResult(True, False, "No abnormal condition; nothing to do")
        if action in sc.resolved_by:
            self._reset_state(now)
            self._log("INFO", f"Recovery action applied: {action}", now)
            return ActionResult(True, True, f"{action} resolved the condition")
        return ActionResult(True, False, f"{action} had no effect on the current condition")