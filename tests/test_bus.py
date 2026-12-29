import asyncio
import unittest

from edpa.bus import EventBus
from edpa.events import Event


def ev(ts: float, priority: int = 1, kind: str = "k", source: str = "s", ttl: float | None = None) -> Event:
    return Event(priority=priority, ts=ts, source=source, kind=kind, payload={"n": 1}, ttl=ttl)


def drain(events, now: float = 100.0, **kw):
    bus = EventBus(**kw)

    async def handler(e: Event) -> None:
        seen.append(e)

    async def go():
        for e in events:
            await bus.publish(e)
        return await bus.drain(handler, now=now), seen

    seen: list[Event] = []
    return asyncio.run(go())


class TestBus(unittest.TestCase):
    def test_drain_merges_and_routes(self):
        events = [ev(0.0, 5), ev(0.1, 5), ev(0.2, 5), ev(0.3, 1, kind="alert")]
        stats, seen = drain(events, merge_window=1.0)
        self.assertEqual(stats.received, 4)
        self.assertEqual(stats.merged, 2)
        self.assertEqual([e.priority for e in seen], [1, 5])
        self.assertEqual(seen[1].payload["merged"], 3)

    def test_disable_merge(self):
        stats, seen = drain([ev(0.0, 5), ev(0.1, 5)], enable_merge=False)
        self.assertEqual(stats.merged, 0)
        self.assertEqual(len(seen), 2)

    def test_drop_expired_with_now(self):
        stats, seen = drain([ev(0.0, 1, ttl=1.0), ev(99.0, 1, kind="b")], now=100.0)
        self.assertEqual(stats.expired, 1)
        self.assertEqual(len(seen), 1)
        stats2, seen2 = drain([ev(0.0, 1, ttl=1.0)], drop_expired_events=False, now=100.0)
        self.assertEqual(stats2.expired, 0)
        self.assertEqual(len(seen2), 1)

    def test_cap_drops_lowest_priority_unless_unlimited(self):
        events = [ev(float(i), 5, kind=f"k{i}") for i in range(20)] + [ev(0.0, 1, kind="alert")]
        stats, seen = drain(events, max_queue=4, enable_merge=False)
        self.assertEqual(stats.dropped, 17)
        self.assertEqual(stats.merged, 0)
        self.assertEqual(seen[0].priority, 1)
        self.assertEqual(len(seen), 4)
        stats2, seen2 = drain(events, max_queue=0, enable_merge=False)
        self.assertEqual(stats2.dropped, 0)
        self.assertEqual(len(seen2), 21)

    def test_no_preempt_keeps_arrival_order(self):
        stats, seen = drain([ev(0.0, 5, kind="a"), ev(0.1, 1, kind="b")], preempt=False)
        self.assertEqual([e.priority for e in seen], [5, 1])
        stats_pre, seen_pre = drain([ev(0.0, 5, kind="a"), ev(0.1, 1, kind="b")], preempt=True)
        self.assertEqual([e.priority for e in seen_pre], [1, 5])

    def test_run_processes_until_cancelled(self):
        async def go():
            bus = EventBus()
            seen: list[Event] = []

            async def handler(e: Event) -> None:
                seen.append(e)

            task = asyncio.create_task(bus.run(handler))
            await bus.publish(ev(0.0))
            await bus.publish(ev(0.0))
            for _ in range(20):
                await asyncio.sleep(0)
                if seen:
                    break
            task.cancel()
            return seen

        self.assertEqual(len(asyncio.run(go())), 1)


if __name__ == "__main__":
    unittest.main()
