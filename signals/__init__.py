"""三个模拟信号源适配器 + 确定性回放流生成。

需要 ``PYTHONPATH=src``（或从仓库根目录以 ``python -m`` 方式运行）。
"""

from signals.chat import ChatSource
from signals.gen_stream import build_stream, read_jsonl, write_jsonl
from signals.hw_sim import HwSimSource
from signals.timer import TimerSource

__all__ = ["ChatSource", "TimerSource", "HwSimSource", "build_stream", "read_jsonl", "write_jsonl"]
