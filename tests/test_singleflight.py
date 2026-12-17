"""SingleFlight 测试。"""
from __future__ import annotations

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kvstore import SingleFlight  # noqa: E402


class TestSingleFlight(unittest.TestCase):
    def test_concurrent_same_key_runs_once(self) -> None:
        sf = SingleFlight()
        calls = []
        results = []
        barrier = threading.Barrier(50)
        lock = threading.Lock()

        def fn() -> str:
            with lock:
                calls.append(1)
            time.sleep(0.1)
            return "value"

        def worker() -> None:
            barrier.wait()
            value = sf.do("hot", fn)
            with lock:
                results.append(value)

        threads = [threading.Thread(target=worker) for _ in range(50)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(calls), 1)
        self.assertEqual(results, ["value"] * 50)
        self.assertEqual(sf.exec_count, 1)
        self.assertEqual(sf.shared_count, 49)

    def test_different_keys_run_in_parallel(self) -> None:
        sf = SingleFlight()
        calls = []
        lock = threading.Lock()

        def make_fn(key: str):
            def fn() -> str:
                with lock:
                    calls.append(key)
                time.sleep(0.05)
                return key.upper()
            return fn

        start = time.monotonic()
        threads = [threading.Thread(target=sf.do, args=(k, make_fn(k))) for k in "ABCD"]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        elapsed = time.monotonic() - start
        self.assertEqual(sorted(calls), list("ABCD"))
        self.assertLess(elapsed, 0.15)  # 并行执行，而不是 4 * 0.05s

    def test_exception_propagates_and_can_retry(self) -> None:
        sf = SingleFlight()
        attempts = []

        def failing() -> str:
            attempts.append(1)
            raise RuntimeError("origin down")

        with self.assertRaises(RuntimeError):
            sf.do("k", failing)
        # 失败后记录已清理，后续请求可以重新回源
        self.assertEqual(sf.do("k", lambda: "ok"), "ok")
        self.assertEqual(len(attempts), 1)
        self.assertEqual(sf.exec_count, 2)

    def test_sequential_calls_each_execute(self) -> None:
        sf = SingleFlight()
        count = [0]

        def fn() -> int:
            count[0] += 1
            return count[0]

        self.assertEqual(sf.do("k", fn), 1)
        self.assertEqual(sf.do("k", fn), 2)
        self.assertEqual(count[0], 2)


if __name__ == "__main__":
    unittest.main()
