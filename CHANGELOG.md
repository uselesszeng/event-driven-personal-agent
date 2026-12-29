# Changelog

本文件记录项目的所有重要变更，格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。

## [Unreleased]

### Added

- 课题 5.1 备选仓库骨架：事件模型、过滤/合并/插队路由、增量上下文与预算压缩、非阻塞事件总线、三个模拟信号源说明、回放基准说明与开题提案
- 三个信号源适配器（消息/定时/硬件模拟流）与固定种子回放事件流生成
- 确定性 token 估算与计量器，增量上下文支持预算压缩、按类型预算与全量基线模式
- 回放基准：模拟时钟驱动总线 drain，确定性假模型，统计 token/延迟/完成率并支持 no_merge/no_budget/no_preempt 消融
- 单文件零依赖演示页：事件流入、合并/插队路由、上下文预算、token 对比，支持播放/步进与八种开关组合，数据由 build_demo.py 从真实回放注入
- README 补充运行方式、演示页说明与基准结果摘要，bench/signals README 写清口径与真实数字，提案补充已落地的评测口径
