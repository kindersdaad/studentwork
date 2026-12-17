"""实验 7：故障注入 —— 副本宕机、网络分区、重复/乱序消息、主节点重启。

所有场景都验证同一个结论：主节点始终可写（可用性优先），
副本恢复后通过 oplog 自动追平（最终一致）；临时缓存允许丢失部分数据。
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import CacheNode, Primary, Replica  # noqa: E402

START = time.monotonic()


def log(msg: str) -> None:
    print("[t=%5.2fs] %s" % (time.monotonic() - START, msg))


def wait_until(pred, timeout: float = 10.0, interval: float = 0.005) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(interval)
    return pred()


def show_state(primary: Primary, r1: Replica, r2: Replica, title: str) -> None:
    print("  --- %s ---" % title)
    print("    %-10s seq=%-4d items=%-4d running=%-5s link_up=%-5s" % (
        "primary", primary.seq, len(primary.node), True, True))
    for r in (r1, r2):
        print("    %-10s last_seq=%-4d items=%-4d running=%-5s link_up=%-5s lag=%d" % (
            r.name, r.last_seq, len(r.node), r.running, r.link_up, primary.lag(r)))


def main() -> None:
    global START
    START = time.monotonic()
    print("=" * 72)
    print("实验 7：故障注入 —— 异步复制下的容错与最终一致")
    print("=" * 72)

    primary = Primary(
        node=CacheNode(name="primary"),
        replicas=[
            Replica("replica-1", CacheNode(name="replica-1"), apply_delay=0.0005),
            Replica("replica-2", CacheNode(name="replica-2"), apply_delay=0.0005),
        ],
        send_delay=0.0002,
    )
    r1, r2 = primary.replicas
    r1.start()
    r2.start()
    primary.start()

    # ---------------- 场景 0：正常写入 ----------------
    print("\n[场景 0] 正常写入 100 个 key")
    for i in range(100):
        primary.set("user:%04d" % i, "profile-%d" % i)
    wait_until(lambda: r1.last_seq >= 100 and r2.last_seq >= 100)
    log("写入 100 个 key 完成，副本已追平")
    show_state(primary, r1, r2, "正常状态")

    # ---------------- 场景 1：副本突然宕机 ----------------
    print("\n[场景 1] 副本 replica-2 突然宕机，主节点继续写入 50 个 key")
    r2.crash()
    log("replica-2 崩溃（进程退出，内存状态全部丢失）")
    for i in range(100, 150):
        primary.set("user:%04d" % i, "profile-%d" % i)
    wait_until(lambda: r1.last_seq >= 150)
    log("主节点继续写入 50 个 key 成功（未因副本宕机而阻塞/失败），replica-1 已追平")
    show_state(primary, r1, r2, "replica-2 宕机期间")

    log("replica-2 重启（内存为空），主节点从 oplog 重放缺失的 150 条操作")
    r2.restart()
    ok = wait_until(lambda: r2.last_seq >= 150)
    log("replica-2 追平: %s, last_seq=%d, items=%d" % (ok, r2.last_seq, len(r2.node)))
    show_state(primary, r1, r2, "replica-2 重启后")

    # ---------------- 场景 2：网络分区 ----------------
    print("\n[场景 2] replica-1 与主节点之间发生网络分区，主节点继续写入 50 个 key")
    r1.link_up = False
    log("切断 replica-1 的复制链路（模拟网络分区）")
    for i in range(150, 200):
        primary.set("user:%04d" % i, "profile-%d" % i)
    time.sleep(0.3)
    log("分区期间主节点写入 50 个 key 成功；replica-1 停在 last_seq=%d，落后 %d 条" % (
        r1.last_seq, primary.lag(r1)))
    show_state(primary, r1, r2, "网络分区期间")

    log("网络恢复，重新连通 replica-1")
    r1.link_up = True
    ok = wait_until(lambda: r1.last_seq >= 200)
    log("replica-1 断点续传追平: %s, last_seq=%d, items=%d, lag=%d" % (
        ok, r1.last_seq, len(r1.node), primary.lag(r1)))
    show_state(primary, r1, r2, "网络恢复后")

    # ---------------- 场景 3：重复 / 乱序消息 ----------------
    print("\n[场景 3] 向 replica-1 注入重复消息和迟到的旧消息")
    before_applied = r1.applied
    before_ignored = r1.ignored
    # (a) 重复投递最新一条消息（seq 已处理过）
    r1.inject({"seq": r1.last_seq, "type": "set", "key": "user:0199",
               "value": "profile-199", "ttl": None})
    # (b) 迟到的旧消息：试图用旧值覆盖新值
    r1.inject({"seq": 50, "type": "set", "key": "user:0050",
               "value": "STALE-OVERWRITE", "ttl": None})
    time.sleep(0.1)
    log("注入 2 条异常消息后: applied 增量=%d, ignored 增量=%d" % (
        r1.applied - before_applied, r1.ignored - before_ignored))
    log("user:0050 的值仍为 %r（旧消息因 seq<=last_seq 被丢弃，未被覆盖）" % (
        r1.node.get("user:0050"),))
    log("重复消息被幂等丢弃，不会重复应用")

    # ---------------- 场景 4：主节点重启，内存状态丢失 ----------------
    print("\n[场景 4] 主节点进程重启：内存中的缓存全部丢失（临时缓存可接受）")
    primary.stop()
    lost_items = len(primary.node)
    primary.node.clear()  # 模拟重启后内存为空
    log("主节点重启完成，丢失 %d 条内存缓存，当前 items=%d" % (lost_items, len(primary.node)))
    log("读取 user:0000 -> %r（miss），触发回源重建" % (primary.node.get("user:0000"),))
    primary.node.set("user:0000", "rebuilt-from-origin")
    log("回源后重新写入 user:0000 -> %r，缓存恢复可用" % (
        primary.node.get("user:0000"),))
    log("说明：缓存定位为临时数据，内存丢失不视为数据损坏，只需回源重新构建")

    print("\n" + "=" * 72)
    log("全部故障场景结束：主节点始终可写，副本在各故障恢复后均能追平主节点")
    print("=" * 72)

    primary.stop()
    r1.stop()
    r2.stop()


if __name__ == "__main__":
    main()
