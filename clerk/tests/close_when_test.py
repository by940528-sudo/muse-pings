#!/usr/bin/env python3
"""close_when A 级自动关单＋旧单 B 级提议回路夹具
（by940528-sudo/muse-ops#303，设计 §5/§9 Phase 3 任务 3）。

用法：python3 clerk/tests/close_when_test.py [-v]
覆盖：A 级稳定期两段（pending->关单逐项回执）、误关防护
（unknown/false/活行/评论面缺失/合同变更重置稳定期）、开关降 B、
B 级提议（显式关联已合入 PR、无合同、无活行、幂等）、反馈回路
驳回率统计与超阈值自动降 C、derive 层回执/提议纯函数。
"""
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import clerk as clerk_mod  # noqa: E402
import derive as D  # noqa: E402

NOW = 1797000000


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


WO = ("```yaml wo\nwo: 1\n"
      "close_when: [pr_merged(by940528-sudo/TRPG-muse#332)]\n"
      "origin: by940528-sudo/muse-ops#264 §9\n```\n正文。")


def ev(issues, comments=None, merged=None, open_prs=None):
    repos = {}
    for repo in ("muse-ops", "muse-pings", "TRPG-muse",
                 "muse-btc", "muse-exp", "muse-math"):
        repos[repo] = {"open_prs": [], "open_issues": [],
                       "merged_prs": [], "closed_prs": [],
                       "closed_issues": [], "issue_bodies": {},
                       "issue_states": {}, "issue_comments": {}}
    for repo, prs in (merged or {}).items():
        repos[repo]["merged_prs"] = prs
    for repo, prs in (open_prs or {}).items():
        repos[repo]["open_prs"] = prs
    repos["muse-ops"]["open_issues"] = issues
    repos["muse-ops"]["issue_comments"] = comments or {}
    return {"type": "schedule", "xrepo": repos}


def issue(n, body=WO):
    return {"number": n, "title": f"单 {n}", "body": body,
            "created_at": iso(NOW - 86400)}


def merged_pr(n=332, base_ref="dev", title="施工", body=""):
    return {"number": n, "title": title, "body": body,
            "merged_at": iso(NOW - 7200), "base_ref": base_ref}


def comment(body):
    return {"body": body, "created_at": iso(NOW - 3600),
            "html_url": "https://example/c"}


def kinds(actions):
    return [a["kind"] for a in actions]


class ALevelTest(unittest.TestCase):
    def plan(self, e, rows=(), mode="A"):
        return clerk_mod.plan_close_when(e, list(rows), NOW, mode=mode)

    def test_first_true_pending_then_close_with_receipt(self):
        e = ev([issue(700)], comments={"700": []},
               merged={"TRPG-muse": [merged_pr()]})
        a1 = self.plan(e)
        self.assertEqual(kinds(a1), ["close-when-pending"])
        pending_body = a1[0]["comment"]["body"]
        self.assertIn("pr_merged(by940528-sudo/TRPG-muse#332)` = true",
                      pending_body)
        self.assertIn("已合入 dev", pending_body)  # base_ref 落地判据
        self.assertIn("合同版本", pending_body)
        # 第二轮：pending 标记在册且仍全真 -> 关单＋逐项回执
        e2 = ev([issue(700)], comments={"700": [comment(pending_body)]},
                merged={"TRPG-muse": [merged_pr()]})
        a2 = self.plan(e2)
        self.assertEqual(kinds(a2), ["close-issue"])
        self.assertEqual(a2[0]["close_issue"],
                         {"repo": "muse-ops", "number": 700})
        self.assertIn("逐项回执", a2[0]["comment"]["body"])
        self.assertIn("https://github.com/by940528-sudo/TRPG-muse/pull/332",
                      a2[0]["comment"]["body"])

    def test_unknown_predicate_never_closes(self):
        # PR 事实不在快照面 -> unknown，不 pending 不关（误关防护）
        e = ev([issue(701)], comments={"701": []})
        self.assertEqual(self.plan(e), [])

    def test_false_predicate_never_closes(self):
        e = ev([issue(702)], comments={"702": []},
               open_prs={"TRPG-muse": [
                   {"number": 332, "title": "施工", "body": ""}]})
        self.assertEqual(self.plan(e), [])

    def test_live_row_blocks_auto_close(self):
        rows = [{"id": 1, "owner": "bai1", "state": "doing",
                 "ref": "ops#703", "blocked_by": []}]
        e = ev([issue(703)], comments={"703": []},
               merged={"TRPG-muse": [merged_pr()]})
        self.assertEqual(self.plan(e, rows), [])

    def test_comments_unreadable_skips(self):
        e = ev([issue(704)], comments={"704": None},
               merged={"TRPG-muse": [merged_pr()]})
        self.assertEqual(self.plan(e), [])

    def test_contract_change_resets_stability(self):
        e = ev([issue(705)], comments={"705": []},
               merged={"TRPG-muse": [merged_pr()]})
        pending = self.plan(e)[0]["comment"]["body"]
        changed = WO.replace("origin: by940528-sudo/muse-ops#264 §9",
                             "origin: by940528-sudo/muse-ops#264 §9 改")
        e2 = ev([issue(705, body=changed)],
                comments={"705": [comment(pending)]},
                merged={"TRPG-muse": [merged_pr()]})
        self.assertEqual(kinds(self.plan(e2)), ["close-when-pending"])

    def test_mode_b_proposes_instead_of_close(self):
        e = ev([issue(706)], comments={"706": []},
               merged={"TRPG-muse": [merged_pr()]})
        a = self.plan(e, mode="B")
        self.assertEqual(kinds(a), ["b-proposal"])
        self.assertIn("/close", a[0]["comment"]["body"])
        self.assertIn("close-when", a[0]["comment"]["key"])

    def test_excluded_when_autoclose_already_closing(self):
        e = ev([issue(707)], comments={"707": []},
               merged={"TRPG-muse": [merged_pr()]})
        a = clerk_mod.plan_close_when(e, [], NOW, mode="A",
                                      exclude={707})
        self.assertEqual(a, [])


class BLevelTest(unittest.TestCase):
    def plan(self, e, rows=()):
        return clerk_mod.plan_close_when(e, list(rows), NOW, mode="A")

    def test_old_issue_linked_merged_pr_proposed(self):
        e = ev([issue(710, body="旧单无合同。")], comments={"710": []},
               merged={"muse-pings": [merged_pr(
                   n=50, base_ref="main", title="[bai1] 施工（ops#710）")]})
        a = self.plan(e)
        self.assertEqual(kinds(a), ["b-proposal"])
        body = a[0]["comment"]["body"]
        self.assertIn("linked-merged-pr", body)
        self.assertIn("/hold", body)

    def test_proposal_idempotent(self):
        e = ev([issue(711, body="旧单。")], comments={"711": []},
               merged={"muse-pings": [merged_pr(
                   n=51, base_ref="main", title="施工 ops#711")]})
        body = self.plan(e)[0]["comment"]["body"]
        e2 = ev([issue(711, body="旧单。")],
                comments={"711": [comment(body)]},
                merged={"muse-pings": [merged_pr(
                    n=51, base_ref="main", title="施工 ops#711")]})
        a2 = self.plan(e2)
        self.assertNotIn("b-proposal", kinds(a2))
        # 统计 noop 出数：提议 1 待反馈 1
        self.assertTrue(any("驳回率" in a["text"] for a in a2))

    def test_no_proposal_with_live_row_or_contract(self):
        rows = [{"id": 2, "owner": "bai2", "state": "ready",
                 "ref": "ops#712", "blocked_by": []}]
        e = ev([issue(712, body="旧单。")], comments={"712": []},
               merged={"muse-pings": [merged_pr(
                   n=52, base_ref="main", title="施工 ops#712")]})
        self.assertEqual(self.plan(e, rows), [])
        # 有 close_when 合同的单不走 B 级（A 级 pending 而非提议）
        e2 = ev([issue(713)], comments={"713": []},
                merged={"TRPG-muse": [merged_pr()]})
        self.assertEqual(kinds(self.plan(e2)), ["close-when-pending"])

    def test_feedback_reject_rate_and_demotion(self):
        # 10 条已决反馈：4 驳回 6 采纳 -> 驳回率 40% > 30% 降 C
        comments, issues = {}, []
        for i in range(10):
            n = 720 + i
            issues.append(issue(n, body="旧单。"))
            marker = f"<!-- clerk:b-proposal:linked-merged-pr:{i:012x} -->"
            verdict = "/hold 还没做完" if i < 4 else "/close"
            comments[str(n)] = [comment(f"[文员] B 级提议\n{marker}"),
                                comment(f"[bai1] {verdict}")]
        issues.append(issue(799, body="旧单待提议。"))
        comments["799"] = []
        e = ev(issues, comments=comments,
               merged={"muse-pings": [merged_pr(
                   n=60, base_ref="main", title="施工 ops#799")]})
        a = self.plan(e)
        self.assertNotIn("b-proposal", kinds(a))  # 已降 C 不再提议
        stat = [x["text"] for x in a if "驳回率" in x["text"]]
        self.assertTrue(any("40%" in t and "降 C" in t for t in stat),
                        stat)

    def _accepted_event(self, n, verdict):
        marker = "<!-- clerk:b-proposal:linked-merged-pr:abcdef012345 -->"
        return ev([issue(n, body="旧单。")],
                  comments={str(n): [
                      comment(f"[文员] B 级提议关单\n{marker}"),
                      comment(verdict)]})

    def test_signed_close_acceptance_closes_proposed_issue(self):
        # B 级单无活行，ops302 /close 无行可销；采纳由此路径关单
        a = self.plan(self._accepted_event(760, "[bai2] /close"))
        closes = [x for x in a if x["kind"] == "close-issue"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["close_issue"],
                         {"repo": "muse-ops", "number": 760})
        self.assertIn("bai2", closes[0]["comment"]["body"])

    def test_unsigned_close_counts_feedback_but_never_closes(self):
        a = self.plan(self._accepted_event(761, "/close"))
        self.assertNotIn("close-issue", kinds(a))

    def test_signed_close_with_live_row_defers_to_row_owner(self):
        rows = [{"id": 3, "owner": "bai2", "state": "doing",
                 "ref": "ops#762", "blocked_by": []}]
        a = self.plan(self._accepted_event(762, "[bai2] /close"), rows)
        self.assertNotIn("close-issue", kinds(a))

    def test_feedback_below_threshold_still_proposes(self):
        comments, issues = {}, []
        for i in range(10):
            n = 740 + i
            issues.append(issue(n, body="旧单。"))
            marker = f"<!-- clerk:b-proposal:linked-merged-pr:{i:012x} -->"
            verdict = "/hold x" if i < 2 else "/close"
            comments[str(n)] = [comment(f"[文员] B 级提议\n{marker}"),
                                comment(f"[bai1] {verdict}")]
        issues.append(issue(798, body="旧单待提议。"))
        comments["798"] = []
        e = ev(issues, comments=comments,
               merged={"muse-pings": [merged_pr(
                   n=61, base_ref="main", title="施工 ops#798")]})
        self.assertIn("b-proposal", kinds(self.plan(e)))


class DerivePureTest(unittest.TestCase):
    def test_receipt_and_mode_b_action(self):
        contract = {"repo": "by940528-sudo/muse-ops", "number": 10,
                    "close_when": ["pr_merged(by940528-sudo/TRPG-muse#332)"]}
        facts = {"issues": [{"repo": "by940528-sudo/muse-ops",
                             "number": 10, "state": "open",
                             "created_at": NOW - 7200}],
                 "prs": [{"repo": "by940528-sudo/TRPG-muse", "number": 332,
                          "state": "closed", "merged_at": iso(NOW - 3600),
                          "base_ref": "dev", "created_at": NOW - 7200}]}
        r1 = D.derive(facts, [], [contract], {}, NOW)
        self.assertEqual(r1["actions"], [])  # 稳定期未满
        r2 = D.derive(facts, [], [contract], {}, NOW, prev=r1["state"])
        self.assertEqual([a["kind"] for a in r2["actions"]], ["close-issue"])
        receipt = r2["actions"][0]["receipt"]
        self.assertEqual(receipt["predicates"][0]["value"], True)
        self.assertIn("dev", receipt["predicates"][0]["reason"])
        rb = D.derive(facts, [], [contract], {}, NOW, prev=r1["state"],
                      auto_close_mode="B")
        self.assertEqual([a["kind"] for a in rb["actions"]],
                         ["propose-close"])

    def test_proposal_stats_thresholds(self):
        rec = ([{"rule": "r", "outcome": "reject"}] * 3
               + [{"rule": "r", "outcome": "accept"}] * 7)
        st = D.proposal_stats(rec)["r"]
        self.assertEqual(st["reject_rate"], 0.3)
        self.assertFalse(st["demoted"])  # 超 30% 才降，等于不降
        rec2 = [{"rule": "r", "outcome": "reject"}] * 9
        self.assertFalse(D.proposal_stats(rec2)["r"]["demoted"])  # 样本<10


if __name__ == "__main__":
    unittest.main()
