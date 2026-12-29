"""生成固定随机种子的回放事件流（JSONL），供 ``bench/replay.py`` 使用。

用法::

    python signals/gen_stream.py --seed 2027 --duration 60 --out bench/streams/default.jsonl

文件首行是 ``{"_meta": {...}}`` 元信息，之后每行一个事件。
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
for _p in (_ROOT / "src", _ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from edpa.events import Event  # noqa: E402
from signals.chat import ChatSource  # noqa: E402
from signals.hw_sim import HwSimSource  # noqa: E402
from signals.timer import TimerSource  # noqa: E402

GENERATOR = "edpa-signals/0.1"
DEFAULT_SEED = 2027


def build_stream(
    seed: int = DEFAULT_SEED,
    duration: float = 60.0,
    chat_rate: float = 0.5,
    noise_ratio: float = 0.3,
    hw_sample_rate: float = 10.0,
    hw_spike_rate: float = 0.05,
    pir: bool = True,
) -> tuple[dict[str, Any], list[Event]]:
    """按种子生成一条完整事件流，返回 (元信息, 按 ts 排序的事件列表)。"""
    sources: list[Any] = [ChatSource(rate=chat_rate, noise_ratio=noise_ratio), TimerSource()]
    sources.append(HwSimSource(sensor="temp", sample_rate=hw_sample_rate, spike_rate=hw_spike_rate))
    if pir:
        sources.append(HwSimSource(sensor="pir", sample_rate=4.0, base=0.0, amplitude=0.0, noise=0.1, threshold=0.6, spike_rate=0.03, spike_duration=2.0, spike_height=1.0))
    events: list[Event] = []
    for src in sources:
        # 每个信号源独立派生随机数，改一个源的参数不影响其他源
        rng = random.Random(f"{seed}:{src.name}:{getattr(src, 'sensor', '')}")
        events.extend(src.generate(duration, rng))
    events.sort(key=lambda e: (e.ts, e.source, e.kind))
    meta = {
        "generator": GENERATOR,
        "seed": seed,
        "duration": duration,
        "params": {"chat_rate": chat_rate, "noise_ratio": noise_ratio, "hw_sample_rate": hw_sample_rate, "hw_spike_rate": hw_spike_rate, "pir": pir},
        "sources": [type(s).__name__ + (f"({s.sensor})" if isinstance(s, HwSimSource) else "") for s in sources],
        "event_count": len(events),
    }
    return meta, events


def write_jsonl(path: Path | str, meta: dict[str, Any], events: Iterator[Event] | list[Event]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"_meta": meta}, ensure_ascii=False) + "\n")
        for e in events:
            f.write(json.dumps(e.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n")
            n += 1
    return n


def read_jsonl(path: Path | str) -> tuple[dict[str, Any], list[Event]]:
    path = Path(path)
    meta: dict[str, Any] = {}
    events: list[Event] = []
    with path.open("r", encoding="utf-8-sig") as f:  # 兼容带 BOM 的文件（Windows 记事本等）
        for line in f:
            line = line.strip()
            if not line:
                continue
            data = json.loads(line)
            if "_meta" in data:
                meta = data["_meta"]
            else:
                events.append(Event.from_dict(data))
    return meta, events


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="生成确定性回放事件流（JSONL）")
    p.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p.add_argument("--duration", type=float, default=60.0)
    p.add_argument("--chat-rate", type=float, default=0.5)
    p.add_argument("--noise-ratio", type=float, default=0.3)
    p.add_argument("--hw-sample-rate", type=float, default=10.0)
    p.add_argument("--hw-spike-rate", type=float, default=0.05)
    p.add_argument("--no-pir", action="store_true")
    p.add_argument("--out", default="bench/streams/default.jsonl")
    a = p.parse_args(argv)
    meta, events = build_stream(a.seed, a.duration, a.chat_rate, a.noise_ratio, a.hw_sample_rate, a.hw_spike_rate, pir=not a.no_pir)
    n = write_jsonl(a.out, meta, events)
    print(f"已写入 {a.out}: {n} 条事件, seed={a.seed}, duration={a.duration}s, sources={meta['sources']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
