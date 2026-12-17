"""实验 5：缓存击穿（thundering herd / cache stampede）防护对比。

热点 key 过期瞬间，100 个并发请求同时打到缓存：
- 无保护      : 100 个请求全部回源
- 互斥锁      : 只有 1 个请求回源，其余等锁后命中缓存（全局锁，不同 key 也会互相阻塞）
- singleflight: 只有 1 个请求回源，其余请求直接复用同一次回源结果（不同 key 并行）
"""
from __future__ import annotations

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode, SingleFlight  # noqa: E402
from kvstore import plotting  # noqa: E402


class Origin:
    """模拟慢速回源（数据库 / 远端服务）。"""

    def __init__(self, delay: float = 0.15) -> None:
        self.delay = delay
        self.calls = 0
        self._lock = threading.Lock()

    def load(self, key: str) -> str:
        with self._lock:
            self.calls += 1
        time.sleep(self.delay)
        return "value-of-" + key


def run_mode(mode: str, threads: int = 100) -> dict:
    node = CacheNode(name="cache-" + mode, policy="lru", max_items=1000)
    origin = Origin(delay=0.15)
    sf = SingleFlight()
    global_lock = threading.Lock()
    hot_key = "hot:product:1"

    barrier = threading.Barrier(threads)
    latencies = [0.0] * threads
    results = [None] * threads

    def worker(idx: int) -> None:
        barrier.wait()  # 让所有线程尽量同时发起请求
        t0 = time.monotonic()
        if mode == "none":
            value = node.get(hot_key)
            if value is None:
                value = origin.load(hot_key)
                node.set(hot_key, value, ttl=5.0)
        elif mode == "lock":
            with global_lock:
                value = node.get(hot_key)
                if value is None:
                    value = origin.load(hot_key)
                    node.set(hot_key, value, ttl=5.0)
        elif mode == "singleflight":
            def load() -> str:
                value = node.get(hot_key)
                if value is None:
                    value = origin.load(hot_key)
                    node.set(hot_key, value, ttl=5.0)
                return value
            value = sf.do(hot_key, load)
        else:
            raise ValueError(mode)
        results[idx] = value
        latencies[idx] = time.monotonic() - t0

    start = time.monotonic()
    workers = [threading.Thread(target=worker, args=(i,)) for i in range(threads)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    elapsed = time.monotonic() - start

    latencies_ms = sorted(x * 1000.0 for x in latencies)
    avg_ms = sum(latencies_ms) / len(latencies_ms)
    p99_ms = latencies_ms[int(len(latencies_ms) * 0.99) - 1]
    assert all(v == "value-of-" + hot_key for v in results)
    return {
        "mode": mode,
        "threads": threads,
        "origin_calls": origin.calls,
        "cache_hits": node.stats["hits"],
        "elapsed_ms": elapsed * 1000.0,
        "avg_latency_ms": avg_ms,
        "p99_latency_ms": p99_ms,
        "sf_exec": sf.exec_count,
        "sf_shared": sf.shared_count,
    }


def main() -> None:
    threads = 100
    modes = ["none", "lock", "singleflight"]
    labels = {"none": "无保护", "lock": "全局互斥锁", "singleflight": "singleflight"}
    print("=" * 72)
    print("实验 5：缓存击穿防护 —— 热点 key 过期瞬间 %d 个并发请求" % threads)
    print("=" * 72)
    print("  回源耗时 150ms；模拟热点 key 过期瞬间的并发 miss")

    stats = [run_mode(mode, threads) for mode in modes]

    print("\n  %-14s %-10s %-10s %-12s %-12s %-12s" % (
        "方案", "回源次数", "缓存命中", "总耗时(ms)", "平均延迟(ms)", "P99延迟(ms)"))
    print("  " + "-" * 68)
    for s in stats:
        print("  %-14s %-10d %-10d %-12.1f %-12.1f %-12.1f" % (
            labels[s["mode"]], s["origin_calls"], s["cache_hits"],
            s["elapsed_ms"], s["avg_latency_ms"], s["p99_latency_ms"]))

    sf_stat = stats[2]
    print("\n  singleflight 内部统计: 真正执行 loader %d 次，合并了 %d 个并发请求" % (
        sf_stat["sf_exec"], sf_stat["sf_shared"]))
    print("  说明：互斥锁与 singleflight 都能把回源次数从 %d 次降到 1 次；" % threads)
    print("        区别在于 singleflight 只合并同一 key，不同 key 的请求互不阻塞。")

    # 图表：回源次数 + 平均延迟
    fig, axes = plotting.new_figure(9.5, 4.2)
    ax1 = axes
    x = range(len(stats))
    names = [labels[s["mode"]] for s in stats]
    calls = [s["origin_calls"] for s in stats]
    bars = ax1.bar([i - 0.18 for i in x], calls, width=0.36, color=plotting.COLORS[3],
                   label="回源次数")
    lat = [s["avg_latency_ms"] for s in stats]
    ax1_twin = ax1.twinx()
    bars2 = ax1_twin.bar([i + 0.18 for i in x], lat, width=0.36, color=plotting.COLORS[0],
                         label="平均延迟 (ms)")
    for bar, val in zip(bars, calls):
        ax1.text(bar.get_x() + bar.get_width() / 2, val + 1.5, str(val),
                 ha="center", va="bottom", fontsize=11, fontweight="bold")
    for bar, val in zip(bars2, lat):
        ax1_twin.text(bar.get_x() + bar.get_width() / 2, val + 2, "%.0fms" % val,
                      ha="center", va="bottom", fontsize=10)
    ax1.set_xticks(list(x))
    ax1.set_xticklabels(names)
    ax1.set_ylabel("回源次数")
    ax1_twin.set_ylabel("平均延迟 (ms)")
    ax1_twin.grid(False)
    ax1.set_title("热点 key 过期瞬间 %d 并发请求：缓存击穿防护对比" % threads)
    ax1.set_ylim(0, max(calls) * 1.25)
    ax1_twin.set_ylim(0, max(lat) * 1.35)
    path = plotting.save(fig, "singleflight.png")
    print("\n  [图表已保存] %s" % path)


if __name__ == "__main__":
    main()
