"""实验 2：系统时间回拨一分钟时，TTL 的行为。

对比：
- 错误实现：用 wall clock（time.time()）保存 expire_at
- 本实现：用单调时钟 time.monotonic() 保存 expire_at

场景：t=0 写入 key，TTL=10s；t=5s 时系统时间被 NTP 校正回拨 60 秒，
之后真实时间又过去了 6 秒（真实总耗时 11s，已经超过 TTL）。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode, SimulatedClock  # noqa: E402


def main() -> None:
    print("=" * 72)
    print("实验 2：系统时间回拨 60 秒 —— 墙钟 TTL vs 单调时钟 TTL")
    print("=" * 72)

    # 两个时钟：wall 代表系统墙钟（可被回拨），mono 代表单调时钟（只增不减）
    wall = SimulatedClock(start=1_700_000_000.0)
    mono = SimulatedClock(start=100.0)

    # 错误实现：朴素墙钟 TTL 字典
    naive_store = {}
    # 本实现：使用单调时钟的 CacheNode
    node = CacheNode(name="cache-mono", clock=mono)

    print("\n[t=0s] 写入 key='config:version'，TTL=10s")
    naive_store["config:version"] = (wall.now() + 10.0, "v1")
    node.set("config:version", "v1", ttl=10.0)

    print("\n[t=5s] 时间正常流逝 5 秒")
    wall.advance(5)
    mono.advance(5)
    naive_alive = wall.now() < naive_store["config:version"][0]
    mono_val = node.get("config:version")
    print("  墙钟实现: %s (now=%.1f < expire_at=%.1f)" % (
        "仍有效(错误地未过期)" if naive_alive else "已过期",
        wall.now(), naive_store["config:version"][0]))
    print("  本实现  : GET -> %r (命中)" % mono_val)

    print("\n[t=5s] 系统时间突然回拨 60 秒（NTP 校正 / 手动改时间）")
    wall.rollback(60)
    print("  墙钟 now=%.1f（倒退了 60s），单调时钟不受影响 now=%.1f" % (wall.now(), mono.now()))

    print("\n[t=11s] 真实时间又过去 6 秒（距写入已 11s > TTL=10s）")
    wall.advance(6)
    mono.advance(6)
    naive_alive = wall.now() < naive_store["config:version"][0]
    mono_val = node.get("config:version")
    print("  墙钟实现: now=%.1f, expire_at=%.1f -> %s" % (
        wall.now(), naive_store["config:version"][0],
        "仍判定有效（过期时间被错误延长了约 60s）" if naive_alive else "已过期"))
    print("  本实现  : GET -> %r -> %s" % (
        mono_val, "正确过期(miss)" if mono_val is None else "仍有效"))
    print("  本实现 stats: hits=%d misses=%d expired=%d" % (
        node.stats["hits"], node.stats["misses"], node.stats["expired"]))

    print("\n结论：TTL 必须基于单调时钟计算（time.monotonic()），"
          "系统时间回拨不会让已过期的缓存“复活”，也不会让正常缓存提前失效。")
    assert naive_alive is True and mono_val is None


if __name__ == "__main__":
    main()
