import asyncio
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT, ROOT / "bench"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import replay  # noqa: E402
from edpa.events import Event  # noqa: E402
from signals.gen_stream import build_stream  # noqa: E402

REPORT_KEYS = {"config", "events", "tokens", "latency", "tasks"}


def small_stream() -> list:
    _, events = build_stream(seed=11, duration=8.0, hw_spike_rate=0.2)
    return events


class TestReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = small_stream()
        cls.opt = asyncio.run(replay.run_replay(cls.events, replay.config_for("none")))
        cls.base = asyncio.run(replay.run_replay(cls.events, replay.config_for("baseline")))

    def test_report_schema(self):
        for r in (self.opt, self.base):
            self.assertTrue(REPORT_KEYS <= set(r))
            ev = r["events"]
            self.assertEqual(ev["total"], len(self.events))
            self.assertEqual(ev["received"], len(self.events))
            self.assertEqual(ev["handled_ok"] + ev["expired_on_handle"], ev["received"] - ev["merged"] - ev["dropped_expired"] - ev["dropped_cap"])
            self.assertEqual(r["tokens"]["total"], r["tokens"]["input"] + r["tokens"]["output"])
            self.assertEqual(sum(x["total"] for x in r["tokens"]["by_kind"]), r["tokens"]["total"])
            self.assertTrue(0 <= r["tasks"]["completion_rate"] <= 1)
            self.assertTrue(0 <= r["tasks"]["on_time_rate"] <= 1)
            self.assertLessEqual(r["tasks"]["on_time"], r["tasks"]["completed"])
            self.assertGreaterEqual(r["latency"]["e2e_p50"], 0)

    def test_deterministic(self):
        again = asyncio.run(replay.run_replay(self.events, replay.config_for("none")))
        self.assertEqual(json.dumps(again, sort_keys=True), json.dumps(self.opt, sort_keys=True))

    def test_budget_beats_full_context(self):
        self.assertLess(self.opt["tokens"]["total"], self.base["tokens"]["total"])
        self.assertEqual(self.base["config"]["budget"], False)
        self.assertEqual(self.opt["config"]["budget"], True)
        self.assertLessEqual(self.opt["tokens"]["max_context"], max(replay.BenchConfig().budget_tokens, replay.BenchConfig().stream_budget))
        self.assertGreater(self.base["tokens"]["max_context"], self.opt["tokens"]["max_context"])
        self.assertEqual(self.opt["tasks"]["on_time_rate"], 1.0)

    def test_ablation_flags(self):
        nm = asyncio.run(replay.run_replay(self.events, replay.config_for("no_merge")))
        self.assertEqual(nm["config"]["merge"], False)
        self.assertEqual(nm["events"]["merged"], 0)
        np_ = asyncio.run(replay.run_replay(self.events, replay.config_for("no_preempt")))
        self.assertEqual(np_["config"]["preempt"], False)
        self.assertEqual(np_["config"]["merge"], True)
        nb = asyncio.run(replay.run_replay(self.events, replay.config_for("no_budget")))
        self.assertEqual(nb["config"]["budget"], False)
        self.assertEqual(nb["config"]["merge"], True)
        self.assertLess(self.opt["tokens"]["total"], nb["tokens"]["total"])
        self.assertEqual(self.base["config"]["filter_ttl"], False)
        self.assertEqual(self.base["config"]["queue_cap"], False)
        self.assertEqual(self.base["events"]["dropped_expired"] + self.base["events"]["dropped_cap"], 0)
        with self.assertRaises(ValueError):
            replay.config_for("nope")

    def test_compare_and_run_all(self):
        data = replay.run_all(self.events, ["none", "baseline", "no_budget"])
        self.assertEqual(set(data["runs"]), {"none", "baseline", "no_budget"})
        cp = data["comparison"]
        self.assertGreater(cp["token_reduction_pct"], 0)
        self.assertEqual(cp["baseline_total"], self.base["tokens"]["total"])
        text = replay.summary(data)
        self.assertIn("基线 → 优化", text)
        self.assertIn("no_budget", text)

    def test_trace_steps(self):
        r = asyncio.run(replay.run_replay(self.events, replay.config_for("none"), trace=True))
        steps = r["trace"]
        self.assertTrue(steps)
        self.assertEqual(sum(len(s["handled"]) for s in steps), r["events"]["handled_ok"] + r["events"]["expired_on_handle"])
        self.assertEqual(sum(s["merged"] for s in steps), r["events"]["merged"])
        self.assertEqual(steps[-1]["cum"], [r["tokens"]["input"], r["tokens"]["output"]])
        for s in steps:
            self.assertEqual({"t", "in", "merged", "dropped", "handled", "hist", "items", "cum", "clock"}, set(s))
            self.assertEqual(len(s["in"]), len(s["handled"]) + s["merged"] + s["dropped"])

    def test_fake_model_deterministic(self):
        m = replay.FakeModel()
        e = Event(priority=0, ts=1.0, source="hw.temp", kind="hw.alert", payload={"sensor": "temp", "value": 27.5, "threshold": 25.0})
        self.assertEqual(m.reply(e), m.reply(e))
        self.assertIn("告警", m.reply(e))
        self.assertIn("temp", m.reply(e))
        self.assertEqual(m.reply(Event(priority=1, ts=0, source="x", kind="unknown.kind")), "已处理")


if __name__ == "__main__":
    unittest.main()
