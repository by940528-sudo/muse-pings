#!/usr/bin/env python3
"""评审链派生单轨夹具（by940528-sudo/muse-ops#297 切换、
by940528-sudo/muse-ops#300 子单 2D-A 删回滚开关与文员落行判读
生成器，设计 §9 Phase 2）：收件箱呈现＋本地现算口径、池认领撤池、
30 分钟超时扩呈现（bai0/作者恒排除）、冲突挂起不进审查建议、
文员不预落评审行、池呈现两段排序快照。

用法：python3 clerk/tests/review_chain_test.py [-v]
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
import derive as D  # noqa: E402
import doorbell  # noqa: E402
import teamlib  # noqa: E402
import render  # noqa: E402
import reconciler as clerk_mod  # noqa: E402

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


class PoolClaimTest(unittest.TestCase):
    def test_review_in_pool_claimable_not_author(self):
        r = run({"prs": [pr()]},
                heartbeats=hb("bai0", "bai1", "bai2", "bai3"))
        pool = [o for o in r["pool"] if o["kind"] == "review"]
        self.assertEqual(len(pool), 1)
        self.assertTrue(D.claimable_by(pool[0], "bai2"))
        self.assertFalse(D.claimable_by(pool[0], "bai1"))  # 作者
        self.assertTrue(D.claimable_by(pool[0], "bai0"))
        self.assertEqual(
            [o["id"] for o in teamlib.claimable_pool(r["pool"], "bai0")],
            [pool[0]["id"]])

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
            [o["id"] for o in teamlib.claimable_pool(r["pool"], "bai5")],
            [])
        # 30 分钟后扩呈现：全体适格可认领（含 bai0）
        r2 = run({"prs": [pr(created_at=NOW - 1860,
                             head_pushed_at=NOW - 1860)]},
                 board=board, heartbeats=members)
        ob2 = [o for o in r2["pool"] if o["kind"] == "review"][0]
        self.assertEqual(ob2["presentation"], "expanded")
        self.assertTrue(D.claimable_by(ob2, "bai5"))
        self.assertTrue(D.claimable_by(ob2, "bai0"))
        self.assertIn("超时扩呈现", ob2["evidence"])

    def test_stale_targeted_snapshot_expands_by_expand_at(self):
        # 板行 3156：world 快照生成在扩呈现前（仍标 targeted），
        # 判读带 now 核 expand_at——已过即按 expanded 放行适格
        # 成员，不等快照刷新；未过仍拒；excluded/bai0 过期仍拒。
        # claim（derive.claimable_by）与呈现（teamlib.claimable_pool）
        # 共用 teamlib.presentation_allows 同一判据，三面同判。
        ob = {"id": "rev1", "kind": "review", "pool": True,
              "target": {"type": "pr", "ref": "pings#158"},
              "presentation": "targeted",
              "presented_to": ["bai3", "bai4", "bai7"],
              "expand_at": NOW, "excluded": ["bai1", "bai2"],
              "suspended": False}
        # expand_at 未过：名单外拒、名单内放行
        self.assertFalse(D.claimable_by(ob, "bai8", NOW - 1))
        self.assertEqual(
            teamlib.claimable_pool([ob], "bai8", NOW - 1), [])
        self.assertTrue(D.claimable_by(ob, "bai3", NOW - 1))
        # expand_at 已过（含恰等）：名单外适格成员放行
        self.assertTrue(D.claimable_by(ob, "bai8", NOW))
        self.assertEqual(
            [o["id"] for o in
             teamlib.claimable_pool([ob], "bai8", NOW + 60)],
            ["rev1"])
        self.assertTrue(teamlib.presentation_allows(ob, "bai8", NOW))
        # excluded（作者/首审）过期仍拒；bai0 不在 excluded、扩呈现后可认领
        self.assertFalse(D.claimable_by(ob, "bai1", NOW + 60))
        self.assertFalse(D.claimable_by(ob, "bai2", NOW + 60))
        self.assertTrue(D.claimable_by(ob, "bai0", NOW + 60))
        self.assertEqual(
            teamlib.claimable_pool([ob], "bai1", NOW + 60), [])
        self.assertEqual(
            [o["id"] for o in
             teamlib.claimable_pool([ob], "bai0", NOW + 60)],
            ["rev1"])
        # render 标签同判据现算：expand_at 已过标超时扩呈现，
        # 未过标定向呈现，不信快照旧标记
        self.assertIn("超时扩呈现", render._ob_line(ob, NOW + 60))
        self.assertIn("定向呈现", render._ob_line(ob, NOW - 1))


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
        line = render._ob_line(suspended[0])
        self.assertIn("挂起", line)
        self.assertIn("冲突", line)


class ClerkSingleTrackTest(unittest.TestCase):
    EV = {"type": "pr-opened", "key": "pr-opened-1", "number": 1,
          "repo": "muse-ops", "title": "示例",
          "body": "Agent: bai1\n审查者：pool\n执行人：bai1",
          "head": "abc1234def"}

    def test_switch_deleted(self):
        self.assertFalse(hasattr(teamlib, "review_chain_mode"))
        root = os.path.join(HERE, "..", "..")
        self.assertFalse(os.path.exists(
            os.path.join(root, "clerk", "review-chain-mode")))
        self.assertFalse(os.path.exists(
            os.path.join(root, "clerk", "review-chain-mode.README.md")))

    def test_pr_opened_no_review_row(self):
        acts = clerk_mod.reconcile(dict(self.EV), [], NOW, set(),
                              stamps={"bai1": NOW, "bai2": NOW})
        kinds = [a["kind"] for a in acts]
        self.assertNotIn("review-row", kinds)
        self.assertTrue(any("派生驱动" in a["text"] for a in acts))

    def test_verdict_without_row_noop(self):
        ev = {"type": "comment", "key": "c1", "number": 1,
              "repo": "muse-ops", "is_pr": True,
              "body": "[bai2] /verdict changes@abc1234 ｜ 需改",
              "author_association": "OWNER", "author_login": "x"}
        acts = clerk_mod.reconcile(ev, [], NOW, set(),
                              stamps={"bai1": NOW, "bai2": NOW})
        self.assertEqual([a["kind"] for a in acts], ["noop"])
        self.assertIn("derive 派生", acts[0]["text"])

    def test_verdict_claimed_row_done_no_transfer(self):
        # 认领租约行 verdict 收口 done，不转返工/合入行
        ev = {"type": "comment", "key": "c2", "number": 1,
              "repo": "muse-ops", "is_pr": True,
              "body": "[bai2] /verdict changes@abc1234 ｜ 需改",
              "author_association": "OWNER", "author_login": "x",
              "pr_head": "abc1234def"}
        rows = [row(9, "bai2", ref="ops#1")]
        acts = clerk_mod.reconcile(ev, rows, NOW, set(),
                              stamps={"bai1": NOW, "bai2": NOW})
        self.assertEqual([a["kind"] for a in acts], ["row-done"])
        self.assertEqual(acts[0]["done"], 9)
        self.assertIn("verdict=changes",
                      acts[0]["update"]["set"]["meta"])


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
