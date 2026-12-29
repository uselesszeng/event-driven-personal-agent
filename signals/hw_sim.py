"""外部硬件传感器**模拟流**（真机接入时用同一接口替换）。

模拟一个环境传感器的采样：
- 以 ``sample_rate`` Hz 产出高频原始读数 ``hw.sample``（最低优先级、短 TTL）
- 叠加正弦基线 + 确定性伪随机噪声，并按 ``spike_rate`` 随机插入尖峰
- 读数上穿 ``threshold`` 的瞬间产出一次 ``hw.alert``（最高优先级、短 TTL）

噪声用时间戳的确定性哈希生成，不消耗随机数，因此改变采样率不会改变尖峰时刻。
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterator
from dataclasses import dataclass

from edpa.events import P0_URGENT, P7_STREAM, Event


def _noise_at(t: float) -> float:
    """与时间戳绑定的确定性伪随机数，范围 [-1, 1)。"""
    frac = (math.sin(t * 12.9898 + 78.233) * 43758.5453) % 1.0
    return 2.0 * frac - 1.0


@dataclass
class HwSimSource:
    name: str = "hw"
    sensor: str = "temp"
    sample_rate: float = 10.0
    base: float = 22.0
    amplitude: float = 1.5
    period: float = 20.0
    noise: float = 0.2
    threshold: float = 25.0
    spike_rate: float = 0.05  # 平均每秒尖峰次数
    spike_duration: float = 1.5
    spike_height: float = 5.0
    sample_ttl: float = 2.0
    alert_ttl: float = 5.0

    @property
    def source(self) -> str:
        return f"hw.{self.sensor}"

    def spikes(self, duration: float, rng: random.Random) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        t = rng.expovariate(self.spike_rate)
        while t < duration:
            out.append((t, t + self.spike_duration))
            t += rng.expovariate(self.spike_rate)
        return out

    def value_at(self, t: float, spikes: list[tuple[float, float]]) -> float:
        v = self.base + self.amplitude * math.sin(2 * math.pi * t / self.period) + self.noise * _noise_at(t)
        if any(s <= t < e for s, e in spikes):
            v += self.spike_height
        return round(v, 2)

    def generate(self, duration: float, rng: random.Random) -> Iterator[Event]:
        spikes = self.spikes(duration, rng)
        events: list[Event] = []
        alert_open = False
        for k in range(int(duration * self.sample_rate)):
            t = round(k / self.sample_rate, 3)
            v = self.value_at(t, spikes)
            events.append(Event(priority=P7_STREAM, ts=t, source=self.source, kind="hw.sample", payload={"sensor": self.sensor, "value": v}, ttl=self.sample_ttl))
            over = v >= self.threshold
            if over and not alert_open:
                events.append(Event(priority=P0_URGENT, ts=t, source=self.source, kind="hw.alert", payload={"sensor": self.sensor, "value": v, "threshold": self.threshold}, ttl=self.alert_ttl))
            alert_open = over
        return iter(events)
