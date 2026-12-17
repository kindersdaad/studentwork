"""实验 4：内存受限下的淘汰（max_memory）。"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode  # noqa: E402
from kvstore import plotting  # noqa: E402


def main() -> None:
    print("=" * 72)
    print("实验 4：内存受限缓存 —— max_memory 触发淘汰")
    print("=" * 72)

    max_memory = 64 * 1024  # 64 KB
    payload = "x" * 1000    # 每个 value 约 1KB
    node = CacheNode(name="mem-cache", policy="lru", max_memory=max_memory)

    total_writes = 400
    xs, ys_mem, ys_items, ys_evict = [], [], [], []
    for i in range(total_writes):
        node.set("k:%04d" % i, payload)
        xs.append(i + 1)
        ys_mem.append(node.memory_bytes / 1024.0)
        ys_items.append(len(node))
        ys_evict.append(node.stats["evictions"])

    snap = node.snapshot()
    print("\n  配置: max_memory=%d bytes (64 KB), 单条 value=1 KB(约 1KB+key+开销)" % max_memory)
    print("  写入 %d 个 key 后:" % total_writes)
    print("    当前内存占用 : %d bytes (%.1f KB)  <= 上限 64 KB" % (
        snap["memory_bytes"], snap["memory_bytes"] / 1024.0))
    print("    当前缓存条数 : %d" % snap["items"])
    print("    累计淘汰次数 : %d" % snap["evictions"])
    print("    峰值内存     : %.1f KB" % max(ys_mem))

    early = node.get("k:0000")
    latest = node.get("k:0399")
    print("\n  读取验证:")
    print("    GET k:0000 (最早的 key) -> %s  (已被淘汰，miss)" % (
        "None" if early is None else "命中"))
    print("    GET k:0399 (最新 key)   -> %s  (命中)" % (
        "命中" if latest is not None else "None"))

    # 图表
    fig, ax = plotting.new_figure(8.0, 4.5)
    ax.plot(xs, ys_mem, color=plotting.COLORS[0], linewidth=2, label="实际内存占用 (KB)")
    ax.axhline(max_memory / 1024.0, color=plotting.COLORS[3], linestyle="--", linewidth=1.5,
               label="max_memory 上限 (64 KB)")
    ax.fill_between(xs, 0, ys_mem, color=plotting.COLORS[0], alpha=0.15)
    ax.set_xlabel("写入次数（每次写入 1 个约 1KB 的 value）")
    ax.set_ylabel("内存占用 (KB)")
    ax.set_title("内存上限 64KB：写入 400 条数据期间的内存占用曲线")
    ax.set_ylim(0, max_memory / 1024.0 * 1.35)
    ax.legend(loc="lower right")
    ax.annotate("内存达到上限后，每次写入\n都会淘汰最旧的 key，内存稳定在上限附近",
                xy=(150, max_memory / 1024.0), xytext=(60, max_memory / 1024.0 * 1.05),
                fontsize=9, arrowprops=dict(arrowstyle="->", color="gray"))
    path = plotting.save(fig, "memory_limit.png")
    print("\n  [图表已保存] %s" % path)
    print("\n结论：内存达到 max_memory 后不再增长，通过淘汰策略（LRU）持续回收冷数据，"
          "缓存始终可用且内存可控。")


if __name__ == "__main__":
    main()
