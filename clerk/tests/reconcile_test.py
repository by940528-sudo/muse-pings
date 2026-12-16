#!/usr/bin/env python3
"""对账口径夹具（by940528-sudo/muse-ops#488 板行 3679，3678 裁 A）。

覆盖：重置段校正回收合成真值（误差界内）、窗首尾外推、采样
缺口窗 invalid、accounted 区间分摊跨窗守恒、同一快照重复读入
恰入账一次、actions-token 不进 residual、已知 N 次调用经
record_response 入账恰 N 次且戳增量 peek/commit 只销一次。
用法：python3 clerk/tests/reconcile_test.py [-v]"""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import reconcile  # noqa: E402
import team_transport as transport  # noqa: E402

API = "https://api.github.com"


def headers(used, rem=4000, reset=9999999999):
    return {"x-ratelimit-used": str(used),
            "x-ratelimit-remaining": str(rem),
            "x-ratelimit-reset": str(reset)}


class PoolTotalTest(unittest.TestCase):
    def test_reset_segment_corrected_within_bound(self):
        # 真值速率恒 1/秒：窗 [0,3600] 真消耗 3600；重置在 1800，
        # 采样每 300 秒，used 在重置后从 0 重计。
        samples = [(t, t if t < 1800 else t - 1800)
                   for t in range(0, 3601, 300)]
        out = reconcile.pool_total(samples, 0, 3600)
        self.assertEqual(out["resets"], 1)
        self.assertTrue(out["valid"])
        self.assertLessEqual(abs(out["pool_total"] - 3600),
                             out["error_bound"] + 1e-9)
        # 旧口径只数正增量会少算重置段整段（300）
        self.assertEqual(out["raw_positive"], 3300)
        self.assertAlmostEqual(out["pool_total"], 3600, places=6)

    def test_head_tail_extrapolation_disclosed(self):
        samples = [(600, 600), (1200, 1200), (1800, 1800)]
        out = reconcile.pool_total(samples, 0, 2400)
        self.assertEqual(out["head_gap_sec"], 600)
        self.assertEqual(out["tail_gap_sec"], 600)
        self.assertAlmostEqual(out["pool_total"], 2400, places=6)
        self.assertGreaterEqual(out["error_bound"], 1200)

    def test_sampling_gap_invalidates_window(self):
        samples = [(0, 0), (300, 300), (2400, 2400), (3600, 3600)]
        out = reconcile.pool_total(samples, 0, 3600)
        self.assertFalse(out["valid"])
        self.assertGreater(out["max_gap_sec"], reconcile.GAP_MAX_SEC)


class AccountedTest(unittest.TestCase):
    def test_interval_prorate_conserves_total(self):
        # bai6 尖峰形态：增量区间跨两窗，按时长分摊而非整段落
        # 入落戳窗；两窗之和恒等于记录总量。
        rec = {"source": "bai6", "interval_start": 0,
               "interval_end": 7200, "total": 526}
        a = reconcile.accounted([rec], 0, 3600)["accounted"]
        b = reconcile.accounted([rec], 3600, 7200)["accounted"]
        self.assertAlmostEqual(a + b, 526)
        self.assertAlmostEqual(a, 263)

    def test_duplicate_snapshot_counted_once(self):
        doc = {"source": "clerk", "generated_at": 1000,
               "interval_start": 400, "total": 126,
               "buckets": {"clerk-pat|GET issues@muse-ops": 124,
                           "actions-token|PUT contents/{path}@muse-pings": 2}}
        recs = [reconcile.snapshot_record(doc) for _ in range(3)]
        out = reconcile.accounted(recs, 0, 3600)
        self.assertEqual(out["duplicates_dropped"], 2)
        self.assertAlmostEqual(out["accounted"], 124)
        self.assertAlmostEqual(out["non_shared"], 2)

    def test_stamp_record_interval(self):
        rec = reconcile.stamp_record("bai2", 0, 3600,
                                     {"GET issues@muse-ops": 10})
        out = reconcile.accounted([rec], 1800, 3600)
        self.assertAlmostEqual(out["accounted"], 5)
        self.assertAlmostEqual(out["by_source"]["bai2"], 5)


class KnownCallsTest(unittest.TestCase):
    def test_known_calls_booked_exactly_once(self):
        # clerk/collector/worldbuild 同路：record_response 收口
        # 计数。已知 7 次调用 -> 快照 total 恰 7、区间非空；
        # 戳增量 peek 后 commit 销账，再 peek 增量为零（只入一次）。
        with tempfile.TemporaryDirectory() as td:
            env = {"TEAM_REST_COUNT_FILE": os.path.join(td, "c.json"),
                   "TEAM_AUTH": "surrogate:custom.github"}
            with mock.patch.dict(os.environ, env):
                transport._PROC.update(
                    {"buckets": {}, "first_at": None, "last_at": None,
                     "graphql_total": 0})
                for i in range(7):
                    transport.record_response(
                        "GET", f"{API}/repos/by940528-sudo/muse-ops"
                               f"/issues/{i}", headers(100 + i))
                snap = transport.snapshot_counts()
                self.assertEqual(snap["total"], 7)
                self.assertIsNotNone(snap["interval_start"])
                self.assertLessEqual(snap["interval_start"],
                                     snap["interval_end"])
                delta, _u, _r, s = transport.peek_stamp_delta()
                self.assertEqual(sum(delta.values()), 7)
                transport.commit_stamp_delta(s)
                delta2, _u, _r, _s = transport.peek_stamp_delta()
                self.assertEqual(sum(delta2.values()), 0)


class WindowTest(unittest.TestCase):
    def test_residual_ratio(self):
        samples = [(t, t) for t in range(0, 3601, 300)]
        rec = {"source": "clerk", "interval_start": 0,
               "interval_end": 3600, "total": 3420}
        out = reconcile.reconcile_window(samples, [rec], 0, 3600)
        self.assertAlmostEqual(out["residual"], 180)
        self.assertAlmostEqual(out["residual_ratio"], 0.05)
        self.assertTrue(out["valid"])


if __name__ == "__main__":
    unittest.main()
