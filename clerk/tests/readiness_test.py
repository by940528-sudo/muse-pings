#!/usr/bin/env python3
"""配额与 PR 就绪一句话判据单测（by940528-sudo/muse-ops#596
板行 4250，方案 §3-H）：行为断言（EXP-0011）——core 耗尽/二级
限流/正常/未核实四态、冲突/红灯/等审/checks 未核实、checks
读不到不假绿、存量红差分（base 同名亦红放行明示/新增红/
base 读不到/pending 照拦、unstable 全存量降明示、verdict 链
缺环仍拦、base 现读仅头红触发）、周用量与 core 余量分行
标注、check-runs 403 替代核实（板行 9456：Actions runs
head_sha＋mergeable_state 明示放行/红/未完成照拦/非 clean
照 unknown/替代读不到照 unknown/非 403 不触发替代）、transport 只捕获
信号事实、gh.entity 现查形状、teamquery 文本与 dict 同源。
用法：python3 clerk/tests/readiness_test.py [-v]"""
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)
import gh  # noqa: E402
import teamlib  # noqa: E402
import render  # noqa: E402
from gh import transport  # noqa: E402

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

    def _chk(self, name, conclusion, cid=1, status="completed"):
        return {"name": name, "status": status,
                "conclusion": conclusion, "id": cid,
                "at": "2026-01-02"}

    def test_stock_red_ready_and_disclosed(self):
        facts = {**BASE, "base_sha": "base123456",
                 "checks": [self._chk("mech-gates", "failure")],
                 "base_checks": [self._chk("mech-gates", "failure")]}
        v = teamlib.pr_ready_verdict(facts, CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "ready", v)
        self.assertEqual(v["stock_red"], ["mech-gates=failure"])
        self.assertIn("存量红明示", v["summary"])
        self.assertIn("base main@base1234", v["summary"])
        self.assertIn("分项子集证据", v["summary"])

    def test_new_red_base_green_or_absent_blocked(self):
        for base_checks in ([self._chk("mech-gates", "success")], []):
            facts = {**BASE,
                     "checks": [self._chk("mech-gates", "failure")],
                     "base_checks": base_checks}
            v = teamlib.pr_ready_verdict(facts, CHAIN_OK, now=NOW)
            self.assertEqual(v["kind"], "blocked", v)
            self.assertEqual(v["stock_red"], [])
            self.assertIn("checks 红灯：mech-gates=failure",
                          v["summary"])

    def test_base_unreadable_blocked_fail_closed(self):
        facts = {**BASE,
                 "checks": [self._chk("mech-gates", "failure")],
                 "base_checks": None,
                 "base_checks_error": "HTTP 403"}
        v = teamlib.pr_ready_verdict(facts, CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "blocked", v)
        self.assertIn("base checks 未现读/读不到：HTTP 403",
                      v["summary"])
        self.assertIn("fail-closed", v["summary"])

    def test_pending_not_exempted(self):
        facts = {**BASE, "mergeable_state": "unstable",
                 "checks": [self._chk("mech-gates", "failure"),
                            self._chk("flags", "", cid=2,
                                      status="in_progress")],
                 "base_checks": [self._chk("mech-gates", "failure"),
                                 self._chk("flags", "failure")]}
        v = teamlib.pr_ready_verdict(facts, CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "blocked", v)
        self.assertIn("checks 未完成：flags", v["summary"])
        self.assertEqual(v["stock_red"], ["mech-gates=failure"])

    def test_unstable_all_stock_downgraded(self):
        facts = {**BASE, "mergeable_state": "unstable",
                 "checks": [self._chk("mech-gates", "failure")],
                 "base_checks": [self._chk("mech-gates", "failure")]}
        v = teamlib.pr_ready_verdict(facts, CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "ready", v)
        self.assertIn("红项全为存量红且无未完成，降明示",
                      v["summary"])

    def test_unstable_new_red_still_blocked(self):
        facts = {**BASE, "mergeable_state": "unstable",
                 "checks": [self._chk("mech-gates", "failure")],
                 "base_checks": [self._chk("mech-gates", "success")]}
        v = teamlib.pr_ready_verdict(facts, CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "blocked", v)
        self.assertIn("mergeable_state=unstable", v["summary"])

    def test_stock_red_chain_missing_still_blocked(self):
        facts = {**BASE,
                 "checks": [self._chk("mech-gates", "failure")],
                 "base_checks": [self._chk("mech-gates", "failure")]}
        chain = {"ok": False, "approvers": [],
                 "missing": ["缺第1审 approve"]}
        v = teamlib.pr_ready_verdict(facts, chain, now=NOW)
        self.assertEqual(v["kind"], "blocked", v)
        self.assertIn("verdict 链：缺第1审", v["summary"])
        self.assertEqual(v["stock_red"], ["mech-gates=failure"])

    def test_base_latest_wins(self):
        head = [self._chk("mech-gates", "failure")]
        base_fixed = [self._chk("mech-gates", "failure", cid=1),
                      self._chk("mech-gates", "success", cid=2)]
        v = teamlib.pr_ready_verdict(
            {**BASE, "checks": head, "base_checks": base_fixed},
            CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "blocked", v)
        base_broke = [self._chk("mech-gates", "success", cid=1),
                      self._chk("mech-gates", "failure", cid=2)]
        v = teamlib.pr_ready_verdict(
            {**BASE, "checks": head, "base_checks": base_broke},
            CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "ready", v)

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

    def _fb(self, runs, **kw):
        facts = {**BASE, "checks": None,
                 "checks_error": "HTTP 403",
                 "actions_runs": runs, **kw}
        return teamlib.pr_ready_verdict(facts, CHAIN_OK, now=NOW)

    def _run(self, name="ci", conclusion="success", rid=1,
             status="completed", wid=7):
        return {"name": name, "status": status,
                "conclusion": conclusion, "id": rid,
                "workflow_id": wid, "at": "2026-01-02"}

    def test_checks_403_fallback_no_runs_clean_ready(self):
        # ops#980 死锁形态：check-runs/status 403、Actions 无
        # 运行、mergeable_state=clean -> 明示替代核实放行，
        # 与快照路径（不因 checks 权限拦）口径对齐。
        v = self._fb([])
        self.assertEqual(v["kind"], "ready", v)
        self.assertEqual(v["checks_fallback"],
                         "actions+mergeable_state")
        self.assertIn("checks 替代核实通过", v["summary"])
        self.assertIn("check-runs 本身未核实", v["summary"])
        self.assertEqual(v["unknowns"], [])

    def test_checks_403_fallback_latest_run_wins(self):
        v = self._fb([self._run(conclusion="failure", rid=1),
                      self._run(conclusion="success", rid=2)])
        self.assertEqual(v["kind"], "ready", v)
        self.assertIn("1 项最新全过", v["summary"])

    def test_checks_403_fallback_red_and_pending_blocked(self):
        v = self._fb([self._run(conclusion="failure")])
        self.assertEqual(v["kind"], "blocked", v)
        self.assertEqual(v["checks_fallback"], "actions_red")
        self.assertIn("ci=failure", v["summary"])
        v = self._fb([self._run(conclusion="", status="in_progress")])
        self.assertEqual(v["kind"], "blocked", v)
        self.assertEqual(v["checks_fallback"], "actions_pending")
        self.assertIn("替代核实未完成", v["summary"])

    def test_checks_403_fallback_non_clean_not_ready(self):
        for ms in ("unstable", "blocked", "unknown", ""):
            v = self._fb([], mergeable_state=ms,
                         mergeable=(True if ms == "unstable"
                                    else None))
            self.assertNotEqual(v["kind"], "ready", (ms, v))
            self.assertEqual(v["checks_fallback"], "", (ms, v))

    def test_checks_403_fallback_unreadable_unknown(self):
        v = teamlib.pr_ready_verdict(
            {**BASE, "checks": None, "checks_error": "HTTP 403",
             "actions_runs": None,
             "actions_runs_error": "HTTP 403"},
            CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "unknown", v)
        self.assertIn("Actions 替代核实亦读不到：HTTP 403",
                      v["summary"])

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
    def test_gh_entity_checks_403_keeps_facts(self):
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
            if key == "actions/runs":
                return 200, {"total_count": 1, "workflow_runs": [{
                    "name": "ci", "status": "completed",
                    "conclusion": "success", "id": 9,
                    "workflow_id": 7, "head_sha": "abc123",
                    "updated_at": "2026-12-18T00:00:00Z"}]}
            return 404, {"message": "not found"}
        facts = gh.pr_readiness_facts(api, "pings#229")
        self.assertEqual(facts["mergeable_state"], "clean")
        self.assertIsNone(facts["checks"])
        self.assertEqual(facts["checks_error"], "HTTP 403")
        # 403 触发 Actions 替代现读，判据层明示放行（板行 9456）
        self.assertEqual([r["name"] for r in facts["actions_runs"]],
                         ["ci"])
        self.assertEqual(facts["actions_runs_error"], "")
        v = teamlib.pr_ready_verdict(
            {**facts, "ref": "pings#229"}, CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "ready", v)
        self.assertEqual(v["checks_fallback"],
                         "actions+mergeable_state")

    def _readiness_api(self, head_conclusion, calls,
                       branch_status=200, base_status=200):
        def api(method, repo, path):
            key = path.split("?")[0]
            calls.append(key)
            if key == "pulls/229":
                return 200, {
                    "state": "open", "title": "[bai5] t",
                    "body": "Agent: bai5\n审查者：pool\n",
                    "mergeable_state": "unstable",
                    "mergeable": True, "draft": False,
                    "head": {"sha": "abc123", "ref": "work/x"},
                    "base": {"ref": "main", "sha": "stale999"},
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
                return 200, {"total_count": 1, "check_runs": [{
                    "name": "mech-gates", "status": "completed",
                    "conclusion": head_conclusion, "id": 1,
                    "completed_at": "2026-12-18T00:00:00Z"}]}
            if key == "branches/main":
                if branch_status != 200:
                    return branch_status, {"message": "no"}
                return 200, {"commit": {"sha": "tip456"}}
            if key == "commits/tip456/check-runs":
                if base_status != 200:
                    return base_status, {"message": "no"}
                return 200, {"total_count": 1, "check_runs": [{
                    "name": "mech-gates", "status": "completed",
                    "conclusion": "failure", "id": 2,
                    "completed_at": "2026-12-18T00:00:00Z"}]}
            return 404, {"message": "not found"}
        return api

    def test_actions_fallback_only_on_check_runs_403(self):
        # 非 403 的 checks 错误与 checks 可读时都不现读 Actions
        # （省配额、口径不扩）；Actions 亦 403 时事实面记错、
        # 判据照 unknown。
        def make(check_status, actions_status, calls):
            def api(method, repo, path):
                key = path.split("?")[0]
                calls.append(key)
                if key == "pulls/229":
                    return 200, {
                        "state": "open", "title": "[bai5] t",
                        "body": "Agent: bai5\n审查者：pool\n",
                        "mergeable_state": "clean",
                        "mergeable": True, "draft": False,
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
                    if check_status != 200:
                        return check_status, {"message": "no"}
                    return 200, {"total_count": 0, "check_runs": []}
                if key == "actions/runs":
                    return actions_status, {"message": "no"}
                return 404, {"message": "not found"}
            return api
        for check_status in (200, 500):
            calls = []
            facts = gh.pr_readiness_facts(
                make(check_status, 200, calls), "pings#229")
            self.assertNotIn("actions/runs", calls, check_status)
            self.assertIsNone(facts["actions_runs"])
        calls = []
        facts = gh.pr_readiness_facts(
            make(403, 403, calls), "pings#229")
        self.assertIn("actions/runs", calls)
        self.assertIsNone(facts["actions_runs"])
        self.assertEqual(facts["actions_runs_error"], "HTTP 403")
        v = teamlib.pr_ready_verdict(
            {**facts, "ref": "pings#229"}, CHAIN_OK, now=NOW)
        self.assertEqual(v["kind"], "unknown", v)

    def test_base_checks_fetched_only_when_head_red(self):
        calls = []
        facts = gh.pr_readiness_facts(
            self._readiness_api("failure", calls), "pings#229")
        self.assertEqual(facts["base_sha"], "tip456")
        self.assertEqual([c["name"] for c in facts["base_checks"]],
                         ["mech-gates"])
        self.assertEqual(facts["base_checks_error"], "")
        self.assertIn("branches/main", calls)
        calls = []
        facts = gh.pr_readiness_facts(
            self._readiness_api("success", calls), "pings#229")
        self.assertIsNone(facts["base_checks"])
        self.assertEqual(facts["base_checks_error"], "")
        self.assertNotIn("branches/main", calls)

    def test_base_unreadable_keeps_none_with_error(self):
        for kw in ({"branch_status": 403}, {"base_status": 403}):
            calls = []
            facts = gh.pr_readiness_facts(
                self._readiness_api("failure", calls, **kw),
                "pings#229")
            self.assertIsNone(facts["base_checks"], kw)
            self.assertIn("403", facts["base_checks_error"], kw)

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
        res = render.ready_result("pings#229", BASE, CHAIN_OK, NOW)
        self.assertEqual(res["schema"], teamlib.QUERY_SCHEMA_VER)
        self.assertEqual(res["verdict"]["kind"], "ready")
        text = "\n".join(render.fmt_ready(res))
        self.assertIn(res["verdict"]["summary"], text)
        self.assertIn("当前头 abc123", text)


if __name__ == "__main__":
    unittest.main()
