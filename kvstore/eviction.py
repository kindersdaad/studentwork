"""淘汰策略：LRU 与 LFU。

设计说明：
- 策略对象只负责维护元数据（访问顺序 / 访问频次）并选出淘汰 victim；
- 真正的删除与内存统计由 CacheNode 完成；
- `select_victim(exclude=...)` 支持在淘汰时保护刚刚写入的 key。

LFU 采用“频次 + LRU tie-break”：频次相同时淘汰最久未访问的那个，
避免低频新 key 大量涌入时淘汰掉刚写入的数据。
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Dict, Optional

_TIE_TYPE = "OrderedDict[str, None]"


class EvictionPolicy:
    """淘汰策略基类。"""

    name = "base"

    def on_insert(self, key: str) -> None:  # pragma: no cover - 接口
        raise NotImplementedError

    def on_access(self, key: str) -> None:  # pragma: no cover - 接口
        raise NotImplementedError

    def on_remove(self, key: str) -> None:  # pragma: no cover - 接口
        raise NotImplementedError

    def select_victim(self, exclude: Optional[str] = None) -> Optional[str]:  # pragma: no cover
        raise NotImplementedError

    def reset(self) -> None:  # pragma: no cover - 接口
        raise NotImplementedError


class LRUPolicy(EvictionPolicy):
    """最近最少使用：用 OrderedDict 维护访问顺序，头部为最旧。"""

    name = "lru"

    def __init__(self) -> None:
        self._order: "OrderedDict[str, None]" = OrderedDict()

    def on_insert(self, key: str) -> None:
        self._order.pop(key, None)
        self._order[key] = None

    def on_access(self, key: str) -> None:
        if key in self._order:
            self._order.move_to_end(key)

    def on_remove(self, key: str) -> None:
        self._order.pop(key, None)

    def select_victim(self, exclude: Optional[str] = None) -> Optional[str]:
        for key in self._order:
            if key != exclude:
                return key
        return None

    def reset(self) -> None:
        self._order.clear()


class LFUPolicy(EvictionPolicy):
    """最不经常使用：频次最低者淘汰，频次相同按最久未访问淘汰。"""

    name = "lfu"

    def __init__(self) -> None:
        self._freq: Dict[str, int] = {}
        self._ties: "OrderedDict[str, None]" = OrderedDict()

    def on_insert(self, key: str) -> None:
        self._freq[key] = 1
        self._ties.pop(key, None)
        self._ties[key] = None

    def on_access(self, key: str) -> None:
        if key in self._freq:
            self._freq[key] += 1
            self._ties.move_to_end(key)

    def on_remove(self, key: str) -> None:
        self._freq.pop(key, None)
        self._ties.pop(key, None)

    def select_victim(self, exclude: Optional[str] = None) -> Optional[str]:
        best_key: Optional[str] = None
        best_freq: Optional[int] = None
        for key in self._ties:  # 插入顺序即最近访问顺序，天然提供 LRU tie-break
            if key == exclude:
                continue
            freq = self._freq[key]
            if best_freq is None or freq < best_freq:
                best_key, best_freq = key, freq
                if freq == 1:
                    break  # 已经是最低频次，且当前就是最早插入的，不可能更优
        return best_key

    def reset(self) -> None:
        self._freq.clear()
        self._ties.clear()


POLICIES = {
    "lru": LRUPolicy,
    "lfu": LFUPolicy,
}


def make_policy(name: str) -> EvictionPolicy:
    try:
        return POLICIES[name.lower()]()
    except KeyError:
        raise ValueError("unknown eviction policy: %r (expected 'lru' or 'lfu')" % (name,))
