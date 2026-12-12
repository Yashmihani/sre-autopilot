"""Shared API dependencies: current user and permission guards."""

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import TokenError, decode_access_token
from app.database.models import User
from app.database.session import get_session

_bearer = HTTPBearer(auto_error=False)


def _unauthorized(message: str = "Not authenticated") -> HTTPException:
    return HTTPException(status_code=401, detail=message, headers={"WWW-Authenticate": "Bearer"})


async def load_user(session: AsyncSession, user_id: int) -> User | None:
    """Load a user with role and permissions, bypassing stale identity-map state."""
    return await session.scalar(
        select(User).where(User.id == user_id).execution_options(populate_existing=True)
    )


async def user_from_token(session: AsyncSession, token: str) -> User:
    """Validate a JWT and return the active user. Reused by the WebSocket handshake."""
    try:
        payload = decode_access_token(token)
        user_id = int(payload["sub"])
    except (TokenError, KeyError, ValueError):
        raise _unauthorized("Invalid or expired token") from None
    user = await load_user(session, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("Invalid or expired token")
    return user


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_session),
) -> User:
    if creds is None:
        raise _unauthorized()
    return await user_from_token(session, creds.credentials)


def require_permission(code: str):
    """Dependency factory: 403 unless the user's role grants `code`."""

    async def _check(user: User = Depends(get_current_user)) -> User:
        if code not in {p.code for p in user.role.permissions}:
            raise HTTPException(status_code=403, detail=f"Missing permission: {code}")
        return user

    return _check