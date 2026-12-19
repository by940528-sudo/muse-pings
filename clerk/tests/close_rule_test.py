#!/usr/bin/env python3
"""关单单函数验收夹具（by940528-sudo/muse-ops#639，终稿第 15 条）。

验收口径：①关单判读实现恰一处、四旧入口名生产代码零命中；
②离线回放：行全终结且无未合关联 PR -> 关单动作＋证据；存在
未终结行 -> 不关；存在未合关联 PR -> 不关（待关判据原样保留：
行全终结且无未合关联 PR）；③面板（derive pending_close）与
文员（扫描直关）共用同一判据函数对象。
用法：python3 clerk/tests/close_rule_test.py [-v]
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)
import clerk_actions  # noqa: E402
import derive as D  # noqa: E402
from rules.close import close_rule  # noqa: E402

NOW = 1797000000
REF = "by940528-sudo/muse-ops#639"


def row(rid=4553, state="done"):
    return {"id": rid, "owner": "bai9", "state": state,
            "blocked_by": [], "lease_until": 0, "gen": 2,
            "ref": "ops#639", "title": "关单合并", "updated": NOW,
            "kind": "work", "src": "", "due": 0, "holder": "",
            "meta": "", "branch": "", "next": "", "wo": ""}


def facts(prs=()):
    return {"issues": [{"repo": "by940528-sudo/muse-ops",
                        "number": 639, "state": "open",
                        "title": "关单四套并一", "body": "",
                        "created_at": NOW - 86400}],
            "prs": list(prs), "branches": []}


def scan():
    return {"owner": "by940528-sudo", "ops_repo": "muse-ops",
            "ops_ok": False, "board_done_ok": True,
            "ops_open_numbers": [639], "closed_numbers": set(),
            "open_truncated": False, "comments_map": {},
            "records": [],
            "board_done_issues": [{"repo": "muse-ops",
                                   "number": 639,
                                   "title": "关单四套并一",
                                   "body": ""}]}


def open_pr():
    return {"repo": "by940528-sudo/muse-pings", "number": 260,
            "state": "open", "merged_at": None, "title": "施工",
            "body": "关联：by940528-sudo/muse-ops#639",
            "created_at": NOW - 3600}


class CloseRuleReplayTest(unittest.TestCase):
    def test_all_terminal_no_open_pr_closes_with_evidence(self):
        out = close_rule(facts(), [], archived_rows=[row()],
                         now=NOW, scan=scan())
        self.assertTrue(out["verdicts"][REF]["pending_close"])
        closes = [a for a in out["actions"]
                  if a["kind"] == "close-issue"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["close_issue"],
                         {"repo": "muse-ops", "number": 639})
        self.assertIn("4553（done，已归档）",
                      closes[0]["comment"]["body"])
        self.assertIn("无未合显式关联 PR",
                      closes[0]["comment"]["body"])

    def test_unfinished_row_never_closes(self):
        out = close_rule(facts(), [row(state="doing")],
                         archived_rows=[row(rid=4554)], now=NOW,
                         scan=scan())
        self.assertNotIn(REF, out["verdicts"])
        self.assertEqual(
            [a for a in out["actions"]
             if a["kind"] == "close-issue"], [])

    def test_open_linked_pr_blocks_close(self):
        out = close_rule(facts(prs=[open_pr()]), [],
                         archived_rows=[row()], now=NOW,
                         scan=scan())
        verdict = out["verdicts"][REF]
        self.assertFalse(verdict["pending_close"])
        self.assertEqual(verdict["open_linked_prs"],
                         ["by940528-sudo/muse-pings#260"])
        self.assertEqual(
            [a for a in out["actions"]
             if a["kind"] == "close-issue"], [])


class CloseRuleSinglePointTest(unittest.TestCase):
    def test_panel_and_clerk_share_same_function_object(self):
        # 面板面 derive 与文员面 clerk_actions 引用同一函数对象，
        # 不是两份同名实现。
        self.assertIs(D.close_rule, close_rule)
        self.assertIs(clerk_actions.close_rule, close_rule)
        panel = D.derive(facts(), [], [], {}, NOW,
                         archived_rows=[row()])["pending_close"]
        clerk = close_rule(facts(), [],
                           archived_rows=[row()])["verdicts"]
        self.assertEqual(panel, clerk)

    def test_old_entry_names_zero_hits_in_production(self):
        old = ("plan_close_when", "plan_board_done_close",
               "plan_close_cmd", "pending_close_verdicts",
               "issue_work_block")
        offenders = []
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs
                       if d not in (".git", "tests", "__pycache__",
                                    "board", "board-archive",
                                    "stamps", "metrics", "world",
                                    "transfer", "inbox")]
            for name in files:
                if not (name.endswith(".py") or name == "team"):
                    continue
                path = os.path.join(base, name)
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                for entry in old:
                    if entry in text:
                        offenders.append(
                            f"{os.path.relpath(path, ROOT)}:{entry}")
        self.assertEqual(offenders, [])

    def test_close_when_without_evaluate_fails_fast(self):
        contract = {"repo": "by940528-sudo/muse-ops",
                    "number": 639,
                    "close_when": ["pr_merged(x/y#1)"]}
        with self.assertRaises(ValueError):
            close_rule(facts(), [], [contract], now=NOW)


if __name__ == "__main__":
    unittest.main(verbosity=2)
