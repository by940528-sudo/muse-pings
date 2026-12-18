#!/usr/bin/env python3
"""team doctor 纯函数单测（ops#89 M15）：exit 判定、凭据形式不泄值、坏环不崩。"""
import importlib.machinery
import importlib.util
import os
import sys
import unittest
import unittest.mock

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

    def test_bare_value_never_echoed(self):
        # 误把裸令牌设进 TEAM_AUTH（无冒号）：返回值不得含原值任何部分
        bare = "bare-token-value-1234567890"
        kind = team.doctor_auth_kind({"TEAM_AUTH": bare})
        self.assertEqual(kind, "非法形式")
        self.assertNotIn(bare, kind)

    def test_unknown_kind_never_echoed(self):
        kind = team.doctor_auth_kind({"TEAM_AUTH": "mytokenvalue:whatever"})
        self.assertEqual(kind, "非法形式")
        self.assertNotIn("mytokenvalue", kind)
        self.assertNotIn("whatever", kind)

    def test_empty_is_illegal(self):
        self.assertEqual(team.doctor_auth_kind({"TEAM_AUTH": ""}), "非法形式")


class DoctorSafeUrlTest(unittest.TestCase):
    def test_userinfo_stripped(self):
        out = team.doctor_safe_url(
            "https://sekret-token@github.com/someone/other.git")
        self.assertNotIn("sekret-token", out)
        self.assertEqual(out, "https://github.com/someone/other.git")

    def test_user_pass_and_query_stripped(self):
        out = team.doctor_safe_url(
            "https://user:sekret@github.com/x/y.git?token=sekret2#frag")
        self.assertNotIn("sekret", out)
        self.assertEqual(out, "https://github.com/x/y.git")

    def test_plain_and_scp_urls_kept(self):
        self.assertEqual(
            team.doctor_safe_url("https://github.com/a/muse-pings.git"),
            "https://github.com/a/muse-pings.git")
        self.assertEqual(
            team.doctor_safe_url("git@github.com:a/muse-pings.git"),
            "github.com:a/muse-pings.git")
        self.assertEqual(team.doctor_safe_url(""), "")


class DoctorSanitizeTest(unittest.TestCase):
    def test_exception_text_sanitized(self):
        env = {"TEAM_AUTH": "file:/secret/path/token"}
        out = team.doctor_sanitize(
            "未知形式 file:/secret/path/token，"
            "url=https://sekret@github.com/x/y?token=sekret2，"
            "tok=ghp_1234567890abcdef", env=env)
        self.assertNotIn("secret", out)
        self.assertNotIn("sekret", out)
        self.assertNotIn("ghp_1234567890abcdef", out)

    def test_env_form_value_sanitized(self):
        env = {"TEAM_AUTH": "env:MY_TOK", "MY_TOK": "real-token-value"}
        out = team.doctor_sanitize("boom real-token-value boom", env=env)
        self.assertNotIn("real-token-value", out)

    def test_doctor_run_output_sanitized(self):
        # 收口：坏环异常里带裸 TEAM_AUTH 值，落进 checks 的说明不得含原值
        bare = "bare-token-value-1234567890"
        checks = []
        with unittest.mock.patch.dict(os.environ, {"TEAM_AUTH": bare}):
            team._doctor_run(
                checks, "坏环",
                lambda: (_ for _ in ()).throw(
                    RuntimeError(f"未知 TEAM_AUTH 形式：{bare!r}")))
        self.assertEqual(checks[0][1], "FAIL")
        self.assertNotIn(bare, checks[0][2])

    def test_illegal_colon_prefix_not_echoed(self):
        # 非法形式带冒号：transport 异常只回显冒号前段，经 _doctor_run
        # 收口后前段不得出现；hsurr: 替身串形态同样抹掉（假值断言）
        checks = []
        with unittest.mock.patch.dict(
                os.environ, {"TEAM_AUTH": "FAKEPREFIXVALUE:whatever"}):
            team._doctor_run(
                checks, "BRIEF可达性",
                lambda: (_ for _ in ()).throw(RuntimeError(
                    "未知 TEAM_AUTH 形式：'FAKEPREFIXVALUE'")))
        self.assertEqual(checks[0][1], "FAIL")
        self.assertNotIn("FAKEPREFIXVALUE", checks[0][2])
        out = team.doctor_sanitize("boom hsurr:FAKESURRVALUE boom", env={})
        self.assertNotIn("FAKESURRVALUE", out)

    def test_legal_surrogate_kind_kept_value_hidden(self):
        # 合法形式名是 doctor 应报告的信息，不得被脱敏抹掉；值段仍抹
        env = {"TEAM_AUTH": "surrogate:custom.github"}
        out = team.doctor_sanitize(
            "凭据形式 surrogate，值 custom.github", env=env)
        self.assertIn("surrogate", out)
        self.assertNotIn("custom.github", out)


class DoctorRunTest(unittest.TestCase):
    def test_broken_probe_becomes_fail_not_crash(self):
        checks = []
        team._doctor_run(checks, "坏环",
                         lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        self.assertEqual(checks[0][1], "FAIL")
        self.assertIn("boom", checks[0][2])


class DoctorFreshnessTest(unittest.TestCase):
    """新鲜度环真读本人戳（by940528-sudo/muse-ops#589 返工，
    bai8 verdict 打回项 1）：新鲜戳须 PASS，不恒 WARN。"""

    def _fake_git(self, *args, **kw):
        class R:
            returncode = 0
            stdout = "0\t0\n" if "rev-list" in args else ""
        return R()

    def test_fresh_stamp_passes_with_brief_ver(self):
        now = 1_800_000_000
        text = (f"{now - 60}\nused_pct: 10\nquota_rem: 4000\n"
                "reset_at: 2027-01-18 00:00 JST\nbrief_ver: v91\n")
        with unittest.mock.patch.object(team, "git", self._fake_git):
            status, line = team.doctor_freshness_check("bai3", now, text)
        self.assertEqual(status, "PASS", line)
        self.assertIn("brief_ver=v91", line)
        self.assertNotIn("时刻未知", line)

    def test_missing_stamp_warns(self):
        now = 1_800_000_000
        with unittest.mock.patch.object(team, "git", self._fake_git):
            status, line = team.doctor_freshness_check("bai3", now, "")
        self.assertEqual(status, "WARN", line)


if __name__ == "__main__":
    unittest.main()
