"""增量上下文与预算压缩。"""

from __future__ import annotations


def build_context(history: list[str], current: str, budget_chars: int) -> str:
    """保留与当前事件相关的历史，超预算时从最旧开始丢弃。"""
    kept: list[str] = []
    used = len(current)
    for item in reversed(history):
        if used + len(item) > budget_chars:
            break
        kept.insert(0, item)
        used += len(item)
    return "\n".join([*kept, current]) if kept else current
