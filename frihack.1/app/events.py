import asyncio
import json
from typing import Any, Dict, Optional, Set

from app.database import utc_now_iso


class EventBus:
    def __init__(self) -> None:
        self._subscribers: Set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    def publish(self, event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
        message = json.dumps({
            "type": event_type,
            "timestamp": utc_now_iso(),
            "payload": payload or {},
        })
        dead = []
        for q in list(self._subscribers):
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            self._subscribers.discard(q)


event_bus = EventBus()
