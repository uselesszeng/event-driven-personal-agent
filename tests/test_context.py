import unittest

from edpa.context import ContextBuilder, ContextRecord, build_context
from edpa.events import Event
from edpa.tokens import estimate_tokens, event_text


def ev(kind: str, source: str = "s", text: str = "x", ts: float = 0.0) -> Event:
    return Event(priority=2, ts=ts, source=source, kind=kind, payload={"text": text})


def filled(mode: str, n: int = 40, **kw) -> ContextBuilder:
    b = ContextBuilder(mode=mode, **kw)
    for i in range(n):
        e = ev("chat.message" if i % 2 else "hw.alert", "chat" if i % 2 else "hw", f"消息{i}" * 3, ts=float(i))
        b.observe(e, f"回复{i}")
    return b


class TestContextBuilder(unittest.TestCase):
    def test_budget_keeps_total_within_budget(self):
        b = filled("budget", budget_tokens=120, compact_at=100)
        rec = b.build(ev("chat.message", "chat", "当前事件"))
        self.assertLessEqual(rec.total_tokens, 120)
        self.assertTrue(rec.truncated)
        self.assertEqual(rec.total_tokens, estimate_tokens(rec.text) + 6)  # 文本 token + 结构开销

    def test_full_mode_keeps_everything_and_never_compacts(self):
        b = filled("full", compact_at=2)
        self.assertEqual(len(b.history), 40)
        rec = b.build(ev("chat.message", "chat", "当前事件"))
        self.assertEqual(rec.history_items, 40)
        self.assertFalse(rec.truncated)
        self.assertEqual(rec.history_tokens, b.history_tokens)

    def test_relevance_prefers_same_source_and_kind(self):
        b = ContextBuilder(budget_tokens=10_000, compact_at=100)
        for i in range(6):
            b.observe(ev("hw.sample", "hw", f"采样{i}", float(i)), "ok")
            b.observe(ev("chat.message", "chat", f"消息{i}", float(i) + 0.5), "ok")
        rec = b.build(ev("chat.message", "chat", "当前"))
        self.assertEqual(rec.history_items, 12)
        small = ContextBuilder(budget_tokens=60, compact_at=100)
        small.history = list(b.history)
        rec2 = small.build(ev("chat.message", "chat", "当前"))
        self.assertEqual(rec2.history_items, 1)
        self.assertIn("chat/chat.message", rec2.text)
        self.assertLessEqual(rec2.total_tokens, 60)

    def test_kind_budgets(self):
        # 系统提示约 36 tok + 当前事件约 14 tok，70 的预算放不下任何一条历史（每条约 30 tok）
        b = ContextBuilder(budget_tokens=500, kind_budgets={"hw.sample": 70}, compact_at=100)
        for i in range(10):
            b.observe(ev("hw.sample", "hw", f"采样{i}" * 4, float(i)), "已记录")
        self.assertEqual(b.budget_for(ev("hw.sample", "hw")), 70)
        self.assertEqual(b.budget_for(ev("chat.message", "chat")), 500)
        rec = b.build(ev("hw.sample", "hw", "采样"))
        self.assertLessEqual(rec.total_tokens, 70)
        self.assertLess(rec.history_items, 10)
        self.assertEqual(rec.dropped_items, 10 - rec.history_items)
        big = b.build(ev("chat.message", "chat", "采样"))
        self.assertEqual(big.history_items, 10)
        self.assertEqual(big.dropped_items, 0)

    def test_compaction_folds_oldest(self):
        b = ContextBuilder(budget_tokens=10_000, compact_at=4)
        for i in range(9):
            b.observe(ev("chat.message", "chat", f"消息{i}", float(i)), "ok")
        self.assertLess(len(b.history), 9)
        self.assertEqual(sum(h.count for h in b.history), 9)
        folded = [h for h in b.history if h.count > 1]
        self.assertTrue(folded)
        self.assertIn("摘要：", folded[0].text)
        self.assertIn("×", folded[0].line)
        self.assertTrue(folded[0].text.startswith("摘要：最近 "))

    def test_compaction_does_not_stack_prefix(self):
        b = ContextBuilder(budget_tokens=10_000, compact_at=2)
        for i in range(10):  # 触发多次折叠，已折叠条目会被再次折叠
            b.observe(ev("chat.message", "chat", f"消息{i}", float(i)), "ok")
        texts = [h.text for h in b.history if h.count > 1]
        self.assertTrue(texts)
        for t in texts:
            self.assertEqual(t.count("摘要：最近 "), 1)
            self.assertTrue(t.startswith("摘要：最近 [chat/chat.message] 消息"))
        self.assertEqual(sum(h.count for h in b.history), 10)
        newest = max(h.ts for h in b.history)
        self.assertEqual(newest, 9.0)

    def test_invalid_mode(self):
        with self.assertRaises(ValueError):
            ContextBuilder(mode="something")

    def test_record_fields(self):
        b = ContextBuilder(budget_tokens=100)
        rec = b.build(ev("chat.message", "chat", "当前事件"))
        self.assertIsInstance(rec, ContextRecord)
        self.assertEqual(rec.history_items, 0)
        self.assertEqual(rec.history_tokens, 0)
        self.assertEqual(rec.current_tokens, 6 + estimate_tokens(event_text(ev("chat.message", "chat", "当前事件"))))
        self.assertEqual(build_context(["a" * 50], "c", 100), "a" * 50 + "\n" + "c")


if __name__ == "__main__":
    unittest.main()
