"""增量上下文与预算压缩。

两种模式：

- ``budget``：按 token 预算挑选与当前事件相关的历史（同源 / 同类加分，最近优先），
  超出预算的历史被丢弃；历史条数超过阈值时把最旧的一部分折叠成摘要。
- ``full``：全量上下文基线，所有历史全部带上，不做任何裁剪，用于对比。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .events import Event
from .tokens import estimate_tokens, event_text

SYSTEM_PROMPT = "你是个人助理，根据上下文中的历史记录和当前信号，给出简短的处理结果。"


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


@dataclass
class HistoryItem:
    """一条已处理事件及其回复的摘要（可代表多条被折叠的记录）。"""

    source: str
    kind: str
    text: str
    reply: str
    ts: float
    count: int = 1

    @property
    def line(self) -> str:
        head = f"[{self.source}/{self.kind}]" if self.count == 1 else f"[{self.source}/{self.kind} ×{self.count}]"
        return f"{head} {self.text} -> {self.reply}"

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.line)


@dataclass
class ContextRecord:
    """一次上下文构造的结果与 token 计量。"""

    text: str
    system_tokens: int
    history_tokens: int
    current_tokens: int
    history_items: int
    dropped_items: int

    @property
    def total_tokens(self) -> int:
        return self.system_tokens + self.history_tokens + self.current_tokens

    @property
    def truncated(self) -> bool:
        return self.dropped_items > 0


SUMMARY_PREFIX = "摘要：最近 "


def _summary_body(text: str) -> str:
    """已折叠过的条目再折叠时，不重复叠加前缀。"""
    return text[len(SUMMARY_PREFIX) :] if text.startswith(SUMMARY_PREFIX) else text


@dataclass
class ContextBuilder:
    """增量维护历史，并按预算或全量构造模型输入。

    ``kind_budgets`` 可为特定事件类型单独指定预算（例如高频采样用小预算），
    未指定的类型用 ``budget_tokens``。``full`` 模式忽略预算，也不折叠历史。
    """

    budget_tokens: int = 256
    mode: str = "budget"  # "budget" | "full"
    relevance: bool = True
    compact_at: int = 16
    system_prompt: str = SYSTEM_PROMPT
    kind_budgets: dict[str, int] = field(default_factory=dict)

    history: list[HistoryItem] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.mode not in ("budget", "full"):
            raise ValueError(f"未知上下文模式: {self.mode}")
        self._system_tokens = estimate_tokens(self.system_prompt)

    def budget_for(self, event: Event) -> int:
        return self.kind_budgets.get(event.kind, self.budget_tokens)

    def observe(self, event: Event, reply: str) -> None:
        """处理完一条事件后，增量追加到历史；预算模式下超过阈值时折叠最旧的一部分。"""
        self.history.append(HistoryItem(event.source, event.kind, event_text(event), reply, event.ts))
        if self.mode == "budget" and len(self.history) > self.compact_at * 2:
            self._compact()

    def _compact(self) -> None:
        """把最旧的 compact_at 条按 source/kind 折叠成摘要行。"""
        old, keep = self.history[: self.compact_at], self.history[self.compact_at :]
        folded: dict[tuple[str, str], HistoryItem] = {}
        for item in old:
            key = (item.source, item.kind)
            body = _summary_body(item.text)
            if key in folded:
                head = folded[key]
                head.count += item.count
                head.text = SUMMARY_PREFIX + body
                head.ts = item.ts
            else:
                folded[key] = HistoryItem(item.source, item.kind, SUMMARY_PREFIX + body, "…", item.ts, item.count)
        self.history = list(folded.values()) + keep

    @property
    def history_tokens(self) -> int:
        return sum(item.tokens for item in self.history)

    def _score(self, item: HistoryItem, event: Event, rank: float) -> float:
        score = rank  # 越新越高，取值 0~1
        if self.relevance:
            if item.source == event.source:
                score += 2.0
            if item.kind == event.kind:
                score += 3.0
        return score

    def build(self, event: Event) -> ContextRecord:
        current = event_text(event)
        current_tokens = 6 + estimate_tokens(current)
        budget = self.budget_for(event)
        if self.mode == "full" or not self.history:
            items = list(self.history)
            dropped = 0
        else:
            n = len(self.history)
            ranked = sorted(
                range(n),
                key=lambda i: (-self._score(self.history[i], event, i / n), -i),
            )
            chosen: list[int] = []
            used = self._system_tokens + current_tokens
            for i in ranked:
                t = self.history[i].tokens
                if used + t <= budget:
                    chosen.append(i)
                    used += t
            chosen.sort()
            items = [self.history[i] for i in chosen]
            dropped = n - len(items)
        lines = [item.line for item in items]
        history_tokens = sum(item.tokens for item in items)
        text = "\n".join([self.system_prompt, *lines, current])
        return ContextRecord(text, self._system_tokens, history_tokens, current_tokens, len(items), dropped)
