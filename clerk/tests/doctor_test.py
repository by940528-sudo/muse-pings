#!/usr/bin/env python3
"""team doctor 纯函数单测（ops#89 M15）：exit 判定、凭据形式不泄值、坏环不崩。"""
import importlib.machinery
import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
_loader = importlib.machinery.SourceFileLoader("team_mod", os.path.join(ROOT, "team"))
spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(spec)
spec.loader.exec_module(team)


class DoctorExitTest(unittest.TestCase):
    def test_all_pass_exit0(self):
        self.assertEqual(team.doctor_exit(
            [("a", "PASS", ""), ("b", "PASS", "")]), 0)

    def test_warn_only_exit0(self):
        self.assertEqual(team.doctor_exit([("a", "WARN", "")]), 0)

    def test_any_fail_exit1(self):
        self.assertEqual(team.doctor_exit(
            [("a", "PASS", ""), ("凭据", "FAIL", "x")]), 1)


class DoctorAuthKindTest(unittest.TestCase):
    def test_default_surrogate(self):
        self.assertEqual(team.doctor_auth_kind({}), "surrogate")

    def test_kind_only_no_value(self):
        kind = team.doctor_auth_kind({"TEAM_AUTH": "file:/secret/path/token"})
        self.assertEqual(kind, "file")
        self.assertNotIn("secret", kind)


class DoctorRunTest(unittest.TestCase):
    def test_broken_probe_becomes_fail_not_crash(self):
        checks = []
        team._doctor_run(checks, "坏环",
                         lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        self.assertEqual(checks[0][1], "FAIL")
        self.assertIn("boom", checks[0][2])


if __name__ == "__main__":
    unittest.main()
