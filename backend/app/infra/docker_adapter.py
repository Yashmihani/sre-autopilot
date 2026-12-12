"""Local mode: reads simulated services over HTTP; actions go to the restricted executor.

The backend never touches the Docker socket or SDK.
"""

import httpx

from app.infra.base import (
    ActionResult,
    InfraError,
    InfrastructureAdapter,
    LogEntry,
    ServiceSnapshot,
    UnknownServiceError,
    log_from_dict,
    snapshot_from_dict,
    unreachable_snapshot,
)
from app.simulation.model import SERVICE_NAMES


class DockerAdapter(InfrastructureAdapter):
    mode = "docker"
    simulated = False

    def __init__(
        self,
        *,
        host: str,
        base_port: int,
        control_token: str,
        executor_url: str,
        executor_secret: str,
        timeout: float = 3.0,
        executor_timeout: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._host = host
        self._base_port = base_port
        self._token = control_token
        self._executor_url = executor_url.rstrip("/")
        self._executor_secret = executor_secret
        self._executor_timeout = executor_timeout
        self._client = client or httpx.AsyncClient(timeout=timeout)

    def _base(self, name: str) -> str:
        if name not in SERVICE_NAMES:
            raise UnknownServiceError(f"Unknown service: {name}")
        return f"http://{self._host}:{self._base_port + SERVICE_NAMES.index(name)}"

    def _control(self) -> dict:
        return {"X-Control-Token": self._token}

    async def get_snapshot(self, name: str) -> ServiceSnapshot:
        url = self._base(name)
        try:
            r = await self._client.get(f"{url}/stats")
            r.raise_for_status()
            return snapshot_from_dict(name, r.json())
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            return unreachable_snapshot(name, f"{exc.__class__.__name__}: {exc}"[:200])

    async def get_logs(self, name: str, since_id: int = 0, limit: int = 200) -> list[LogEntry]:
        url = self._base(name)
        try:
            r = await self._client.get(f"{url}/logs", params={"since_id": since_id, "limit": limit})
            r.raise_for_status()
            return [log_from_dict(d) for d in r.json()]
        except (httpx.HTTPError, ValueError, KeyError):
            return []

    async def inject_chaos(self, name: str, scenario: str, duration_seconds: int = 300) -> None:
        url = self._base(name)
        try:
            r = await self._client.post(
                f"{url}/chaos",
                json={"scenario": scenario, "duration_seconds": duration_seconds},
                headers=self._control(),
            )
        except httpx.HTTPError as exc:
            raise InfraError(f"{name} unreachable: {exc.__class__.__name__}") from exc
        if r.status_code != 200:
            raise InfraError(f"Chaos injection rejected ({r.status_code}): {r.text[:200]}")

    async def clear_chaos(self, name: str) -> None:
        url = self._base(name)
        try:
            r = await self._client.delete(f"{url}/chaos", headers=self._control())
        except httpx.HTTPError as exc:
            raise InfraError(f"{name} unreachable: {exc.__class__.__name__}") from exc
        if r.status_code != 200:
            raise InfraError(f"Clearing chaos rejected ({r.status_code})")

    async def get_active_chaos(self, name: str) -> dict | None:
        url = self._base(name)
        try:
            r = await self._client.get(f"{url}/chaos", headers=self._control())
            r.raise_for_status()
            return r.json().get("active")
        except (httpx.HTTPError, ValueError):
            return None

    async def execute_action(self, name: str, action: str, params: dict | None = None) -> ActionResult:
        if name not in SERVICE_NAMES:
            raise UnknownServiceError(f"Unknown service: {name}")
        try:
            r = await self._client.post(
                f"{self._executor_url}/v1/actions",
                json={"service": name, "action": action, "params": params or {}},
                headers={"X-Executor-Secret": self._executor_secret},
                timeout=self._executor_timeout,
            )
        except httpx.HTTPError as exc:
            return ActionResult(False, None, f"Executor unreachable: {exc.__class__.__name__}")
        if r.status_code != 200:
            return ActionResult(False, None, f"Executor rejected the action ({r.status_code}): {r.text[:200]}")
        try:
            d = r.json()
        except ValueError:
            return ActionResult(False, None, "Executor returned an invalid response")
        data = d.get("data") or {}
        return ActionResult(bool(d.get("ok")), data.get("resolved"), str(d.get("message", "")), data)

    async def close(self) -> None:
        await self._client.aclose()