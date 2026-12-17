"""异步主从复制测试。"""
from __future__ import annotations

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode, Primary, Replica  # noqa: E402


def wait_until(pred, timeout: float = 5.0, interval: float = 0.005) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(interval)
    return pred()


class TestReplication(unittest.TestCase):
    def setUp(self) -> None:
        self.r1 = Replica("replica-1", CacheNode(name="replica-1"))
        self.r2 = Replica("replica-2", CacheNode(name="replica-2"))
        self.primary = Primary(
            node=CacheNode(name="primary"),
            replicas=[self.r1, self.r2],
            send_delay=0.0,
        )
        self.r1.start()
        self.r2.start()
        self.primary.start()

    def tearDown(self) -> None:
        self.primary.stop()
        self.r1.stop()
        self.r2.stop()

    def test_set_and_delete_propagate(self) -> None:
        for i in range(20):
            self.primary.set("k%d" % i, "v%d" % i)
        self.primary.delete("k0")
        self.assertTrue(wait_until(lambda: self.r1.last_seq >= 21 and self.r2.last_seq >= 21))
        self.assertEqual(len(self.r1.node), 19)
        self.assertIsNone(self.r1.node.get("k0"))
        self.assertEqual(self.r1.node.get("k5"), "v5")
        self.assertEqual(len(self.r2.node), 19)

    def test_partition_and_heal(self) -> None:
        self.primary.set("a", 1)
        self.assertTrue(wait_until(lambda: self.r1.last_seq >= 1))
        self.r1.link_up = False
        for i in range(10):
            self.primary.set("p%d" % i, i)
        time.sleep(0.1)
        self.assertEqual(self.r1.last_seq, 1)          # 分区期间不接收
        self.assertGreater(self.primary.lag(self.r1), 0)
        self.assertEqual(self.r2.last_seq, 11)         # 另一个副本不受影响
        self.r1.link_up = True
        self.assertTrue(wait_until(lambda: self.r1.last_seq >= 11))
        self.assertEqual(self.primary.lag(self.r1), 0)
        self.assertEqual(len(self.r1.node), 11)

    def test_crash_and_restart_rebuilds_from_oplog(self) -> None:
        for i in range(10):
            self.primary.set("k%d" % i, i)
        self.assertTrue(wait_until(lambda: self.r2.last_seq >= 10))
        self.r2.crash()
        self.assertEqual(len(self.r2.node), 0)         # 内存状态丢失
        self.assertEqual(self.r2.last_seq, 0)
        for i in range(10, 20):
            self.primary.set("k%d" % i, i)             # 主节点仍可写
        self.assertTrue(wait_until(lambda: self.r1.last_seq >= 20))
        self.r2.restart()
        self.assertTrue(wait_until(lambda: self.r2.last_seq >= 20))
        self.assertEqual(len(self.r2.node), 20)
        self.assertEqual(self.r2.node.get("k0"), 0)
        self.assertEqual(self.r2.node.get("k19"), 19)

    def test_duplicate_and_stale_messages_are_ignored(self) -> None:
        self.primary.set("k", "new-value")
        self.primary.set("k", "newer-value")
        self.assertTrue(wait_until(lambda: self.r1.last_seq >= 2))
        applied_before = self.r1.applied
        # 重复消息
        self.r1.inject({"seq": 2, "type": "set", "key": "k", "value": "newer-value", "ttl": None})
        # 迟到的旧消息（试图用旧值覆盖）
        self.r1.inject({"seq": 1, "type": "set", "key": "k", "value": "old-value", "ttl": None})
        self.assertTrue(wait_until(lambda: self.r1.ignored >= 2))
        self.assertEqual(self.r1.applied, applied_before)
        self.assertEqual(self.r1.node.get("k"), "newer-value")

    def test_ttl_is_sent_as_remaining_time(self) -> None:
        self.primary.set("temp", "v", ttl=0.25)
        self.assertTrue(wait_until(lambda: self.r1.last_seq >= 1))
        self.assertEqual(self.r1.node.get("temp"), "v")
        time.sleep(0.35)
        self.assertIsNone(self.r1.node.get("temp"))  # 副本上也会正常过期

    def test_snapshot(self) -> None:
        self.primary.set("k", "v")
        self.assertTrue(wait_until(lambda: self.r2.last_seq >= 1))
        snap = self.primary.snapshot()
        self.assertEqual(snap["primary_seq"], 1)
        self.assertEqual(len(snap["replicas"]), 2)
        self.assertEqual(snap["replicas"][0]["last_seq"], 1)


if __name__ == "__main__":
    unittest.main()
