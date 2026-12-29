# 演示页

`index.html` 是**单文件、零外部依赖**的演示页（不引用 CDN、外链字体或图片），直接双击用浏览器打开即可。

展示内容（中文界面，coder176 色系）：

1. **信号流入**：消息 / 定时 / 外部硬件三个模拟信号源的事件逐批到达
2. **事件总线**：本批到达 → TTL 过期 / 溢出丢弃 → 同类合并 → 按优先级插队 → 逐条调用假模型
3. **上下文预算**：本次模型输入的构成（系统提示 / 历史 / 当前事件），预算线与超出部分
4. **Token 对比**：基线 vs 当前配置的总 token、调用次数、平均上下文、按时完成率，以及累计 token 随模拟时间变化的曲线

操作：

- **播放 / 暂停 / 步进 / 重置**：按“模拟秒 / 真实秒”推进（速度可调），所有配置的播放时长一致
- **三个开关**：同类合并、上下文预算、插队路由，可任意组合（共 8 种），页面即时切换到对应轨迹
- 演示页里的“基线”= 三个开关全部关闭（全量上下文 + 先进先出 + 不合并，但仍保留 TTL 过滤与队列上限）；
  `bench/replay.py` 的 `baseline` 还会额外关闭 TTL 过滤与队列上限，所以数字不完全相同

## 数据来源

页面内嵌的数据**全部来自 `bench/replay.py` 的真实回放输出**（种子 7，30 秒事件流，342 条事件），
由 `demo/build_demo.py` 生成并注入到 `index.html` 的 `// DATA-BEGIN` 与 `// DATA-END` 之间。
延迟是按事件时间戳模拟的，不是真实模型的测量值；Token 为确定性估算值。

## 用自己的数据替换

1. 修改 `bench/streams/default.jsonl`（用 `python signals/gen_stream.py --seed <种子> --duration <秒> --out ...` 生成），
   或直接修改 `demo/build_demo.py` 里的 `DEMO_PARAMS`
2. 在仓库根目录运行：

   ```sh
   python demo/build_demo.py            # 对 8 种开关组合各回放一遍并注入 index.html
   python demo/build_demo.py --check    # 只打印各组合的数字，不写文件
   ```

3. 刷新浏览器即可。`index.html` 中 `DATA-BEGIN` / `DATA-END` 之外的页面代码不会被覆盖，可以放心改样式与布局。

如果只想换事件流而不换页面参数，也可以直接把 `bench/replay.py --trace` 输出的轨迹整理成同样的结构后替换 `window.EDPA_DATA`。
