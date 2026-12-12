"""In-process WebSocket hub. Broadcast failures never propagate to callers."""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

SEND_TIMEOUT_SECONDS = 5.0


class ConnectionHub:
    def __init__(self) -> None:
        self._connections: set[Any] = set()

    @property
    def count(self) -> int:
        return len(self._connections)

    def connect(self, ws: Any) -> None:
        self._connections.add(ws)

    def disconnect(self, ws: Any) -> None:
        self._connections.discard(ws)

    async def _send(self, ws: Any, message: str) -> bool:
        try:
            await asyncio.wait_for(ws.send_text(message), timeout=SEND_TIMEOUT_SECONDS)
            return True
        except Exception:
            return False

    async def broadcast(self, event_type: str, data: dict | None = None) -> None:
        if not self._connections:
            return
        message = json.dumps(
            {"type": event_type, "data": data or {}, "ts": datetime.now(timezone.utc).isoformat()},
            default=str,
        )
        targets = list(self._connections)
        results = await asyncio.gather(*(self._send(ws, message) for ws in targets))
        for ws, ok in zip(targets, results):
            if not ok:
                self._connections.discard(ws)
                logger.info("Dropped dead websocket connection")


hub = ConnectionHub()