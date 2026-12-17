"""时钟抽象。

缓存 TTL 必须使用单调时钟（monotonic）计算到期时间，而不是 wall clock
（time.time()）。否则当系统时间被 NTP 校正、手动修改或发生回拨时，
TTL 会被错误地拉长或缩短（故障模型：“系统时间突然倒退一分钟”）。
"""
from __future__ import annotations

import time


class Clock:
    """时钟接口：返回单调递增的秒数。"""

    def now(self) -> float:
        raise NotImplementedError


class MonotonicClock(Clock):
    """生产使用的时钟：time.monotonic()，不受系统时间调整影响。"""

    def now(self) -> float:
        return time.monotonic()


class WallClock(Clock):
    """墙钟（time.time()），仅用于对比实验：演示时间回拨时 TTL 失效。"""

    def now(self) -> float:
        return time.time()


class SimulatedClock(Clock):
    """可控时钟：用于单元测试与确定性演示（可加速、可回拨）。"""

    def __init__(self, start: float = 0.0) -> None:
        self._t = float(start)

    def now(self) -> float:
        return self._t

    def advance(self, seconds: float) -> None:
        """时间前进（模拟正常流逝）。"""
        self._t += seconds

    def rollback(self, seconds: float) -> None:
        """时间回拨（模拟系统时间被调小）。"""
        self._t -= seconds
