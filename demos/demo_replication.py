"""实验 6：异步主从复制与最终一致（正常情况下的复制延迟）。"""
from __future__ import annotations

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode, Primary, Replica  # noqa: E402
from kvstore import plotting  # noqa: E402

TOTAL_WRITES = 400


def main() -> None:
    print("=" * 72)
    print("实验 6：异步复制 —— 主节点写成功后立即返回，副本异步追平")
    print("=" * 72)

    primary = Primary(
        node=CacheNode(name="primary"),
        replicas=[
            Replica("replica-1", CacheNode(name="replica-1"), apply_delay=0.001),
            Replica("replica-2", CacheNode(name="replica-2"), apply_delay=0.001),
        ],
        send_delay=0.0004,
    )
    r1, r2 = primary.replicas
    r1.start()
    r2.start()
    primary.start()

    print("  节点: primary + replica-1 + replica-2")
    print("  配置: 副本单条处理耗时 1.0ms，网络发送延迟 0.4ms（模拟复制滞后）")
    print("  写入: 主节点连续写入 %d 个 key" % TOTAL_WRITES)

    samples = []
    start = time.monotonic()
    stop_writer = threading.Event()

    def writer() -> None:
        for i in range(TOTAL_WRITES):
            primary.set("user:%04d" % i, "profile-%d" % i)
            time.sleep(0.001)
        stop_writer.set()

    writer_thread = threading.Thread(target=writer, daemon=True)
    writer_thread.start()

    while True:
        t = time.monotonic() - start
        samples.append((t, primary.seq, r1.last_seq, r2.last_seq))
        if stop_writer.is_set() and r1.last_seq >= TOTAL_WRITES and r2.last_seq >= TOTAL_WRITES:
            break
        if t > 20:
            break
        time.sleep(0.02)

    writer_thread.join()
    lag1 = primary.lag(r1)
    lag2 = primary.lag(r2)

    print("\n  写入完成，最终状态:")
    print("    primary   : seq=%d  items=%d" % (primary.seq, len(primary.node)))
    print("    replica-1 : last_seq=%d  items=%d  lag=%d" % (r1.last_seq, len(r1.node), lag1))
    print("    replica-2 : last_seq=%d  items=%d  lag=%d" % (r2.last_seq, len(r2.node), lag2))
    max_lag = max(p - max(a, b) for _, p, a, b in samples)
    print("    同步过程中观测到的最大落后 op 数: %d" % max_lag)
    print("    副本数据与主节点一致: %s" % (
        len(r1.node) == len(primary.node) and len(r2.node) == len(primary.node)))

    # 抽查数据一致性
    sample_keys = ["user:0000", "user:0199", "user:0399"]
    same = all(primary.node.get(k) == r1.node.get(k) == r2.node.get(k) for k in sample_keys)
    print("    抽查 %s 三节点值一致: %s" % (sample_keys, same))

    print("\n  结论：主节点写入不等待副本确认（低延迟）；副本在短暂滞后后追平主节点，"
          "满足最终一致。")

    # ---------- 图表 ----------
    fig, ax = plotting.new_figure(8.5, 4.5)
    ts = [s[0] for s in samples]
    p_seq = [s[1] for s in samples]
    r1_seq = [s[2] for s in samples]
    r2_seq = [s[3] for s in samples]
    ax.plot(ts, p_seq, color=plotting.COLORS[3], linewidth=2, label="primary 已写 seq")
    ax.plot(ts, r1_seq, color=plotting.COLORS[0], linewidth=2, label="replica-1 已应用")
    ax.plot(ts, r2_seq, color=plotting.COLORS[2], linewidth=2, linestyle="--",
            label="replica-2 已应用")
    ax.fill_between(ts, r1_seq, p_seq, color=plotting.COLORS[3], alpha=0.12,
                    label="复制滞后（lag）")
    ax.set_xlabel("时间 (s)")
    ax.set_ylabel("操作数 (op)")
    ax.set_title("异步复制：主节点写入进度与副本追赶过程（最终一致）")
    ax.legend(loc="lower right")
    path = plotting.save(fig, "replication_lag.png")
    print("  [图表已保存] %s" % path)

    primary.stop()
    r1.stop()
    r2.stop()


if __name__ == "__main__":
    main()
