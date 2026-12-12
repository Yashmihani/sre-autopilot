"""Admin routes: user management and audit log."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import load_user, require_permission
from app.core.audit import write_audit
from app.database.models import AuditLog, Role, User
from app.database.models.enums import ActorType
from app.database.session import get_session
from app.schemas.monitoring import ActiveChange, AdminUserOut, AuditOut, AuditPage, RoleChange

router = APIRouter(tags=["admin"])


def _admin_out(user: User) -> AdminUserOut:
    out = AdminUserOut.from_user(user)
    out.last_login_at = user.last_login_at
    return out


async def _target(session: AsyncSession, admin: User, user_id: int) -> User:
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot change your own role or active status")
    target = await load_user(session, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    return target


@router.get("/api/admin/users", response_model=list[AdminUserOut])
async def list_users(
    _: User = Depends(require_permission("manage:users")),
    session: AsyncSession = Depends(get_session),
) -> list[AdminUserOut]:
    users = (await session.scalars(select(User).order_by(User.id))).all()
    return [_admin_out(u) for u in users]


@router.patch("/api/admin/users/{user_id}/role", response_model=AdminUserOut)
async def change_role(
    user_id: int,
    body: RoleChange,
    admin: User = Depends(require_permission("manage:users")),
    session: AsyncSession = Depends(get_session),
) -> AdminUserOut:
    target = await _target(session, admin, user_id)
    role = await session.scalar(select(Role).where(Role.name == body.role))
    if role is None:
        raise HTTPException(status_code=503, detail="Roles are not initialised")
    old = target.role.name
    if old != role.name:
        target.role = role
        await write_audit(
            session,
            actor_type=ActorType.USER,
            actor_id=str(admin.id),
            action="user.role_change",
            entity_type="user",
            entity_id=str(target.id),
            details={"from": old, "to": role.name},
        )
        await session.commit()
    return _admin_out(await load_user(session, target.id))


@router.patch("/api/admin/users/{user_id}/active", response_model=AdminUserOut)
async def set_active(
    user_id: int,
    body: ActiveChange,
    admin: User = Depends(require_permission("manage:users")),
    session: AsyncSession = Depends(get_session),
) -> AdminUserOut:
    target = await _target(session, admin, user_id)
    if target.is_active != body.is_active:
        target.is_active = body.is_active
        await write_audit(
            session,
            actor_type=ActorType.USER,
            actor_id=str(admin.id),
            action="user.activate" if body.is_active else "user.deactivate",
            entity_type="user",
            entity_id=str(target.id),
        )
        await session.commit()
    return _admin_out(await load_user(session, target.id))


@router.get("/api/audit", response_model=AuditPage)
async def audit_log(
    action: str | None = Query(default=None, max_length=64),
    entity_type: str | None = Query(default=None, max_length=48),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_permission("read:audit")),
    session: AsyncSession = Depends(get_session),
) -> AuditPage:
    conds = []
    if action:
        conds.append(AuditLog.action == action)
    if entity_type:
        conds.append(AuditLog.entity_type == entity_type)
    total = await session.scalar(select(func.count()).select_from(AuditLog).where(*conds))
    rows = (
        await session.scalars(
            select(AuditLog).where(*conds).order_by(AuditLog.id.desc()).limit(limit).offset(offset)
        )
    ).all()
    return AuditPage(
        items=[AuditOut.model_validate(r) for r in rows], total=total or 0, limit=limit, offset=offset
    )