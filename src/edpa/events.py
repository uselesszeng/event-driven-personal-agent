"""事件模型：统一多源信号的表示。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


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
