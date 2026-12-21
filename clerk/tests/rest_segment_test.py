#!/usr/bin/env python3
"""归因跨界切分入窗夹具（by940528-sudo/muse-ops#808 板行 6355）。

覆盖：transport 每笔调用按回包头 reset 分段计数（跨重置
戳增量分两段、peek/commit 只销一次）、旧账本未报增量迁移
为 unknown 段不丢不重、戳 rest_delta_seg 行往返、reconcile
带段记录按 reset 精确入窗（重置前突发不摊进重置后窗、
单窗已归因不超过该窗总量）、段总量不一致报错、快照
successive 差分逐段、pool_attributed 同口径、无段存量
记录比例分摊量披露 prorated_assigned。
用法：python3 clerk/tests/rest_segment_test.py [-v]"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import reconcile  # noqa: E402
import schema  # noqa: E402
from gh import transport  # noqa: E402

API = "https://api.github.com"


def headers(used, reset):
    return {"x-ratelimit-used": str(used),
            "x-ratelimit-remaining": str(5000 - used),
            "x-ratelimit-reset": str(reset),
            "x-ratelimit-resource": "core"}


class TransportSegmentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.count_file = os.path.join(self.tmp.name, "c.json")
        self.env = mock.patch.dict(os.environ, {
            "TEAM_REST_COUNT_FILE": self.count_file,
            "TEAM_AUTH": "surrogate:custom.github"})
        self.env.start()
        transport._reset_counts_for_test()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()
        transport._reset_counts_for_test()

    def test_cross_reset_calls_segmented_by_header(self):
        now = int(time.time())
        r1, r2 = now + 600, now + 4200
        for i in range(3):
            transport.record_response(
                "GET", f"{API}/repos/o/r/issues/{i}",
                headers(100 + i, r1))
        for i in range(2):
            transport.record_response(
                "GET", f"{API}/repos/o/r/issues/{10 + i}",
                headers(1 + i, r2))
        delta, _u, _r, snap = transport.peek_stamp_delta()
        self.assertEqual(sum(delta.values()), 5)
        segs = snap["segments"]
        self.assertEqual([s["reset"] for s in segs], [r1, r2])
        self.assertEqual(
            [sum(s["buckets"].values()) for s in segs], [3, 2])
        # 段求和恒等于总量 delta
        seg_total = {}
        for s in segs:
            for k, v in s["buckets"].items():
                seg_total[k] = seg_total.get(k, 0) + v
        self.assertEqual(seg_total, delta)
        # peek 不销账；commit 后再 peek 为零（只入一次）
        self.assertEqual(transport.peek_stamp_delta()[0], delta)
        transport.commit_stamp_delta(snap)
        delta2, _u, _r, snap2 = transport.peek_stamp_delta()
        self.assertEqual(delta2, {})
        self.assertEqual(snap2["segments"], [])
        # 进程快照同样带段（clerk/worldbuild 跨重置精确入窗）
        snap_counts = transport.snapshot_counts()
        self.assertEqual(
            [sum(s["buckets"].values())
             for s in snap_counts["segments"]], [3, 2])

    def test_legacy_ledger_migrates_to_unknown_segment(self):
        # 旧账本（无 segments）：pending＋未报 buckets 合成
        # unknown 段承接，不丢；新调用进真实 reset 段，不重。
        with open(self.count_file, "w", encoding="utf-8") as f:
            json.dump({
                "reset": 9999999999,
                "buckets": {"member|GET a": 10},
                "reported": {"member|GET a": 4},
                "pending": {"member|GET b": 2},
                "readings": {}}, f)
        delta, _u, _r, snap = transport.peek_stamp_delta()
        self.assertEqual(delta, {"member|GET a": 6,
                                 "member|GET b": 2})
        self.assertEqual(len(snap["segments"]), 1)
        self.assertIsNone(snap["segments"][0]["reset"])
        transport.commit_stamp_delta(snap)
        self.assertEqual(transport.peek_stamp_delta()[0], {})
        # 迁移后新调用只计一次
        transport.record_response(
            "GET", f"{API}/rate_limit",
            headers(5, int(time.time()) + 3600))
        delta2, _u, _r, snap2 = transport.peek_stamp_delta()
        self.assertEqual(delta2, {"member|GET rate_limit@-": 1})
        self.assertIsNotNone(snap2["segments"][0]["reset"])


class StampSegLineTest(unittest.TestCase):
    def test_roundtrip_and_parse_stamp(self):
        segs = [
            {"reset": 3600, "resource": "core", "first_at": 100,
             "last_at": 3500,
             "buckets": {"member|GET a": 90,
                         "clerk-pat|GET b": 1}},
            {"reset": 7200, "resource": "core", "first_at": 3700,
             "last_at": 7100, "buckets": {"member|GET a": 10}}]
        lines = schema.rest_stamp_lines(
            {"member|GET a": 100, "clerk-pat|GET b": 1},
            rest_cum=123, segments=segs)
        self.assertEqual(len(lines), 3)
        st = schema.parse_stamp("7200\n" + "\n".join(lines) + "\n")
        self.assertEqual(st["rest_delta_seg"], segs)
        # 旧戳无分段行＝None（未报），与零段 [] 区分
        old = schema.parse_stamp("7200\nrest_delta: none\n")
        self.assertIsNone(old["rest_delta_seg"])
        zero = schema.parse_stamp(
            "7200\n" + "\n".join(schema.rest_stamp_lines(
                {}, segments=[])) + "\n")
        self.assertEqual(zero["rest_delta_seg"], [])


class ReconcileSegmentTest(unittest.TestCase):
    def _burst_record(self):
        # 戳区间 [0,7200] 跨重置点 3600：90 次在重置前突发、
        # 10 次在重置后。旧比例分摊给两窗各 50，重置后窗
        # 总量只有 10 时未归因 -40（ops#808 负窗形态）。
        return reconcile.stamp_record(
            "bai9", 0, 7200, {"GET a": 100},
            segments=[
                {"reset": 3600, "resource": "core",
                 "first_at": 100, "last_at": 3500,
                 "buckets": {"GET a": 90}},
                {"reset": 7200, "resource": "core",
                 "first_at": 3700, "last_at": 7100,
                 "buckets": {"GET a": 10}}])

    def test_burst_before_reset_not_prorated_into_next_window(self):
        rec = self._burst_record()
        w1 = reconcile.accounted([rec], 0, 3600)
        w2 = reconcile.accounted([rec], 3600, 7200)
        self.assertEqual(w1["accounted"], 90)
        self.assertEqual(w2["accounted"], 10)
        self.assertEqual(w1["exact_assigned"], 90)
        self.assertEqual(w2["exact_assigned"], 10)
        self.assertEqual(w1["prorated_assigned"], 0)
        self.assertEqual(w2["prorated_assigned"], 0)
        # 重复读入同一戳逐段恰入账一次
        dup = reconcile.accounted([rec, rec], 0, 3600)
        self.assertEqual(dup["accounted"], 90)
        self.assertEqual(dup["duplicates_dropped"], 2)  # 逐段去重

    def test_series_windows_non_negative_residual(self):
        samples = [(0, 0), (3500, 90), (3700, 10, 3600),
                   (7100, 10)]
        out = reconcile.reconcile_series(
            samples, [self._burst_record()], 0, 7200)
        self.assertEqual(out["boundaries"], [0, 3600, 7200])
        self.assertEqual(
            [w["accounted"] for w in out["windows"]], [90, 10])
        self.assertEqual(out["totals"]["exact_assigned"], 100)
        self.assertEqual(out["totals"]["prorated_assigned"], 0)

    def test_segment_total_mismatch_raises(self):
        rec = reconcile.stamp_record(
            "bai9", 0, 7200, {"GET a": 100},
            segments=[{"reset": 3600, "resource": "core",
                       "first_at": 100, "last_at": 3500,
                       "buckets": {"GET a": 90}}])
        with self.assertRaises(ValueError):
            reconcile.accounted([rec], 0, 3600)

    def test_legacy_record_prorated_disclosed(self):
        rec = reconcile.stamp_record("bai9", 0, 7200,
                                     {"GET a": 100})
        out = reconcile.accounted([rec], 3600, 7200)
        self.assertEqual(out["accounted"], 50)
        self.assertEqual(out["prorated_assigned"], 50)
        self.assertEqual(out["exact_assigned"], 0)

    def test_outer_clip_prorates_only_cut_segment(self):
        # 范围界 5400 切进第二段内部：该段按区间重叠分摊
        # 并披露，第一段仍精确归窗前不入本窗。
        out = reconcile.accounted([self._burst_record()],
                                  3600, 5400)
        self.assertAlmostEqual(
            out["accounted"], 10 * (5400 - 3700) / (7100 - 3700))
        self.assertEqual(out["exact_assigned"], 0)
        self.assertAlmostEqual(out["prorated_assigned"],
                               out["accounted"])

    def test_snapshot_increment_segment_diff(self):
        prev = {"source": "clerk", "interval_start": 0,
                "interval_end": 3500,
                "buckets": {"clerk-pat|GET a": 90},
                "segments": [{"reset": 3600, "resource": "core",
                              "first_at": 100, "last_at": 3500,
                              "buckets": {"clerk-pat|GET a": 90}}]}
        doc = {"source": "clerk", "interval_start": 0,
               "interval_end": 7100,
               "buckets": {"clerk-pat|GET a": 100},
               "segments": [
                   {"reset": 3600, "resource": "core",
                    "first_at": 100, "last_at": 3500,
                    "buckets": {"clerk-pat|GET a": 90}},
                   {"reset": 7200, "resource": "core",
                    "first_at": 3700, "last_at": 7100,
                    "buckets": {"clerk-pat|GET a": 10}}]}
        rec = reconcile.snapshot_increment(prev, doc)
        self.assertEqual(len(rec["segments"]), 1)
        self.assertEqual(rec["segments"][0]["reset"], 7200)
        att = reconcile.pool_attributed([rec], 3600, 7200)
        self.assertEqual(att["attributed"], 10)
        att1 = reconcile.pool_attributed([rec], 0, 3600)
        self.assertEqual(att1["attributed"], 0)


if __name__ == "__main__":
    unittest.main()
