import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT, ROOT / "bench", ROOT / "demo"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import build_demo  # noqa: E402


STREAM_KINDS = ("hw.sample", "timer.tick", "chat.noise")


def mirror_tasks_so_far(trace: list, n: int) -> dict:
    """镜像 demo/index.html 的 tasksSoFar（分母含 drain 阶段被丢弃的任务）。"""
    total = done = on_time = 0
    for s in trace[:n]:
        total += sum(1 for e in s["in"] if e[1] not in STREAM_KINDS)
        for h in s["handled"]:
            if h[0] in STREAM_KINDS:
                continue
            m = h[8] or 1
            done += m if h[7] else 0
            on_time += m if h[9] else 0
    return {"total": total, "done": done, "on_time": on_time}


class TestDemoBuild(unittest.TestCase):
    def test_page_task_rate_matches_reports(self):
        """页面“任务按时完成率”算法在最后一步必须与 8 组报告的 on_time_rate 一致。"""
        html = (ROOT / "demo" / "index.html").read_text(encoding="utf-8")
        data = json.loads(re.search(r"window\.EDPA_DATA = (\{.*?\});\n// DATA-END", html, re.S).group(1))
        fn = re.search(r"function tasksSoFar\(cfg, n\)\{.*?\n\}", html, re.S).group(0)
        for token in ("s.in", "h[8]", "h[9]", "h[7]"):  # 分母用流入事件，分子用合并条数与按时标记
            self.assertIn(token, fn)
        self.assertEqual(len(data["configs"]), 8)
        for key, v in data["configs"].items():
            m = mirror_tasks_so_far(v["trace"], len(v["trace"]))
            self.assertEqual(m["total"], v["report"]["tasks"]["total"], key)
            self.assertEqual(m["on_time"], v["report"]["tasks"]["on_time"], key)
            self.assertAlmostEqual(m["on_time"] / m["total"], v["report"]["tasks"]["on_time_rate"], places=4, msg=key)
            # 被丢弃的任务确实存在于某些组合里（否则这条测试没有覆盖到口径问题）
        dropped = [k for k, v in data["configs"].items() if v["report"]["tasks"]["on_time"] < v["report"]["tasks"]["total"]]
        self.assertTrue(dropped, "应至少有一组配置存在未按时完成的任务")

    def test_build_data_deterministic_and_complete(self):
        old = build_demo.DEMO_PARAMS
        build_demo.DEMO_PARAMS = {"seed": 3, "duration": 4.0, "chat_rate": 1.0, "noise_ratio": 0.3, "hw_sample_rate": 3.0, "hw_spike_rate": 0.3, "pir": True}
        try:
            a = build_demo.build_data()
            b = build_demo.build_data()
        finally:
            build_demo.DEMO_PARAMS = old
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(len(a["configs"]), 8)
        for key, v in a["configs"].items():
            r = v["report"]
            self.assertEqual(r["tokens"]["total"], r["tokens"]["input"] + r["tokens"]["output"])
            self.assertEqual(sum(x["total"] for x in r["by_kind"]), r["tokens"]["total"])
            self.assertTrue(v["trace"])
            self.assertEqual(v["trace"][-1]["cum"], [r["tokens"]["input"], r["tokens"]["output"]])
        self.assertIn("merge=0,budget=0,preempt=0", a["configs"])
        self.assertIn("merge=1,budget=1,preempt=1", a["configs"])

    def test_inject_is_idempotent(self):
        tpl = "<html>\n<script>\n// DATA-BEGIN\nwindow.EDPA_DATA = {};\n// DATA-END\n</script>\n</html>\n"
        data = {"configs": {"k": {"report": {"tokens": {"total": 1}}, "trace": []}}, "meta": {"duration": 1}}
        once = build_demo.inject(tpl, data)
        twice = build_demo.inject(once, data)
        self.assertEqual(once, twice)
        self.assertIn("// DATA-BEGIN", once)
        self.assertIn("// DATA-END", once)
        self.assertEqual(json.loads(re.search(r"window\.EDPA_DATA = (\{.*?\});", once, re.S).group(1)), data)
        with self.assertRaises(ValueError):
            build_demo.inject("<html></html>", data)

    def test_shipped_page_is_self_contained(self):
        html = (ROOT / "demo" / "index.html").read_text(encoding="utf-8")
        self.assertIn("// DATA-BEGIN", html)
        self.assertIn("// DATA-END", html)
        self.assertFalse(re.search(r"(?:src|href)\s*=\s*[\"'](?:https?:)?//", html), "演示页不得引用外部资源")
        self.assertNotIn("@import", html)
        self.assertNotIn("url(http", html)
        data = json.loads(re.search(r"window\.EDPA_DATA = (\{.*?\});\n// DATA-END", html, re.S).group(1))
        self.assertEqual(len(data["configs"]), 8)
        from signals.gen_stream import build_stream

        _, events = build_stream(**build_demo.DEMO_PARAMS)
        self.assertEqual(data["meta"]["event_count"], len(events), "页面内嵌数据与 build_demo.DEMO_PARAMS 不一致，请重新运行 demo/build_demo.py")
        for v in data["configs"].values():
            self.assertTrue(v["trace"])
            self.assertEqual(v["trace"][-1]["cum"][0] + v["trace"][-1]["cum"][1], v["report"]["tokens"]["total"])


if __name__ == "__main__":
    unittest.main()
