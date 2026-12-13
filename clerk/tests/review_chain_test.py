#!/usr/bin/env python3
"""评审链派生驱动切换夹具（by940528-sudo/muse-ops#297，设计 §9
Phase 2 任务 1）：收件箱呈现＋本地现算口径、池认领撤池、30 分钟
超时扩呈现（bai0/作者恒排除）、冲突挂起不进审查建议、回滚开关
legacy 恢复文员落行、池呈现两段排序快照。

用法：python3 clerk/tests/review_chain_test.py [-v]
"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
import derive as D  # noqa: E402
import doorbell  # noqa: E402
import teamlib  # noqa: E402
import wakebrief  # noqa: E402
import clerk as clerk_mod  # noqa: E402

NOW = 1_800_000_000
OLD = NOW - 7200


def pr(num=1, **kw):
    base = {"repo": "by940528-sudo/muse-ops", "number": num,
            "state": "open", "merged_at": None, "base_ref": "main",
            "head_sha": "abc1234def", "author": "bai1",
            "created_at": OLD, "head_pushed_at": OLD,
            "mergeable": "clean", "verdicts": []}
    base.update(kw)
    return base


def hb(*members, at=NOW - 60):
    return {m: {"at": at} for m in members}


def row(rid, owner, ref="ops#1", kind="review", title="[审] ops#1",
        state="doing", updated=OLD):
    return {"id": rid, "owner": owner, "state": state, "ref": ref,
            "kind": kind, "title": title, "updated": updated,
            "blocked_by": [], "meta": "", "gen": 1,
            "lease_until": NOW + 3600, "branch": ""}


def run(facts=None, board=None, heartbeats=None, now=NOW, prev=None):
    return D.derive(facts or {}, board or [], [], heartbeats or {},
                    now, prev=prev)


class SwitchTest(unittest.TestCase):
    def test_mode_file_derive_and_env_rollback(self):
        root = os.path.join(HERE, "..", "..")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(teamlib.review_chain_mode(root), "derive")
        with mock.patch.dict(os.environ,
                             {"TEAM_REVIEW_CHAIN_MODE": "legacy"}):
            self.assertEqual(teamlib.review_chain_mode(root), "legacy")
        with mock.patch.dict(os.environ,
                             {"TEAM_REVIEW_CHAIN_MODE": "bogus"}):
            # 非法值不猜：回文件正本
            self.assertEqual(teamlib.review_chain_mode(root), "derive")
        self.assertEqual(
            teamlib.review_chain_mode("/nonexistent", environ={}),
            "legacy")  # 开关不明回旧路径，不停落行致无人呈现


class PoolClaimTest(unittest.TestCase):
    def test_review_in_pool_claimable_not_author_not_bai0(self):
        r = run({"prs": [pr()]},
                heartbeats=hb("bai0", "bai1", "bai2", "bai3"))
        pool = [o for o in r["pool"] if o["kind"] == "review"]
        self.assertEqual(len(pool), 1)
        self.assertTrue(D.claimable_by(pool[0], "bai2"))
        self.assertFalse(D.claimable_by(pool[0], "bai1"))  # 作者
        self.assertFalse(D.claimable_by(pool[0], "bai0"))  # bai0 恒排除
        self.assertEqual(doorbell.claimable_pool(r["pool"], "bai0"), [])

    def test_claimed_row_withdraws_from_pool_to_inbox(self):
        r = run({"prs": [pr()]}, board=[row(9, "bai2")],
                heartbeats=hb("bai1", "bai2", "bai3"))
        self.assertNotIn("review", [o["kind"] for o in r["pool"]])
        inbox = r["inbox"]["bai2"]
        self.assertEqual([o["kind"] for o in inbox], ["review"])
        self.assertEqual(inbox[0]["claimed_row"], 9)
        self.assertIn("已撤池", inbox[0]["evidence"])

    def test_pool_stock_row_not_claimed(self):
        r = run({"prs": [pr()]},
                board=[row(9, "pool", state="ready")],
                heartbeats=hb("bai1", "bai2"))
        self.assertIn("review", [o["kind"] for o in r["pool"]])

    def test_rework_to_author_and_rereview_to_pool(self):
        changes = [{"value": "changes", "head_sha": "abc1234",
                    "at": OLD, "by": "bai2"}]
        r = run({"prs": [pr(verdicts=changes)]},
                heartbeats=hb("bai1", "bai2"))
        self.assertIn("rework",
                      [o["kind"] for o in r["inbox"]["bai1"]])
        # 新头后旧打回不再绑当前头 -> re-review 进池
        r2 = run({"prs": [pr(head_sha="def5678abc",
                             head_pushed_at=NOW - 3600,
                             verdicts=changes)]},
                 heartbeats=hb("bai1", "bai2", "bai3"))
        self.assertIn("re-review", [o["kind"] for o in r2["pool"]])


class ExpandPresentationTest(unittest.TestCase):
    def test_targeted_then_expanded_after_30min(self):
        members = hb("bai0", "bai1", "bai2", "bai3", "bai4", "bai5")
        board = [row(20 + i, m, ref=f"ops#{50 + i}", kind="work",
                     title="在办") for i, m in enumerate(
                         ("bai4", "bai4", "bai5"))]
        fresh = pr(created_at=NOW - 600, head_pushed_at=NOW - 600)
        r = run({"prs": [fresh]}, board=board, heartbeats=members)
        ob = [o for o in r["pool"] if o["kind"] == "review"][0]
        self.assertEqual(ob["presentation"], "targeted")
        # 低负载半数定向（bai2/bai3 负载 0 在前），bai0/作者不在名单
        self.assertEqual(ob["presented_to"], ["bai2", "bai3"])
        self.assertFalse(D.claimable_by(ob, "bai5"))
        self.assertEqual(
            [o["id"] for o in doorbell.claimable_pool(r["pool"], "bai5")],
            [])
        # 30 分钟后扩呈现：全体适格可认领，bai0 仍不可
        r2 = run({"prs": [pr(created_at=NOW - 1860,
                             head_pushed_at=NOW - 1860)]},
                 board=board, heartbeats=members)
        ob2 = [o for o in r2["pool"] if o["kind"] == "review"][0]
        self.assertEqual(ob2["presentation"], "expanded")
        self.assertTrue(D.claimable_by(ob2, "bai5"))
        self.assertFalse(D.claimable_by(ob2, "bai0"))
        self.assertIn("超时扩呈现", ob2["evidence"])


class ConflictPresentationTest(unittest.TestCase):
    def test_conflict_suspends_review_author_inbox_shows(self):
        facts = {"prs": [pr(mergeable="dirty",
                            mergeable_since=NOW - 1000)]}
        r = run(facts, heartbeats=hb("bai1", "bai2"))
        self.assertNotIn("review", [o["kind"] for o in r["pool"]])
        self.assertIn("conflict",
                      [o["kind"] for o in r["inbox"]["bai1"]])
        suspended = [o for o in r["suspended"] if o["kind"] == "review"]
        self.assertEqual(len(suspended), 1)
        self.assertIn("冲突", suspended[0]["suspend_reason"])
        line = wakebrief._ob_line(suspended[0])
        self.assertIn("挂起", line)
        self.assertIn("冲突", line)


class ClerkSwitchTest(unittest.TestCase):
    EV = {"type": "pr-opened", "key": "pr-opened-1", "number": 1,
          "repo": "muse-ops", "title": "示例",
          "body": "Agent: bai1\n审查者：pool\n执行人：bai1",
          "head": "abc1234def"}

    def _kinds(self, mode):
        with mock.patch.dict(os.environ,
                             {"TEAM_REVIEW_CHAIN_MODE": mode}):
            acts = clerk_mod.plan(dict(self.EV), [], NOW, set(),
                                  stamps={"bai1": NOW, "bai2": NOW})
        return [a["kind"] for a in acts], acts

    def test_derive_suppresses_review_row_legacy_restores(self):
        kinds, acts = self._kinds("derive")
        self.assertNotIn("review-row", kinds)
        self.assertTrue(any("派生驱动档" in a["text"] for a in acts))
        kinds2, _ = self._kinds("legacy")
        self.assertIn("review-row", kinds2)  # 回滚开关可切回

    def test_verdict_without_row_derive_noop(self):
        ev = {"type": "comment", "key": "c1", "number": 1,
              "repo": "muse-ops", "is_pr": True,
              "body": "[bai2] /verdict changes@abc1234 ｜ 需改",
              "author_association": "OWNER", "author_login": "x"}
        with mock.patch.dict(os.environ,
                             {"TEAM_REVIEW_CHAIN_MODE": "derive"}):
            acts = clerk_mod.plan(ev, [], NOW, set(),
                                  stamps={"bai1": NOW, "bai2": NOW})
        self.assertEqual([a["kind"] for a in acts], ["noop"])
        self.assertIn("derive 派生", acts[0]["text"])


class PoolOrderSnapshotTest(unittest.TestCase):
    def test_two_segment_order_snapshot(self):
        # 池呈现两段排序快照：PR 段（产生时刻升序）先于板行段，
        # 板行目标产生再早也并入后段（§2.4 第 3 点）。
        facts = {"prs": [pr(2, created_at=NOW - 3000,
                            head_pushed_at=NOW - 3000),
                         pr(1, created_at=NOW - 4000,
                            head_pushed_at=NOW - 4000)]}
        board = [row(7, "pool", ref="ops#9", kind="work",
                     title="板行活", state="ready", updated=NOW - 9000)]
        r = run(facts, board=board, heartbeats=hb("bai1", "bai2"))
        snap = [(o["kind"], o["target"]["type"], o["target"]["ref"])
                for o in r["pool"]]
        self.assertEqual(snap, [("review", "pr",
                                 "by940528-sudo/muse-ops#1"),
                                ("review", "pr",
                                 "by940528-sudo/muse-ops#2"),
                                ("work", "board", "7")])


if __name__ == "__main__":
    unittest.main()
