"""FastAPI application entry point."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import ws as ws_module
from app.api.routes import admin as admin_routes
from app.api.routes import auth as auth_routes
from app.api.routes import dashboard as dashboard_routes
from app.api.routes import incidents as incident_routes
from app.api.routes import services as service_routes
from app.config import get_settings
from app.core.logging import configure_logging
from app.database.seed import run_seed
from app.database.session import dispose_engine

logger = logging.getLogger(__name__)

_ERROR_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
    405: "method_not_allowed", 409: "conflict", 422: "validation_error",
    429: "rate_limited", 503: "unavailable",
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
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="SRE-Autopilot API",
        version="0.2.0",
        description="Autonomous AI-powered incident detection, RCA and remediation platform.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,  # bearer tokens, not cookies
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return _envelope(exc.status_code, message, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        details = [
            {
                "field": ".".join(str(p) for p in err["loc"] if p != "body"),
                "message": err["msg"],
            }
            for err in exc.errors()
        ]
        return _envelope(422, "Request validation failed", details)

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return _envelope(500, "Internal server error")

    @app.get("/api/health", tags=["system"])
    async def health() -> dict:
        s = get_settings()
        return {
            "status": "ok",
            "env": s.app_env,
            "infra_mode": s.infra_mode,
            "llm_provider": s.llm_provider,
            "demo_mode": s.demo_mode,
        }

    app.include_router(auth_routes.router)
    app.include_router(incident_routes.router)
    app.include_router(service_routes.router)
    app.include_router(dashboard_routes.router)
    app.include_router(admin_routes.router)
    app.include_router(ws_module.router)
    return app


app = create_app()