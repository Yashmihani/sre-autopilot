"""FastAPI application entry point."""

import asyncio
import logging
import time
from contextlib import asynccontextmanager, suppress

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.agents.factory import build_agents
from app.agents.orchestrator import Orchestrator
from app.ai.gateway import get_gateway
from app.api import ws as ws_module
from app.api.routes import admin as admin_routes
from app.api.routes import ai as ai_routes
from app.api.routes import auth as auth_routes
from app.api.routes import dashboard as dashboard_routes
from app.api.routes import incidents as incident_routes
from app.api.routes import remediation as remediation_routes
from app.api.routes import reports as report_routes
from app.api.routes import services as service_routes
from app.api.routes import simulation as simulation_routes
from app.config import get_settings
from app.core.logging import configure_logging
from app.database.seed import run_seed
from app.database.session import SessionLocal, dispose_engine
from app.infra.factory import get_adapter
from app.monitoring.collector import MonitoringService
from app.rca.service import ReportService
from app.safety.runner import PlanRunner
from app.api.routes import settings as settings_routes

logger = logging.getLogger(__name__)

_ERROR_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
    405: "method_not_allowed", 409: "conflict", 422: "validation_error",
    429: "rate_limited", 502: "bad_gateway", 503: "unavailable",
}


def _envelope(status: int, message: str, details=None, headers: dict | None = None) -> JSONResponse:
    body = {"error": {"code": _ERROR_CODES.get(status, "error"), "message": message, "details": details}}
    return JSONResponse(status_code=status, content=body, headers=headers)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    try:
        await run_seed(settings)
    except Exception:  # the API must still start so /api/health can report the problem
        logger.exception("Startup seed failed; is the database reachable and migrated?")

    adapter = get_adapter()
    gateway = get_gateway()
    monitor = MonitoringService(adapter, SessionLocal, settings)
    # A real container restart can take several seconds to become reachable: allow ~20 s to verify.
    runner = PlanRunner(adapter, SessionLocal, settings, monitor=monitor, verify_attempts=10)
    triage_agent, mitigation_agent = build_agents(gateway, settings.agent_engine)
    orchestrator = Orchestrator(adapter, SessionLocal, gateway, runner, auto=settings.monitor_enabled,
                                triage=triage_agent, mitigation=mitigation_agent)
    monitor.incident_listeners.append(orchestrator.on_incident)
    reports = ReportService(SessionLocal)
    app.state.monitor = monitor
    app.state.runner = runner
    app.state.gateway = gateway
    app.state.orchestrator = orchestrator
    app.state.reports = reports

    background = [
        asyncio.create_task(runner.run_expiry_loop(), name="approval-expiry"),
        asyncio.create_task(reports.run_loop(), name="report-sweeper"),
    ]
    if settings.monitor_enabled:
        background.append(asyncio.create_task(monitor.run_forever(), name="monitor-loop"))
    else:
        logger.info("Monitoring loop disabled (MONITOR_ENABLED=false)")

    yield

    for task in background:
        task.cancel()
    for task in background:
        with suppress(asyncio.CancelledError):
            await task
    await monitor.drain()
    await orchestrator.drain()
    await runner.drain()
    await gateway.close()
    await adapter.close()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="SRE-Autopilot API",
        version="0.6.0",
        description="Autonomous AI-powered incident detection, RCA and remediation platform.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,  # bearer tokens, not cookies
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition", "X-Total-Count"],
    )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return _envelope(exc.status_code, message, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(p) for p in err["loc"] if p != "body"), "message": err["msg"]}
            for err in exc.errors()
        ]
        return _envelope(422, "Request validation failed", details)

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return _envelope(500, "Internal server error")

    _executor_probe = {"at": 0.0, "ok": None}

    async def _executor_reachable() -> bool | None:
        s = get_settings()
        if s.infra_mode != "docker":
            return None  # cloud mode has no executor
        if time.monotonic() - _executor_probe["at"] < 5:  # cached: the endpoint is unauthenticated
            return _executor_probe["ok"]
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                r = await client.get(f"{s.executor_url.rstrip('/')}/health")
            ok = r.status_code == 200 and r.json().get("docker") is True
        except Exception:
            ok = False
        _executor_probe.update(at=time.monotonic(), ok=ok)
        return ok

    @app.get("/api/health", tags=["system"])
    async def health() -> dict:
        s = get_settings()
        return {
            "status": "ok",
            "env": s.app_env,
            "infra_mode": s.infra_mode,
            "llm_provider": s.llm_provider,
            "demo_mode": s.demo_mode,
            "monitor_enabled": s.monitor_enabled,
            "executor_reachable": await _executor_reachable(),
        }

    app.include_router(auth_routes.router)
    app.include_router(incident_routes.router)
    app.include_router(service_routes.router)
    app.include_router(dashboard_routes.router)
    app.include_router(admin_routes.router)
    app.include_router(simulation_routes.router)
    app.include_router(remediation_routes.router)
    app.include_router(ai_routes.router)
    app.include_router(report_routes.router)
    app.include_router(ws_module.router)
    app.include_router(settings_routes.router)
    return app


app = create_app()