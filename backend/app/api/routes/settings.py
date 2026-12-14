"""Read-only runtime settings (no secrets) and the auto-investigate switch."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.config import get_settings
from app.core.audit import write_audit
from app.database.models import User
from app.database.models.enums import ActorType
from app.database.session import get_session

router = APIRouter(tags=["settings"])


class AutoInvestigate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def _orchestrator(request: Request):
    return getattr(request.app.state, "orchestrator", None)


@router.get("/api/settings")
async def read_settings(request: Request, _: User = Depends(require_permission("read:dashboard"))) -> dict:
    s = get_settings()
    orch = _orchestrator(request)
    return {
        "environment": {
            "app_env": s.app_env,
            "infra_mode": s.infra_mode,
            "simulated_infrastructure": s.infra_mode == "cloud_sim",
            "demo_mode": s.demo_mode,
        },
        "ai": {
            "provider": s.llm_provider,
            "model": s.ollama_model if s.llm_provider == "ollama" else None,
            "agent_engine": s.agent_engine,
            "timeout_seconds": s.llm_timeout_seconds,
            "context_tokens": s.llm_num_ctx,
            "auto_investigate": getattr(orch, "auto", None),
        },
        "monitoring": {
            "enabled": s.monitor_enabled,
            "interval_seconds": s.monitor_interval_seconds,
            "cpu_threshold": s.detection_cpu_threshold,
            "memory_threshold": s.detection_memory_threshold,
            "error_rate_threshold": s.detection_error_rate_threshold,
            "latency_p95_ms": s.detection_latency_p95_ms,
            "consecutive_samples": s.detection_consecutive_failures,
            "incident_cooldown_seconds": s.incident_cooldown_seconds,
            "metrics_retention_hours": s.metrics_retention_hours,
        },
        "safety": {
            "approval_ttl_minutes": s.approval_ttl_minutes,
            "action_timeout_seconds": s.action_timeout_seconds,
        },
    }


@router.put("/api/settings/auto-investigate")
async def set_auto_investigate(
    body: AutoInvestigate,
    request: Request,
    user: User = Depends(require_permission("manage:settings")),
    session: AsyncSession = Depends(get_session),
) -> dict:
    orch = _orchestrator(request)
    if orch is None:
        raise HTTPException(status_code=503, detail="Orchestrator is not available")
    old = orch.auto
    orch.auto = body.enabled
    await write_audit(
        session, actor_type=ActorType.USER, actor_id=str(user.id), action="settings.auto_investigate",
        entity_type="settings", entity_id="auto_investigate", details={"from": old, "to": body.enabled},
    )
    await session.commit()
    return {"auto_investigate": orch.auto, "persistent": False}