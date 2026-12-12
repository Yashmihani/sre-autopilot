"""The only module that talks to Docker. Single operation: restart a labelled container."""

import threading

import docker.errors


class Refused(Exception):
    """The container exists but is not eligible (label or name mismatch)."""


class NotFound(Exception):
    """No such container."""


class Unavailable(Exception):
    """The Docker daemon cannot be reached."""


class ActionFailed(Exception):
    """Docker accepted the request but the result is not as required."""


class DockerOps:
    def __init__(self, client_factory, label: tuple[str, str]) -> None:
        self._factory = client_factory
        self._label = label
        self._client = None
        self._lock = threading.Lock()

    def _get_client(self):
        with self._lock:
            if self._client is None:
                try:
                    self._client = self._factory()
                except Exception as exc:
                    raise Unavailable(f"Docker unavailable: {exc.__class__.__name__}") from exc
            return self._client

    def ping(self) -> bool:
        try:
            return bool(self._get_client().ping())
        except Exception:
            return False

    def restart(self, container_name: str, timeout: int = 10) -> dict:
        client = self._get_client()
        key, value = self._label
        try:
            container = client.containers.get(container_name)
        except docker.errors.NotFound:
            raise NotFound(f"Container not found: {container_name}") from None
        except docker.errors.DockerException as exc:
            raise Unavailable(f"Docker error: {exc.__class__.__name__}") from exc

        # Re-verify on every call: the name must match exactly AND the managed label must be set.
        if container.name.lstrip("/") != container_name:
            raise Refused("Container name mismatch")
        if (container.labels or {}).get(key) != value:
            raise Refused("Container is not managed by SRE-Autopilot (missing label)")

        try:
            container.restart(timeout=timeout)
            container.reload()
        except docker.errors.DockerException as exc:
            raise ActionFailed(f"Restart failed: {exc.__class__.__name__}") from exc
        if container.status != "running":
            raise ActionFailed(f"Container is '{container.status}' after restart")
        return {"container": container_name, "status": container.status}