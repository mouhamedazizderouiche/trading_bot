"""In-process real-time market data pub/sub broadcaster for SSE live streaming.

Publishes newly ingested MT5 quotes and completed candles to connected SSE clients
with bounded per-subscriber queues so slow clients never cause memory growth.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator


@dataclass(frozen=True)
class StreamEvent:
    event_type: str  # "quote" | "candle"
    payload: dict[str, Any]


class MarketDataBroadcaster:
    def __init__(self, max_queue_size: int = 128) -> None:
        self._max_queue_size = max_queue_size
        self._subscribers: dict[tuple[str, str], set[asyncio.Queue[StreamEvent]]] = {}

    def publish(
        self,
        *,
        instrument: str,
        source: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> int:
        key = (instrument.upper(), source)
        queues = self._subscribers.get(key)
        if not queues:
            return 0

        event = StreamEvent(event_type=event_type, payload=payload)
        delivered = 0
        for queue in list(queues):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(event)
                delivered += 1
            except asyncio.QueueFull:
                pass
        return delivered

    @asynccontextmanager
    async def subscribe(
        self,
        *,
        instrument: str,
        source: str,
    ) -> AsyncIterator[asyncio.Queue[StreamEvent]]:
        key = (instrument.upper(), source)
        queue: asyncio.Queue[StreamEvent] = asyncio.Queue(
            maxsize=self._max_queue_size
        )
        subscribers = self._subscribers.setdefault(key, set())
        subscribers.add(queue)
        try:
            yield queue
        finally:
            subscribers.discard(queue)
            if not subscribers:
                self._subscribers.pop(key, None)


market_stream_broadcaster = MarketDataBroadcaster()
