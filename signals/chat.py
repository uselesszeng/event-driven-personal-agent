"""消息类信号源：模拟 IM 与系统通知。

特征：
- 泊松到达（平均 ``rate`` 条/秒），可配置
- 以 ``burst_prob`` 的概率出现**突发**：同一会话短时间内连发多条
- 以 ``duplicate_prob`` 的概率出现**重复**：刚发过的消息在 0.3 秒后再发一遍
- ``noise_ratio`` 比例的消息是低价值噪声（"收到"、"好的" 之类），TTL 很短

信号源只负责产出 ``edpa.events.Event``，不关心路由与上下文。
所有随机数来自调用方传入的 ``random.Random``，同一种子可完整复现。
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import dataclass

from edpa.events import P2_USER, P3_NORMAL, P6_NOISE, Event

SENDERS = ("user_a", "user_b", "user_c")
CONVERSATIONS = ("direct", "group-project", "group-family")
TEXT_HIGH = (
    "帮我看下今天的日程安排",
    "提醒我 15 分钟后参加会议",
    "把这段话翻译成英文：会议纪要已同步",
    "查一下明天去上海的票价",
    "总结一下刚才的讨论要点",
)
TEXT_MID = (
    "文档已经更新到共享目录",
    "今晚的聚会改到 19:30",
    "快递到了，放在前台",
    "这个方案我觉得可以，细节见附件",
    "下周一的评审请提前准备材料",
)
TEXT_NOISE = ("收到", "好的", "👍", "哈哈哈", "在吗", "+1", "。。", "辛苦了")


def _r(x: float) -> float:
    return round(x, 3)


@dataclass
class ChatSource:
    name: str = "chat"
    rate: float = 0.5  # 平均每秒消息数
    noise_ratio: float = 0.3  # 低价值噪声占比
    burst_prob: float = 0.08  # 一次到达变成突发的概率
    burst_size: tuple[int, int] = (3, 6)
    burst_gap: float = 0.15  # 突发内消息间隔（秒）
    duplicate_prob: float = 0.2  # 非噪声消息被重复发送的概率
    duplicate_gap: float = 0.3
    ttl_high: float = 25.0
    ttl_mid: float = 30.0
    ttl_noise: float = 4.0

    def generate(self, duration: float, rng: random.Random) -> Iterator[Event]:
        events: list[Event] = []
        msg_id = 0

        def make(ts: float, kind: str, priority: int, text: str, sender: str, conv: str, value: str, ttl: float, **extra: object) -> Event:
            nonlocal msg_id
            msg_id += 1
            payload = {"text": text, "sender": sender, "conversation": conv, "value": value, "msg_id": msg_id, **extra}
            return Event(priority=priority, ts=_r(ts), source="chat", kind=kind, payload=payload, ttl=ttl)

        t = rng.expovariate(self.rate)
        while t < duration:
            if rng.random() < self.burst_prob:
                n = rng.randint(*self.burst_size)
                conv = rng.choice(CONVERSATIONS[1:])
                for k in range(n):
                    sender = rng.choice(SENDERS)
                    text = rng.choice(TEXT_MID)
                    events.append(make(t + k * self.burst_gap, "chat.group", P3_NORMAL, text, sender, conv, "mid", self.ttl_mid))
                t += n * self.burst_gap
            else:
                r = rng.random()
                if r < self.noise_ratio:
                    e = make(t, "chat.noise", P6_NOISE, rng.choice(TEXT_NOISE), rng.choice(SENDERS), rng.choice(CONVERSATIONS), "low", self.ttl_noise)
                    events.append(e)
                else:
                    high_share = 0.4
                    is_high = rng.random() < high_share
                    if is_high:
                        e = make(t, "chat.message", P2_USER, rng.choice(TEXT_HIGH), rng.choice(SENDERS), "direct", "high", self.ttl_high)
                    else:
                        kind, conv = ("chat.notify", "system") if rng.random() < 0.3 else ("chat.group", rng.choice(CONVERSATIONS[1:]))
                        e = make(t, kind, P3_NORMAL, rng.choice(TEXT_MID), rng.choice(SENDERS) if kind == "chat.group" else "system_notify", conv, "mid", self.ttl_mid)
                    events.append(e)
                    if rng.random() < self.duplicate_prob:
                        dup = Event(priority=e.priority, ts=_r(t + self.duplicate_gap), source=e.source, kind=e.kind, payload={**e.payload, "msg_id": e.payload["msg_id"] + 100000, "dup": True}, ttl=e.ttl)
                        events.append(dup)
                        msg_id += 1
            t += rng.expovariate(self.rate)
        events.sort(key=lambda e: (e.ts, e.payload["msg_id"]))
        return iter(events)
