# Event-Driven Personal Agent（课题 5.1 预研仓库）

魔搭 AI 公开赛 2027 · 课题 5.1「低并发模型下的事件驱动 Personal Agent 框架与高频信号处理」预研仓库（备选课题；主选 5.2，均已报名、等待初筛）。
主选课题 5.2 预研仓库见 https://github.com/uselesszeng/hybrid-cu-engine （CNB 主仓镜像）。

本仓库用于提前完成 5.1 的预研工作：事件模型、路由策略、增量上下文与回放基准，使课题切换成本最低。
作者：songge176。纯 Python 标准库，无网络、无模型调用，核心逻辑确定、可回放。

## 课题要点（来自赛事说明）

- 低并发本地模型（端侧小模型）下处理多源高频异步信号
- 3+ 模态信号源（含 1 个外部硬件，可用模拟流）
- 事件结构与增量上下文、过滤 / 合并 / 插队路由、Chat 动态定制、非阻塞架构、回放基准
- 硬指标：Token 消耗降低 80%

## 目录

```
src/edpa/            框架
  events.py          事件模型（Event / 优先级常量 / JSON 序列化）
  merge.py           过滤、合并、插队路由（纯函数、可测试）
  bus.py             非阻塞事件总线（asyncio），run 常驻 / drain 单批
  tokens.py          确定性 token 估算与计量器
  context.py         增量上下文：预算挑选、折叠摘要、按类型预算、全量基线模式
  demo.py            最小演示（三源 + 总线 + 预算上下文）
signals/             信号源适配器：chat.py / timer.py / hw_sim.py，gen_stream.py 生成固定种子的 JSONL 回放流
bench/replay.py      回放基准：模拟时钟 + 确定性假模型，Token / 延迟 / 完成率 + 消融开关
bench/reports/       回放报告（真实输出）
demo/index.html      单文件演示页（零外部依赖），demo/build_demo.py 用真实回放数据注入
tests/               确定性测试（44 项）
docs/proposal-5.1.md 课题提案（预研）
```

## 本地运行

```sh
set PYTHONPATH=src            # macOS / Linux 用 export PYTHONPATH=src
python -m unittest discover -s tests -v            # 44 项测试
python -m edpa.demo                                 # 最小演示
python bench/replay.py                              # 回放基准（默认流 + 全部消融），报告写到 bench/out/report.json
python bench/replay.py --ablation none,no_budget    # 只跑指定消融
python demo/build_demo.py                           # 重新生成演示页数据
```

直接用浏览器打开 `demo/index.html` 即可查看演示（播放 / 暂停 / 步进，可切换合并 / 预算 / 插队三个开关）。
模型侧可接任意 OpenAI 兼容端点（本地小模型即可），仓库内不放置任何密钥；回放基准不依赖模型。

## 演示页

`demo/index.html` 展示：事件流入 → 过滤 / 合并 / 插队路由 → 上下文预算 → Token 对比（基线 vs 当前配置），
内嵌数据来自 `bench/replay.py` 的真实输出（种子 7，30 秒，342 条事件）。替换数据的方法见 `demo/README.md`。

## 基准结果

口径见 `bench/README.md`。事件流：种子 2027，60 秒，926 条事件（硬件采样 840 条、消息 65 条、定时 13 条、告警 8 条）；
模拟处理器 500 tok/s，单并发。完整报告：`bench/reports/default.json`。

| 配置 | 总 token | 平均上下文 | 调用 | e2e 均值 | 紧急事件均值 | 按时完成率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 优化（合并 + 预算 + 插队） | 28,528 | 87.5 | 294 | 0.89 s | 0.86 s | 100% |
| 关闭合并 | 29,967 | 110.4 | 247 | 1.88 s | 1.31 s | 100% |
| 关闭预算压缩 | 45,520 | 859.2 | 52 | 9.59 s | 5.36 s | 69.2% |
| 关闭插队路由 | 28,483 | 87.4 | 294 | 0.85 s | 1.23 s | 100% |
| 无条件全量上下文 + 串行处理（基线） | 9,081,208 | 9,798.4 | 926 | 6,053.8 s | 7,635.8 s | 6.2% |

- 对无条件全量基线，总 token 降低 **99.69%**（9,081,208 → 28,528），模拟总耗时 18,174 s → 60.3 s
- 对只关闭预算压缩的对照（仍保留过滤与合并），总 token 降低 **37.3%**，按时完成率 69.2% → 100%
- 延迟全部是按事件时间戳**模拟**的，Token 是确定性**估算**值；两者都只用于策略之间的相对比较，不是真实模型的测量值

## 许可

Apache-2.0
