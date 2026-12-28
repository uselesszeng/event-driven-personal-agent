# Event-Driven Personal Agent（课题 5.1 备选）

魔搭 AI 公开赛 2027 · 课题 5.1「低并发模型下的事件驱动 Personal Agent 框架与高频信号处理」备选参赛仓库。
主选课题 5.2 见 https://github.com/uselesszeng/hybrid-cu-engine （CNB 主仓镜像）。

本仓库用于提前完成 5.1 的准备工作：事件模型、路由策略、增量上下文与回放基准，使课题切换成本最低。

## 课题要点（来自赛事说明）

- 低并发本地模型（端侧小模型）下处理多源高频异步信号
- 3+ 模态信号源（含 1 个外部硬件，可用模拟流）
- 事件结构与增量上下文、过滤 / 合并 / 插队路由、Chat 动态定制、非阻塞架构、回放基准
- 硬指标：Token 消耗降低 80%

## 目录

```
src/edpa/            框架骨架
  events.py          事件模型（Event / SignalSource / 优先级）
  merge.py           过滤、合并、插队路由（纯函数、可测试）
  context.py         增量上下文与压缩预算
  bus.py             非阻塞事件总线（asyncio）
signals/             信号源适配器（模拟流：定时、消息、外部硬件）
bench/               回放基准与 Token 计数
tests/               确定性测试
docs/proposal-5.1.md 开题提案
```

## 本地运行

```sh
python -m unittest discover -s tests -v
python -m edpa.demo            # 需要 PYTHONPATH=src
```

模型侧使用任意 OpenAI 兼容端点（本地小模型即可），不在仓库内放置任何密钥。

## 许可

Apache-2.0
