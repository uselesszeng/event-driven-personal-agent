"""最小演示：三个模拟信号源 + 总线 + 预算上下文。"""

from __future__ import annotations

import asyncio

from .bus import EventBus
from .context import build_context
from .events import Event


async def main() -> None:
    bus = EventBus(merge_window=0.5, max_queue=8)
    history: list[str] = []

    async def handler(e: Event) -> None:
        nonlocal history
        ctx = build_context(history, f"[{e.source}/{e.kind}] {e.payload}", budget_chars=120)
        history.append(ctx)
        print(ctx.replace("\n", " | "))

    async def source(name: str, kind: str, priority: int, times: int) -> None:
        for i in range(times):
            await bus.publish(Event(priority=priority, source=name, kind=kind, payload={"i": i}))
            await asyncio.sleep(0.05)

    tasks = [source("chat", "message", 1, 3), source("timer", "tick", 5, 3), source("hw", "sensor", 2, 3)]
    run = asyncio.create_task(bus.run(handler))
    await asyncio.gather(*tasks)
    run.cancel()


if __name__ == "__main__":
    asyncio.run(main())
