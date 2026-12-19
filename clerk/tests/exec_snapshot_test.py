#!/usr/bin/env python3
"""执行件快照＋派生子进程重试夹具（by940528-sudo/muse-ops#524
板行 3657）。

验收口径（单据）：模拟 reset 中途换文件（旧 teamlib＋新
doorbell 引用新函数），next 不 degraded 或自动重试成功；正常
轮次行为不变。本夹具以行为断言覆盖三面：
A 快照：入口进程从快照 import，源目录随后被换文件（模拟
  reset）不影响在跑进程已载/惰性载入的代码集；
  快照拷贝中途源变化整份重拷，不漏混载。
B 重试：派生收件箱混载签名（直抛 AttributeError 与本地现算
  degraded 文案两形态）触发子进程以现行文件重算，成功不报
  degraded；重试失败保留原异常/原 degraded，不冒充成功；
  非混载异常不重试。
开关：TEAM_EXEC_SNAPSHOT=0/1 与 doctor 不走快照。
"""
import importlib.machinery
import importlib.util
import os
import shutil
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import execsnap  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_snap", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_snap", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)


class ShouldSnapshotTest(unittest.TestCase):
    def test_normal_command_snapshots(self):
        self.assertTrue(execsnap.should_snapshot(
            ["next", "--as", "bai10"], environ={}))
        self.assertTrue(execsnap.should_snapshot(
            ["--as", "bai10", "next"], environ={}))

    def test_doctor_skips(self):
        self.assertFalse(execsnap.should_snapshot(
            ["doctor", "--as", "bai10"], environ={}))
        self.assertFalse(execsnap.should_snapshot(
            ["--as", "bai10", "doctor"], environ={}))

    def test_env_guards_skip(self):
        for v in ("0", "1"):
            self.assertFalse(execsnap.should_snapshot(
                ["next"], environ={"TEAM_EXEC_SNAPSHOT": v}))

    def test_title_containing_doctor_still_snapshots(self):
        self.assertTrue(execsnap.should_snapshot(
            ["add", "doctor", "--as", "bai10"], environ={}))


class MakeSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.origin = os.path.join(self.tmp, "origin")
        os.makedirs(os.path.join(self.origin, "clerk"))
        for rel in execsnap.SELFCHECK_FILES:
            os.makedirs(os.path.dirname(
                os.path.join(self.origin, rel)), exist_ok=True)
            with open(os.path.join(self.origin, rel), "w") as f:
                f.write(f"# {rel} v1\n")
        with open(os.path.join(
                self.origin, "clerk", "extra.py"), "w") as f:
            f.write("# extra v1\n")

    def test_snapshot_copies_closure_and_extras(self):
        snap = execsnap.make_snapshot(self.origin)
        self.addCleanup(shutil.rmtree, snap, ignore_errors=True)
        for rel in list(execsnap.SELFCHECK_FILES) + [
                "clerk/extra.py"]:
            self.assertTrue(
                os.path.isfile(os.path.join(snap, rel)), rel)

    def test_source_swap_after_snapshot_does_not_leak(self):
        # 模拟 reset 中途换文件：快照后源 teamlib/inbox
        # 换成新版，快照内仍是启动时刻整套旧版（不混载）。
        snap = execsnap.make_snapshot(self.origin)
        self.addCleanup(shutil.rmtree, snap, ignore_errors=True)
        for rel in ("teamlib.py", "inbox.py"):
            with open(os.path.join(self.origin, rel), "w") as f:
                f.write(f"# {rel} v2 新版\n")
        for rel in ("teamlib.py", "inbox.py"):
            with open(os.path.join(snap, rel)) as f:
                self.assertIn("v1", f.read(), rel)

    def test_entry_file_always_in_snapshot(self):
        # ops#614：doorbell 入口不在 team 导入闭包内，快照须
        # 明示带入口件本身，否则 re-exec 找不到入口。
        with open(os.path.join(self.origin, "doorbell.py"), "w") as f:
            f.write("# doorbell v1\n")
        snap = execsnap.make_snapshot(self.origin, "doorbell.py")
        self.addCleanup(shutil.rmtree, snap, ignore_errors=True)
        self.assertTrue(
            os.path.isfile(os.path.join(snap, "doorbell.py")))

    def test_copy_race_recopies_whole_set(self):
        # 拷贝中途源被换：复核发现不一致整份重拷，最终快照
        # 与源终态逐文件一致，不留半新半旧。
        real_copy = shutil.copyfile
        swapped = []

        def racing_copy(src, dst):
            real_copy(src, dst)
            if not swapped:
                swapped.append(True)
                with open(os.path.join(
                        self.origin, "teamlib.py"), "w") as f:
                    f.write("# teamlib v2\n")

        with mock.patch.object(execsnap.shutil, "copyfile",
                               racing_copy):
            snap = execsnap.make_snapshot(self.origin)
        self.addCleanup(shutil.rmtree, snap, ignore_errors=True)
        with open(os.path.join(snap, "teamlib.py")) as f:
            self.assertIn("v2", f.read())


class ReexecMixedLoadTest(unittest.TestCase):
    """端到端混载夹具：旧 teamlib（无新函数）＋入口惰性
    import 的新 inbox（引用新函数）。无快照时入口先载旧
    teamlib、源被换后惰性载入新 inbox 即 AttributeError
    （事故形态）；有快照时整套冻结启动时刻，源换文件不
    影响在跑进程。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.origin = os.path.join(self.tmp, "origin")
        os.makedirs(os.path.join(self.origin, "clerk"))
        # 执行闭包占位件（快照清单要求存在者才拷，缺件不造）
        for rel in execsnap.SELFCHECK_FILES:
            os.makedirs(os.path.dirname(
                os.path.join(self.origin, rel)), exist_ok=True)
            with open(os.path.join(self.origin, rel), "w") as f:
                f.write(f"# {rel}\n")
        shutil.copyfile(os.path.join(ROOT, "execsnap.py"),
                        os.path.join(self.origin, "execsnap.py"))
        shutil.copyfile(os.path.join(ROOT, "flags.py"),
                        os.path.join(self.origin, "flags.py"))
        with open(os.path.join(self.origin, "teamlib.py"), "w") as f:
            f.write("def old_fn():\n    return 'old'\n")
        with open(os.path.join(self.origin, "inbox.py"), "w") as f:
            f.write("import teamlib\n"
                    "def probe():\n"
                    "    return teamlib.old_fn()\n")
        with open(os.path.join(self.origin, "team"), "w") as f:
            f.write(
                "import os, sys\n"
                "sys.path.insert(0, os.path.dirname("
                "os.path.abspath(__file__)))\n"
                "import execsnap\n"
                "if __name__ == '__main__':\n"
                "    rc = execsnap.reexec(__file__, sys.argv[1:])\n"
                "    if rc is not None:\n"
                "        sys.exit(rc)\n"
                "import teamlib\n"
                # 模拟本轮 reset：源 inbox 换成引用新函数版
                "origin = os.environ.get('TEAM_EXEC_ORIGIN')\n"
                "if origin:\n"
                "    with open(os.path.join(origin, 'inbox.py'),"
                " 'w') as fh:\n"
                "        fh.write('import teamlib\\n'\n"
                "                 'def probe():\\n'\n"
                "                 '    return teamlib.new_fn()\\n')\n"
                "import inbox\n"
                "print(inbox.probe())\n")

    def run_entry(self, env_extra):
        env = dict(os.environ)
        env.pop("TEAM_EXEC_SNAPSHOT", None)
        env.pop("TEAM_EXEC_ORIGIN", None)
        env.update(env_extra)
        return subprocess.run(
            [sys.executable, os.path.join(self.origin, "team"),
             "next", "--as", "bai10"],
            capture_output=True, text=True, env=env, timeout=60)

    def test_snapshot_freezes_code_set_against_reset(self):
        r = self.run_entry({})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("old", r.stdout)


class DerivedRetryTest(unittest.TestCase):
    """B 子进程重试：混载签名触发、成功消 degraded、失败
    不冒充、非混载不重试、防成环。"""

    GOOD = {"mine": [], "pool": [], "suspended": [],
            "pool_all_refs": set(), "source": "local-derive",
            "degraded": []}

    def run_derived(self, once, retry, env=None):
        with mock.patch.object(team, "_derived_review_inbox_once",
                               once), \
                mock.patch.object(
                    team, "_derived_inbox_retry_subprocess",
                    retry), \
                mock.patch.dict(os.environ, env or {},
                                clear=False):
            if env is None:
                os.environ.pop("TEAM_DERIVED_RETRY", None)
            return team.derived_review_inbox("bai10", 1000)

    def test_attribute_error_retries_and_succeeds(self):
        calls = []

        def once(me, t):
            raise AttributeError(
                "module 'teamlib' has no attribute "
                "'is_broadcast_obligation'")

        def retry(me, t):
            calls.append((me, t))
            return dict(self.GOOD)

        got = self.run_derived(once, retry)
        self.assertEqual(got["degraded"], [])
        self.assertEqual(calls, [("bai10", 1000)])

    def test_local_derive_degraded_signature_retries(self):
        bad = dict(self.GOOD, degraded=[
            "本地现算失败：module 'teamlib' has no attribute "
            "'obligation_member_counted'"])
        got = self.run_derived(lambda me, t: dict(bad),
                               lambda me, t: dict(self.GOOD))
        self.assertEqual(got["degraded"], [])

    def test_retry_failure_reraises_original(self):
        def once(me, t):
            raise AttributeError("has no attribute 'x'")

        with self.assertRaises(AttributeError):
            self.run_derived(once, lambda me, t: None)

    def test_retry_still_degraded_keeps_original(self):
        bad = dict(self.GOOD, degraded=[
            "本地现算失败：module 'teamlib' has no attribute 'x'"])
        got = self.run_derived(lambda me, t: dict(bad),
                               lambda me, t: dict(bad))
        self.assertEqual(got["degraded"], bad["degraded"])

    def test_non_mixload_error_not_retried(self):
        def once(me, t):
            raise RuntimeError("network down")

        def retry(me, t):
            raise AssertionError("非混载异常不许重试")

        with self.assertRaises(RuntimeError):
            self.run_derived(once, retry)

    def test_retry_child_does_not_retry_again(self):
        def once(me, t):
            raise AttributeError("has no attribute 'x'")

        def retry(me, t):
            raise AssertionError("重试子进程不许再重试")

        with self.assertRaises(AttributeError):
            self.run_derived(once, retry,
                             env={"TEAM_DERIVED_RETRY": "1"})

    def test_normal_result_unchanged_no_retry(self):
        def retry(me, t):
            raise AssertionError("正常结果不许重试")

        got = self.run_derived(lambda me, t: dict(self.GOOD),
                               retry)
        self.assertEqual(got, self.GOOD)

    def test_internal_json_command_wiring(self):
        got = dict(self.GOOD, pool_all_refs={"ops#524"})
        out = io.StringIO()
        with mock.patch.object(team, "_derived_review_inbox_once",
                               lambda me, t: got), \
                mock.patch.object(
                    sys, "argv",
                    ["team", "_derived-inbox-json",
                     "--as", "bai10", "--at", "1000"]), \
                contextlib.redirect_stdout(out):
            rc = team.bai0()
        self.assertEqual(rc, 0)
        doc = json.loads(out.getvalue().strip())
        self.assertEqual(doc["pool_all_refs"], ["ops#524"])
        self.assertEqual(doc["degraded"], [])


if __name__ == "__main__":
    unittest.main()
