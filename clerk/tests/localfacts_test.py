#!/usr/bin/env python3
"""localfacts 行为断言（ops#651 成员机零 REST 读）：
world facts 本地适配 ghread 查询面、过期 fail-closed、
成员侧散读入口 grep 门（BRIEF/doctor 探针登记豁免）。"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import ghread  # noqa: E402
import localfacts  # noqa: E402

NOW = 1797669000
DOC = {
    "generated_at": NOW - 60,
    "facts": {
        "issues": [{"repo": "by940528-sudo/muse-ops", "number": 651,
                    "state": "open", "title": "[工具] 零 REST 读",
                    "body": "Agent: bai12\n审查者：pool\n",
                    "author": "bai0", "created_at": "2026-12-19T00:00:00Z",
                    "updated_at": "2026-12-19T01:00:00Z",
                    "url": "https://example/651"}],
        "prs": [{"repo": "by940528-sudo/muse-pings", "number": 264,
                 "state": "open", "title": "[bai12] stuck 证据锚",
                 "body": "Agent: bai12\n审查者：pool\n代次：板行 4688 gen=2\n",
                 "author": "bai12", "base_ref": "main",
                 "head_branch": "bai12/4688-evidence-anchor",
                 "head_sha": "c8e91c9610543c57ada9d3bed86d4ca911a56dbf",
                 "head_pushed_at": "2026-12-19T08:00:00Z",
                 "head_pusher": "bai12", "mergeable": "clean",
                 "merged_at": "", "created_at": "2026-12-19T07:00:00Z",
                 "updated_at": "2026-12-19T08:00:00Z",
                 "url": "https://example/264",
                 "verdicts": [{"value": "approve",
                               "head_sha": "c8e91c96",
                               "at": "2026-12-19T08:05:00Z",
                               "by": "bai6", "url": "https://example/c1"}],
                 "rework_done": [{"by": "bai12",
                                  "at": "2026-12-19T07:50:00Z",
                                  "url": "https://example/c0"}],
                 "changed_files": ["team", "teamlib.py"],
                 "checks": [{"name": "mech-gates", "status": "completed",
                             "conclusion": "success",
                             "head_sha": "c8e91c96", "id": 1,
                             "at": "2026-12-19T08:01:00Z",
                             "source": "check-runs", "url": ""}],
                 "checks_error": ""}],
        "branches": [{"repo": "by940528-sudo/muse-pings",
                      "branch": "bai12/4688-evidence-anchor",
                      "head_sha": "c8e91c96",
                      "head_pushed_at": "2026-12-19T08:00:00Z"}],
    },
}


class LocalFactsApiTest(unittest.TestCase):
    def setUp(self):
        self.lf = localfacts.LocalFacts(doc=DOC)

    def test_ghread_pr_review_facts_local(self):
        pr = ghread.pr_review_facts(self.lf.api, "pings#264", [])
        self.assertEqual(pr["head_sha"][:7], "c8e91c9")
        self.assertEqual(pr["author"], "bai12")
        self.assertEqual(pr["head_pusher"], "bai12")
        self.assertTrue(pr["machine_line_valid"])
        self.assertEqual(pr["changed_files"], ["team", "teamlib.py"])
        self.assertEqual([(v["value"], v["by"]) for v in pr["verdicts"]],
                         [("approve", "bai6")])
        self.assertEqual([e["by"] for e in pr["rework_done"]], ["bai12"])

    def test_ghread_readiness_checks_local(self):
        pr = ghread.pr_readiness_facts(self.lf.api, "pings#264", [])
        self.assertEqual(pr["checks"][0]["name"], "mech-gates")
        self.assertEqual(pr["mergeable_state"], "clean")

    def test_ref_status_and_branch_local(self):
        st = ghread.ref_status(self.lf.api, "ops#651")
        self.assertEqual(st["state"], "open")
        self.assertFalse(st["is_pr"])
        epoch, known = ghread.branch_pushed_at(
            self.lf.api, "bai12/4688-evidence-anchor", ref="pings#264")
        self.assertTrue(known)
        self.assertIsNotNone(epoch)
        epoch, known = ghread.branch_pushed_at(self.lf.api, "no/such")
        self.assertEqual((epoch, known), (None, True))

    def test_missing_entity_404_not_pr(self):
        pr = ghread.pr_review_facts(self.lf.api, "pings#999", [])
        self.assertTrue(pr["not_pr"])

    def test_write_rejected(self):
        with self.assertRaises(localfacts.LocalFactsError):
            self.lf.api("PUT", "by940528-sudo/muse-pings",
                        "pulls/264/merge", {})

    def test_unpublished_endpoint_rejected(self):
        with self.assertRaises(localfacts.LocalFactsError):
            self.lf.api("GET", "by940528-sudo/muse-ops",
                        "contents/spec/BRIEF.md?ref=main")


class LoadWorldFailClosedTest(unittest.TestCase):
    def test_stale_world_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(localfacts.LocalFactsError):
                localfacts.load_world(root=d, now=NOW, fetch=False)


class MemberRestReadGrepGateTest(unittest.TestCase):
    """成员侧散读入口零命中：team/doorbell/inbox 不得直调
    transport GET；登记豁免两处——brief_info（ops#650 world
    带 brief 合入后改本地）与 doctor 仓权限探针（本义测 REST
    读权限，ops#641）。豁免集合只许变小（EXP-0014）。"""

    ALLOW = {"team": ["contents/{BRIEF_PATH}", "doctor_repo_probe"],
             "doorbell.py": [], "inbox.py": []}

    def test_no_member_rest_reads(self):
        for fname, allow in self.ALLOW.items():
            with open(os.path.join(ROOT, fname), encoding="utf-8") as f:
                lines = f.read().splitlines()
            for i, line in enumerate(lines, 1):
                if re.search(r'transport\.call_(api|root)\(\s*"GET"', line) \
                        or re.search(r'call\("GET"', line):
                    ctx = "\n".join(lines[max(0, i - 12):i + 2])
                    self.assertTrue(
                        any(a in ctx for a in allow),
                        f"{fname}:{i} 成员侧 REST 读未清零：{line.strip()}")


if __name__ == "__main__":
    unittest.main()
