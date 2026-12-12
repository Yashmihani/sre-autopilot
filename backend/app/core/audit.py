"""Audit trail helper. The caller commits, so the entry is atomic with the change."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AuditLog
from app.database.models.enums import ActorType


async def write_audit(
    session: AsyncSession,
    *,
    actor_type: ActorType,
    actor_id: str | None,
    action: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    details: dict | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_type=str(actor_type),
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details,
        )
    )