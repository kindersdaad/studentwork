"""实验 1：TTL 过期（惰性删除 + 主动清理）。"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode  # noqa: E402


def main() -> None:
    print("=" * 72)
    print("实验 1：TTL 过期 —— 惰性删除 + 主动清理")
    print("=" * 72)

    node = CacheNode(name="cache-1", policy="lru", max_items=100)

    # ---------- Part A：惰性删除 ----------
    print("\n[Part A] 惰性删除：访问到过期 key 时才真正移除")
    print("  SET session:alice = 'logged_in'  TTL=2.0s")
    node.set("session:alice", "logged_in", ttl=2.0)
    t0 = time.monotonic()

    value = node.get("session:alice")
    print("  t=%.2fs  GET session:alice -> %r  (命中, 剩余 TTL=%s)" % (
        time.monotonic() - t0, value, "%.2fs" % node.ttl_remaining("session:alice")))
    print("          stats: hits=%d misses=%d expired=%d items=%d" % (
        node.stats["hits"], node.stats["misses"], node.stats["expired"], len(node)))

    time.sleep(2.1)
    value = node.get("session:alice")
    print("  t=%.2fs  GET session:alice -> %r  (已过期 -> miss，条目被惰性删除)" % (
        time.monotonic() - t0, value))
    print("          stats: hits=%d misses=%d expired=%d items=%d" % (
        node.stats["hits"], node.stats["misses"], node.stats["expired"], len(node)))

    # ---------- Part B：主动清理 ----------
    print("\n[Part B] 主动清理：purge_expired() 扫描并回收过期条目，释放内存")
    for i in range(5):
        node.set("tmp:%d" % i, "payload-" + "x" * 200, ttl=1.0)
    for i in range(2):
        node.set("keep:%d" % i, "permanent", ttl=None)

    before_items, before_mem = len(node), node.memory_bytes
    print("  写入 5 个 TTL=1.0s 的临时 key + 2 个永久 key")
    print("  清理前: items=%d  memory=%d bytes" % (before_items, before_mem))

    time.sleep(1.1)
    removed = node.purge_expired()
    print("  等待 1.1s 后执行 purge_expired() -> 清理了 %d 个过期 key" % removed)
    print("  清理后: items=%d  memory=%d bytes  剩余 keys=%s" % (
        len(node), node.memory_bytes, node.keys()))
    print("  释放内存: %d bytes" % (before_mem - node.memory_bytes))
    print("\n结论：TTL 到期后既可以通过访问惰性删除，也可以后台定时 purge 主动回收；"
          "过期条目占用的内存会被释放。")


if __name__ == "__main__":
    main()
