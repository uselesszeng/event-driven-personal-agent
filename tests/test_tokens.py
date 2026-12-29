import unittest

from edpa.events import Event
from edpa.tokens import EVENT_OVERHEAD_TOKENS, TokenMeter, estimate_event_tokens, estimate_tokens, event_text


class TestEstimateTokens(unittest.TestCase):
    def test_ascii_and_empty(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertEqual(estimate_tokens("hello world"), 3)  # 11 个非空白字符 → ceil(11/4)
        self.assertEqual(estimate_tokens("    "), 0)

    def test_cjk_one_token_per_char(self):
        self.assertEqual(estimate_tokens("你好"), 2)
        self.assertEqual(estimate_tokens("你好 world"), 2 + 2)

    def test_event_text_formats(self):
        e = Event(priority=7, ts=0.0, source="hw.temp", kind="hw.sample", payload={"sensor": "temp", "value": 22.5})
        self.assertEqual(event_text(e), "[hw.temp/hw.sample] temp=22.5")
        e2 = Event(priority=2, ts=0.0, source="chat", kind="chat.message", payload={"text": "在吗", "merged": 3})
        self.assertEqual(event_text(e2), "[chat/chat.message] 在吗（合并 3 条）")
        e3 = Event(priority=4, ts=0.0, source="timer", kind="timer.task", payload={"task": "喝水提醒", "due": 1.0})
        self.assertEqual(event_text(e3), "[timer/timer.task] task=喝水提醒")
        self.assertGreaterEqual(estimate_event_tokens(e3), EVENT_OVERHEAD_TOKENS)


class TestTokenMeter(unittest.TestCase):
    def test_accumulate_and_report_sorted(self):
        m = TokenMeter()
        m.record("b", 10, 5)
        m.record("a", 100, 0)
        m.record("b", 1, 4)
        self.assertEqual(m.input_tokens, 111)
        self.assertEqual(m.output_tokens, 9)
        self.assertEqual(m.total, 120)
        self.assertEqual(m.calls, 3)
        rows = m.report()
        self.assertEqual([r["kind"] for r in rows], ["a", "b"])
        self.assertEqual(rows[1]["calls"], 2)
        self.assertEqual(rows[1]["total"], 20)


if __name__ == "__main__":
    unittest.main()
