"""In-process event fan-out used by the SSE endpoint."""

from __future__ import annotations

import asyncio
import json
from collections import deque
from datetime import UTC, datetime
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._recent: deque[dict[str, Any]] = deque(maxlen=200)
        self._lock = asyncio.Lock()

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        event = {
            "type": event_type,
            "at": datetime.now(UTC).isoformat(),
            "payload": payload or {},
        }
        self._recent.append(event)
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        async with self._lock:
            self._subscribers.add(queue)
        for recent in list(self._recent)[-20:]:
            queue.put_nowait(recent)
        return queue

    async def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        async with self._lock:
            self._subscribers.discard(queue)

    @property
    def subscribers(self) -> int:
        return len(self._subscribers)


bus = EventBus()


def sse(event: dict[str, Any]) -> str:
    name = str(event.get("type", "message")).replace("\n", " ")
    return f"event: {name}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
