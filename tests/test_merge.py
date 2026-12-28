import unittest

from edpa.events import Event
from edpa.merge import drop_expired, merge_same_kind, route
from edpa.context import build_context


def ev(ts: float, priority: int = 1, kind: str = "k", source: str = "s", ttl: float | None = None) -> Event:
    return Event(priority=priority, ts=ts, source=source, kind=kind, payload={"n": 1}, ttl=ttl)


class TestMerge(unittest.TestCase):
    def test_merge_same_kind_in_window(self):
        merged = merge_same_kind([ev(0), ev(0.4), ev(3.0)], window=1.0)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0].payload["merged"], 2)

    def test_drop_expired(self):
        self.assertEqual(len(drop_expired([ev(0, ttl=1.0)], now=5)), 0)
        self.assertEqual(len(drop_expired([ev(0, ttl=1.0)], now=0.5)), 1)

    def test_route_priority_and_cap(self):
        out = route([ev(0, priority=5), ev(1, priority=1), ev(2, priority=3)], max_queue=2)
        self.assertEqual([e.priority for e in out], [1, 3])

    def test_context_budget(self):
        ctx = build_context(["a" * 50, "b" * 50], "c" * 10, budget_chars=62)
        self.assertTrue(ctx.startswith("b"))
        self.assertEqual(ctx, "b" * 50 + "\n" + "c" * 10)
        self.assertEqual(len(ctx), 61)


if __name__ == "__main__":
    unittest.main()
