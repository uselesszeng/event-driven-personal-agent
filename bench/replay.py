"""回放基准：固定事件流 + 确定性假模型，比较 Token / 延迟 / 任务完成率。

模拟方式（不联网、不调用真实模型）：

- 事件按 JSONL 中的时间戳 ``ts`` 依次进入 ``EventBus``；
- 处理器是单并发的：每处理一条事件，模拟时钟前进
  ``base_latency + 上下文 token × per_token_latency`` 秒；
- 处理期间到达的事件在队列里累积，下一次 ``drain`` 时统一过滤 / 合并 / 插队路由；
- 事件带 TTL，轮到它处理时若已过期则直接丢弃（不计 token，任务未完成）。

延迟全部是**用事件时间戳模拟**出来的，不是真实模型的测量值。

用法::

    python bench/replay.py                          # 默认流 + 全部消融，输出 JSON 报告
    python bench/replay.py --ablation none,no_budget
    python bench/replay.py --trace bench/out/trace.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "src", ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from edpa.bus import EventBus  # noqa: E402
from edpa.context import ContextBuilder  # noqa: E402
from edpa.events import Event  # noqa: E402
from edpa.tokens import TokenMeter, estimate_tokens  # noqa: E402
from signals.gen_stream import build_stream, read_jsonl  # noqa: E402

EPS = 1e-9
TASK_KINDS = frozenset({"chat.message", "chat.group", "chat.notify", "hw.alert", "timer.task"})
URGENT_PRIORITY = 0

# 消融名 -> 关闭的能力；baseline = 无条件全量上下文 + 串行处理（不过滤、不合并、不插队、不限队列）
ABLATIONS: dict[str, tuple[str, ...]] = {
    "none": (),
    "no_merge": ("merge",),
    "no_budget": ("budget",),
    "no_preempt": ("preempt",),
    "baseline": ("merge", "budget", "preempt", "filter_ttl", "queue_cap"),
}


STREAM_KINDS = ("hw.sample", "timer.tick", "chat.noise")  # 低价值流式信号


@dataclass
class BenchConfig:
    merge: bool = True
    budget: bool = True
    preempt: bool = True
    filter_ttl: bool = True  # 入队后过期的事件直接过滤
    queue_cap: bool = True  # 队列超长时丢弃低优先级 / 队尾
    budget_tokens: int = 256  # 任务类事件的上下文预算
    stream_budget: int = 64  # 低价值流式信号（采样 / 心跳 / 噪声）的上下文预算
    merge_window: float = 1.0
    max_queue: int = 16
    base_latency: float = 0.03  # 每次模型调用的固定耗时（模拟秒）
    per_token_latency: float = 0.002  # 每个 token 的耗时（模拟秒），约等于 500 tok/s 的本地小模型
    compact_at: int = 16

    def kind_budgets(self) -> dict[str, int]:
        return {k: self.stream_budget for k in STREAM_KINDS}

    def key(self) -> str:
        return f"merge={int(self.merge)},budget={int(self.budget)},preempt={int(self.preempt)}"


def config_for(ablation: str = "none", **overrides: Any) -> BenchConfig:
    if ablation not in ABLATIONS:
        raise ValueError(f"未知消融: {ablation}（可选 {sorted(ABLATIONS)}）")
    cfg = BenchConfig(**{k: v for k, v in overrides.items() if k in BenchConfig.__dataclass_fields__})
    for name in ABLATIONS[ablation]:
        setattr(cfg, name, False)
    return cfg


class FakeModel:
    """确定性假模型：按事件类型产出固定格式的回复，不联网。"""

    def reply(self, e: Event) -> str:
        p = e.payload
        if e.kind == "chat.message":
            return f"好的，我来处理「{str(p.get('text', ''))[:24]}」"
        if e.kind == "chat.group":
            return f"已在会话 {p.get('conversation', '')} 回复：{str(p.get('text', ''))[:12]}"
        if e.kind == "chat.notify":
            return "通知已归档，无需处理"
        if e.kind == "chat.noise":
            return "低价值消息，已忽略"
        if e.kind == "hw.alert":
            return f"告警：{p.get('sensor')} 读数 {p.get('value')} 超过阈值 {p.get('threshold')}，已触发处置流程"
        if e.kind == "hw.sample":
            return f"{p.get('sensor')} 读数 {p.get('value')} 已记录"
        if e.kind == "timer.task":
            return f"已执行定时任务：{p.get('task')}"
        if e.kind == "timer.tick":
            return "心跳正常"
        return "已处理"


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = max(1, math.ceil(q * len(s)))
    return round(s[k - 1], 4)


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


async def run_replay(events: list[Event], cfg: BenchConfig, trace: bool = False) -> dict[str, Any]:
    bus = EventBus(
        merge_window=cfg.merge_window,
        max_queue=cfg.max_queue if cfg.queue_cap else 0,
        enable_merge=cfg.merge,
        preempt=cfg.preempt,
        drop_expired_events=cfg.filter_ttl,
    )
    ctx = ContextBuilder(budget_tokens=cfg.budget_tokens, mode="budget" if cfg.budget else "full", compact_at=cfg.compact_at, kind_budgets=cfg.kind_budgets())
    model = FakeModel()
    meter = TokenMeter()

    clock = 0.0
    i = 0
    n = len(events)
    records: list[dict[str, Any]] = []
    totals = {"received": 0, "merged": 0, "expired": 0, "dropped": 0}
    steps: list[dict[str, Any]] = []
    tasks_total = sum(1 for e in events if e.kind in TASK_KINDS)
    tasks_done = 0
    tasks_on_time = 0
    step_handled: list[list[Any]] = []

    async def handler(e: Event) -> None:
        nonlocal clock, tasks_done, tasks_on_time
        if cfg.filter_ttl and e.expired(clock):
            records.append({"ts": e.ts, "kind": e.kind, "priority": e.priority, "latency": None, "input": 0, "output": 0, "ok": False, "reason": "expired"})
            if trace:
                step_handled.append([e.kind, e.priority, 0, 0, 0, 0, 0, 0, 1, 0])
            return
        rec = ctx.build(e)
        reply = model.reply(e)
        out = estimate_tokens(reply)
        clock += cfg.base_latency + rec.total_tokens * cfg.per_token_latency
        latency = clock - e.ts
        meter.record(e.kind, rec.total_tokens, out)
        ctx.observe(e, reply)
        merged_cnt = int(e.payload.get("merged", 1))
        on_time = e.ttl is None or latency <= e.ttl
        if e.kind in TASK_KINDS:
            tasks_done += merged_cnt
            if on_time:
                tasks_on_time += merged_cnt
        records.append(
            {
                "ts": e.ts,
                "kind": e.kind,
                "priority": e.priority,
                "latency": round(latency, 4),
                "input": rec.total_tokens,
                "output": out,
                "history_tokens": rec.history_tokens,
                "history_items": rec.history_items,
                "dropped": rec.dropped_items,
                "ok": True,
            }
        )
        if trace:
            # [kind, priority, system, history, current, output, latency, ok, merged_count, on_time]
            step_handled.append([e.kind, e.priority, rec.system_tokens, rec.history_tokens, rec.current_tokens, out, round(latency, 3), 1, merged_cnt, int(on_time)])

    while i < n:
        if bus.pending() == 0:
            clock = max(clock, events[i].ts)
        drain_at = clock
        first = i
        while i < n and events[i].ts <= clock + EPS:
            await bus.publish(events[i])
            i += 1
        step_handled = []
        st = await bus.drain(handler, now=clock)
        totals["received"] += st.received
        totals["merged"] += st.merged
        totals["expired"] += st.expired
        totals["dropped"] += st.dropped
        if trace:
            steps.append(
                {
                    "t": round(drain_at, 3),
                    "in": [[e.source, e.kind, e.priority] for e in events[first:i]],
                    "merged": st.merged,
                    "dropped": st.expired + st.dropped,
                    "handled": step_handled,
                    "hist": ctx.history_tokens,
                    "items": len(ctx.history),
                    "cum": [meter.input_tokens, meter.output_tokens],
                    "clock": round(clock, 3),
                }
            )

    ok = [r for r in records if r["ok"]]
    expired_on_handle = len(records) - len(ok)
    lat = [r["latency"] for r in ok]
    urgent = [r["latency"] for r in ok if r["priority"] == URGENT_PRIORITY]
    inputs = [r["input"] for r in ok]
    report: dict[str, Any] = {
        "config": asdict(cfg),
        "events": {
            "total": n,
            "received": totals["received"],
            "merged": totals["merged"],
            "dropped_expired": totals["expired"],
            "dropped_cap": totals["dropped"],
            "expired_on_handle": expired_on_handle,
            "handled_ok": len(ok),
        },
        "tokens": {
            "input": meter.input_tokens,
            "output": meter.output_tokens,
            "total": meter.total,
            "calls": meter.calls,
            "avg_context": _mean(inputs),
            "max_context": max(inputs) if inputs else 0,
            "history_final": ctx.history_tokens,
            "by_kind": meter.report(),
        },
        "latency": {
            "e2e_mean": _mean(lat),
            "e2e_p50": _pct(lat, 0.5),
            "e2e_p95": _pct(lat, 0.95),
            "e2e_max": round(max(lat), 4) if lat else None,
            "urgent_count": len(urgent),
            "urgent_mean": _mean(urgent),
            "urgent_p95": _pct(urgent, 0.95),
            "urgent_max": round(max(urgent), 4) if urgent else None,
            "sim_time": round(clock, 3),
        },
        "tasks": {
            "total": tasks_total,
            "completed": tasks_done,
            "completion_rate": round(tasks_done / tasks_total, 4) if tasks_total else 1.0,
            "on_time": tasks_on_time,
            "on_time_rate": round(tasks_on_time / tasks_total, 4) if tasks_total else 1.0,
            "tokens_per_completed": round(meter.total / tasks_done, 1) if tasks_done else None,
        },
    }
    if trace:
        report["trace"] = steps
    return report


def compare(baseline: dict[str, Any], optimized: dict[str, Any]) -> dict[str, Any]:
    bt, ot = baseline["tokens"]["total"], optimized["tokens"]["total"]

    def red(a: float, b: float) -> float | None:
        return round((1 - b / a) * 100, 2) if a else None

    return {
        "baseline_total": bt,
        "optimized_total": ot,
        "token_reduction_pct": red(bt, ot),
        "input_reduction_pct": red(baseline["tokens"]["input"], optimized["tokens"]["input"]),
        "baseline_avg_context": baseline["tokens"]["avg_context"],
        "optimized_avg_context": optimized["tokens"]["avg_context"],
        "baseline_urgent_mean": baseline["latency"]["urgent_mean"],
        "optimized_urgent_mean": optimized["latency"]["urgent_mean"],
        "baseline_e2e_mean": baseline["latency"]["e2e_mean"],
        "optimized_e2e_mean": optimized["latency"]["e2e_mean"],
        "baseline_completion": baseline["tasks"]["completion_rate"],
        "optimized_completion": optimized["tasks"]["completion_rate"],
        "baseline_on_time": baseline["tasks"]["on_time_rate"],
        "optimized_on_time": optimized["tasks"]["on_time_rate"],
        "baseline_tokens_per_task": baseline["tasks"]["tokens_per_completed"],
        "optimized_tokens_per_task": optimized["tasks"]["tokens_per_completed"],
        "baseline_sim_time": baseline["latency"]["sim_time"],
        "optimized_sim_time": optimized["latency"]["sim_time"],
    }


def run_all(events: list[Event], ablations: list[str] | None = None, **overrides: Any) -> dict[str, Any]:
    names = ablations or ["none", "baseline", "no_merge", "no_budget", "no_preempt"]
    runs: dict[str, Any] = {}
    for name in names:
        cfg = config_for(name, **overrides)
        runs[name] = asyncio.run(run_replay(events, cfg))
        runs[name]["config"]["ablation"] = name
    out: dict[str, Any] = {"runs": runs}
    if "baseline" in runs and "none" in runs:
        out["comparison"] = compare(runs["baseline"], runs["none"])
    return out


def load_events(args: argparse.Namespace) -> tuple[dict[str, Any], list[Event]]:
    path = Path(args.stream)
    if path.exists():
        return read_jsonl(path)
    if args.stream_explicit:
        raise SystemExit(f"错误：--stream 指向的文件不存在：{path.resolve()}（缺省路径才会按 --seed/--duration 回退生成）")
    return build_stream(args.seed, args.duration)


def summary(data: dict[str, Any]) -> str:
    lines = ["消融         模式                                   总token   输入token  平均上下文  e2e均值  紧急均值  完成率  按时率"]
    for name, r in data["runs"].items():
        c = r["config"]
        mode = f"merge={int(c['merge'])} budget={int(c['budget'])} preempt={int(c['preempt'])} ttl={int(c['filter_ttl'])} cap={int(c['queue_cap'])}"
        t, l, k = r["tokens"], r["latency"], r["tasks"]
        um = l["urgent_mean"] if l["urgent_mean"] is not None else float("nan")
        lines.append(
            f"{name:12s} {mode:37s} {t['total']:8d} {t['input']:10d} {str(t['avg_context']):>9s} {str(l['e2e_mean']):>8s} {um:8.3f} {k['completion_rate'] * 100:6.1f}% {k['on_time_rate'] * 100:6.1f}%"
        )
    if "comparison" in data:
        cp = data["comparison"]
        lines.append("")
        lines.append(f"基线 → 优化：总 token {cp['baseline_total']} → {cp['optimized_total']}（降低 {cp['token_reduction_pct']}%）")
        lines.append(
            f"  平均上下文 {cp['baseline_avg_context']} → {cp['optimized_avg_context']} tok；每个完成任务 {cp['baseline_tokens_per_task']} → {cp['optimized_tokens_per_task']} tok"
        )
        lines.append(f"  紧急响应均值 {cp['baseline_urgent_mean']} → {cp['optimized_urgent_mean']} s；e2e 均值 {cp['baseline_e2e_mean']} → {cp['optimized_e2e_mean']} s（均为模拟）")
        lines.append(
            f"  任务完成率 {cp['baseline_completion'] * 100:.1f}% → {cp['optimized_completion'] * 100:.1f}%；按时完成率 {cp['baseline_on_time'] * 100:.1f}% → {cp['optimized_on_time'] * 100:.1f}%；模拟总时长 {cp['baseline_sim_time']} → {cp['optimized_sim_time']} s"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="回放基准：Token / 延迟 / 完成率 + 消融")
    p.add_argument("--stream", default=None, help="JSONL 事件流；缺省 bench/streams/default.jsonl，缺省路径不存在时按 --seed/--duration 生成；显式指定却不存在则报错退出")
    p.add_argument("--seed", type=int, default=2027)
    p.add_argument("--duration", type=float, default=60.0)
    p.add_argument("--ablation", default="none,baseline,no_merge,no_budget,no_preempt", help="逗号分隔：none|no_merge|no_budget|no_preempt|baseline")
    p.add_argument("--budget-tokens", type=int, default=256)
    p.add_argument("--stream-budget", type=int, default=64)
    p.add_argument("--merge-window", type=float, default=1.0)
    p.add_argument("--max-queue", type=int, default=16)
    p.add_argument("--base-latency", type=float, default=0.03)
    p.add_argument("--per-token-latency", type=float, default=0.002)
    p.add_argument("--out", default="bench/out/report.json")
    p.add_argument("--trace", default="", help="把优化模式的逐步轨迹写到该路径（供演示页使用）")
    args = p.parse_args(argv)
    args.stream_explicit = args.stream is not None
    if args.stream is None:
        args.stream = "bench/streams/default.jsonl"

    meta, events = load_events(args)
    names = [s.strip() for s in args.ablation.split(",") if s.strip()]
    data = run_all(
        events,
        names,
        budget_tokens=args.budget_tokens,
        stream_budget=args.stream_budget,
        merge_window=args.merge_window,
        max_queue=args.max_queue,
        base_latency=args.base_latency,
        per_token_latency=args.per_token_latency,
    )
    data["stream"] = meta
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(summary(data))
    print(f"\n报告已写入 {out}")
    if args.trace:
        cfg = config_for(
            "none",
            budget_tokens=args.budget_tokens,
            stream_budget=args.stream_budget,
            merge_window=args.merge_window,
            max_queue=args.max_queue,
            base_latency=args.base_latency,
            per_token_latency=args.per_token_latency,
        )
        traced = asyncio.run(run_replay(events, cfg, trace=True))
        tp = Path(args.trace)
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text(json.dumps({"config": traced["config"], "steps": traced["trace"]}, ensure_ascii=False), encoding="utf-8")
        print(f"轨迹已写入 {tp}（{len(traced['trace'])} 步）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
