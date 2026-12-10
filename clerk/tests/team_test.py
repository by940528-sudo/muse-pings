#!/usr/bin/env python3
"""team v8 单测（外部评审 §3）：holder 会话锁、ready SLA、claim 额度门。
team 是无扩展名脚本，用 importlib 按路径加载；只测纯函数，不碰网络。"""
import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import teamlib  # noqa: E402

import importlib.machinery  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(spec)
spec.loader.exec_module(team)

T = 1796837700


def mkrow(**kw):
    r = {"id": 1, "owner": "bai2", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "trpg#1", "title": "x",
         "updated": T, "kind": "", "src": "", "due": "", "holder": "",
         "meta": ""}
    r.update(kw)
    return r


class HolderTest(unittest.TestCase):
    def test_conflict_only_other_session(self):
        self.assertIsNone(team.holder_conflict(mkrow(), "bai4"))
        self.assertIsNone(team.holder_conflict(
            mkrow(holder=team.my_holder("bai4")), "bai4"))
        self.assertEqual(team.holder_conflict(
            mkrow(holder="bai4/deadbeef"), "bai4"), "bai4/deadbeef")


class SlaTest(unittest.TestCase):
    def test_ready_sla_nudge_then_return_to_pool(self):
        rows = [mkrow(id=7, owner="bai2", updated=T - 10000)]
        changes, changed = team.reap(rows, {"bai2": T}, T)
        self.assertIn(7, changed)
        self.assertTrue(any("已 nudge" in c for c in changes))
        meta = teamlib.parse_meta(rows[0]["meta"])
        self.assertEqual(meta.get("sla_nudged"), str(T))
        t2 = T + 2 * team.T1 + 1
        team.reap(rows, {"bai2": t2}, t2)
        self.assertEqual(rows[0]["owner"], "pool")
        self.assertEqual(rows[0]["gen"], 2)

    def test_ready_sla_skips_stale_owner(self):
        rows = [mkrow(id=8, owner="bai2", updated=T - 10000)]
        changes, _ = team.reap(rows, {"bai2": T - 100000}, T)
        self.assertFalse(any("SLA" in c for c in changes))


class QuotaGateTest(unittest.TestCase):
    def test_gate_warns_over_soft_line_with_four_numbers(self):
        team.BEGIN_INFO["report"] = {
            "used_pct": "95", "quota_rem": "100",
            "reset_at": "2026-12-16 20:06 JST"}
        gate = team.claim_quota_gate("bai2", T)
        self.assertTrue(gate.startswith("额度门提醒"))
        self.assertIn("quota_rem=100", gate)

    def test_gate_unknown(self):
        team.BEGIN_INFO["report"] = {
            "used_pct": "unknown", "quota_rem": "unknown",
            "reset_at": "unknown"}
        gate = team.claim_quota_gate("bai2", T)
        self.assertIn("额度门：unknown", gate)


if __name__ == "__main__":
    unittest.main(verbosity=2)
