"""Restricted Docker executor. Run from the project root:
    executor\\.venv\\Scripts\\python -m uvicorn executor.main:app --host 127.0.0.1 --port 8100
"""

import hmac
import json
import logging
import sys
import threading

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from executor import docker_ops
from executor.allowlist import (
    ALLOWED_ACTIONS,
    DOCKER_ACTIONS,
    SERVICE_NAMES,
    container_for,
    port_for,
)
from executor.config import ExecutorSettings

logger = logging.getLogger("executor")


def _configure_logging() -> None:
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False


def _audit(outcome: str, service: str, action: str, **extra) -> None:
    logger.info(json.dumps({"event": "executor.action", "outcome": outcome, "service": service[:64],
                            "action": action[:64], **extra}))


class ActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: str = Field(max_length=64)
    action: str = Field(max_length=64)
    params: dict = Field(default_factory=dict)


def _default_docker_factory():
    import docker  # imported lazily so the app can start (and report) when Docker is down

    return docker.from_env()


def create_app(
    settings: ExecutorSettings | None = None,
    ops: docker_ops.DockerOps | None = None,
    http_client: httpx.Client | None = None,
) -> FastAPI:
    _configure_logging()
    cfg = settings or ExecutorSettings()
    docker = ops or docker_ops.DockerOps(_default_docker_factory, cfg.managed_label)
    http = http_client or httpx.Client(timeout=cfg.action_timeout_seconds)
    locks = {name: threading.Lock() for name in SERVICE_NAMES}

    app = FastAPI(title="SRE-Autopilot restricted executor", docs_url=None, redoc_url=None)
    app.state.locks = locks

    def _check_secret(provided: str) -> None:
        if not hmac.compare_digest(provided.encode(), cfg.executor_shared_secret.encode()):
            raise HTTPException(status_code=401, detail="invalid executor secret")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "docker": docker.ping()}

    @app.post("/v1/actions")
    def run_action(req: ActionRequest, x_executor_secret: str = Header(default="")) -> dict:
        _check_secret(x_executor_secret)

        # --- independent validation (never trusts the caller) ---
        if req.service not in SERVICE_NAMES:
            _audit("denied_service", req.service, req.action)
            raise HTTPException(status_code=403, detail="service is not allowlisted")
        if req.action not in ALLOWED_ACTIONS:
            _audit("denied_action", req.service, req.action)
            raise HTTPException(status_code=403, detail="action is not allowlisted")
        if req.params:
            _audit("denied_params", req.service, req.action)
            raise HTTPException(status_code=400, detail="this action accepts no parameters")

        lock = locks[req.service]
        if not lock.acquire(blocking=False):
            _audit("busy", req.service, req.action)
            raise HTTPException(status_code=409, detail="another action is already running for this service")
        try:
            if req.action in DOCKER_ACTIONS:
                return _docker_action(req)
            return _service_action(req)
        finally:
            lock.release()

    def _docker_action(req: ActionRequest) -> dict:
        name = container_for(req.service)
        try:
            data = docker.restart(name, timeout=cfg.docker_restart_timeout_seconds)
        except docker_ops.Refused as exc:
            _audit("denied_label", req.service, req.action, container=name)
            raise HTTPException(status_code=403, detail=str(exc)) from None
        except docker_ops.NotFound as exc:
            _audit("not_found", req.service, req.action, container=name)
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except docker_ops.Unavailable as exc:
            _audit("docker_unavailable", req.service, req.action)
            raise HTTPException(status_code=503, detail=str(exc)) from None
        except docker_ops.ActionFailed as exc:
            _audit("failed", req.service, req.action, container=name)
            raise HTTPException(status_code=502, detail=str(exc)) from None
        _audit("ok", req.service, req.action, container=name)
        # Only verification can say whether the incident is resolved.
        return {"ok": True, "message": "Container restarted", "data": {**data, "resolved": None}}

    def _service_action(req: ActionRequest) -> dict:
        port = port_for(req.service, cfg.sim_base_port)
        url = f"http://{cfg.sim_host}:{port}/actions/{req.action}"  # action is allowlisted: safe in a path
        try:
            r = http.post(url, headers={"X-Control-Token": cfg.sim_control_token},
                          timeout=cfg.action_timeout_seconds)
        except httpx.HTTPError as exc:
            _audit("service_unreachable", req.service, req.action)
            raise HTTPException(status_code=502, detail=f"service unreachable: {exc.__class__.__name__}") from None
        if r.status_code != 200:
            _audit("service_rejected", req.service, req.action, status=r.status_code)
            raise HTTPException(status_code=502, detail=f"service rejected the action ({r.status_code})")
        try:
            body = r.json()
        except ValueError:
            raise HTTPException(status_code=502, detail="service returned an invalid response") from None
        _audit("ok", req.service, req.action)
        return {"ok": bool(body.get("ok")), "message": str(body.get("message", "")),
                "data": body.get("data") or {}}

    return app


app = create_app()