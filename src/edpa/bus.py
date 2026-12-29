"""非阻塞事件总线（asyncio）。

``run`` 是常驻循环；``drain`` 只处理当前已排队的这一批并返回统计，
回放基准用模拟时钟反复调用 ``drain``，不需要真实等待。
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from .events import Event
from .merge import drop_expired, merge_same_kind, route

Handler = Callable[[Event], Awaitable[None]]


@dataclass
class DrainStats:
    received: int = 0  # 本批收到的事件数
    merged: int = 0  # 被合并掉的事件数
    expired: int = 0  # 入队后过期被过滤的数量
    dropped: int = 0  # 超出队列上限被丢弃的数量
    handled: list[Event] = field(default_factory=list)  # 实际交给处理器的事件（按处理顺序）


class EventBus:
    def __init__(
        self,
        merge_window: float = 2.0,
        max_queue: int = 16,
        enable_merge: bool = True,
        preempt: bool = True,
        drop_expired_events: bool = True,
    ) -> None:
        self._queue: asyncio.Queue[Event] = asyncio.Queue()
        self._merge_window = merge_window
        self._max_queue = max_queue
        self._enable_merge = enable_merge
        self._preempt = preempt
        self._drop_expired = drop_expired_events

    def pending(self) -> int:
        return self._queue.qsize()

    async def publish(self, event: Event) -> None:
        await self._queue.put(event)

    async def drain(self, handler: Handler, now: float | None = None) -> DrainStats:
        """取出当前所有排队事件：过滤过期 → 合并同类 → 插队路由 → 依次处理。"""
        stats = DrainStats()
        batch = [await self._queue.get()]
        while not self._queue.empty():
            batch.append(self._queue.get_nowait())
        stats.received = len(batch)

        fresh = drop_expired(batch, now) if (now is not None and self._drop_expired) else batch
        stats.expired = len(batch) - len(fresh)

        merged = merge_same_kind(fresh, self._merge_window) if self._enable_merge else list(fresh)
        stats.merged = len(fresh) - len(merged)

        routed = route(merged, self._max_queue, preempt=self._preempt)
        stats.dropped = len(merged) - len(routed)

        for e in routed:
            await handler(e)
            stats.handled.append(e)
        return stats

    async def run(self, handler: Handler) -> None:
        while True:
            await self.drain(handler)
