#!/usr/bin/env python3
"""板行全终结直关夹具（by940528-sudo/muse-ops#559 板行 4021）。

用户裁定：文员识别即关——名下实质板行全终结且单仍 open，
当轮直接关单，不落池行、不等宽限、不要求 close_when 合同；
常驻/总单/档案形态豁免。样本含 ops#551-556 同型（板行
3996-4001 done、六单仍 open，真实样本已被手关，此处等价构造）。

用法：python3 clerk/tests/board_done_close_test.py [-v]
"""
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import clerk as clerk_mod  # noqa: E402
import teamlib  # noqa: E402

NOW = 1797000000


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def row(rid, ref, state="done", **kw):
    r = {"id": rid, "owner": "bai1", "state": state,
         "blocked_by": [], "lease_until": 0, "gen": 1, "ref": ref,
         "title": f"行{rid}", "updated": NOW - 60, "kind": "work",
         "src": "", "due": 0, "holder": "", "meta": "",
         "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


def ev(issues_by_repo, archived=(), merged=None):
    repos = {}
    for repo in ("muse-ops", "muse-pings", "muse-trpg",
                 "muse-btc", "muse-exp", "muse-math"):
        repos[repo] = {"open_prs": [], "open_issues": [],
                       "merged_prs": [], "closed_prs": [],
                       "closed_issues": [], "issue_bodies": {},
                       "issue_states": {}, "issue_comments": {}}
    for repo, issues in issues_by_repo.items():
        repos[repo]["open_issues"] = issues
    for repo, prs in (merged or {}).items():
        repos[repo]["merged_prs"] = prs
    return {"type": "schedule", "xrepo": repos,
            "archived_rows": list(archived),
            "archived_refs": sorted({r["ref"] for r in archived}),
            "archived_srcs": [], "archived_ids":
            [r["id"] for r in archived]}


def issue(n, title=None, body=""):
    return {"number": n, "title": title or f"单 {n}", "body": body,
            "created_at": iso(NOW - 86400),
            "updated_at": iso(NOW - 60)}


def closes(actions):
    return [(a["close_issue"]["repo"], a["close_issue"]["number"])
            for a in actions if a.get("close_issue")]


class BoardDoneCloseTest(unittest.TestCase):
    def plan(self, e, rows=(), planned=()):
        return clerk_mod.plan_board_done_close(
            e, list(rows), NOW, planned=list(planned))

    def test_ops551_556_same_shape_closed_next_round(self):
        archived = [row(3996 + i, f"ops#{551 + i}")
                    for i in range(6)]
        e = ev({"muse-ops": [issue(551 + i) for i in range(6)]},
               archived=archived)
        actions = self.plan(e)
        self.assertEqual(closes(actions),
                         [("muse-ops", 551 + i) for i in range(6)])
        self.assertEqual([a for a in actions if a.get("row")], [])
        for i, a in enumerate(actions):
            self.assertEqual(
                a["comment"]["key"],
                f"board-done-close-muse-ops-{551 + i}")
            self.assertIn(f"#{3996 + i}（done，已归档）",
                          a["comment"]["body"])
            self.assertIn("识别即关", a["comment"]["body"])

    def test_live_row_or_no_row_not_closed(self):
        e = ev({"muse-ops": [issue(10), issue(11), issue(12)]})
        rows = [row(1, "ops#10"),
                row(2, "ops#10", state="ready"),
                row(3, "ops#12", state="doing")]
        self.assertEqual(closes(self.plan(e, rows)), [])

    def test_cancelled_residue_terminal(self):
        e = ev({"muse-ops": [issue(547, "[游戏] 读者带档案")]})
        rows = [row(1, "ops#547"),
                row(2, "ops#547", state="ready",
                    meta=teamlib.fmt_meta({"cancelled_by": "bai1"}))]
        actions = self.plan(e, rows)
        self.assertEqual(closes(actions), [("muse-ops", 547)])
        self.assertIn("#2（cancelled）", actions[0]["comment"]["body"])

    def test_standing_archive_master_exempt_mention_not(self):
        e = ev({"muse-ops": [issue(10, "【档案】长期记录"),
                             issue(11, "改造总单"),
                             issue(12, "[总单] 汇总"),
                             issue(13, "读者带档案修法")]})
        rows = [row(i, f"ops#{9 + i}") for i in range(1, 5)]
        self.assertEqual(closes(self.plan(e, rows)),
                         [("muse-ops", 13)])

    def test_standing_anchor_marker_exempt(self):
        # by940528-sudo/muse-ops#607 板行 4334：常设锚点单
        # （ops#576 同形态：机制 ref 锚点、标题非常驻形态）正文
        # 带标记且名下行全终结 -> 不直关；无标记同形态照常关；
        # 标记只出现在引用/围栏/行内代码里不误触发豁免。
        marker = teamlib.STANDING_ANCHOR_MARKER
        e = ev({"muse-ops": [
            issue(576, "[游戏] 空间客户端同步常设回执单",
                  body=f"关闭条件：guard 存续期间保持 open。\n{marker}\n"),
            issue(577, "[游戏] 空间客户端同步常设回执单",
                  body="关闭条件：guard 存续期间保持 open。\n"),
            issue(578, "引用标记示例单",
                  body=f"> {marker}\n正文。\n"),
            issue(579, "围栏标记示例单",
                  body=f"```\n{marker}\n```\n正文。\n"),
            issue(580, "行内代码标记示例单",
                  body=f"标记形态是 `{marker}`，本单未挂。\n"),
        ]})
        rows = [row(i, f"ops#{575 + i}") for i in range(1, 6)]
        self.assertEqual(closes(self.plan(e, rows)),
                         [("muse-ops", 577), ("muse-ops", 578),
                          ("muse-ops", 579), ("muse-ops", 580)])

    def test_standing_anchor_predicate_shapes(self):
        # 判据单点 teamlib.is_standing_anchor：标记空白变体认、
        # 子串提及不认、空正文不认。
        self.assertTrue(teamlib.is_standing_anchor(
            "<!--standing-anchor-->"))
        self.assertTrue(teamlib.is_standing_anchor(
            "正文\n<!--  standing-anchor  -->\n"))
        self.assertFalse(teamlib.is_standing_anchor(
            "本单是 standing-anchor 常设锚点。"))
        self.assertFalse(teamlib.is_standing_anchor(""))
        self.assertFalse(teamlib.is_standing_anchor(None))

    def test_mechanism_rows_neither_trigger_nor_block(self):
        e = ev({"muse-ops": [issue(20), issue(21), issue(22)]})
        rows = [
            row(1, "ops#20", kind="check",
                src="patrol-zombie-issue:ops#20"),
            row(2, "ops#20", kind="silence", src="clerk-silence-x"),
            row(3, "ops#21"),
            row(4, "ops#21", state="ready", owner="pool",
                kind="check", src="patrol-zombie-issue:ops#21"),
            row(5, "ops#21", state="ready", owner="pool",
                kind="check", src="b-proposal-21"),
            row(6, "ops#22"),
            row(7, "ops#22", state="doing", owner="bai2",
                kind="check", src="b-proposal-22"),
        ]
        self.assertEqual(closes(self.plan(e, rows)),
                         [("muse-ops", 21)])

    def test_cross_repo_and_merged_pr_evidence(self):
        merged = {"muse-pings": [{
            "number": 205, "title": "修法",
            "body": "关联：by940528-sudo/muse-ops#549",
            "created_at": iso(NOW - 7200),
            "merged_at": iso(NOW - 3600), "base_ref": "main"}]}
        e = ev({"muse-ops": [issue(549)],
                "muse-trpg": [issue(88)]}, merged=merged)
        rows = [row(1, "ops#549"), row(2, "trpg#88")]
        actions = self.plan(e, rows)
        self.assertEqual(closes(actions),
                         [("muse-ops", 549), ("muse-trpg", 88)])
        self.assertIn("pings#205 已合入 main",
                      actions[0]["comment"]["body"])
        self.assertIn("无显式关联 PR", actions[1]["comment"]["body"])

    def test_planned_new_row_blocks_and_planned_close_dedup(self):
        e = ev({"muse-ops": [issue(30), issue(31)]})
        rows = [row(1, "ops#30"), row(2, "ops#31")]
        planned = [
            {"kind": "check-row", "row": {"owner": "pool",
             "state": "ready", "ref": "ops#30", "kind": "work",
             "src": "", "title": "新义务"}},
            {"kind": "close-issue",
             "close_issue": {"repo": "muse-ops", "number": 31}},
        ]
        self.assertEqual(closes(self.plan(e, rows, planned)), [])

    def test_repo_error_skipped(self):
        e = ev({"muse-ops": [issue(40)]})
        e["xrepo"]["muse-ops"] = {"error": "boom"}
        self.assertEqual(self.plan(e, [row(1, "ops#40")]), [])

    def test_plan_scan_direct_close_suppresses_b_proposal(self):
        # PR #208 一审必改：无合同旧单＋Closes 关联已合入 PR＋
        # 名下行全终结（归档 done）时，plan_close_when 先产 B 级
        # 提议、直关后到——本轮被直关的单只许 close-issue，
        # 无 b-proposal 评论、无 b-proposal-row pool 行；未被
        # 直关的同形单（无板行）提议照旧，不误伤。
        archived = [row(3996, "ops#549")]
        merged = {"muse-pings": [
            {"number": 205, "title": "修法",
             "body": "Closes by940528-sudo/muse-ops#549",
             "created_at": iso(NOW - 7200),
             "merged_at": iso(NOW - 3600), "base_ref": "main"},
            {"number": 206, "title": "修法二",
             "body": "Closes by940528-sudo/muse-ops#550",
             "created_at": iso(NOW - 7200),
             "merged_at": iso(NOW - 3600), "base_ref": "main"}]}
        e = ev({"muse-ops": [issue(549, body="旧单无合同。"),
                              issue(550, body="旧单无合同。")]},
               archived=archived, merged=merged)
        e["xrepo"]["muse-ops"]["issue_comments"] = {"549": [],
                                                    "550": []}
        actions = clerk_mod.plan_scan(e, [], NOW, {})
        self.assertEqual(closes(actions), [("muse-ops", 549)])
        self.assertEqual(
            [a for a in actions if a.get("kind") in
             ("b-proposal", "b-proposal-row",
              "b-proposal-row-note")
             and ((a.get("comment") or {}).get("number") == 549
                  or (a.get("row") or {}).get("ref") == "ops#549")],
            [])
        self.assertEqual(
            [a["kind"] for a in actions
             if a.get("kind") in ("b-proposal", "b-proposal-row")],
            ["b-proposal"])  # ops#592 双写：评论＋落行同动作  # ops#550 提议保留

    def test_plan_scan_integration_no_pool_row(self):
        archived = [row(3996, "ops#551")]
        e = ev({"muse-ops": [issue(551)]}, archived=archived)
        actions = clerk_mod.plan_scan(e, [], NOW, {})
        self.assertIn(("muse-ops", 551), closes(actions))
        self.assertEqual(
            [a for a in actions
             if (a.get("row") or {}).get("ref") == "ops#551"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
