"""非阻塞事件总线（asyncio）。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from .events import Event
from .merge import merge_same_kind, route

Handler = Callable[[Event], Awaitable[None]]


class EventBus:
    def __init__(self, merge_window: float = 2.0, max_queue: int = 16) -> None:
        self._queue: asyncio.Queue[Event] = asyncio.Queue()
        self._merge_window = merge_window
        self._max_queue = max_queue

    async def publish(self, event: Event) -> None:
        await self._queue.put(event)

    async def run(self, handler: Handler) -> None:
        while True:
            batch = [await self._queue.get()]
            while not self._queue.empty():
                batch.append(self._queue.get_nowait())
            for e in route(merge_same_kind(batch, self._merge_window), self._max_queue):
                await handler(e)
