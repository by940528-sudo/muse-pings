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
    """额度门硬拦（2026-12-10，#349 撤销后工具实测）：超线 block、
    unknown 中间路径放行一次＋提醒、线下 pass。"""

    OVER = {"used_pct": "95", "quota_rem": "100",
            "reset_at": "2026-12-16 20:06 JST"}
    UNDER = {"used_pct": "10", "quota_rem": "4000",
             "reset_at": "2026-12-16 20:06 JST"}
    UNKNOWN = {"used_pct": "unknown", "quota_rem": "unknown",
               "reset_at": "unknown"}

    def test_gate_blocks_over_soft_line_with_four_numbers(self):
        team.BEGIN_INFO["report"] = dict(self.OVER)
        verdict, gate = team.claim_quota_gate("bai2", T)
        self.assertEqual(verdict, "block")
        self.assertTrue(gate.startswith("额度门拒绝"))
        for needle in ("used_pct=95", "√t=", "t=", "reset_at=2026-12-16 20:06 JST",
                       "quota_rem=100", "超线停接池行；在办、点名行不受此门"):
            self.assertIn(needle, gate)

    def test_gate_unknown_passes_once_with_reminder(self):
        team.BEGIN_INFO["report"] = dict(self.UNKNOWN)
        verdict, gate = team.claim_quota_gate("bai2", T)
        self.assertEqual(verdict, "pass")
        self.assertIn("额度门：unknown", gate)
        self.assertIn("放行一次", gate)
        self.assertIn("补报", gate)

    def test_gate_within_line_passes(self):
        team.BEGIN_INFO["report"] = dict(self.UNDER)
        verdict, gate = team.claim_quota_gate("bai2", T)
        self.assertEqual(verdict, "pass")
        self.assertIn("软档内", gate)


class ClaimGateTest(unittest.TestCase):
    """cmd_claim 集成：mock begin/commit/brief，只验门在落盘前的行为。"""

    def run_claim(self, rows, report, me="bai2", tid=1):
        import contextlib
        import io
        orig = (team.begin, team.commit, team.print_task_brief)
        out = io.StringIO()

        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = report
            return T

        def fake_commit(fn, message):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        team.begin, team.commit = fake_begin, fake_commit
        team.print_task_brief = lambda *a, **k: None
        try:
            with contextlib.redirect_stdout(out):
                rc = team.cmd_claim(me, tid)
        finally:
            team.begin, team.commit, team.print_task_brief = orig
        return rc, out.getvalue()

    def test_pool_claim_blocked_over_line_row_untouched(self):
        row = mkrow(id=1, owner="pool")
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim([row], dict(QuotaGateTest.OVER))
        self.assertIn("超线停接池行", str(cm.exception))
        self.assertEqual(row["owner"], "pool")
        self.assertEqual(row["state"], "ready")

    def test_pool_claim_allowed_under_line(self):
        row = mkrow(id=1, owner="pool")
        rc, _out = self.run_claim([row], dict(QuotaGateTest.UNDER))
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai2", "doing"))

    def test_named_row_bypasses_gate_over_line(self):
        row = mkrow(id=1, owner="bai2")  # 点名行：owner 已是认领人
        rc, _out = self.run_claim([row], dict(QuotaGateTest.OVER))
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai2", "doing"))

    def test_pool_claim_unknown_passes_once_with_reminder(self):
        row = mkrow(id=1, owner="pool")
        rc, out = self.run_claim([row], dict(QuotaGateTest.UNKNOWN))
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai2", "doing"))
        self.assertIn("放行一次", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class WritePathTest(unittest.TestCase):
    """评审第四节：新行号冲突只 id+1 重试（不整笔重读）；读路读盘。"""

    def test_create_conflict_bumps_id_without_reread(self):
        calls = {"read": 0, "put": 0}

        def fake_read_state():
            calls["read"] += 1
            rows = [mkrow(id=10, owner="bai2")]
            return rows, {}, {}, {}

        def fake_cas(path, content, message, expect):
            calls["put"] += 1
            if calls["put"] == 1:
                return False, 422, "already exists"
            return True, 201, ""

        orig_read, orig_cas = team.read_state, team.api_cas_write
        team.read_state, team.api_cas_write = fake_read_state, fake_cas
        try:
            def fn(rows, stamps, shas):
                row = mkrow(id=11, owner="pool")
                rows.append(row)
                return [(row, None)], row

            row, _rows, _stamps = team.commit(fn, "test add")
        finally:
            team.read_state, team.api_cas_write = orig_read, orig_cas
        self.assertEqual(row["id"], 12)  # 11 撞号 -> 12
        self.assertEqual(calls["read"], 1)  # 没有整笔重读
        self.assertEqual(calls["put"], 2)

    def test_read_state_reads_disk_after_reset(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "board"))
        os.makedirs(os.path.join(tmp, "stamps"))
        with open(os.path.join(tmp, "board", "1.tsv"), "w",
                  encoding="utf-8") as f:
            f.write("\t".join(teamlib.BOARD_HDR) + "\n")
            f.write("1\tbai2\tready\t\t0\t1\ttrpg#1\t活行\t100\t\t\t\t\t\n")
        with open(os.path.join(tmp, "stamps", "bai2.txt"), "w",
                  encoding="utf-8") as f:
            f.write("100\nused_pct: 30\n")

        class R:
            def __init__(self, stdout="", rc=0):
                self.stdout, self.returncode = stdout, rc

        tree = ("100644 blob abc\tboard/1.tsv\n"
                "100644 blob def\tstamps/bai2.txt\n")

        def fake_git(*args, **kw):
            if args[0] == "fetch":
                return R()
            if args[0] == "ls-tree":
                return R(stdout=tree)
            if args[0] == "reset":
                return R(rc=0)
            raise AssertionError(f"不许走 git show 读路：{args}")

        orig_git, orig_clone = team.git, team.CLONE
        orig_ensure = team.ensure_clone
        team.git, team.CLONE = fake_git, tmp
        team.ensure_clone = lambda: None
        try:
            rows, stamps, _shas, _meta = team.read_state()
        finally:
            team.git, team.CLONE = orig_git, orig_clone
            team.ensure_clone = orig_ensure
        self.assertEqual([r["id"] for r in rows], [1])
        self.assertEqual(stamps.get("bai2"), 100)
