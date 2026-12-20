#!/usr/bin/env python3
"""ops#655 终稿第 16 条验收：租约回收三处并一处、成员机停跑 reap。

①回收判读实现恰一处（rules.lease.lease_verdict）、执行恰一处
（reconciler.hygiene.reconcile_reap）、成员侧 reap 入口删除
（team 无 reap/cmd_reap/命令登记）；
②夹具：租约到期行被回收、未到期不动、回收动作幂等
（落盘后同判读零动作）、并发换手 expect fencing 跳过不 clobber；
③既有测试绿（全量另跑）。
用法：python3 clerk/tests/lease_reap_single_test.py [-v]
"""
import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(HERE, ".."))

import store  # noqa: E402
import teamlib  # noqa: E402
from reconciler import apply as apply_mod  # noqa: E402
from reconciler.hygiene import reconcile_reap  # noqa: E402

NOW = 1_800_000_000


def row(**kw):
    r = {"id": 9, "owner": "bai4", "state": "doing", "blocked_by": [],
         "lease_until": NOW - 600, "gen": 2, "ref": "ops#655",
         "title": "在办", "updated": NOW - 7200, "kind": "work",
         "src": "", "due": "", "holder": "bai4/s1", "meta": "",
         "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


def _defs(path):
    tree = ast.parse(open(os.path.join(ROOT, path)).read())
    return {n.name for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef)}


class SingleImplementationTest(unittest.TestCase):
    def test_verdict_and_action_single_place(self):
        self.assertIn("lease_verdict", _defs("rules/lease.py"))
        self.assertNotIn("lease_verdict", _defs("teamlib.py"))
        self.assertIn("reconcile_reap",
                      _defs("reconciler/hygiene.py"))
        self.assertNotIn("reconcile_lease_expired",
                         _defs("reconciler/hygiene.py"))

    def test_member_reap_entry_deleted(self):
        team_defs = _defs("team")
        self.assertNotIn("reap", team_defs)
        self.assertNotIn("cmd_reap", team_defs)
        src = open(os.path.join(ROOT, "team")).read()
        self.assertNotIn('"reap":', src)
        self.assertNotIn("team reap", src)


class ReapBehaviorTest(unittest.TestCase):
    def test_expired_recycled_unexpired_untouched(self):
        acts = reconcile_reap([row()], NOW, stamps={"bai4": NOW})
        self.assertEqual([a["kind"] for a in acts],
                         ["stale-lease-return"])
        self.assertEqual(acts[0]["update"]["set"]["owner"], "pool")
        self.assertEqual(
            acts[0]["update"]["expect"],
            {"gen": 2, "owner": "bai4", "state": "doing"})
        acts = reconcile_reap([row(lease_until=NOW + 600)], NOW,
                              stamps={"bai4": NOW})
        self.assertEqual(acts, [])

    def test_expected_wait_active_not_recycled(self):
        # ops#715 板行 5542：双件未到期未 hold 行租约过期
        # 不回收；到期后恢复常态回收。
        meta = teamlib.fmt_meta({
            "expected_wait_until": NOW + 86400,
            "expected_wait_evidence":
                "https://github.com/by940528-sudo/muse-ops/"
                "issues/715"})
        acts = reconcile_reap([row(meta=meta)], NOW,
                              stamps={"bai4": NOW})
        self.assertEqual(acts, [])
        meta = teamlib.fmt_meta({
            "expected_wait_until": NOW - 60,
            "expected_wait_evidence":
                "https://github.com/by940528-sudo/muse-ops/"
                "issues/715"})
        acts = reconcile_reap([row(meta=meta)], NOW,
                              stamps={"bai4": NOW})
        self.assertEqual([a["kind"] for a in acts],
                         ["stale-lease-return"])

    def test_idempotent_after_apply(self):
        r = row()
        acts = reconcile_reap([r], NOW, stamps={"bai4": NOW})
        r.update(acts[0]["update"]["set"])
        r["updated"] = NOW
        self.assertEqual(
            reconcile_reap([r], NOW + 60,
                           stamps={"bai4": NOW + 60}), [])

    def test_unblock_and_decide_and_sla_in_same_action(self):
        rows = [
            row(id=20, owner="pool", state="ready", lease_until=0,
                blocked_by=[21], updated=NOW - 10000),
            row(id=21, owner="bai2", state="done", lease_until=0,
                updated=NOW - 60),
            row(id=22, owner="pool", state="ready", lease_until=0,
                kind="decide", due=NOW - 1,
                meta=teamlib.fmt_meta({"default": "按方案甲"})),
        ]
        acts = reconcile_reap(rows, NOW, stamps={"bai2": NOW},
                              contract_deciders={})
        kinds = {a["kind"] for a in acts}
        self.assertIn("reap-unblock", kinds)
        self.assertIn("decide-default-row", kinds)


class Remote:
    """替身远端：PUT sha 不符回 409（同 Contents 口径）。"""

    def __init__(self, stored_row, sha):
        self.text = teamlib.dump_row(stored_row)
        self.sha = sha

    def put_contents(self, repo, path, content, message, sha=None,
                     branch=None):
        if sha != self.sha:
            return 409, {"message": "conflict"}
        self.text = content
        self.sha = "sha-new"
        return 200, {}

    def get_contents(self, repo, path, branch=None):
        return 200, self.text, self.sha

    def stored(self):
        return teamlib.parse_board(self.text)[0]


class ExpectFencingTest(unittest.TestCase):
    def test_concurrent_takeover_not_clobbered(self):
        # 规划快照 bai4 doing gen2；落盘前已被 bai5 认领
        # （doing gen3）——回收动作 expect 不符整动作跳过。
        snap = row()
        acts = reconcile_reap([snap], NOW, stamps={"bai4": NOW})
        remote = Remote(row(owner="bai5", state="doing", gen=3,
                            lease_until=NOW + 3600,
                            holder="bai5/s2"), "sha-remote")
        applier = apply_mod.ActionApplier(store.Store(remote), board_branch="main")
        res = applier.apply(acts, [snap],
                            {"board/9.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["written"], [])
        self.assertEqual(res["failed"], [])
        self.assertTrue(any("expect-mismatch" in s
                            for s in res["skipped_dup"]))
        stored = remote.stored()
        self.assertEqual((stored["owner"], stored["state"],
                          stored["gen"]), ("bai5", "doing", 3))


if __name__ == "__main__":
    unittest.main()
