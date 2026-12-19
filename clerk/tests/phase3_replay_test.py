#!/usr/bin/env python3
"""Phase 3 重放验收（by940528-sudo/muse-ops#305，设计 §9 Phase 3）。

四例（夹具正本 muse-ops tools/world-replay/fixtures/）：
- ops#122 误催落地：PR 合入目标分支 dev 即落地，不催 main；
  close_when 其余谓词未真时不关、不催。
- pings#48 误关联：正文满篇 ops#N 无显式声明，不关联、不提议。
- ops#82 / ops#110 声明只在评论：自然语言「未满足/不关单」
  不再被关键词正则判读；human 谓词未落 /done 前不关单，
  显式命令落痕后才走 A 级当轮关单（无稳定期观察）。
无误催无误关：四例均断言无 nudge-row、无 landing 催办行。
用法：python3 clerk/tests/phase3_replay_test.py [-v]
"""
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import clerk as clerk_mod  # noqa: E402,F401
import clerk_actions  # noqa: E402
import derive as D  # noqa: E402,F401
from rules.close import close_rule, _pr_linked_issues  # noqa: E402

NOW = 1797000000


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def ev(issues, comments=None, merged=None):
    repos = {}
    for repo in ("muse-ops", "muse-pings", "muse-trpg",
                 "muse-btc", "muse-exp", "muse-math"):
        repos[repo] = {"open_prs": [], "open_issues": [],
                       "merged_prs": [], "closed_prs": [],
                       "closed_issues": [], "issue_bodies": {},
                       "issue_states": {}, "issue_comments": {}}
    for repo, prs in (merged or {}).items():
        repos[repo]["merged_prs"] = prs
    repos["muse-ops"]["open_issues"] = issues
    repos["muse-ops"]["issue_comments"] = comments or {}
    return {"type": "schedule", "xrepo": repos}


def issue(n, body):
    return {"number": n, "title": f"单 {n}", "body": body,
            "created_at": iso(NOW - 86400)}


def merged_pr(n, base_ref="main", title="施工", body=""):
    return {"number": n, "title": title, "body": body,
            "created_at": iso(NOW - 10800),
            "merged_at": iso(NOW - 7200), "base_ref": base_ref}


def comment(body):
    return {"body": body, "created_at": iso(NOW - 3600),
            "html_url": "https://example/c"}


def kinds(actions):
    return [a["kind"] for a in actions]


class Phase3ReplayTest(unittest.TestCase):
    def plan(self, e, rows=()):
        inputs = clerk_actions._close_scan_inputs(e, NOW)
        inputs["scan"]["board_done_ok"] = False
        return close_rule(board=list(rows), **inputs)["actions"]

    def assert_no_nudge_no_close(self, actions):
        self.assertNotIn("nudge-row", kinds(actions))
        self.assertNotIn("close-issue", kinds(actions))
        for a in actions:
            self.assertNotIn("landing", a.get("text") or "")

    def test_ops122_dev_landing_no_false_nudge(self):
        body = ("```yaml wo\nclose_when: "
                "[pr_merged(by940528-sudo/muse-trpg#319, into=dev), "
                "check_green(lore:check, by940528-sudo/muse-trpg#319)]\n"
                "```\n正文。")
        e = ev([issue(122, body)], comments={"122": []},
               merged={"muse-trpg": [merged_pr(319, base_ref="dev")]})
        # CI 下架（by940528-sudo/muse-ops#473/#489，板行 3256）：
        # check_green 存量条款恒真，pr_merged(into=dev) 已真即
        # close_when 全真——A 级当轮关单（无稳定期观察，
        # ops#526 板行 3780）、不催落地 main（dev 即落地）。
        acts = self.plan(e)
        self.assertEqual(kinds(acts), ["close-issue"])
        for a in acts:
            self.assertNotIn("landing", a.get("text") or "")

    def test_pings48_text_mention_no_association(self):
        pr = {"repo": "by940528-sudo/muse-pings", "number": 48,
              "title": "文员自动关单实现",
              "body": "涉及 ops#82 ops#110 ops#122，"
                      "见 by940528-sudo/muse-ops#305"}
        self.assertEqual(_pr_linked_issues(pr), set())
        e = ev([issue(82, "旧单无合同。"), issue(110, "旧单。"),
                issue(122, "旧单。")],
               comments={"82": [], "110": [], "122": []},
               merged={"muse-pings": [merged_pr(
                   48, title=pr["title"], body=pr["body"])]})
        actions = self.plan(e)
        self.assert_no_nudge_no_close(actions)
        self.assertNotIn("b-proposal", kinds(actions))

    def _declaration_case(self, n, declaration):
        body = ("```yaml wo\nclose_when: "
                "[pr_merged(by940528-sudo/muse-pings#59), "
                "human(验收:后半)]\n```\n正文。")
        return ev([issue(n, body)],
                  comments={str(n): [comment(declaration)]},
                  merged={"muse-pings": [merged_pr(59)]})

    def test_ops82_declaration_in_comment_no_keyword_close(self):
        e = self._declaration_case(
            82, "[bai1] 后半未满足，缺活板实跑回帖，可关二字也不算")
        actions = self.plan(e)
        self.assert_no_nudge_no_close(actions)
        self.assertEqual(actions, [])

    def test_ops110_hold_declaration_no_keyword_close(self):
        e = self._declaration_case(
            110, "[bai1] 落地回帖（不关单）：dev 已落地，等验收")
        actions = self.plan(e)
        self.assert_no_nudge_no_close(actions)
        self.assertEqual(actions, [])


if __name__ == "__main__":
    unittest.main()
