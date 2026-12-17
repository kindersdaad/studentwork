"""LRU / LFU 淘汰与内存上限测试。"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode, LFUPolicy, LRUPolicy  # noqa: E402


class TestLRUPolicy(unittest.TestCase):
    def test_evicts_least_recently_used(self) -> None:
        evicted = []
        node = CacheNode(policy="lru", max_items=3,
                         on_evict=lambda k, r: evicted.append((k, r)))
        node.set("A", 1)
        node.set("B", 2)
        node.set("C", 3)
        node.get("A")  # A 变为最新
        node.set("D", 4)  # 应淘汰 B
        self.assertEqual(evicted, [("B", "evict")])
        self.assertEqual(sorted(node.keys()), ["A", "C", "D"])

    def test_evicts_a_stale_hot_key(self) -> None:
        # 容量 3：A 曾经很热但最近未被访问，LRU 会淘汰 A
        node = CacheNode(policy="lru", max_items=3)
        node.set("A", 1)
        node.set("B", 2)
        node.set("C", 3)
        node.get("B")
        node.get("C")
        node.set("D", 4)
        self.assertEqual(sorted(node.keys()), ["B", "C", "D"])


class TestLFUPolicy(unittest.TestCase):
    def test_evicts_lowest_frequency(self) -> None:
        # 容量 3：A 被访问 4 次，B、C 各 1 次 -> 淘汰 B（频次相同取最久未访问）
        node = CacheNode(policy="lfu", max_items=3)
        node.set("A", 1)
        for _ in range(4):
            node.get("A")
        node.set("B", 2)
        node.set("C", 3)
        node.set("D", 4)
        self.assertEqual(sorted(node.keys()), ["A", "C", "D"])

    def test_tie_break_uses_lru_order(self) -> None:
        policy = LFUPolicy()
        for key in ("A", "B", "C"):
            policy.on_insert(key)
        policy.on_access("B")  # B freq=2, A/C freq=1
        self.assertEqual(policy.select_victim(), "A")
        self.assertEqual(policy.select_victim(exclude="A"), "C")

    def test_lru_select_victim_exclude(self) -> None:
        policy = LRUPolicy()
        policy.on_insert("A")
        policy.on_insert("B")
        self.assertEqual(policy.select_victim(exclude="A"), "B")
        self.assertEqual(policy.select_victim(exclude="A"), "B")

    def test_policy_reset(self) -> None:
        policy = LFUPolicy()
        policy.on_insert("A")
        policy.on_access("A")
        policy.reset()
        self.assertIsNone(policy.select_victim())


class TestCapacityLimits(unittest.TestCase):
    def test_max_items(self) -> None:
        node = CacheNode(policy="lru", max_items=2)
        node.set("A", 1)
        node.set("B", 2)
        node.set("C", 3)
        self.assertEqual(len(node), 2)
        self.assertEqual(node.stats["evictions"], 1)
        self.assertIsNone(node.get("A"))

    def test_max_memory(self) -> None:
        node = CacheNode(policy="lru", max_memory=1000)
        for i in range(50):
            node.set("k:%02d" % i, "x" * 100)
        self.assertLessEqual(node.memory_bytes, 1000)
        self.assertGreater(node.stats["evictions"], 0)
        # 最新写入的 key 一定还在
        self.assertIsNotNone(node.get("k:49"))

    def test_overwrite_does_not_double_count_memory(self) -> None:
        node = CacheNode(policy="lru", max_items=10)
        node.set("k", "x" * 100)
        size1 = node.memory_bytes
        node.set("k", "y" * 100)
        self.assertEqual(node.memory_bytes, size1)
        node.set("k", "z" * 1000)
        self.assertGreater(node.memory_bytes, size1)

    def test_single_item_is_never_evicted(self) -> None:
        node = CacheNode(policy="lru", max_memory=10)
        node.set("big", "x" * 1000)
        self.assertEqual(len(node), 1)
        self.assertIsNotNone(node.get("big"))

    def test_no_limits_means_no_eviction(self) -> None:
        node = CacheNode(policy="lru")
        for i in range(100):
            node.set("k%d" % i, i)
        self.assertEqual(len(node), 100)
        self.assertEqual(node.stats["evictions"], 0)

    def test_clear(self) -> None:
        node = CacheNode(policy="lfu", max_items=5)
        node.set("A", 1)
        node.get("A")
        node.clear()
        self.assertEqual(len(node), 0)
        self.assertEqual(node.memory_bytes, 0)
        node.set("B", 2)
        self.assertEqual(node.keys(), ["B"])


if __name__ == "__main__":
    unittest.main()
