"""临时缓存 KV Store（场景 8：临时缓存服务）。

模块说明：
- ttl: 时钟抽象（单调时钟 / 可模拟时钟）
- eviction: LRU / LFU 淘汰策略
- node: 单节点内存缓存（TTL + 淘汰 + 内存上限）
- singleflight: 缓存击穿防护（同 key 回源合并）
- replication: 异步主从复制（可注入分区 / 宕机 / 重复消息）
"""

from .node import CacheNode
from .ttl import Clock, MonotonicClock, SimulatedClock, WallClock
from .eviction import LRUPolicy, LFUPolicy, make_policy
from .singleflight import SingleFlight
from .replication import Primary, Replica

__all__ = [
    "CacheNode",
    "Clock",
    "MonotonicClock",
    "SimulatedClock",
    "WallClock",
    "LRUPolicy",
    "LFUPolicy",
    "make_policy",
    "SingleFlight",
    "Primary",
    "Replica",
]
