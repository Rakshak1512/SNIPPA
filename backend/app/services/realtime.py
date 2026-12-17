import asyncio
from collections import defaultdict
from typing import Any, Dict, Set

from fastapi import WebSocket


class PadRealtimeHub:
    """In-memory WebSocket connection hub with per-IP connection limits."""

    MAX_SOCKETS_PER_IP = 12
    MAX_SOCKETS_PER_ROOM = 100

    def __init__(self) -> None:
        self._rooms: Dict[str, Set[WebSocket]] = defaultdict(set)
        self._ip_counts: Dict[str, int] = defaultdict(int)
        self._socket_ip: Dict[WebSocket, str] = {}
        self._lock = asyncio.Lock()

    async def connect(self, slug: str, websocket: WebSocket, client_ip: str = "unknown") -> bool:
        async with self._lock:
            if self._ip_counts[client_ip] >= self.MAX_SOCKETS_PER_IP:
                await websocket.close(code=1008)
                return False
            if len(self._rooms[slug]) >= self.MAX_SOCKETS_PER_ROOM:
                await websocket.close(code=1013)
                return False
            await websocket.accept()
            self._rooms[slug].add(websocket)
            self._ip_counts[client_ip] += 1
            self._socket_ip[websocket] = client_ip
            return True

    async def disconnect(self, slug: str, websocket: WebSocket) -> None:
        async with self._lock:
            room = self._rooms.get(slug)
            if room and websocket in room:
                room.discard(websocket)
            if room is not None and len(room) == 0:
                del self._rooms[slug]
            ip = self._socket_ip.pop(websocket, None)
            if ip:
                remaining = self._ip_counts.get(ip, 1) - 1
                if remaining <= 0:
                    self._ip_counts.pop(ip, None)
                else:
                    self._ip_counts[ip] = remaining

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
            for ws in stale:
                await self.disconnect(slug, ws)


realtime_hub = PadRealtimeHub()
