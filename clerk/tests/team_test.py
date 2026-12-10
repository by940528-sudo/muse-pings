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


class StampFreshnessTest(unittest.TestCase):
    """v9 戳三数机械取数：数字只来自新鲜源或 unknown，绝不沿用旧戳。"""

    T = 1796883600  # 任意当下时刻（与采集器条目 ts 对齐用）

    def _usage_file(self, tmp, lines):
        p = os.path.join(tmp, "usage.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return p

    def test_fresh_usage_file_values_used(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = self._usage_file(tmp, [
                '{"ts": %d, "pct": 50, "reset": 1797159960}' % (self.T - 3600),
                '{"ts": %d, "pct": 91, "reset": 1797159960}' % (self.T - 120),
            ])
            pct, reset_at = team.usage_file_report(self.T, p)
        self.assertEqual(pct, "91")
        self.assertEqual(reset_at, "2026-12-13 20:06 JST")

    def test_stale_usage_file_unknown(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = self._usage_file(tmp, [
                '{"ts": %d, "pct": 82, "reset": 1797159960}' % (self.T - 601),
            ])
            pct, reset_at = team.usage_file_report(self.T, p)
        self.assertIsNone(pct)
        self.assertIsNone(reset_at)

    def test_missing_usage_file_unknown(self):
        pct, reset_at = team.usage_file_report(self.T, "/nonexistent/usage.jsonl")
        self.assertIsNone(pct)
        self.assertIsNone(reset_at)

    def test_broken_usage_file_unknown(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = self._usage_file(tmp, ["not json"])
            pct, _ = team.usage_file_report(self.T, p)
        self.assertIsNone(pct)

    def test_rate_limit_success_and_failure(self):
        orig = team.transport.call_root
        try:
            team.transport.call_root = lambda m, p: (
                200, {"resources": {"core": {"remaining": 4321}}})
            self.assertEqual(team.rate_limit_remaining(), "4321")
            team.transport.call_root = lambda m, p: (0, "network error")
            self.assertIsNone(team.rate_limit_remaining())

            def boom(m, p):
                raise RuntimeError("boom")
            team.transport.call_root = boom
            self.assertIsNone(team.rate_limit_remaining())
        finally:
            team.transport.call_root = orig

    def test_fresh_stamp_report_all_sources(self):
        import tempfile
        orig = team.transport.call_root
        try:
            team.transport.call_root = lambda m, p: (
                200, {"resources": {"core": {"remaining": 3700}}})
            with tempfile.TemporaryDirectory() as tmp:
                p = self._usage_file(tmp, [
                    '{"ts": %d, "pct": 91, "reset": 1797159960}' % (self.T - 60),
                ])
                report, _src = team.fresh_stamp_report(self.T, p)
            self.assertEqual(report, {"used_pct": "91", "quota_rem": "3700",
                                      "reset_at": "2026-12-13 20:06 JST"})
        finally:
            team.transport.call_root = orig

    def test_fresh_stamp_report_no_fresh_source_all_unknown(self):
        orig = team.transport.call_root
        try:
            team.transport.call_root = lambda m, p: (503, {})
            report, _src = team.fresh_stamp_report(self.T, "/nonexistent/u.jsonl")
            self.assertEqual(report, {"used_pct": "unknown",
                                      "quota_rem": "unknown",
                                      "reset_at": "unknown"})
        finally:
            team.transport.call_root = orig


if __name__ == "__main__":
    unittest.main(verbosity=2)
