"""缓存节点与 TTL 相关测试。"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode, SimulatedClock  # noqa: E402


class TestCacheNodeTTL(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = SimulatedClock(start=100.0)
        self.node = CacheNode(clock=self.clock, max_items=10)

    def test_set_and_get_hit(self) -> None:
        self.node.set("k", "v")
        self.assertEqual(self.node.get("k"), "v")
        self.assertEqual(self.node.stats["hits"], 1)
        self.assertEqual(self.node.stats["misses"], 0)

    def test_get_miss(self) -> None:
        self.assertIsNone(self.node.get("nope"))
        self.assertEqual(self.node.stats["misses"], 1)

    def test_delete(self) -> None:
        self.node.set("k", "v")
        self.assertTrue(self.node.delete("k"))
        self.assertFalse(self.node.delete("k"))
        self.assertIsNone(self.node.get("k"))
        self.assertEqual(self.node.stats["deletes"], 1)

    def test_ttl_expires_lazily_on_get(self) -> None:
        self.node.set("k", "v", ttl=5.0)
        self.clock.advance(4.9)
        self.assertEqual(self.node.get("k"), "v")
        self.clock.advance(0.2)  # now=105.1 > expire_at=105.0
        self.assertIsNone(self.node.get("k"))
        self.assertEqual(self.node.stats["expired"], 1)
        self.assertEqual(len(self.node), 0)

    def test_ttl_boundary_exact_expire(self) -> None:
        self.node.set("k", "v", ttl=5.0)
        self.clock.advance(5.0)  # now == expire_at -> 视为过期
        self.assertIsNone(self.node.get("k"))

    def test_default_ttl(self) -> None:
        node = CacheNode(clock=self.clock, default_ttl=2.0)
        node.set("k", "v")
        self.clock.advance(1.0)
        self.assertEqual(node.get("k"), "v")
        self.clock.advance(1.5)
        self.assertIsNone(node.get("k"))

    def test_ttl_none_means_no_expiry(self) -> None:
        self.node.set("k", "v")
        self.clock.advance(10_000.0)
        self.assertEqual(self.node.get("k"), "v")

    def test_overwrite_resets_ttl_and_memory(self) -> None:
        self.node.set("k", "v1", ttl=10.0)
        self.clock.advance(5.0)
        self.node.set("k", "v2-longer-value", ttl=3.0)
        self.assertEqual(self.node.ttl_remaining("k"), 3.0)
        self.clock.advance(3.0)
        self.assertIsNone(self.node.get("k"))
        # 覆盖写入后只剩一份记录，内存不应叠加
        self.assertEqual(self.node.memory_bytes, 0)

    def test_purge_expired_frees_memory(self) -> None:
        for i in range(5):
            self.node.set("tmp:%d" % i, "x" * 100, ttl=1.0)
        self.node.set("keep", "v")
        mem_before = self.node.memory_bytes
        self.assertGreater(mem_before, 0)
        self.clock.advance(1.0)
        removed = self.node.purge_expired()
        self.assertEqual(removed, 5)
        self.assertEqual(len(self.node), 1)
        self.assertEqual(self.node.keys(), ["keep"])
        self.assertLess(self.node.memory_bytes, mem_before)
        # 再次 purge 不会重复计数
        self.assertEqual(self.node.purge_expired(), 0)
        self.assertEqual(self.node.stats["expired"], 5)

    def test_ttl_remaining(self) -> None:
        self.node.set("k", "v", ttl=5.0)
        self.assertIsNone(self.node.ttl_remaining("missing"))
        self.assertAlmostEqual(self.node.ttl_remaining("k"), 5.0)
        self.clock.advance(2.0)
        self.assertAlmostEqual(self.node.ttl_remaining("k"), 3.0)
        self.node.set("forever", "v")
        self.assertIsNone(self.node.ttl_remaining("forever"))

    def test_ttl_immune_to_clock_rollback(self) -> None:
        # 模拟系统时间回拨 60s 时，单调时钟（由节点持有）继续前进
        wall = SimulatedClock(start=1_700_000_000.0)
        mono = SimulatedClock(start=0.0)
        node = CacheNode(clock=mono)
        node.set("k", "v", ttl=10.0)
        mono.advance(5.0)
        wall.rollback(60.0)  # 墙钟回拨，不影响单调时钟
        self.assertEqual(node.get("k"), "v")
        mono.advance(6.0)     # 真实时间超过 TTL
        self.assertIsNone(node.get("k"))

    def test_contains(self) -> None:
        self.node.set("k", "v", ttl=1.0)
        self.assertIn("k", self.node)
        self.clock.advance(1.0)
        self.assertNotIn("k", self.node)


if __name__ == "__main__":
    unittest.main()
