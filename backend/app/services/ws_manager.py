"""WebSocket connection manager with thread-safe broadcast from sync/background threads."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set

from fastapi import WebSocket


class WebSocketManager:
    """Tracks live dashboard WebSocket clients per restaurant tenant."""

    def __init__(self) -> None:
        self._connections: Dict[str, Set[WebSocket]] = defaultdict(set)
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, restaurant_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections[restaurant_id].add(websocket)

    def disconnect(self, restaurant_id: str, websocket: WebSocket) -> None:
        clients = self._connections.get(restaurant_id)
        if clients:
            clients.discard(websocket)

    async def broadcast(self, restaurant_id: str, event_type: str, data: Any) -> None:
        clients = list(self._connections.get(restaurant_id, set()))
        if not clients:
            return
        message = {
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        stale: list[WebSocket] = []
        for ws in clients:
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(restaurant_id, ws)

    def broadcast_threadsafe(self, restaurant_id: str, event_type: str, data: Any) -> None:
        """Schedule a broadcast from a non-async thread (e.g., background CV worker)."""
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(
                self.broadcast(restaurant_id, event_type, data),
                self._loop,
            )
