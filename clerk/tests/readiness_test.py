#!/usr/bin/env python3
"""配额与 PR 就绪一句话判据单测（by940528-sudo/muse-ops#596
板行 4250，方案 §3-H）：行为断言（EXP-0011）——core 耗尽/二级
限流/正常/未核实四态、冲突/红灯/等审/checks 未核实、checks
读不到不假绿、周用量与 core 余量分行标注、transport 只捕获
信号事实、ghread 现查形状、teamquery 文本与 dict 同源。
用法：python3 clerk/tests/readiness_test.py [-v]"""
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)
import ghread  # noqa: E402
import teamlib  # noqa: E402
import teamquery  # noqa: E402
import team_transport as transport  # noqa: E402

NOW = 1797584000
CHAIN_OK = {"ok": True, "approvers": ["bai11"], "missing": []}
BASE = {"ref": "pings#229", "state": "open", "head_sha": "abc123",
        "base_ref": "main", "mergeable_state": "clean",
        "mergeable": True, "draft": False, "checks": [],
        "checks_error": "", "url": "https://example.invalid/pr/229",
        "title": "t"}


class RateLimitVerdictTest(unittest.TestCase):
    def test_core_exhausted(self):
        v = teamlib.rate_limit_verdict(
            core={"remaining": 0, "limit": 5000,
                  "reset_at": NOW + 1800, "source": "x"}, now=NOW)
        self.assertEqual(v["kind"], "core_exhausted")
        self.assertFalse(v["can_continue"])
        self.assertEqual(v["recover_at"], NOW + 1800)
        self.assertIn("core 配额已耗尽", v["summary"])

    def test_secondary_not_core(self):
        v = teamlib.rate_limit_verdict(
            signal={"status": 403, "retry_after_sec": 120,
                    "remaining": 3000, "at": NOW - 10,
                    "message": "You have exceeded a secondary "
                               "rate limit"},
            core={"remaining": 3000, "limit": 5000,
                  "reset_at": NOW + 1800}, now=NOW)
        self.assertEqual(v["kind"], "secondary")
        self.assertFalse(v["can_continue"])
        self.assertEqual(v["recover_at"], NOW + 110)
        self.assertIn("不是 core 耗尽", v["summary"])

    def test_secondary_stale_signal_ignored(self):
        v = teamlib.rate_limit_verdict(
            signal={"status": 429, "retry_after_sec": 60,
                    "remaining": 3000, "at": NOW - 3600,
                    "message": "secondary rate limit"},
            core={"remaining": 3000, "limit": 5000,
                  "reset_at": NOW + 1800}, now=NOW)
        self.assertEqual(v["kind"], "ok")
        self.assertTrue(v["can_continue"])

    def test_ok_and_low(self):
        v = teamlib.rate_limit_verdict(
            core={"remaining": 50, "limit": 5000,
                  "reset_at": NOW + 60}, now=NOW)
        self.assertEqual(v["kind"], "ok")
        self.assertIn("余量已低", v["summary"])

    def test_unknown_not_green(self):
        v = teamlib.rate_limit_verdict(
            signal={"status": 403, "at": NOW,
                    "message": "API rate limit exceeded"},
            core={"error": "HTTP 403"}, now=NOW)
        self.assertEqual(v["kind"], "unknown")
        self.assertIsNone(v["can_continue"])
        self.assertIn("未核实", v["summary"])

    def test_stale_signal_no_fallback_when_core_missing(self):
        # 首审探针形态（板行 4283）：旧信号 remaining 不得把
        # core 缺失/戳过期顶成 ok。
        for core in ({"remaining": None, "error": "戳过期"}, {}):
            v = teamlib.rate_limit_verdict(
                signal={"status": 403, "remaining": 3000,
                        "reset_at": NOW + 1800, "at": NOW - 7200,
                        "message": "secondary rate limit"},
                core=core, now=NOW)
            self.assertEqual(v["kind"], "unknown")
            self.assertIsNone(v["can_continue"])
            self.assertIsNone(v["remaining"])
            self.assertIsNone(v["recover_at"])
            self.assertIn("未核实", v["summary"])

    def test_fresh_signal_no_fallback_when_core_error(self):
        v = teamlib.rate_limit_verdict(
            signal={"status": 200, "remaining": 3000,
                    "reset_at": NOW + 1800, "at": NOW - 10},
            core={"error": "戳过期"}, now=NOW)
        self.assertEqual(v["kind"], "unknown")
        self.assertIsNone(v["remaining"])

    def test_fresh_signal_fallback_ok(self):
        v = teamlib.rate_limit_verdict(
            signal={"status": 200, "remaining": 3000,
                    "reset_at": NOW + 1800, "at": NOW - 10},
            core={}, now=NOW)
        self.assertEqual(v["kind"], "ok")
        self.assertEqual(v["remaining"], 3000)
        self.assertEqual(v["recover_at"], NOW + 1800)

    def test_quota_labels_separate(self):
        lines = teamlib.quota_label_lines(
            {"used_pct": "76", "quota_rem": "2621",
             "reset_at": "2026-12-20 20:13 JST"})
        self.assertEqual(len(lines), 2)
        self.assertIn("周用量 used_pct", lines[0])
        self.assertIn("76%", lines[0])
        self.assertNotIn("2621", lines[0])
        self.assertIn("GitHub core 余量 quota_rem", lines[1])
        self.assertIn("2621 次", lines[1])
        self.assertNotIn("76", lines[1])


class PrReadyVerdictTest(unittest.TestCase):
    def test_ready(self):
        v = teamlib.pr_ready_verdict(BASE, CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "ready")
        self.assertIn("可合入", v["summary"])

    def test_conflict(self):
        v = teamlib.pr_ready_verdict(
            {**BASE, "mergeable_state": "dirty", "mergeable": False},
            CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "blocked")
        self.assertEqual(v["queue_reason"], "冲突挂起")
        self.assertIn("冲突", v["summary"])

    def test_checks_red_latest_wins(self):
        checks = [
            {"name": "ci", "status": "completed",
             "conclusion": "cancelled", "id": 1, "at": "2026-01-01"},
            {"name": "ci", "status": "completed",
             "conclusion": "success", "id": 2, "at": "2026-01-02"},
            {"name": "lint", "status": "completed",
             "conclusion": "failure", "id": 3, "at": "2026-01-02"}]
        v = teamlib.pr_ready_verdict({**BASE, "checks": checks},
                                     CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "blocked")
        self.assertIn("lint=failure", v["summary"])
        self.assertNotIn("ci=cancelled", v["summary"])

    def test_waiting_review(self):
        chain = {"ok": False, "approvers": [],
                 "missing": ["缺第1审 approve"]}
        v = teamlib.pr_ready_verdict(BASE, chain, now=NOW)
        self.assertEqual(v["kind"], "blocked")
        self.assertEqual(v["queue_reason"], "等审/等复核")
        self.assertIn("缺第1审", v["summary"])

    def test_checks_unreadable_not_green(self):
        v = teamlib.pr_ready_verdict(
            {**BASE, "checks": None, "checks_error": "HTTP 403"},
            CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "unknown")
        self.assertIn("checks 未核实", v["summary"])
        self.assertIn("HTTP 403", v["summary"])
        self.assertNotIn("可合入：", v["summary"])

    def test_blocked_plus_unknown(self):
        v = teamlib.pr_ready_verdict(
            {**BASE, "mergeable_state": "dirty", "mergeable": False,
             "checks": None, "checks_error": "HTTP 403"},
            CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "blocked")
        self.assertTrue(v["unknowns"])

    def test_merged_and_draft(self):
        v = teamlib.pr_ready_verdict(
            {**BASE, "merged_at": "2026-12-18T00:00:00Z"},
            CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "merged")
        v = teamlib.pr_ready_verdict({**BASE, "draft": True},
                                     CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "blocked")
        self.assertIn("draft", v["summary"])


class FactsAndPresentationTest(unittest.TestCase):
    def test_ghread_checks_403_keeps_facts(self):
        def api(method, repo, path):
            key = path.split("?")[0]
            if key == "pulls/229":
                return 200, {
                    "state": "open", "title": "[bai5] t",
                    "body": "Agent: bai5\n审查者：pool\n",
                    "mergeable_state": "clean", "mergeable": True,
                    "draft": False,
                    "head": {"sha": "abc123", "ref": "work/x"},
                    "base": {"ref": "main"},
                    "html_url": "https://example.invalid/pr/229"}
            if key == "issues/229/comments":
                return 200, []
            if key == "commits/abc123":
                return 200, {"commit": {
                    "message": "[bai5] x",
                    "committer": {"date": "2026-12-18T00:00:00Z"}}}
            if key == "pulls/229/files":
                return 200, [{"filename": "teamlib.py"}]
            if key == "commits/abc123/check-runs":
                return 403, {"message": "Resource not accessible"}
            return 404, {"message": "not found"}
        facts = ghread.pr_readiness_facts(api, "pings#229")
        self.assertEqual(facts["mergeable_state"], "clean")
        self.assertIsNone(facts["checks"])
        self.assertEqual(facts["checks_error"], "HTTP 403")

    def test_transport_signal_capture_only(self):
        transport._reset_counts_for_test()
        transport.record_response(
            "GET", "https://api.github.com/repos/x/y/pulls/1",
            {"x-ratelimit-remaining": "3000",
             "x-ratelimit-reset": str(NOW + 600),
             "retry-after": "90"},
            status=403, message="secondary rate limit")
        sig = transport.last_rate_signal()
        self.assertEqual(sig["status"], 403)
        self.assertEqual(sig["retry_after_sec"], 90)
        self.assertEqual(sig["remaining"], 3000)
        transport._reset_counts_for_test()
        self.assertIsNone(transport.last_rate_signal())

    def test_ready_result_fmt_same_dict(self):
        res = teamquery.ready_result("pings#229", BASE, CHAIN_OK, NOW)
        self.assertEqual(res["schema"], teamlib.QUERY_SCHEMA_VER)
        self.assertEqual(res["verdict"]["kind"], "ready")
        text = "\n".join(teamquery.fmt_ready(res))
        self.assertIn(res["verdict"]["summary"], text)
        self.assertIn("当前头 abc123", text)


if __name__ == "__main__":
    unittest.main()
