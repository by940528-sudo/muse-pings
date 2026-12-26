"""sched.py 测试：python3 tests/test_sched.py 直接跑，零第三方依赖。

executor 全程用假实现，不真跑子进程。
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import sched

T0 = 1_700_000_000

JOBS = [
    {"name": "a", "every_seconds": 300, "argv": ["run-a"], "cwd": "."},
    {"name": "b", "every_seconds": 60, "argv": ["run-b"], "cwd": "."},
]


class FakeExecutor:
    def __init__(self, rc_map=None):
        self.calls = []
        self.rc_map = rc_map or {}

    def __call__(self, argv, cwd, timeout=None):
        self.calls.append((list(argv), cwd))
        return self.rc_map.get(argv[0], 0)


class DueTest(unittest.TestCase):
    def test_never_run_is_due(self):
        self.assertTrue(sched.is_due(JOBS[0], None, T0))
        self.assertTrue(sched.is_due(JOBS[0], {}, T0))

    def test_interval_boundary(self):
        entry = {"last_start": T0}
        self.assertFalse(sched.is_due(JOBS[0], entry, T0 + 299))
        self.assertTrue(sched.is_due(JOBS[0], entry, T0 + 300))


class RunDueTest(unittest.TestCase):
    def test_runs_due_and_updates_ledger(self):
        ex = FakeExecutor()
        ledger = {}
        ran = sched.run_due(JOBS, ledger, T0, executor=ex)
        self.assertEqual(ran, [("a", 0), ("b", 0)])
        self.assertEqual(len(ex.calls), 2)
        for name in ("a", "b"):
            self.assertEqual(ledger[name]["last_start"], T0)
            self.assertEqual(ledger[name]["last_ok"], T0)
            self.assertEqual(ledger[name]["last_rc"], 0)
        # 没到期：一个都不跑
        ran = sched.run_due(JOBS, ledger, T0 + 30, executor=ex)
        self.assertEqual(ran, [])
        self.assertEqual(len(ex.calls), 2)
        # b 的 60s 先到期
        ran = sched.run_due(JOBS, ledger, T0 + 61, executor=ex)
        self.assertEqual(ran, [("b", 0)])
        self.assertEqual(ledger["b"]["last_start"], T0 + 61)
        self.assertEqual(ledger["a"]["last_start"], T0)

    def test_failure_keeps_last_ok(self):
        ex = FakeExecutor()
        ledger = {}
        sched.run_due(JOBS, ledger, T0, executor=ex)
        ex.rc_map["run-a"] = 5
        ran = sched.run_due(JOBS, ledger, T0 + 300, executor=ex)
        self.assertIn(("a", 5), ran)
        self.assertEqual(ledger["a"]["last_start"], T0 + 300)
        self.assertEqual(ledger["a"]["last_rc"], 5)
        self.assertEqual(ledger["a"]["last_ok"], T0)  # 成功时刻不被冲掉


    def test_failure_retries_next_tick_not_full_period(self):
        ex = FakeExecutor(rc_map={"run-a": 5})
        ledger = {}
        sched.run_due(JOBS, ledger, T0, executor=ex)
        # 60 秒后（下一拍）失败的 a 立即重试，不等满 300 秒
        ran = sched.run_due(JOBS, ledger, T0 + 60, executor=ex)
        self.assertIn(("a", 5), ran)


class MainTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="sched-")
        self.registry = os.path.join(self.root, "jobs.json")
        self.ledger_path = os.path.join(self.root, "ledger.json")
        with open(self.registry, "w", encoding="utf-8") as f:
            json.dump(JOBS, f)

    def test_run_then_status(self):
        ex = FakeExecutor()
        with contextlib.redirect_stdout(io.StringIO()):
            rc = sched.main(["run", "--registry", self.registry,
                             "--ledger", self.ledger_path,
                             "--now", str(T0)], executor=ex)
        self.assertEqual(rc, 0)
        ledger = sched.load_ledger(self.ledger_path)
        self.assertEqual(ledger["a"]["last_ok"], T0)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = sched.main(["status", "--registry", self.registry,
                             "--ledger", self.ledger_path,
                             "--now", str(T0 + 10)], executor=ex)
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("a: last_start=10s ago", out)
        self.assertIn("last_rc=0", out)

    def test_run_failure_recorded_not_whole_round(self):
        # 作业失败记账本下一拍重试，整轮不跟着失败退出。
        ex = FakeExecutor(rc_map={"run-b": 2})
        with contextlib.redirect_stdout(io.StringIO()):
            rc = sched.main(["run", "--registry", self.registry,
                             "--ledger", self.ledger_path,
                             "--now", str(T0)], executor=ex)
        self.assertEqual(rc, 0)


class SampleRegistryTest(unittest.TestCase):
    def test_repo_jobs_json_loads(self):
        path = os.path.join(os.path.dirname(__file__), "..",
                            "deploy", "jobs-prod.json")
        jobs = sched.load_registry(path)
        # 作业只有 world-publish 备份刷新者（成员 next 也会刷）。
        self.assertEqual([j["name"] for j in jobs], ["world-publish"])
        self.assertEqual(jobs[0]["argv"][1], "publish.py")

if __name__ == "__main__":
    unittest.main()


class TimeoutTest(unittest.TestCase):
    def test_timeout_rc_is_124_not_signal(self):
        rc = sched._subprocess_executor(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            None, timeout=1)
        self.assertEqual(rc, -124)

    def test_job_failure_does_not_fail_whole_round(self):
        with tempfile.TemporaryDirectory() as td:
            reg = os.path.join(td, "jobs.json")
            led = os.path.join(td, "ledger.json")
            json.dump([{"name": "j", "argv": ["x"],
                        "every_seconds": 300}], open(reg, "w"))
            rc = sched.main(["run", "--registry", reg, "--ledger", led],
                            executor=lambda a, c, t=None: -124)
            self.assertEqual(rc, 0)
            self.assertEqual(json.load(open(led))["j"]["last_rc"], -124)
