"""事件模型：统一多源信号的表示。

所有信号源（消息 / 定时 / 外部硬件）都只产出 :class:`Event`，
路由、合并与上下文构建只依赖这里的字段，便于回放与测试。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

# 优先级约定：数值越小越紧急。
P0_URGENT = 0  # 硬件阈值告警等必须立即响应
P1_HIGH = 1
P2_USER = 2  # 用户直接消息
P3_NORMAL = 3  # 群消息 / 系统通知
P4_TASK = 4  # 定时任务
P5_LOW = 5  # 心跳等低价值信号
P6_NOISE = 6  # 可忽略的噪声消息
P7_STREAM = 7  # 高频原始采样流


@dataclass(order=True)
class Event:
    """一条待处理的信号。priority 越小越紧急。"""

    priority: int
    ts: float = field(default_factory=time.time)
    source: str = ""
    kind: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    ttl: float | None = None

    def expired(self, now: float | None = None) -> bool:
        if self.ttl is None:
            return False
        return (now if now is not None else time.time()) - self.ts > self.ttl

    @property
    def label(self) -> str:
        return f"{self.source}/{self.kind}"

    def to_dict(self) -> dict[str, Any]:
        """序列化为 JSON 兼容字典（用于 JSONL 回放流）。"""
        return {
            "priority": self.priority,
            "ts": self.ts,
            "source": self.source,
            "kind": self.kind,
            "payload": dict(self.payload),
            "ttl": self.ttl,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Event":
        missing = [k for k in ("priority", "ts", "source", "kind") if k not in data]
        if missing:
            raise ValueError(f"事件缺少字段: {missing}")
        return cls(
            priority=int(data["priority"]),
            ts=float(data["ts"]),
            source=str(data["source"]),
            kind=str(data["kind"]),
            payload=dict(data.get("payload") or {}),
            ttl=None if data.get("ttl") is None else float(data["ttl"]),
        )
