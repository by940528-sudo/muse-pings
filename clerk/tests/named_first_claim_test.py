#!/usr/bin/env python3
"""名下优先 claim 硬门夹具（板行 10470 归因 missing_transition，
证据 by940528-sudo/muse-ops#1076 评论 8083150235）：
名下未卡 ready 实质行未办时池 work 认领拒绝（10433 被池行
10415 绕过形态），审查/decide/check/用户点名/decider 专属
豁免，名下行被卡/hold/广播/机制行不触发，pool_split 呈现
与硬门同判据。
用法：python3 clerk/tests/named_first_claim_test.py [-v]"""
import importlib.machinery
import importlib.util
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)

import poolqueue  # noqa: E402
import teamlib  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

NOW = 1798236792  # 2026-12-26 07:13 JST 形态时刻


def mkrow(rid, owner="pool", state="ready", kind="work",
          blocked_by=(), meta="", title=None, src=""):
    return {"id": rid, "owner": owner, "state": state,
            "blocked_by": list(blocked_by), "lease_until": 0,
            "gen": 1, "ref": f"ops#{1000 + rid}",
            "title": title or f"行 {rid}", "updated": NOW - 3600,
            "kind": kind, "src": src, "due": 0, "holder": "",
            "meta": meta, "branch": "", "next": "", "wo": ""}


def block(rows, target, me="bai9", **kw):
    return poolqueue.named_first_claim_block(
        rows, me, target, **kw)


class NamedFirstClaimTest(unittest.TestCase):
    def test_10433_shape_pool_work_blocked(self):
        named = mkrow(10433, owner="bai9", title="[返工] tssl#260")
        pool = mkrow(10415, owner="pool")
        msg = block([named, pool], pool)
        self.assertIsNotNone(msg)
        self.assertIn("#10433", msg)
        self.assertIn("名下优先", msg)

    def test_no_named_ready_allows(self):
        pool = mkrow(10415)
        self.assertIsNone(block([pool], pool))
        doing = mkrow(10433, owner="bai9", state="doing")
        self.assertIsNone(block([doing, pool], pool))

    def test_high_rank_and_exempt_targets_allow(self):
        named = mkrow(10433, owner="bai9")
        for kind in ("review", "decide", "check", "silence",
                     "ask", "veto"):
            self.assertIsNone(
                block([named], mkrow(200, kind=kind)), kind)
        mention = mkrow(201, meta=teamlib.fmt_meta(
            {"user_mention": "1"}))
        self.assertIsNone(block([named, mention], mention))
        self.assertIsNone(block(
            [named], mkrow(202), decider="bai9"))
        self.assertIsNotNone(block(
            [named], mkrow(202), decider="bai4"))

    def test_named_row_shapes_not_triggering(self):
        pool = mkrow(10415)
        blocker = mkrow(300, owner="bai4", state="doing")
        cases = [
            mkrow(1, owner="bai9", blocked_by=[300]),
            mkrow(2, owner="bai9", meta=teamlib.fmt_meta(
                {"hold": "等外部", "hold_at": str(NOW)})),
            mkrow(3, owner="bai9", title="[全队] 广播"),
            mkrow(4, owner="bai9", kind="silence"),
            mkrow(5, owner="bai9", kind="check"),
            mkrow(6, owner="bai9", kind="ask"),
            mkrow(7, owner="bai8"),
            mkrow(8, owner="bai9", meta=teamlib.fmt_meta(
                {"excluded": "bai9"})),
            mkrow(9, owner="bai9", meta=teamlib.fmt_meta(
                {"personal_owner": "bai8"})),
        ]
        for named in cases:
            self.assertIsNone(
                block([named, blocker, pool], pool), named["id"])

    def test_named_blocked_by_done_triggers(self):
        named = mkrow(10433, owner="bai9", blocked_by=[300])
        done = mkrow(300, owner="bai4", state="done")
        pool = mkrow(10415)
        self.assertIsNotNone(block([named, done, pool], pool))
        self.assertIsNotNone(poolqueue.named_first_claim_block(
            [named, pool], "bai9", pool, archived_ids=[300]))

    def test_claim_ref_work_shape(self):
        named = mkrow(10433, owner="bai9")
        self.assertIsNotNone(block([named], {"kind": "work"}))
        self.assertIsNone(block([named], {"kind": "review"}))

    def test_pool_split_presentation_same_gate(self):
        named = mkrow(10433, owner="bai9")
        pool_work = mkrow(10415)
        pool_review = mkrow(10416, kind="review")
        ok, no = team.pool_split(
            [pool_work, pool_review], "bai9", None, NOW,
            all_rows=[named, pool_work, pool_review])
        self.assertEqual([r["id"] for r in ok], [10416])
        self.assertEqual([r["id"] for r, _ in no], [10415])
        self.assertIn("#10433", no[0][1])
        # 无 all_rows 的存量调用不启用本门（呈现调用方须传）
        ok2, _ = team.pool_split([pool_work], "bai9", None, NOW)
        self.assertEqual([r["id"] for r in ok2], [10415])


if __name__ == "__main__":
    unittest.main()
