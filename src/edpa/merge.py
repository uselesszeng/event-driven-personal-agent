"""过滤、合并与插队路由：纯函数，便于测试与回放。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from .events import Event


def drop_expired(events: Iterable[Event], now: float) -> list[Event]:
    return [e for e in events if not e.expired(now)]


def merge_same_kind(events: Sequence[Event], window: float) -> list[Event]:
    """同一 source+kind 在 window 秒内合并为一条，payload 合并计数。"""
    merged: list[Event] = []
    for e in sorted(events, key=lambda x: x.ts):
        for m in merged:
            if (m.source, m.kind) == (e.source, e.kind) and e.ts - m.ts <= window:
                m.payload = {**m.payload, **e.payload, "merged": m.payload.get("merged", 1) + 1}
                break
        else:
            merged.append(Event(priority=e.priority, ts=e.ts, source=e.source, kind=e.kind, payload=dict(e.payload), ttl=e.ttl))
    return merged


def route(events: Sequence[Event], max_queue: int, preempt: bool = True) -> list[Event]:
    """按优先级插队排序，并限制队列长度（低优先级被丢弃）。

    ``preempt=False`` 时保持到达顺序（先进先出），溢出时丢弃队尾，
    用来模拟没有插队路由的基线。``max_queue<=0`` 表示不限制队列长度。
    """
    if preempt:
        ordered = sorted(events, key=lambda x: (x.priority, x.ts))
        if max_queue <= 0 or len(ordered) <= max_queue:
            return ordered
        # 溢出时从最低优先级、最晚到达的开始丢弃
        dropped = sorted(range(len(ordered)), key=lambda k: (-ordered[k].priority, -ordered[k].ts))
        keep = set(range(len(ordered))) - set(dropped[: len(ordered) - max_queue])
        return [ordered[k] for k in sorted(keep)]
    ordered = sorted(events, key=lambda x: x.ts)
    return ordered if max_queue <= 0 else ordered[:max_queue]
