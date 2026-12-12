"""Infrastructure adapter interface and shared types."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.simulation.model import SERVICE_NAMES


class InfraError(RuntimeError):
    """Infrastructure operation failed."""


class UnknownServiceError(InfraError):
    pass


@dataclass(frozen=True)
class ServiceSnapshot:
    name: str
    reachable: bool
    health: str                 # healthy | degraded | unhealthy | unknown
    container_state: str        # running | exited | unreachable
    cpu_percent: float | None
    memory_percent: float | None
    error_rate: float | None
    p95_ms: float | None
    request_count: int | None
    ts: datetime
    error: str | None = None


@dataclass(frozen=True)
class LogEntry:
    id: int
    ts: datetime
    level: str
    message: str
    service: str


@dataclass(frozen=True)
class ActionResult:
    ok: bool                    # the action executed
    resolved: bool | None       # True/False if known, None if only verification can tell
    message: str
    data: dict = field(default_factory=dict)


def snapshot_from_dict(name: str, d: dict, container_state: str = "running") -> ServiceSnapshot:
    return ServiceSnapshot(
        name=name,
        reachable=True,
        health=d["health"],
        container_state=container_state,
        cpu_percent=d.get("cpu_percent"),
        memory_percent=d.get("memory_percent"),
        error_rate=d.get("error_rate"),
        p95_ms=d.get("p95_ms"),
        request_count=d.get("request_count"),
        ts=datetime.now(timezone.utc),
    )


def unreachable_snapshot(name: str, error: str, container_state: str = "unreachable") -> ServiceSnapshot:
    return ServiceSnapshot(
        name=name, reachable=False, health="unhealthy", container_state=container_state,
        cpu_percent=None, memory_percent=None, error_rate=None, p95_ms=None, request_count=None,
        ts=datetime.now(timezone.utc), error=error,
    )


def log_from_dict(d: dict) -> LogEntry:
    return LogEntry(
        id=int(d["id"]),
        ts=datetime.fromisoformat(d["ts"]),
        level=d["level"],
        message=d["message"],
        service=d["service"],
    )


class InfrastructureAdapter(ABC):
    mode: str
    simulated: bool

    def service_names(self) -> list[str]:
        return list(SERVICE_NAMES)

    @abstractmethod
    async def get_snapshot(self, name: str) -> ServiceSnapshot: ...

    @abstractmethod
    async def get_logs(self, name: str, since_id: int = 0, limit: int = 200) -> list[LogEntry]: ...

    @abstractmethod
    async def inject_chaos(self, name: str, scenario: str, duration_seconds: int = 300) -> None: ...

    @abstractmethod
    async def clear_chaos(self, name: str) -> None: ...

    @abstractmethod
    async def get_active_chaos(self, name: str) -> dict | None:
        """Ground truth. Evaluation and simulation only; never pass to agents."""

    @abstractmethod
    async def execute_action(self, name: str, action: str, params: dict | None = None) -> ActionResult:
        """Run a recovery action. Callers must have passed it through the safety layer first."""

    async def close(self) -> None:
        return None