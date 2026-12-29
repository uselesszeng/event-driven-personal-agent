"""定时任务信号源：周期性任务提醒与低价值心跳。"""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import dataclass

from edpa.events import P4_TASK, P5_LOW, Event

# (任务名, 周期秒)
DEFAULT_TASKS: tuple[tuple[str, float], ...] = (
    ("喝水提醒", 30.0),
    ("站立活动", 45.0),
    ("检查收件箱", 60.0),
    ("日报草稿", 120.0),
)


@dataclass
class TimerSource:
    name: str = "timer"
    tasks: tuple[tuple[str, float], ...] = DEFAULT_TASKS
    jitter: float = 0.4  # 每个周期附加的随机抖动上限（秒）
    heartbeat: float = 5.0  # 心跳间隔（秒），0 表示关闭
    task_ttl: float = 30.0
    tick_ttl: float = 3.0

    def generate(self, duration: float, rng: random.Random) -> Iterator[Event]:
        events: list[Event] = []
        for task, interval in self.tasks:
            t = interval + rng.uniform(0, self.jitter)
            while t < duration:
                events.append(Event(priority=P4_TASK, ts=round(t, 3), source="timer", kind="timer.task", payload={"task": task, "due": round(t, 3)}, ttl=self.task_ttl))
                t += interval + rng.uniform(0, self.jitter)
        if self.heartbeat > 0:
            seq = 0
            t = self.heartbeat
            while t < duration:
                events.append(Event(priority=P5_LOW, ts=round(t, 3), source="timer", kind="timer.tick", payload={"seq": seq}, ttl=self.tick_ttl))
                seq += 1
                t += self.heartbeat
        events.sort(key=lambda e: (e.ts, e.kind))
        return iter(events)
