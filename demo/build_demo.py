"""用真实的回放输出构建演示页数据，并注入 demo/index.html。

演示页是单文件、零外部依赖，所以数据必须内嵌：本脚本对 8 种开关组合
（合并 × 预算 × 插队）各跑一遍 ``bench/replay.py`` 的回放（带逐步轨迹），
把精简后的报告与轨迹写进 ``index.html`` 的 ``// DATA-BEGIN`` / ``// DATA-END`` 之间。

用法::

    python demo/build_demo.py            # 重新生成并注入
    python demo/build_demo.py --check    # 只打印各组合的总 token
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "src", ROOT, ROOT / "bench"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import replay  # noqa: E402
from signals.gen_stream import build_stream  # noqa: E402

DEMO_PARAMS = {"seed": 7, "duration": 30.0, "chat_rate": 1.0, "noise_ratio": 0.3, "hw_sample_rate": 6.0, "hw_spike_rate": 0.1, "pir": True}
BEGIN = "// DATA-BEGIN"
END = "// DATA-END"


def compact_report(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "tokens": {k: r["tokens"][k] for k in ("input", "output", "total", "calls", "avg_context", "max_context", "history_final")},
        "by_kind": r["tokens"]["by_kind"],
        "latency": {k: r["latency"][k] for k in ("e2e_mean", "e2e_p95", "urgent_mean", "urgent_max", "sim_time")},
        "tasks": r["tasks"],
        "events": {k: r["events"][k] for k in ("total", "merged", "dropped_expired", "dropped_cap", "expired_on_handle", "handled_ok")},
    }


def build_data() -> dict[str, Any]:
    meta, events = build_stream(**DEMO_PARAMS)
    data: dict[str, Any] = {
        "meta": {"seed": meta["seed"], "duration": meta["duration"], "event_count": meta["event_count"], "sources": meta["sources"]},
        "budgetTokens": replay.BenchConfig().budget_tokens,
        "streamBudget": replay.BenchConfig().stream_budget,
        "configs": {},
    }
    for merge in (1, 0):
        for budget in (1, 0):
            for preempt in (1, 0):
                cfg = replay.BenchConfig(merge=bool(merge), budget=bool(budget), preempt=bool(preempt))
                r = asyncio.run(replay.run_replay(events, cfg, trace=True))
                data["configs"][cfg.key()] = {"report": compact_report(r), "trace": r["trace"]}
    return data


def inject(html: str, data: dict[str, Any]) -> str:
    payload = "window.EDPA_DATA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";"
    a, b = html.index(BEGIN) + len(BEGIN), html.index(END)
    return html[:a] + "\n" + payload + "\n" + html[b:]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true", help="只打印各组合的数字，不写文件")
    p.add_argument("--html", default=str(ROOT / "demo" / "index.html"))
    a = p.parse_args(argv)
    data = build_data()
    for key, v in sorted(data["configs"].items()):
        t, l, k = v["report"]["tokens"], v["report"]["latency"], v["report"]["tasks"]
        print(f"{key:32s} steps={len(v['trace']):4d} total={t['total']:7d} avg_ctx={t['avg_context']:8.2f} urgent={l['urgent_mean']} on_time={k['on_time_rate']}")
    if a.check:
        return 0
    path = Path(a.html)
    html = path.read_text(encoding="utf-8")
    if BEGIN not in html or END not in html:
        raise SystemExit("index.html 缺少 DATA-BEGIN / DATA-END 标记")
    path.write_text(inject(html, data), encoding="utf-8", newline="\n")
    print(f"已注入 {path}（{path.stat().st_size // 1024} KB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
