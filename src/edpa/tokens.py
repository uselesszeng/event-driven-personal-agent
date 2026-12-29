"""确定性 Token 估算与计量。

不依赖任何分词器或模型，用固定规则估算文本的 token 数，
目的是让回放基准可复现、可在不同策略之间做**相对**比较。
估算值不等于某个具体分词器的精确计数。
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from .events import Event

# 结构化包装（source / kind / priority / ts）序列化后的大致 token 开销
EVENT_OVERHEAD_TOKENS = 6
# 非 CJK 文本按每 4 个字符 1 个 token 估算
ASCII_CHARS_PER_TOKEN = 4

_CJK_RANGES = (
    (0x4E00, 0x9FFF),  # CJK 统一表意文字
    (0x3400, 0x4DBF),  # 扩展 A
    (0x3000, 0x303F),  # CJK 标点
    (0xFF00, 0xFFEF),  # 全角字符
    (0x3040, 0x30FF),  # 平假名 / 片假名
    (0xAC00, 0xD7AF),  # 谚文
)


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return any(lo <= o <= hi for lo, hi in _CJK_RANGES)


def estimate_tokens(text: str) -> int:
    """估算文本 token 数：CJK 字符 1 字 1 token，其余非空白字符每 4 个 1 token。"""
    if not text:
        return 0
    cjk = 0
    other = 0
    for ch in text:
        if ch.isspace():
            continue
        if _is_cjk(ch):
            cjk += 1
        else:
            other += 1
    return cjk + math.ceil(other / ASCII_CHARS_PER_TOKEN)


def event_text(event: Event) -> str:
    """事件进入上下文时的规范文本形式（确定性）。"""
    payload = event.payload
    if event.kind == "hw.sample":
        body = f"{payload.get('sensor', '')}={payload.get('value', '')}"
    elif "text" in payload:
        body = str(payload["text"])
    elif "task" in payload:
        body = f"task={payload['task']}"
    else:
        body = " ".join(f"{k}={v}" for k, v in sorted(payload.items()) if k != "merged")
    merged = payload.get("merged")
    suffix = f"（合并 {merged} 条）" if isinstance(merged, int) and merged > 1 else ""
    return f"[{event.label}] {body}{suffix}"


def estimate_event_tokens(event: Event) -> int:
    """单条事件作为上下文一行时的 token 估算（含结构开销）。"""
    return EVENT_OVERHEAD_TOKENS + estimate_tokens(event_text(event))


@dataclass
class TokenMeter:
    """按事件类型累计输入 / 输出 token 与模型调用次数。"""

    by_kind: dict[str, dict[str, int]] = field(default_factory=lambda: defaultdict(lambda: {"input": 0, "output": 0, "calls": 0}))
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0

    def record(self, kind: str, input_tokens: int, output_tokens: int) -> None:
        slot = self.by_kind[kind]
        slot["input"] += input_tokens
        slot["output"] += output_tokens
        slot["calls"] += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.calls += 1

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens

    def report(self) -> list[dict[str, Any]]:
        """按总 token 降序输出各类型的分布。"""
        rows = []
        for kind, slot in self.by_kind.items():
            rows.append({"kind": kind, **slot, "total": slot["input"] + slot["output"]})
        rows.sort(key=lambda r: (-r["total"], r["kind"]))
        return rows
