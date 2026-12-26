"""cli.py 测试：python3 tests/test_cli.py 直接跑，零第三方依赖。

全程走假通道（FakeGh＋临时 Board），不碰网络与真实 board。
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cli
import ledger
from ledger import Board

T0 = 1_700_000_000


class FakeGh:
    """内存版 gh 通道：facts 可预置，评论落进 fact，merge 翻 merged。"""

    def __init__(self):
        self.facts = {}        # ref -> fact dict
        self.posted = []       # (ref, body)
        self.checks_map = {}   # ref -> green/red/pending/unknown

    def get_fact(self, ref):
        return self.facts.get(ref)

    def open_prs(self):
        return {r: f for r, f in self.facts.items()
                if f.get("kind") == "pr" and f.get("state") == "open"}

    def post_comment(self, ref, body):
        self.posted.append((ref, body))
        fact = self.facts.get(ref)
        if fact is not None:
            fact.setdefault("comments", []).append(body)

    def checks(self, ref):
        return self.checks_map.get(ref, "unknown")

    def merge(self, ref):
        fact = self.facts.get(ref)
        if fact is not None:
            fact["merged"] = True
            fact["state"] = "closed"
        return bool(fact and fact["merged"])


def pr_fact(head="abcdef1234567890", author="bai2", **kw):
    fact = {"kind": "pr", "state": "open", "merged": False,
            "author": author, "head": head, "comments": [],
            "labels": [], "changed_files": 1, "additions": 10}
    fact.update(kw)
    return fact


def run(board, gh, members, argv, now=T0):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), \
            contextlib.redirect_stderr(io.StringIO()):
        rc = cli.main(argv, board=board, gh=gh, members=members,
                      config={}, now=now)
    return rc, buf.getvalue()


class CliTestBase(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp(prefix="board-")
        self.board = Board(os.path.join(d, "board"))
        self.gh = FakeGh()
        self.members = {
            "bai1": {"used_pct": 0.1, "last_seen": T0,
                     "capabilities": ["deploy"]},
            "bai2": {"used_pct": 0.1, "last_seen": T0,
                     "capabilities": []},
        }


class AddTest(CliTestBase):
    def test_add_idempotent_replay(self):
        argv = ["--as", "bai1", "add", "--title", "修一件事",
                "--ref", "ops#1"]
        rc1, out1 = run(self.board, self.gh, self.members, argv)
        rc2, out2 = run(self.board, self.gh, self.members, argv)
        self.assertEqual((rc1, rc2), (0, 0))
        self.assertIn("added #1", out1)
        self.assertIn("exists #1", out2)
        self.assertEqual(len(self.board.rows), 1)

    def test_add_done_row_does_not_block_readd(self):
        self.board.add("旧活", ref="ops#1", now=T0)
        self.board.claim(1, "bai1", now=T0)
        self.board.done(1, "bai1", now=T0)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "add", "--title", "旧活",
                       "--ref", "ops#1"])
        self.assertEqual(rc, 0)
        self.assertIn("added #2", out)


class ClaimDoneTest(CliTestBase):
    def test_claim_done_full_flow(self):
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "add", "--title", "干活",
                     "--ref", "ops#2", "--capability", "deploy"])
        self.assertEqual(rc, 0)
        # 无 deploy 能力的 bai2 认领被拒
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai2", "claim", "1"])
        self.assertEqual(rc, 1)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "claim", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("claimed #1 by bai1", out)
        self.assertEqual(self.board.get(1)["state"], "doing")
        # 他人不可代 done
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai2", "done", "1"])
        self.assertEqual(rc, 1)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "done", "1"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.board.get(1)["state"], "done")

    def test_release_returns_to_pool(self):
        self.board.add("活", ref="ops#3", now=T0)
        self.board.claim(1, "bai1", now=T0)
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "release", "1"])
        self.assertEqual(rc, 0)
        row = self.board.get(1)
        self.assertEqual((row["state"], row["owner"]),
                         ("ready", ledger.POOL))


class CorrectTest(CliTestBase):
    def test_correct_whitelist(self):
        self.board.add("活", ref="ops#4", now=T0)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "correct", "1", "capability",
                       "deploy"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.board.get(1)["capability"], "deploy")
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "correct", "1", "owner", "bai2"])
        self.assertEqual(rc, 1)  # 白名单外字段拒


class VerdictMergeTest(CliTestBase):
    REF = "pings#510"

    def setUp(self):
        super().setUp()
        self.gh.facts[self.REF] = pr_fact()
        self.gh.checks_map[self.REF] = "green"

    def test_verdict_then_merge_passes(self):
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "verdict", self.REF, "approve"])
        self.assertEqual(rc, 0)
        self.assertEqual(
            self.gh.posted,
            [(self.REF, "verdict: approve @abcdef12 by bai1")])
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai2", "merge", self.REF])
        self.assertEqual(rc, 0)
        self.assertIn("merged", out)
        self.assertTrue(self.gh.facts[self.REF]["merged"])

    def test_merge_refused_without_verdict(self):
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "merge", self.REF])
        self.assertEqual(rc, 1)
        self.assertFalse(self.gh.facts[self.REF]["merged"])

    def test_merge_refused_when_checks_unknown(self):
        self.gh.checks_map[self.REF] = "unknown"
        run(self.board, self.gh, self.members,
            ["--as", "bai1", "verdict", self.REF, "approve"])
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai2", "merge", self.REF])
        self.assertEqual(rc, 1)
        self.assertFalse(self.gh.facts[self.REF]["merged"])

    def test_author_self_verdict_does_not_open_gate(self):
        run(self.board, self.gh, self.members,
            ["--as", "bai2", "verdict", self.REF, "approve"])
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "merge", self.REF])
        self.assertEqual(rc, 1)


class NextTest(CliTestBase):
    def setUp(self):
        super().setUp()
        # 指名给 bai9 的活（bai9 静默中，指名义务永不过滤）
        self.board.add("指名活", owner="bai9", ref="ops#9", now=T0)
        # 池里人人可认领的活
        self.board.add("池活", ref="ops#10", now=T0)
        # bai1 的 doing 行，租约已过期 -> lease_expired finding
        self.board.add("在办的活", ref="ops#11", now=T0 - 7200)
        self.board.claim(3, "bai1", now=T0 - 7200)
        self.members["bai9"] = {"used_pct": 0.1,
                                "last_seen": T0 - 20000,
                                "capabilities": []}

    def test_next_three_sections_and_on_duty_filter(self):
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai9", "next"], now=T0)
        self.assertEqual(rc, 0)
        self.assertIn("-- 本人活（bai9）--", out)
        self.assertIn("指名活", out)          # 指名义务照常呈现
        self.assertIn("-- 可认领 --", out)
        self.assertIn("不在岗", out)          # 静默超阈：池段被过滤
        self.assertNotIn("池活", out)
        self.assertIn("-- findings（与本人相关）--", out)
        self.assertLessEqual(len(out.rstrip().splitlines()), 40)

    def test_next_claimable_shown_when_on_duty(self):
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "next"], now=T0)
        self.assertEqual(rc, 0)
        self.assertIn("池活", out)
        self.assertIn("lease_expired", out)   # 本人相关 finding 出现
        self.assertIn("在办的活", out)


class IdentityTest(CliTestBase):
    def test_missing_identity_rejected(self):
        rc, _ = run(self.board, self.gh, self.members,
                    ["add", "--title", "x"])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
