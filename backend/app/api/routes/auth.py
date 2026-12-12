"""Authentication routes."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, load_user
from app.core.audit import write_audit
from app.core.ratelimit import login_limiter
from app.core.security import (
    create_access_token,
    dummy_hash,
    hash_password_async,
    verify_password_async,
)
from app.database.models import Role, User
from app.database.models.enums import ActorType
from app.database.session import get_session
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/register", response_model=UserOut, status_code=201)
async def register(
    body: RegisterRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> UserOut:
    email = body.email.lower()
    role = await session.scalar(select(Role).where(Role.name == "viewer"))
    if role is None:
        raise HTTPException(status_code=503, detail="Roles are not initialised yet; try again shortly")

    clash = await session.scalar(
        select(User.id).where(
            or_(User.email == email, func.lower(User.username) == body.username.lower())
        )
    )
    if clash is not None:
        raise HTTPException(status_code=409, detail="Email or username is already in use")

    user = User(
        email=email,
        username=body.username,
        password_hash=await hash_password_async(body.password),
        role=role,  # always viewer; admins promote users later
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:  # lost a race with a concurrent registration
        await session.rollback()
        raise HTTPException(status_code=409, detail="Email or username is already in use") from None

    await write_audit(
        session,
        actor_type=ActorType.USER,
        actor_id=str(user.id),
        action="user.register",
        entity_type="user",
        entity_id=str(user.id),
        details={"ip": _client_ip(request)},
    )
    await session.commit()
    fresh = await load_user(session, user.id)
    return UserOut.from_user(fresh)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> TokenResponse:
    email = body.email.strip().lower()
    ip = _client_ip(request)
    key = f"{ip}|{email}"

    wait = login_limiter.retry_after(key)
    if wait:
        raise HTTPException(
            status_code=429,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(wait)},
        )

    user = await session.scalar(select(User).where(User.email == email))
    # Always run a bcrypt verification so response time does not reveal whether the account exists.
    password_ok = await verify_password_async(
        body.password, user.password_hash if user else dummy_hash()
    )

    if user is None or not password_ok or not user.is_active:
        login_limiter.record_failure(key)
        await write_audit(
            session,
            actor_type=ActorType.USER,
            actor_id=str(user.id) if user else None,
            action="auth.login_failed",
            entity_type="user",
            entity_id=str(user.id) if user else None,
            details={"email": email, "ip": ip},
        )
        await session.commit()
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    login_limiter.reset(key)
    user.last_login_at = datetime.now(timezone.utc)
    await write_audit(
        session,
        actor_type=ActorType.USER,
        actor_id=str(user.id),
        action="auth.login",
        entity_type="user",
        entity_id=str(user.id),
        details={"ip": ip},
    )
    await session.commit()

    fresh = await load_user(session, user.id)
    token, expires_in = create_access_token(fresh.id, fresh.role.name)
    return TokenResponse(access_token=token, expires_in=expires_in, user=UserOut.from_user(fresh))


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.from_user(user)