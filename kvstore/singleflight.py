"""SingleFlight：合并对同一个 key 的并发回源请求，防止缓存击穿。

原理（参考 Go 的 singleflight）：
- 第一个到达的请求成为 leader，真正执行 loader（回源）；
- 同一时刻到达、key 相同的其它请求成为 follower，等待 leader 的结果；
- leader 完成后把结果分发给所有 follower，并清理记录。

与“给 key 加互斥锁”的区别：
- 互斥锁会让 follower 串行等待并重复检查缓存；不同 key 之间也可能互相阻塞；
- singleflight 只合并同一 key 的请求，不同 key 完全并行，且 follower 直接复用结果。
"""
from __future__ import annotations

import threading
from typing import Any, Callable, Dict


class _Call:
    __slots__ = ("event", "result", "error", "shared")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.result: Any = None
        self.error: BaseException = None  # type: ignore[assignment]
        self.shared = 1


class SingleFlight:
    """按 key 合并并发调用。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._calls: Dict[str, _Call] = {}
        # 统计：exec_count = 真正执行 fn 的次数；shared_count = 被合并的请求数
        self.exec_count = 0
        self.shared_count = 0

    def do(self, key: str, fn: Callable[[], Any]) -> Any:
        """执行 fn；若同一 key 已有进行中的调用则等待并复用其结果。"""
        with self._lock:
            call = self._calls.get(key)
            leader = call is None
            if leader:
                call = _Call()
                self._calls[key] = call
                self.exec_count += 1
            else:
                call.shared += 1
                self.shared_count += 1

        if not leader:
            call.event.wait()
            if call.error is not None:
                raise call.error
            return call.result

        try:
            call.result = fn()
        except BaseException as exc:  # noqa: BLE001 - 需要把异常传递给所有 follower
            call.error = exc
            raise
        finally:
            # 必须在唤醒 follower 之前清理，保证后续请求可以发起新的回源
            with self._lock:
                self._calls.pop(key, None)
            call.event.set()
        return call.result
