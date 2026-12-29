# 信号源适配器

三个模拟信号源（对应课题要求 3+ 模态，含 1 个外部硬件），统一产出 `edpa.events.Event`。
适配器只负责产出事件，不关心路由与上下文。所有随机数来自按种子派生的 `random.Random`，同一种子可完整复现。

| 模块 | 来源 | 事件类型 | 特征 |
| --- | --- | --- | --- |
| `chat.py` | IM / 系统通知 | `chat.message`（P2）、`chat.group` / `chat.notify`（P3）、`chat.noise`（P6） | 泊松到达、突发（同一会话连发）、重复（0.3 s 后重发）、可配置噪声占比 |
| `timer.py` | 定时任务 | `timer.task`（P4）、`timer.tick` 心跳（P5） | 固定周期 + 抖动 |
| `hw_sim.py` | 外部硬件传感器**模拟流** | `hw.sample`（P7，高频）、`hw.alert`（P0，上穿阈值时一次） | 正弦基线 + 确定性噪声 + 随机尖峰；真机接入时用同一接口替换 |

每个源实现 `generate(duration, rng) -> Iterator[Event]`，`ts` 为相对流开始的秒数。

## 生成回放流

```sh
python signals/gen_stream.py --seed 2027 --duration 60 --chat-rate 0.5 --noise-ratio 0.3 --hw-sample-rate 10 --out bench/streams/default.jsonl
```

首行是 `{"_meta": {...}}` 元信息，之后每行一个事件（`Event.to_dict()`）。`signals.read_jsonl(path)` 读回 `(meta, events)`。
仓库自带的 `bench/streams/default.jsonl` 即由上面这条命令生成（926 条事件）。

在 Python 里调用：`from signals import build_stream; meta, events = build_stream(seed=2027, duration=60)`。
需要 `PYTHONPATH=src`（或从仓库根目录运行）。
