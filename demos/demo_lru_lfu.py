"""实验 3：LRU 与 LFU 淘汰策略对比。"""
from __future__ import annotations

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode  # noqa: E402
from kvstore import plotting  # noqa: E402


def deterministic_demo(policy: str):
    """容量=3 的确定性访问序列，展示两种策略淘汰结果的差异。"""
    evicted = []
    node = CacheNode(
        name="demo-" + policy,
        policy=policy,
        max_items=3,
        on_evict=lambda key, reason: evicted.append(key),
    )
    actions = []
    node.set("A", "a")
    actions.append("SET A")
    for _ in range(4):
        node.get("A")
    actions.append("GET A x4")
    node.set("B", "b")
    actions.append("SET B")
    node.set("C", "c")
    actions.append("SET C")
    actions.append("SET D  -> 触发淘汰")
    node.set("D", "d")
    return actions, evicted, node.keys()


def build_workload(seed: int = 2026, hot_n: int = 20, cold_n: int = 500,
                   requests: int = 8000, hot_ratio: float = 0.6):
    """构造读多写少 + 热点的访问序列：60% 访问 20 个热点 key（头部更热），
    40% 访问 500 个冷 key（模拟扫描 / 长尾请求）。"""
    rng = random.Random(seed)
    hot_keys = ["hot:%02d" % i for i in range(hot_n)]
    cold_keys = ["cold:%03d" % i for i in range(cold_n)]
    hot_weights = [1.0 / (i + 1) for i in range(hot_n)]
    trace = []
    for _ in range(requests):
        if rng.random() < hot_ratio:
            trace.append(rng.choices(hot_keys, weights=hot_weights, k=1)[0])
        else:
            trace.append(rng.choice(cold_keys))
    return trace


def run_trace(policy: str, trace, capacity: int):
    node = CacheNode(name=policy, policy=policy, max_items=capacity)
    for key in trace:
        value = node.get(key)
        if value is None:
            node.set(key, "value-of-" + key)  # 模拟回源后写入缓存
    snap = node.snapshot()
    total = snap["hits"] + snap["misses"]
    hit_rate = snap["hits"] / total * 100.0
    return hit_rate, snap


def main() -> None:
    print("=" * 72)
    print("实验 3：LRU vs LFU 淘汰策略")
    print("=" * 72)

    # ---------- 确定性序列 ----------
    print("\n[Part A] 小序列对比（容量=3）")
    print("  访问序列：SET A -> GET A x4 -> SET B -> SET C -> SET D(触发淘汰)")
    print("  (淘汰前 LRU 顺序: A 最旧；LFU 频次: A=5, B=1, C=1)")
    for policy in ("lru", "lfu"):
        _, evicted, final_keys = deterministic_demo(policy)
        print("  %-3s: 淘汰 key = %-4s  当前缓存 = %s" % (
            policy.upper(), ",".join(evicted), sorted(final_keys)))
    print("  说明：LRU 淘汰了“最久未访问但很热”的 A；LFU 保护了高频 key A，淘汰冷 key B。")

    # ---------- 热点负载 ----------
    capacity = 20
    trace = build_workload()
    print("\n[Part B] 热点负载下的命中率（容量=%d，请求=%d，60%% 热点 + 40%% 冷 key 扫描）" % (
        capacity, len(trace)))

    results = []
    for policy in ("lru", "lfu"):
        hit_rate, snap = run_trace(policy, trace, capacity)
        results.append((policy, hit_rate, snap))
        print("  %-3s: 命中率=%.2f%%  hits=%d misses=%d evictions=%d 内存=%d bytes" % (
            policy.upper(), hit_rate, snap["hits"], snap["misses"],
            snap["evictions"], snap["memory_bytes"]))

    lru_rate = results[0][1]
    lfu_rate = results[1][1]
    print("\n  命中率提升：LFU 比 LRU 高 %.2f 个百分点" % (lfu_rate - lru_rate))
    print("  原因：冷 key 扫描会把 LRU 中只访问过一次的热点 key 挤出；"
          "LFU 按频次淘汰，保护了热点数据。")
    print("  取舍：LFU 需要维护频次；热点发生变化时旧热点频次高难以淘汰，可加衰减/窗口。")

    # ---------- 图表 ----------
    fig, ax = plotting.new_figure(7.5, 4.5)
    names = ["LRU", "LFU"]
    values = [lru_rate, lfu_rate]
    bars = ax.bar(names, values, color=plotting.COLORS[:2], width=0.45)
    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, val + 0.8, "%.2f%%" % val,
                ha="center", va="bottom", fontsize=12, fontweight="bold")
    ax.set_ylabel("命中率 (%)")
    ax.set_title("热点负载下 LRU 与 LFU 命中率对比\n(容量 20，8000 次请求，60% 热点 + 40% 冷 key 扫描)")
    ax.set_ylim(0, max(values) * 1.25)
    path = plotting.save(fig, "lru_vs_lfu.png")
    print("\n  [图表已保存] %s" % path)


if __name__ == "__main__":
    main()
