#!/usr/bin/env python3
"""PR 合入后文员自动给作者落收口行验收夹具。

口径：关联 PR 已合入＋关联单仍 open＋作者名下有与该单相关
的未终结实质行 -> 给作者落一张点名行（陈述句标题、ref 指
关联单、标题带 PR ref）；同一 PR 只落一次（src 去重查活板
全状态＋归档）；作者行全终结、单已关闭、PR 未合入、无关联
单、相关行不在作者名下均不落；作者认不出出 noop 不落行。
用法：python3 clerk/tests/merged_closeout_test.py [-v]
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)
from rules.close import close_rule  # noqa: E402
import rules.predicates  # noqa: E402,F401 先载 predicates 解 scans 循环导入（同 reconciler 入口序）
from rules.scans import _close_facts  # noqa: E402

NOW = 1797000000
ISSUE = {"repo": "by940528-sudo/muse-ops", "number": 689,
         "state": "open", "title": "合入收口", "body": "",
         "created_at": NOW - 86400}


def row(rid=5194, owner="bai1", state="doing", ref="ops#689",
        src=""):
    return {"id": rid, "owner": owner, "state": state,
            "blocked_by": [], "lease_until": 0, "gen": 2,
            "ref": ref, "title": "在办行", "updated": NOW,
            "kind": "work", "src": src, "due": 0, "holder": "",
            "meta": "", "branch": "", "next": "", "wo": ""}


def merged_pr(author="bai1", body="关联：by940528-sudo/muse-ops#689",
              merged_at="2026-12-20T00:00:00Z", number=300):
    return {"repo": "by940528-sudo/muse-pings", "number": number,
            "state": "closed", "merged_at": merged_at,
            "title": "[bai1] 施工", "body": body,
            "author": author, "created_at": NOW - 3600,
            "base_ref": "main"}


def facts(prs=(), issues=(ISSUE,)):
    return {"issues": list(issues), "prs": list(prs),
            "branches": []}


def scan():
    return {"owner": "by940528-sudo", "ops_repo": "muse-ops",
            "ops_ok": False, "board_done_ok": True,
            "ops_open_numbers": [689], "closed_numbers": set(),
            "open_truncated": False, "comments_map": {},
            "records": [],
            "board_done_issues": [{"repo": "muse-ops",
                                   "number": 689,
                                   "title": "合入收口",
                                   "body": ""}]}


def closeout_actions(out):
    return [a for a in out["actions"]
            if a["kind"] == "merged-closeout-row"]


def run(board, prs=(merged_pr(),), archived=(), planned=(),
        issues=(ISSUE,)):
    return close_rule(facts(prs, issues), board,
                      archived_rows=list(archived), now=NOW,
                      scan=scan(), planned=list(planned))


class MergedCloseoutTriggerTest(unittest.TestCase):
    def test_merged_pr_open_issue_author_row_creates_row(self):
        out = run([row()])
        acts = closeout_actions(out)
        self.assertEqual(len(acts), 1)
        new = acts[0]["row"]
        self.assertEqual(new["owner"], "bai1")
        self.assertEqual(new["state"], "ready")
        self.assertEqual(new["ref"], "ops#689")
        self.assertEqual(new["src"], "merged-closeout-muse-pings-300")
        self.assertIn("pings#300 已合入", new["title"])
        self.assertIn("ops#689 仍 open", new["title"])
        self.assertIn("#5194", acts[0]["draft"])
        # 标题陈述句：不带祈使词
        for word in ("请", "必须", "务必"):
            self.assertNotIn(word, new["title"])

    def test_second_round_with_row_on_board_no_duplicate(self):
        first = closeout_actions(run([row()]))[0]["row"]
        landed = row(rid=5200, owner=first["owner"],
                     state="ready", ref=first["ref"],
                     src=first["src"])
        self.assertEqual(closeout_actions(run([row(), landed])),
                         [])

    def test_done_or_archived_closeout_row_still_dedups(self):
        src = "merged-closeout-muse-pings-300"
        done = row(rid=5200, state="done", src=src)
        self.assertEqual(closeout_actions(run([row(), done])), [])
        self.assertEqual(
            closeout_actions(run([row()], archived=[done])), [])

    def test_author_rows_all_terminal_no_row(self):
        self.assertEqual(
            closeout_actions(run([row(state="done")])), [])

    def test_related_row_of_other_owner_no_row(self):
        self.assertEqual(
            closeout_actions(run([row(owner="bai2")])), [])

    def test_issue_closed_no_row(self):
        closed = dict(ISSUE, state="closed")
        self.assertEqual(
            closeout_actions(run([row()], issues=[closed])), [])

    def test_pr_not_merged_no_row(self):
        pr = merged_pr(merged_at=None)
        pr["state"] = "open"
        self.assertEqual(closeout_actions(run([row()], prs=[pr])),
                         [])

    def test_pr_without_linked_issue_no_row(self):
        pr = merged_pr(body="无关联声明，正文顺带提 ops#689")
        self.assertEqual(closeout_actions(run([row()], prs=[pr])),
                         [])

    def test_machine_line_row_ref_derives_linked_issue(self):
        # 跨仓交付 PR 模板无「关联：」行、正文只散文提单号时，
        # 机读行「代次：板行 N」经板行 ref 派生关联单
        # （by940528-sudo/muse-ops#798 复盘：sword-world-2-5
        # 交付 PR 关联集为空、收口行永不触发）。
        pr = merged_pr(body=(
            "Agent: bai1\n审查者：pool\n"
            "代次：板行 5194 gen=2\n\n"
            "实施单 by940528-sudo/muse-ops#689，散文提及。"))
        acts = closeout_actions(run([row()], prs=[pr]))
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["row"]["ref"], "ops#689")

    def test_machine_line_unknown_row_no_derivation(self):
        pr = merged_pr(body=(
            "Agent: bai1\n审查者：pool\n"
            "代次：板行 9999 gen=2\n"))
        self.assertEqual(
            closeout_actions(run([row()], prs=[pr])), [])

    def test_author_rework_row_on_pr_ref_counts_related(self):
        rework = row(ref="pings#300")
        self.assertEqual(len(closeout_actions(run([rework]))), 1)

    def test_unknown_author_no_row(self):
        out = run([row()], prs=[merged_pr(author="")])
        self.assertEqual(closeout_actions(out), [])

    def test_bai0_or_pool_author_no_row(self):
        # valid_owner 对 bai0/pool 恒合法（行 owner 口径），但
        # 二者不是握收口义务的作者本人：即便名下有未终结相关
        # 行，判读层也显式排除、不落收口行。
        for author in ("bai0", "pool"):
            out = run([row(owner=author)],
                      prs=[merged_pr(author=author)])
            self.assertEqual(closeout_actions(out), [], author)

    def test_multi_linked_issues_one_row_lists_others(self):
        other = dict(ISSUE, number=690)
        pr = merged_pr(body="关联：by940528-sudo/muse-ops#689\n"
                            "Closes by940528-sudo/muse-ops#690")
        out = run([row(), row(rid=5195, ref="ops#690")],
                  prs=[pr], issues=[ISSUE, other])
        acts = closeout_actions(out)
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["row"]["ref"], "ops#689")
        self.assertIn("muse-ops#690", acts[0]["draft"])

    def test_planned_done_of_author_row_suppresses(self):
        planned = [{"kind": "close-row",
                    "update": {"id": 5194,
                               "set": {"state": "done"}}}]
        self.assertEqual(
            closeout_actions(run([row()], planned=planned)), [])

    def test_closeout_row_is_substantive_blocks_direct_close(self):
        # 收口行本身计入待关判读：原行终结、收口行未终结时
        # 单不直关，等作者收口后走既有判据。
        src = "merged-closeout-muse-pings-300"
        board = [row(state="done"),
                 row(rid=5200, state="ready", src=src)]
        out = run(board)
        self.assertNotIn("by940528-sudo/muse-ops#689",
                         out["verdicts"])
        self.assertEqual(
            [a for a in out["actions"]
             if a["kind"] == "close-issue"], [])


class CloseFactsAuthorTest(unittest.TestCase):
    def _snap(self, pr):
        return {"muse-pings": {"open_prs": [], "open_issues": [],
                               "merged_prs": [pr],
                               "closed_prs": [],
                               "closed_issues": [],
                               "issue_states": {}}}

    def test_author_from_machine_line(self):
        pr = {"number": 300, "title": "施工",
              "body": "执行人：bai3｜审查者：pool\n关联：x/y#1",
              "created_at": "", "merged_at": "2026-12-20T00:00:00Z",
              "base_ref": "main"}
        facts_out = _close_facts(self._snap(pr))
        self.assertEqual(facts_out["prs"][0]["author"], "bai3")

    def test_author_from_title_signer(self):
        pr = {"number": 300, "title": "[bai4] 施工", "body": "",
              "created_at": "", "merged_at": "2026-12-20T00:00:00Z",
              "base_ref": "main"}
        facts_out = _close_facts(self._snap(pr))
        self.assertEqual(facts_out["prs"][0]["author"], "bai4")


if __name__ == "__main__":
    unittest.main(verbosity=2)
