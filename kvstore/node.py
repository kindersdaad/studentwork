"""单节点内存缓存。

特性：
- TTL 过期：惰性删除（get 时检查）+ 主动清理（purge_expired）
- 淘汰：LRU / LFU，可切换
- 容量限制：max_items（条数）与 max_memory（近似字节数）双重上限
- TTL 使用单调时钟，系统时间回拨不影响过期判断
- 线程安全：所有读写都在 RLock 内完成
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from .eviction import EvictionPolicy, make_policy
from .ttl import Clock, MonotonicClock

# 每条记录除 key/value 之外的框架开销（近似值，用于估算内存占用）
ENTRY_OVERHEAD = 64


def value_size(value: Any) -> int:
    """估算 value 占用的字节数。"""
    if isinstance(value, (bytes, bytearray)):
        return len(value)
    if isinstance(value, str):
        return len(value.encode("utf-8"))
    return len(repr(value).encode("utf-8"))


@dataclass
class Entry:
    value: Any
    expire_at: Optional[float]
    inserted_at: float
    freq: int = 0


class CacheNode:
    """带 TTL 与淘汰策略的内存缓存节点。"""

    def __init__(
        self,
        name: str = "cache",
        policy: str = "lru",
        max_items: Optional[int] = None,
        max_memory: Optional[int] = None,
        clock: Optional[Clock] = None,
        default_ttl: Optional[float] = None,
        on_evict: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.name = name
        self.clock: Clock = clock or MonotonicClock()
        self.policy: EvictionPolicy = (
            make_policy(policy) if isinstance(policy, str) else policy
        )
        self.max_items = max_items
        self.max_memory = max_memory
        self.default_ttl = default_ttl
        self._on_evict = on_evict
        self._data: Dict[str, Entry] = {}
        self._memory = 0
        self._lock = threading.RLock()
        self.stats: Dict[str, int] = {
            "hits": 0,
            "misses": 0,
            "sets": 0,
            "deletes": 0,
            "expired": 0,   # 因 TTL 到期被移除的条数
            "evictions": 0,  # 因容量 / 内存上限被淘汰的条数
        }

    # ------------------------------------------------------------------ 内部
    def _entry_size(self, key: str, value: Any) -> int:
        return ENTRY_OVERHEAD + len(key.encode("utf-8")) + value_size(value)

    def _drop(self, key: str, reason: str) -> bool:
        entry = self._data.pop(key, None)
        if entry is None:
            return False
        self._memory -= self._entry_size(key, entry.value)
        self.policy.on_remove(key)
        if reason == "expired":
            self.stats["expired"] += 1
        elif reason == "evict":
            self.stats["evictions"] += 1
        elif reason == "delete":
            self.stats["deletes"] += 1
        if self._on_evict is not None:
            self._on_evict(key, reason)
        return True

    @staticmethod
    def _is_expired(entry: Entry, now: float) -> bool:
        return entry.expire_at is not None and now >= entry.expire_at

    def _evict_if_needed(self, protected: Optional[str] = None) -> None:
        """容量或内存超限时循环淘汰，直到重新满足约束。"""
        while True:
            over_items = (
                self.max_items is not None and len(self._data) > self.max_items
            )
            over_mem = (
                self.max_memory is not None and self._memory > self.max_memory
            )
            if not (over_items or over_mem):
                return
            if len(self._data) <= 1:
                # 只剩最后一条（或为空）时不再淘汰，避免缓存被清空
                return
            victim = self.policy.select_victim(exclude=protected)
            if victim is None:
                return
            self._drop(victim, "evict")

    # ------------------------------------------------------------------ 读写
    def get(self, key: str) -> Any:
        """读取；不存在、已过期均返回 None。"""
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                self.stats["misses"] += 1
                return None
            now = self.clock.now()
            if self._is_expired(entry, now):
                # 惰性删除：访问到过期 key 时才真正移除
                self._drop(key, "expired")
                self.stats["misses"] += 1
                return None
            self.stats["hits"] += 1
            entry.freq += 1
            self.policy.on_access(key)
            return entry.value

    def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None:
        """写入；ttl 为 None 时使用 default_ttl（仍为 None 则永不过期）。"""
        with self._lock:
            if ttl is None:
                ttl = self.default_ttl
            now = self.clock.now()
            expire_at = now + ttl if ttl is not None else None
            old = self._data.pop(key, None)
            if old is not None:
                self._memory -= self._entry_size(key, old.value)
                self.policy.on_remove(key)
            self._data[key] = Entry(value=value, expire_at=expire_at, inserted_at=now)
            self._memory += self._entry_size(key, value)
            self.policy.on_insert(key)
            self.stats["sets"] += 1
            self._evict_if_needed(protected=key)

    def delete(self, key: str) -> bool:
        with self._lock:
            return self._drop(key, "delete")

    def ttl_remaining(self, key: str) -> Optional[float]:
        """返回剩余 TTL 秒数；永不过期或不存在返回 None。"""
        with self._lock:
            entry = self._data.get(key)
            if entry is None or entry.expire_at is None:
                return None
            return max(0.0, entry.expire_at - self.clock.now())

    def purge_expired(self) -> int:
        """主动清理所有已过期的 key，返回清理数量。"""
        with self._lock:
            now = self.clock.now()
            expired = [k for k, e in self._data.items() if self._is_expired(e, now)]
            for key in expired:
                self._drop(key, "expired")
            return len(expired)

    def clear(self) -> None:
        """清空内存状态（用于模拟节点重启后丢失内存数据）。"""
        with self._lock:
            self._data.clear()
            self._memory = 0
            self.policy.reset()

    # ------------------------------------------------------------------ 观测
    def keys(self) -> List[str]:
        with self._lock:
            return list(self._data.keys())

    def items(self) -> List[Tuple[str, Any]]:
        with self._lock:
            return [(k, e.value) for k, e in self._data.items()]

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    def __contains__(self, key: str) -> bool:
        with self._lock:
            entry = self._data.get(key)
            return entry is not None and not self._is_expired(entry, self.clock.now())

    @property
    def memory_bytes(self) -> int:
        with self._lock:
            return self._memory

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            snap: Dict[str, Any] = dict(self.stats)
            snap.update(
                name=self.name,
                items=len(self._data),
                memory_bytes=self._memory,
                policy=self.policy.name,
                max_items=self.max_items,
                max_memory=self.max_memory,
            )
            return snap
