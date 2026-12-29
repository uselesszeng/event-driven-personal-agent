import random
import tempfile
import unittest
from pathlib import Path

from edpa.events import P0_URGENT, P6_NOISE, P7_STREAM
from signals.chat import ChatSource
from signals.gen_stream import build_stream, read_jsonl, write_jsonl
from signals.hw_sim import HwSimSource
from signals.timer import TimerSource


def collect(src, duration: float, seed: str) -> list:
    return list(src.generate(duration, random.Random(seed)))


class TestChatSource(unittest.TestCase):
    def test_noise_ratio_extremes(self):
        noisy = collect(ChatSource(rate=5.0, noise_ratio=1.0, burst_prob=0.0), 20, "s")
        self.assertTrue(noisy)
        self.assertTrue(all(e.kind == "chat.noise" and e.priority == P6_NOISE for e in noisy))

    def test_burst_and_duplicate(self):
        src = ChatSource(rate=2.0, noise_ratio=0.0, burst_prob=1.0, burst_size=(4, 4), duplicate_prob=1.0)
        self.assertTrue(all(e.kind == "chat.group" for e in collect(src, 10, "s")))
        single = ChatSource(rate=2.0, noise_ratio=0.0, burst_prob=0.0, duplicate_prob=1.0)
        evs = collect(single, 20, "s")
        dups = [e for e in evs if e.payload.get("dup")]
        self.assertEqual(len(evs), 2 * len(dups))
        for d in dups:
            orig = next(e for e in evs if e.payload["msg_id"] == d.payload["msg_id"] - 100000)
            self.assertEqual((orig.kind, orig.payload["text"]), (d.kind, d.payload["text"]))
            self.assertAlmostEqual(d.ts - orig.ts, 0.3, places=3)

    def test_deterministic_and_sorted(self):
        a = collect(ChatSource(), 30, "seed-x")
        b = collect(ChatSource(), 30, "seed-x")
        self.assertEqual([e.to_dict() for e in a], [e.to_dict() for e in b])
        self.assertEqual([e.ts for e in a], sorted(e.ts for e in a))


class TestTimerSource(unittest.TestCase):
    def test_tasks_and_heartbeat(self):
        src = TimerSource(tasks=(("t1", 2.0),), heartbeat=1.0, jitter=0.0)
        evs = collect(src, 6.0, "s")
        tasks = [e for e in evs if e.kind == "timer.task"]
        ticks = [e for e in evs if e.kind == "timer.tick"]
        self.assertEqual([e.ts for e in tasks], [2.0, 4.0])
        self.assertEqual([e.ts for e in ticks], [1.0, 2.0, 3.0, 4.0, 5.0])
        self.assertTrue(all(e.source == "timer" and e.ttl for e in evs))


class TestHwSimSource(unittest.TestCase):
    def test_samples_and_alerts(self):
        src = HwSimSource(sensor="temp", sample_rate=10.0, spike_rate=0.5, spike_duration=1.0)
        evs = collect(src, 20.0, "s")
        samples = [e for e in evs if e.kind == "hw.sample"]
        alerts = [e for e in evs if e.kind == "hw.alert"]
        self.assertEqual(len(samples), 200)
        self.assertTrue(all(e.priority == P7_STREAM and e.source == "hw.temp" for e in samples))
        spikes = src.spikes(20.0, random.Random("s"))
        # 重叠的尖峰连成一个连续超阈值区间，只在上升沿告警一次
        episodes: list[list[float]] = []
        for a, b in spikes:
            if episodes and a < episodes[-1][1]:
                episodes[-1][1] = max(episodes[-1][1], b)
            else:
                episodes.append([a, b])
        self.assertLess(len(episodes), len(spikes))
        self.assertEqual(len(alerts), len(episodes))
        for a, (start, _) in zip(alerts, episodes):
            self.assertEqual(a.priority, P0_URGENT)
            self.assertGreaterEqual(a.ts, start - 1e-9)
            self.assertLess(a.ts, start + 0.1 + 1e-9)
            self.assertGreaterEqual(a.payload["value"], src.threshold)
        # 无尖峰时读数不会超过阈值
        self.assertTrue(all(src.value_at(k / 10, []) < src.threshold for k in range(200)))

    def test_noise_independent_of_rng(self):
        src = HwSimSource()
        self.assertEqual(src.value_at(3.3, []), src.value_at(3.3, []))
        self.assertEqual(src.value_at(3.3, []), HwSimSource().value_at(3.3, []))


class TestGenStream(unittest.TestCase):
    def test_roundtrip_and_meta(self):
        meta, events = build_stream(seed=1, duration=8.0)
        self.assertEqual(meta["event_count"], len(events))
        self.assertEqual([e.ts for e in events], sorted(e.ts for e in events))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.jsonl"
            write_jsonl(p, meta, events)
            meta2, events2 = read_jsonl(p)
        self.assertEqual(meta2["seed"], 1)
        self.assertEqual([e.to_dict() for e in events2], [e.to_dict() for e in events])

    def test_read_jsonl_with_bom(self):
        meta, events = build_stream(seed=2, duration=3.0)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bom.jsonl"
            write_jsonl(p, meta, events)
            raw = p.read_bytes()
            p.write_bytes(b"\xef\xbb\xbf" + raw)  # 模拟带 UTF-8 BOM 的文件
            meta2, events2 = read_jsonl(p)
        self.assertEqual(meta2["seed"], 2)
        self.assertEqual([e.to_dict() for e in events2], [e.to_dict() for e in events])

    def test_deterministic_and_sources_independent(self):
        _, a = build_stream(seed=3, duration=10.0)
        _, b = build_stream(seed=3, duration=10.0)
        self.assertEqual([e.to_dict() for e in a], [e.to_dict() for e in b])
        _, c = build_stream(seed=3, duration=10.0, chat_rate=3.0)
        self.assertEqual([e.to_dict() for e in c if e.source != "chat"], [e.to_dict() for e in a if e.source != "chat"])
        self.assertNotEqual(len(c), len(a))


if __name__ == "__main__":
    unittest.main()
