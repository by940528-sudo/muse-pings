#!/usr/bin/env python3
"""team 启动自检夹具（by940528-sudo/muse-ops#511 板行 3527）。

判据正本在 team.executing_copy_check：执行副本四件（team/teamlib/
team_transport/wakebrief）与 TEAM_CLONE 正本逐字节一致才放行，
过期野副本响亮失败（两处路径/版本/正解）。三形态：野副本旧版
调用失败、正本调用正常、TEAM_CLONE 指向副本调用正常；同版野副本
与正本未建克隆放行。doctor 版本环同判据（嵌套函数不单测，样例
输出附 PR）。
"""
import importlib.machinery
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
_loader = importlib.machinery.SourceFileLoader("team_mod", os.path.join(ROOT, "team"))
spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(spec)
spec.loader.exec_module(team)

FILES = team.SELFCHECK_FILES


def make_copy(dirpath, ver="v56", tweak=None):
    os.makedirs(dirpath, exist_ok=True)
    for name in FILES:
        body = f'TEAM_VER = "{ver}"\n' if name == "team" else f"# {name}\n"
        if tweak == name:
            body += "# 旧版差异\n"
        with open(os.path.join(dirpath, name), "w", encoding="utf-8") as f:
            f.write(body)
    return dirpath


class ExecutingCopyCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.clone = make_copy(os.path.join(self.tmp, "clone"), ver="v56")

    def test_exec_inside_clone_passes(self):
        self.assertIsNone(team.executing_copy_check(self.clone, self.clone))

    def test_identical_wild_copy_passes(self):
        wild = make_copy(os.path.join(self.tmp, "wild"), ver="v56")
        self.assertIsNone(team.executing_copy_check(wild, self.clone))

    def test_clone_not_built_yet_passes(self):
        wild = make_copy(os.path.join(self.tmp, "wild"), ver="v54")
        missing = os.path.join(self.tmp, "not-built")
        self.assertIsNone(team.executing_copy_check(wild, missing))

    def test_stale_wild_copy_fails_loudly(self):
        wild = make_copy(os.path.join(self.tmp, "wild"), ver="v54")
        bad = team.executing_copy_check(wild, self.clone)
        self.assertIsNotNone(bad)
        self.assertIn(os.path.join(wild, "team"), bad)
        self.assertIn(os.path.join(self.clone, "team"), bad)
        self.assertIn("v54", bad)
        self.assertIn("v56", bad)
        self.assertIn("正解", bad)
        self.assertIn(f"TEAM_CLONE={wild}", bad)

    def test_stale_sibling_only_fails(self):
        # team 本体同版、teamlib 冻版：实际执行代码仍是旧的，须拦。
        wild = make_copy(os.path.join(self.tmp, "wild"), ver="v56",
                         tweak="teamlib.py")
        bad = team.executing_copy_check(wild, self.clone)
        self.assertIsNotNone(bad)
        self.assertIn("teamlib.py", bad)

    def test_missing_sibling_fails(self):
        wild = make_copy(os.path.join(self.tmp, "wild"), ver="v56")
        os.remove(os.path.join(wild, "wakebrief.py"))
        bad = team.executing_copy_check(wild, self.clone)
        self.assertIsNotNone(bad)
        self.assertIn("wakebrief.py", bad)


class SelfcheckSubprocessTest(unittest.TestCase):
    """真复制四件到临时目录调用（验收三形态）。放行形态用未知命令
    探针：自检通过后才轮到命令判定（rc=2 unknown），全程零网络。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.clone = os.path.join(self.tmp, "clone")
        self.wild = os.path.join(self.tmp, "wild")
        for d in (self.clone, self.wild):
            os.makedirs(d)
            for name in FILES:
                shutil.copy(os.path.join(ROOT, name), os.path.join(d, name))

    def run_team(self, exec_dir, clone):
        env = {**os.environ, "TEAM_CLONE": clone,
               "TEAM_AUTH": "surrogate:custom.github"}
        return subprocess.run(
            [sys.executable, os.path.join(exec_dir, "team"),
             "next", "--as", "bai3"],
            capture_output=True, text=True, timeout=60, env=env)

    def run_probe(self, exec_dir, clone):
        env = {**os.environ, "TEAM_CLONE": clone,
               "TEAM_AUTH": "surrogate:custom.github"}
        return subprocess.run(
            [sys.executable, os.path.join(exec_dir, "team"),
             "bogus-cmd", "--as", "bai3"],
            capture_output=True, text=True, timeout=60, env=env)

    def test_stale_wild_copy_next_fails_before_any_work(self):
        path = os.path.join(self.wild, "team")
        with open(path, encoding="utf-8") as f:
            src = f.read()
        src = re.sub(r'TEAM_VER = "v\d+"', 'TEAM_VER = "v0"', src, count=1)
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
        r = self.run_team(self.wild, self.clone)
        self.assertEqual(r.returncode, 1)
        self.assertIn("v0", r.stderr)
        self.assertIn(team.TEAM_VER, r.stderr)
        self.assertIn(os.path.join(self.wild, "team"), r.stderr)
        self.assertIn(os.path.join(self.clone, "team"), r.stderr)
        self.assertIn("正解", r.stderr)

    def test_clone_copy_passes_selfcheck(self):
        r = self.run_probe(self.clone, self.clone)
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown command", r.stdout + r.stderr)
        self.assertNotIn("ops#511", r.stderr)

    def test_team_clone_pointing_at_copy_passes(self):
        r = self.run_probe(self.wild, self.wild)
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown command", r.stdout + r.stderr)
        self.assertNotIn("ops#511", r.stderr)

    def test_identical_wild_copy_passes_selfcheck(self):
        r = self.run_probe(self.wild, self.clone)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("ops#511", r.stderr)


if __name__ == "__main__":
    unittest.main()
