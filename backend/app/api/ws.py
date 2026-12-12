"""WebSocket endpoint. The first message must be {"type":"auth","token":"<jwt>"}."""

import asyncio
import json
import logging
import time

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import user_from_token
from app.config import get_settings
from app.core.events import hub
from app.core.security import decode_access_token
from app.database.session import get_session

logger = logging.getLogger(__name__)
router = APIRouter()

AUTH_TIMEOUT_SECONDS = 5.0
MAX_AUTH_MESSAGE_CHARS = 4096
MAX_CLIENT_MESSAGE_CHARS = 1024


async def _close(ws: WebSocket, code: int, reason: str = "") -> None:
    try:
        await ws.close(code=code, reason=reason)
    except Exception:
        pass


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, session: AsyncSession = Depends(get_session)) -> None:
    origin = websocket.headers.get("origin")
    if origin and origin not in get_settings().cors_origin_list:
        await _close(websocket, 4403, "origin not allowed")
        return

    await websocket.accept()

    # ---- first-message authentication ----
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=AUTH_TIMEOUT_SECONDS)
        if len(raw) > MAX_AUTH_MESSAGE_CHARS:
            raise ValueError("auth message too large")
        msg = json.loads(raw)
        if not isinstance(msg, dict) or msg.get("type") != "auth" or not isinstance(msg.get("token"), str):
            raise ValueError("invalid auth message")
        token = msg["token"]
    except Exception:  # timeout, disconnect, non-text frame, bad JSON, wrong shape
        await _close(websocket, 4401, "authentication required")
        return

    try:
        user = await user_from_token(session, token)
        user_id, username, role = user.id, user.username, user.role.name
        exp = float(decode_access_token(token)["exp"])
    except HTTPException:
        await _close(websocket, 4401, "invalid or expired token")
        return
    except Exception:
        logger.exception("WebSocket auth failed unexpectedly")
        await _close(websocket, 1011, "server error")
        return
    finally:
        await session.close()  # release the DB connection; the socket may live for hours

    await websocket.send_json({"type": "auth.ok", "data": {"user_id": user_id, "username": username, "role": role}})
    hub.connect(websocket)
    try:
        while True:
            remaining = exp - time.time()
            if remaining <= 0:
                await _close(websocket, 4401, "token expired")
                break
            try:
                text = await asyncio.wait_for(websocket.receive_text(), timeout=remaining)
            except asyncio.TimeoutError:
                await _close(websocket, 4401, "token expired")
                break
            if len(text) > MAX_CLIENT_MESSAGE_CHARS:
                await _close(websocket, 1009, "message too large")
                break
            try:
                payload = json.loads(text)
            except ValueError:
                continue
            if isinstance(payload, dict) and payload.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.debug("WebSocket loop ended", exc_info=True)
    finally:
        hub.disconnect(websocket)