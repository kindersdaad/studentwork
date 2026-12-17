"""一键运行全部演示实验，并在 charts/ 目录生成图表。"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from demos import (  # noqa: E402
    demo_clock_rollback,
    demo_fault_injection,
    demo_lru_lfu,
    demo_memory,
    demo_replication,
    demo_thundering_herd,
    demo_ttl,
)

DEMOS = [
    ("TTL 过期", demo_ttl.main),
    ("时间回拨", demo_clock_rollback.main),
    ("LRU vs LFU", demo_lru_lfu.main),
    ("内存受限", demo_memory.main),
    ("缓存击穿", demo_thundering_herd.main),
    ("异步复制", demo_replication.main),
    ("故障注入", demo_fault_injection.main),
]


def main() -> None:
    for name, func in DEMOS:
        func()
        print("\n")


if __name__ == "__main__":
    main()
