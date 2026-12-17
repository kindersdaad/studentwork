"""异步主从复制（最终一致）。

模型：
- Primary：包装一个 CacheNode，写操作会追加到有序操作日志（oplog），
  每个 op 带全局递增 seq；后台线程把 op 异步推送给各 Replica。
- Replica：包装一个 CacheNode，后台线程按 FIFO 顺序应用 op；
  通过“已应用的最大 seq”（last_seq）做幂等去重：重复消息、乱序到达的旧消息直接丢弃。
- 故障注入：
    * replica.crash()  / replica.start()   模拟副本突然宕机与重启（重启后内存状态丢失，
      通过 epoch 通知 Primary 从 oplog 重放）
    * replica.link_up = False / True       模拟网络分区与恢复（恢复后从断点续传）
    * replica.inject(op)                   模拟重复 / 乱序消息

一致性取舍：写主节点成功后立即返回，不等待副本确认；主节点宕机或
oplog 被截断时可能丢失最近的少量数据——对“临时缓存”场景可以接受，
因为缓存丢失后可以通过回源重新构建。
"""
from __future__ import annotations

import queue
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional

from .node import CacheNode


class Replica:
    """从节点：异步应用主节点下发的操作。"""

    def __init__(self, name: str, node: Optional[CacheNode] = None, apply_delay: float = 0.0) -> None:
        self.name = name
        self.node = node or CacheNode(name=name)
        self.apply_delay = apply_delay  # 每条 op 的处理耗时，用于模拟复制延迟
        self.link_up = True             # 复制链路是否可用（网络分区开关）
        self.running = False            # 副本进程是否存活
        self.connected = False
        self.last_seq = 0               # 已应用的最大 seq（幂等依据）
        self.applied = 0
        self.ignored = 0                # 被丢弃的重复 / 过期消息数
        self.epoch = 0                  # 崩溃次数；用于通知主节点重放 oplog
        self._inbox: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    # --------------------------------------------------------------- 生命周期
    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            self.running = True
            self.connected = True
            self._thread = threading.Thread(
                target=self._run, name="replica-%s" % self.name, daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        """优雅停止（保留内存状态，模拟进程被正常关闭）。"""
        with self._lock:
            self.running = False
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self.connected = False

    def crash(self) -> None:
        """模拟副本突然宕机：停止处理、丢弃内存状态，重启后需要从 oplog 重建。"""
        self.stop()
        with self._lock:
            self.node.clear()
            self.last_seq = 0
            self.epoch += 1
            while True:
                try:
                    self._inbox.get_nowait()
                except queue.Empty:
                    break

    def restart(self) -> None:
        """重启副本进程（内存为空，等待主节点重放）。"""
        self.start()

    # --------------------------------------------------------------- 消息处理
    def enqueue(self, op: Dict[str, Any]) -> None:
        self._inbox.put(op)

    def inject(self, op: Dict[str, Any]) -> None:
        """注入任意消息（用于演示重复 / 乱序投递的幂等处理）。"""
        self._inbox.put(op)

    def _apply(self, op: Dict[str, Any]) -> None:
        seq = int(op["seq"])
        if seq <= self.last_seq:
            # 重复消息或迟到的旧消息：直接丢弃（幂等）
            self.ignored += 1
            return
        op_type = op["type"]
        if op_type == "set":
            self.node.set(op["key"], op["value"], ttl=op.get("ttl"))
        elif op_type == "delete":
            self.node.delete(op["key"])
        else:  # pragma: no cover - 未知操作类型
            return
        self.last_seq = seq
        self.applied += 1

    def _run(self) -> None:
        while self.running:
            try:
                op = self._inbox.get(timeout=0.05)
            except queue.Empty:
                continue
            if not self.running:
                break
            self._apply(op)
            if self.apply_delay > 0:
                time.sleep(self.apply_delay)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "running": self.running,
            "link_up": self.link_up,
            "last_seq": self.last_seq,
            "applied": self.applied,
            "ignored": self.ignored,
            "items": len(self.node),
            "epoch": self.epoch,
            "queued": self._inbox.qsize(),
        }


class Primary:
    """主节点：写操作本地完成后异步复制到各副本。"""

    def __init__(
        self,
        node: Optional[CacheNode] = None,
        replicas: Optional[List[Replica]] = None,
        max_log: int = 20000,
        send_delay: float = 0.0,
    ) -> None:
        self.node = node or CacheNode(name="primary")
        self.replicas: List[Replica] = list(replicas or [])
        self._log: Deque[Dict[str, Any]] = deque(maxlen=max_log)
        self._seq = 0
        self._lock = threading.Lock()
        self.send_delay = send_delay  # 每个 op 的网络发送延迟
        self.running = False
        self._thread: Optional[threading.Thread] = None
        self._sent: Dict[str, int] = {}       # 每个副本“下一个待发送的 seq”
        self._sent_epoch: Dict[str, int] = {}

    # --------------------------------------------------------------- 管理
    def add_replica(self, replica: Replica) -> None:
        self.replicas.append(replica)

    def start(self) -> None:
        if self.running:
            return
        self.running = True
        self._thread = threading.Thread(target=self._run, name="primary-replicator", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.running = False
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    # --------------------------------------------------------------- 写操作
    @property
    def seq(self) -> int:
        return self._seq

    def _append(self, op_type: str, key: str, value: Any = None, ttl: Optional[float] = None) -> Dict[str, Any]:
        with self._lock:
            self._seq += 1
            op = {
                "seq": self._seq,
                "type": op_type,
                "key": key,
                "value": value,
                "ttl": ttl,
                "ts": time.monotonic(),
            }
            self._log.append(op)
            return op

    def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None:
        """写主节点并追加到复制日志；不等待副本确认即返回。"""
        if ttl is None:
            ttl = self.node.default_ttl
        self.node.set(key, value, ttl=ttl)
        self._append("set", key, value, ttl)

    def delete(self, key: str) -> bool:
        existed = self.node.delete(key)
        if existed:
            self._append("delete", key)
        return existed

    def get(self, key: str) -> Any:
        return self.node.get(key)

    # --------------------------------------------------------------- 复制循环
    def _reset_cursor_if_needed(self, replica: Replica, first_seq: int) -> int:
        cursor = self._sent.get(replica.name)
        if cursor is None or self._sent_epoch.get(replica.name) != replica.epoch:
            # 新副本，或副本崩溃重启丢失了内存状态：从副本 last_seq+1 处重放
            cursor = max(first_seq, replica.last_seq + 1)
            self._sent[replica.name] = cursor
            self._sent_epoch[replica.name] = replica.epoch
        return cursor

    def _pending_for(self, replica: Replica, limit: int = 8) -> List[Dict[str, Any]]:
        with self._lock:
            if not self._log:
                return []
            first_seq = self._log[0]["seq"]
            last_seq = self._log[-1]["seq"]
            cursor = self._reset_cursor_if_needed(replica, first_seq)
            if cursor < first_seq:
                # 需要的 op 已被 oplog 截断：这部分数据永久丢失（可接受）
                cursor = first_seq
            if cursor > last_seq:
                self._sent[replica.name] = cursor
                return []
            start_idx = cursor - first_seq
            end_idx = min(len(self._log), start_idx + limit)
            ops = [self._log[i] for i in range(start_idx, end_idx)]
            self._sent[replica.name] = ops[-1]["seq"] + 1
            return ops

    def _materialize(self, op: Dict[str, Any]) -> Dict[str, Any]:
        """发送前把绝对 TTL 换算成“剩余 TTL”，避免在传输中被错误拉长。"""
        out = dict(op)
        ttl = op.get("ttl")
        if op["type"] == "set" and ttl is not None:
            remaining = ttl - (time.monotonic() - op["ts"])
            out["ttl"] = max(remaining, 0.001)
        return out

    def _run(self) -> None:
        while self.running:
            progressed = False
            for replica in list(self.replicas):
                if not self.running:
                    break
                if not (replica.running and replica.link_up):
                    continue  # 副本宕机或网络分区：跳过，等待恢复后续传
                for op in self._pending_for(replica):
                    if not self.running or not (replica.running and replica.link_up):
                        break
                    replica.enqueue(self._materialize(op))
                    progressed = True
                    if self.send_delay > 0:
                        time.sleep(self.send_delay)
            if not progressed:
                time.sleep(0.005)

    # --------------------------------------------------------------- 观测
    def lag(self, replica: Replica) -> int:
        """主从差距（未应用的 op 数量）。"""
        return max(0, self._seq - replica.last_seq)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "primary_seq": self._seq,
            "oplog_size": len(self._log),
            "primary_items": len(self.node),
            "replicas": [r.snapshot() for r in self.replicas],
        }
