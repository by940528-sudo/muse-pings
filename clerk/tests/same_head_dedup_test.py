#!/usr/bin/env python3
"""派生评审同头双认领机械去重夹具（板行 4544 裁决／
by940528-sudo/muse-ops#636，板行 4545）。

验收判据逐条钉行为：
- 并发双 claim 同 obligation＋head：只剩一行 doing，后认领者
  让位 done 并明示正审行号（落盘后复读全板，先落痕者得）；
- 二审义务（subtype=second-review，obligation id 不同）与
  一审同头并行不被误去重；
- 派生 claim 新建行撞号禁止 bump 跳过重读：整笔重读重跑
  contention 检查（普通 add 撞号 bump 保留）。
mock begin/commit/read_state/world，不碰网络。
用法：python3 clerk/tests/same_head_dedup_test.py [-v]
"""
import contextlib
import copy
import importlib.machinery
import importlib.util
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import inbox  # noqa: E402
import store  # noqa: E402
import teamlib  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

T = 1797621862
HEAD = "ba1751ef17fb5df58be67c3cdad46535880f6edb"
UNDER = {"used_pct": "10", "quota_rem": "4000",
         "reset_at": "2026-12-19 20:06 JST"}


def mkrow(**kw):
    r = {"id": 1, "owner": "pool", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "exp#46", "title": "x",
         "updated": T, "kind": "review", "src": "", "due": 0,
         "holder": "", "meta": "", "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


def review_row(rid, owner, claimed_at, ob="ob-1", head=HEAD,
               title="[复审] exp#46 派生评审认领", state="doing"):
    return mkrow(
        id=rid, owner=owner, state=state, title=title,
        src="derive-review-exp-46",
        meta=teamlib.fmt_meta({"obligation": ob,
                               "obligation_head": head,
                               "claimed_at": str(claimed_at)}))



def _store_of(fake_cas):
    """fake_cas(path, content, message, expect) -> (ok, status, detail)
    适配为 store 后端（put_contents 形），注入 team.STORE。"""
    class Backend:
        def put_contents(self, repo, path, content, message, sha=None,
                         branch=None):
            _ok, status, detail = fake_cas(path, content, message, sha)
            return status, {"message": detail}
    return store.Store(Backend(), sleep=lambda attempt: None)

class PredicateTest(unittest.TestCase):
    def test_earlier_claimed_wins_tie_smaller_id(self):
        mine = review_row(4542, "bai3", T + 7)
        winner = review_row(4541, "bai1", T)
        self.assertIs(
            teamlib.same_head_earlier_review([winner, mine], mine),
            winner)
        # 本人更早：不让位（后者复读时自撤）
        self.assertIsNone(
            teamlib.same_head_earlier_review([winner, mine], winner))
        # 同刻行号小者为正审
        a = review_row(10, "bai1", T)
        b = review_row(11, "bai3", T)
        self.assertIs(teamlib.same_head_earlier_review([a, b], b), a)
        self.assertIsNone(teamlib.same_head_earlier_review([a, b], a))

    def test_done_pool_other_head_other_obligation_ignored(self):
        mine = review_row(11, "bai3", T + 7)
        for other in (
                review_row(10, "bai1", T, state="done"),
                review_row(10, "pool", T, state="ready"),
                review_row(10, "bai1", T, head="otherhead"),
                review_row(10, "bai1", T, ob="ob-2")):
            self.assertIsNone(
                teamlib.same_head_earlier_review([other, mine], mine),
                other)

    def test_second_review_not_deduped_against_first(self):
        first = review_row(10, "bai1", T, ob="ob-first",
                           title="[审] exp#46 派生评审认领")
        second = review_row(11, "bai3", T + 7, ob="ob-second",
                            title="[二审] exp#46 派生评审认领")
        self.assertIsNone(
            teamlib.same_head_earlier_review([first, second], second))
        # 同 obligation id 误配一审/二审类不同亦不互去重
        second_same_ob = review_row(
            11, "bai3", T + 7, ob="ob-first",
            title="[二审] exp#46 派生评审认领")
        self.assertIsNone(teamlib.same_head_earlier_review(
            [first, second_same_ob], second_same_ob))
        # 两名二审同 obligation＋head 仍去重（同一义务）
        second2 = review_row(12, "bai5", T + 9, ob="ob-second",
                             title="[二审] exp#46 派生评审认领")
        self.assertIs(teamlib.same_head_earlier_review(
            [second, second2], second2), second)


class ConcurrentClaimRefTest(unittest.TestCase):
    """模拟并发：两人 claim 快照互不见对方新行（各写不同行文件
    互不冲突），落盘后复读全板才见同头正审。board 为远端真相，
    snapshot 为各自 commit 读入的陈旧快照。"""

    def setUp(self):
        self.board = [mkrow(id=4540, owner="bai9", state="doing",
                            kind="work", ref="ops#1", title="无关行")]
        self.orig = (team.begin, team.transact_rows, team.read_state,
                     team.print_task_brief, team._claim_fresh_block,
                     inbox.world_inbox_full)
        team.print_task_brief = lambda *a, **k: None
        team._claim_fresh_block = lambda *a, **k: None
        team.read_state = lambda: (list(self.board), {}, {}, {})

    def tearDown(self):
        (team.begin, team.transact_rows, team.read_state,
         team.print_task_brief, team._claim_fresh_block,
         inbox.world_inbox_full) = self.orig
        team.BEGIN_INFO.pop("rows_at_begin", None)

    def claim(self, me, t, snapshot, ob):
        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = dict(UNDER)
            team.BEGIN_INFO["rows_at_begin"] = snapshot
            return t

        def fake_transact(fn, msg):
            writes, result = fn(snapshot, {}, {})
            for row, _expect in writes:
                for i, old in enumerate(self.board):
                    if old["id"] == row["id"]:
                        self.board[i] = row
                        break
                else:
                    self.board.append(row)
            return result, snapshot, {}

        team.begin, team.transact_rows = fake_begin, fake_transact
        inbox.world_inbox_full = lambda root, m, tt: {
            "pool": [ob], "mine": [], "suspended": []}
        with contextlib.redirect_stdout(io.StringIO()):
            return team.cmd_claim_ref(me, "exp#46")

    def obligation(self, **kw):
        ob = {"id": "ob-1", "kind": "re-review", "pool": True,
              "target": {"type": "pr", "ref": "exp#46"},
              "excluded": [], "suspended": False,
              "presentation": "expanded", "presented_to": [],
              "head_sha": HEAD}
        ob.update(kw)
        return ob

    def test_concurrent_double_claim_only_one_doing(self):
        # bai1 先认领（快照只有无关行），落 4541 doing
        snap1 = copy.deepcopy(self.board)
        self.assertEqual(
            self.claim("bai1", T, snap1, self.obligation()), 0)
        # 期间无关行 4542 落板；bai3 快照陈旧不见 4541，
        # 7 秒后同义务同头认领落 4543——落盘后复读须让位
        self.board.append(mkrow(id=4542, owner="bai9", state="doing",
                                kind="work", ref="ops#2",
                                title="无关行二"))
        snap2 = [copy.deepcopy(r) for r in self.board
                 if r["id"] != 4541]
        with self.assertRaises(team.ContentionError) as cm:
            self.claim("bai3", T + 7, snap2, self.obligation())
        self.assertIn("4541", str(cm.exception))
        self.assertIn("让位", str(cm.exception))
        reviews = [r for r in self.board if r["kind"] == "review"]
        doing = [r for r in reviews if r["state"] == "doing"]
        self.assertEqual([r["id"] for r in doing], [4541])
        loser = [r for r in reviews if r["id"] == 4543][0]
        self.assertEqual(loser["state"], "done")
        self.assertEqual(
            teamlib.parse_meta(loser["meta"]).get("yield_to"), "4541")

    def test_second_review_same_head_parallel_not_yielded(self):
        # 一审已认领同头 doing；二审义务 id 不同、同头并行认领
        # 不被误去重（快照不见一审行，靠落盘后复读判据放行）
        self.board.append(review_row(
            4541, "bai1", T, ob="ob-first",
            title="[审] exp#46 派生评审认领"))
        self.board.append(mkrow(id=4542, owner="bai9", state="doing",
                                kind="work", ref="ops#2",
                                title="无关行二"))
        snap = [copy.deepcopy(r) for r in self.board
                if r["id"] != 4541]
        ob = self.obligation(id="ob-second", kind="review",
                             subtype="second-review")
        self.assertEqual(self.claim("bai3", T + 7, snap, ob), 0)
        doing = [r for r in self.board
                 if r["kind"] == "review" and r["state"] == "doing"]
        self.assertEqual(sorted(r["id"] for r in doing), [4541, 4543])


class TransactBumpTest(unittest.TestCase):
    def setUp(self):
        self.orig = (team.read_state, team.STORE)
        self.calls = []

    def tearDown(self):
        team.read_state, team.STORE = self.orig

    def test_derived_claim_collision_rereads_not_bump(self):
        winner = review_row(4541, "bai1", T)
        snapshots = [[], [winner]]
        team.read_state = lambda: (snapshots.pop(0), {}, {}, {})

        def fake_cas(path, content, message, expect):
            self.calls.append(path)
            return False, 422, "status=422 已存在"

        team.STORE = _store_of(fake_cas)
        fn_calls = []

        def fn(rows, stamps, shas):
            fn_calls.append(len(rows))
            if rows:  # 整笔重读后 contention 检查重跑
                raise team.ContentionError(
                    "exp#46 已被 bai1 认领（板行 4541）")
            row = review_row(4541, "bai3", T + 7)
            rows.append(row)
            return [(row, None)], row

        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(team.ContentionError) as cm:
                team.transact_rows(fn, "team claim exp#46 by bai3")
        self.assertIn("4541", str(cm.exception))
        self.assertEqual(fn_calls, [0, 1])   # 整笔重读重算
        self.assertEqual(self.calls, ["board/4541.tsv"])  # 未 bump

    def test_ordinary_add_collision_still_bumps(self):
        rows = [mkrow(id=4, kind="work")]
        team.read_state = lambda: (rows, {}, {}, {})
        attempts = []

        def fake_cas(path, content, message, expect):
            attempts.append(path)
            if len(attempts) == 1:
                return False, 422, "status=422 已存在"
            return True, 201, ""

        team.STORE = _store_of(fake_cas)

        def fn(rs, stamps, shas):
            row = mkrow(id=5, kind="work", src="bai1")
            rs.append(row)
            return [(row, None)], row

        with contextlib.redirect_stderr(io.StringIO()):
            result, _rows, _stamps = team.transact_rows(fn, "team add")
        self.assertEqual(result["id"], 6)
        self.assertEqual(attempts, ["board/5.tsv", "board/6.tsv"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
