import asyncio
from collections import defaultdict
from typing import Any, Dict, Set

from fastapi import WebSocket


class PadRealtimeHub:
    """In-memory WebSocket connection hub for live multi-device pad sync."""

    def __init__(self) -> None:
        self._rooms: Dict[str, Set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, slug: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._rooms[slug].add(websocket)

    async def disconnect(self, slug: str, websocket: WebSocket) -> None:
        async with self._lock:
            room = self._rooms.get(slug)
            if room and websocket in room:
                room.discard(websocket)
            if room is not None and len(room) == 0:
                del self._rooms[slug]

    async def broadcast(self, slug: str, event: Dict[str, Any]) -> None:
        async with self._lock:
            sockets = list(self._rooms.get(slug, ()))
        if not sockets:
            return
        stale: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_json(event)
            except Exception:
                stale.append(ws)
        if stale:
            async with self._lock:
                room = self._rooms.get(slug)
                if room:
                    for ws in stale:
                        room.discard(ws)
                    if not room:
                        del self._rooms[slug]


realtime_hub = PadRealtimeHub()
