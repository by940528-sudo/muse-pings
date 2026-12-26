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

    def __call__(self, argv, cwd):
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

    def test_run_failure_exit_code(self):
        ex = FakeExecutor(rc_map={"run-b": 2})
        with contextlib.redirect_stdout(io.StringIO()):
            rc = sched.main(["run", "--registry", self.registry,
                             "--ledger", self.ledger_path,
                             "--now", str(T0)], executor=ex)
        self.assertEqual(rc, 1)


class SampleRegistryTest(unittest.TestCase):
    def test_repo_jobs_json_loads(self):
        path = os.path.join(os.path.dirname(__file__), "..",
                            "jobs.json")
        jobs = sched.load_registry(path)
        # 顺序即依赖：meter-collect 先产计量输入，publish 三件
        # 随后，board-autoclose 末位消费 world-publish 同轮
        # 产出的 facts.json。
        self.assertEqual([j["name"] for j in jobs],
                         ["meter-collect", "world-publish",
                          "meter-publish", "panel-publish",
                          "board-autoclose"])
        by_name = {j["name"]: j for j in jobs}
        self.assertEqual(by_name["meter-collect"]["argv"][1],
                         "collect.py")
        for name in ("world-publish", "meter-publish",
                     "panel-publish"):
            self.assertEqual(by_name[name]["argv"][1], "publish.py")
        self.assertEqual(by_name["board-autoclose"]["argv"][1],
                         "autoclose.py")
        self.assertEqual(
            by_name["board-autoclose"]["every_seconds"], 300)
        # panel/meter 消费 collect 的产出文件，路径对得上。
        collect_out = by_name["meter-collect"]["argv"][
            by_name["meter-collect"]["argv"].index("--out") + 1]
        for name in ("meter-publish", "panel-publish"):
            argv = by_name[name]["argv"]
            self.assertEqual(
                argv[argv.index("--readings") + 1],
                f"{collect_out}/readings.json")


if __name__ == "__main__":
    unittest.main()
