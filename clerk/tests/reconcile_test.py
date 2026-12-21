#!/usr/bin/env python3
"""对账口径夹具（by940528-sudo/muse-ops#488 板行 3679，3678 裁 A）。

覆盖：重置段校正回收合成真值（误差界内）、窗首尾外推、跨窗界
采样不双重计数、head/tail 缺口进 max_gap 判 invalid、首尾外推
用最近段速率、采样缺口窗 invalid、accounted 区间分摊跨窗守恒、
同一快照重复读入恰入账一次、successive 累计快照差分不重计、
interval_end 优先与 None 兼容、actions-token 不进 residual、
已知 N 次调用经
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
sys.path.insert(0, os.path.join(ROOT, "tools"))

import reconcile  # noqa: E402
from gh import transport  # noqa: E402

API = "https://api.github.com"


def headers(used, rem=4000, reset=9999999999):
    return {"x-ratelimit-used": str(used),
            "x-ratelimit-remaining": str(rem),
            "x-ratelimit-reset": str(reset)}


class ExternalImportTest(unittest.TestCase):
    def test_imported_from_tools_with_same_api(self):
        # 外部配额同步（team-quota-sync）把 tools/ 加入 sys.path 后
        # import reconcile：模块住 tools/、对账 API 面不变。
        self.assertEqual(
            os.path.relpath(reconcile.__file__, ROOT),
            os.path.join("tools", "reconcile.py"))
        for name in ("pool_total", "accounted", "snapshot_record",
                     "snapshot_increment", "stamp_record",
                     "reconcile_window", "bucket_shared",
                     "window_boundaries", "reconcile_series",
                     "sum_windows"):
            self.assertTrue(callable(getattr(reconcile, name)), name)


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

    def test_cross_boundary_samples_not_double_counted(self):
        # bai9 必改 1 复现：跨窗界段插值已覆盖整窗，head/tail
        # 未覆盖跨度为 0，真值 1200（旧口径多算 head+tail=600）。
        samples = [(-300, 0), (300, 600), (900, 1200), (1500, 1800)]
        out = reconcile.pool_total(samples, 0, 1200)
        self.assertEqual(out["head_gap_sec"], 0)
        self.assertEqual(out["tail_gap_sec"], 0)
        self.assertAlmostEqual(out["pool_total"], 1200, places=6)
        self.assertTrue(out["valid"])

    def test_head_tail_gap_invalidates_window(self):
        # bai9 必改 2 复现：窗 83% 靠外推，head/tail 缺口进
        # max_gap 后 valid=False（旧口径 max_gap=300 漏放）。
        samples = [(2000, 2000), (2300, 2300), (2600, 2600)]
        out = reconcile.pool_total(samples, 0, 3600)
        self.assertEqual(out["head_gap_sec"], 2000)
        self.assertEqual(out["tail_gap_sec"], 1000)
        self.assertEqual(out["max_gap_sec"], 2000)
        self.assertFalse(out["valid"])

    def test_edge_extrapolation_uses_nearest_segment_rate(self):
        # bai9 必改 3：段速率不等时 head 用首段速率、tail 用
        # 末段速率（非中位数）。head 例：速率 1 与 4，中位数
        # 2.5 会给 1500，最近段口径应为 600。
        out = reconcile.pool_total(
            [(0, 0), (300, 300), (600, 1500)], -600, 600)
        self.assertAlmostEqual(out["correction"], 600, places=6)
        self.assertAlmostEqual(out["pool_total"], 2100, places=6)
        # tail 例（镜像）：速率 4 与 1，tail 用末段速率 1。
        out = reconcile.pool_total(
            [(0, 0), (300, 1200), (600, 1500)], 0, 1200)
        self.assertAlmostEqual(out["correction"], 600, places=6)
        self.assertAlmostEqual(out["pool_total"], 2100, places=6)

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
        # ops#677：clerk-pat 自成一池，与 actions-token 同列
        # non_shared，不进成员共享池 accounted。
        self.assertAlmostEqual(out["accounted"], 0)
        self.assertAlmostEqual(out["non_shared"], 126)
        self.assertEqual(out["non_shared_by_bucket"],
                         {"clerk-pat": 124.0, "actions-token": 2.0})

    def test_successive_cumulative_snapshots_diffed(self):
        # bai9 必改 4 复现：同一进程两份累计 doc 直接入账得
        # 348（真值 224）；按契约差分后恰 224。snapshot_record
        # 优先取 doc interval_end 而非 generated_at。
        doc1 = {"source": "clerk", "generated_at": 1100,
                "interval_start": 400, "interval_end": 1000,
                "total": 124, "buckets": {"clerk-pat|GET x": 124}}
        doc2 = {"source": "clerk", "generated_at": 2100,
                "interval_start": 400, "interval_end": 2000,
                "total": 224, "buckets": {"clerk-pat|GET x": 224}}
        self.assertEqual(
            reconcile.snapshot_record(doc1)["interval_end"], 1000)
        recs = [reconcile.snapshot_increment(None, doc1),
                reconcile.snapshot_increment(doc1, doc2)]
        out = reconcile.accounted(recs, 0, 3600)
        # 差分总量仍恰 224，但全属 clerk-pat 桶（ops#677）。
        self.assertAlmostEqual(out["accounted"], 0)
        self.assertAlmostEqual(out["non_shared"], 224)
        self.assertEqual(out["duplicates_dropped"], 0)

    def test_bucket_disappearance_is_new_process(self):
        # bai8 必改复现：prev buckets={a:100,b:50}、doc 只剩
        # {a:120}（桶 b 消失=累计回落到 0），旧判读只查 doc
        # 现有桶给 diff 20；真增量为新进程整份 120。
        prev = {"source": "clerk", "interval_end": 1000,
                "total": 150, "buckets": {"a": 100, "b": 50}}
        doc = {"source": "clerk", "interval_start": 1500,
               "interval_end": 2000, "total": 120,
               "buckets": {"a": 120}}
        rec = reconcile.snapshot_increment(prev, doc)
        self.assertEqual(rec["buckets"], {"a": 120})
        self.assertEqual(rec["total"], 120)
        # 整份计区间取 doc 自带，不错分到 prev 末记之后
        self.assertEqual(
            (rec["interval_start"], rec["interval_end"]), (1500, 2000))

    def test_interval_start_change_is_new_process(self):
        # 两份 interval_start 均在位且不同即新进程：即使桶
        # 单调不回落也整份计（新进程累计恰超旧进程时桶判读
        # 会漏判）；相同则同进程差分，桶消失只按现存桶差分、
        # 不整份重计。
        prev = {"source": "clerk", "interval_start": 400,
                "interval_end": 1000, "total": 100,
                "buckets": {"a": 100}}
        doc = {"source": "clerk", "interval_start": 1500,
               "interval_end": 2000, "total": 130,
               "buckets": {"a": 130}}
        rec = reconcile.snapshot_increment(prev, doc)
        self.assertEqual(rec["total"], 130)
        self.assertEqual(
            (rec["interval_start"], rec["interval_end"]), (1500, 2000))
        same = dict(doc, interval_start=400, total=120,
                    buckets={"a": 120})
        prev2 = dict(prev, total=150, buckets={"a": 100, "b": 50})
        rec2 = reconcile.snapshot_increment(prev2, same)
        self.assertEqual(rec2["buckets"], {"a": 20})
        self.assertEqual(rec2["total"], 20)
        self.assertEqual(rec2["interval_start"], 1000)

    def test_float_interval_start_same_second_is_new_process(self):
        # 发射端 interval_start 是 time.time() 浮点：两进程
        # 首记落在同一整数秒（400.2 vs 400.8）仍是不同进程，
        # 身份判读不得 int 截断到秒——截断会误判同进程，
        # 给 diff 20 而非新进程整份 120，系统性少算。
        prev = {"source": "clerk", "interval_start": 400.2,
                "interval_end": 1000, "total": 150,
                "buckets": {"a": 100, "b": 50}}
        doc = {"source": "clerk", "interval_start": 400.8,
               "interval_end": 2000, "total": 120,
               "buckets": {"a": 120}}
        rec = reconcile.snapshot_increment(prev, doc)
        self.assertEqual(rec["buckets"], {"a": 120})
        self.assertEqual(rec["total"], 120)
        # 同一浮点首记（确证同进程）仍走差分
        same = dict(doc, interval_start=400.2)
        rec2 = reconcile.snapshot_increment(prev, same)
        self.assertEqual(rec2["buckets"], {"a": 20})
        self.assertEqual(rec2["total"], 20)

    def test_interval_end_none_and_bucket_composition_key(self):
        # 次要披露：interval_end=None 不 KeyError，退化为
        # interval_start 点记录；同 source/区间/总量但桶构成
        # 不同的合法记录不被幂等键误丢。
        rec = {"source": "x", "interval_start": 100,
               "interval_end": None, "total": 5}
        out = reconcile.accounted([rec], 0, 3600)
        self.assertAlmostEqual(out["accounted"], 5)
        a = {"source": "x", "interval_start": 0, "interval_end": 600,
             "buckets": {"member|GET a": 10}}
        b = {"source": "x", "interval_start": 0, "interval_end": 600,
             "buckets": {"member|GET b": 10}}
        out = reconcile.accounted([a, b, dict(a)], 0, 3600)
        self.assertAlmostEqual(out["accounted"], 20)
        self.assertEqual(out["duplicates_dropped"], 1)

    def test_stamp_record_interval(self):
        rec = reconcile.stamp_record("bai2", 0, 3600,
                                     {"GET issues@muse-ops": 10})
        out = reconcile.accounted([rec], 1800, 3600)
        self.assertAlmostEqual(out["accounted"], 5)
        self.assertAlmostEqual(out["by_source"]["bai2"], 5)

    def test_segmented_stamp_record_lands_exact_windows(self):
        # ops#808 端到端：戳区间 (900,4500] 跨重置点 3600，平桶
        # 总量 150 若按时长分摊会给首窗 112.5、次窗 37.5（错位
        # 入窗正是单窗未归因为负的来源）；带 segments 时两段
        # 整段入各自窗（100/50），两窗 residual 均不为负。
        rec = reconcile.stamp_record(
            "bai9", 900, 4500, {"GET a@muse-ops": 150},
            segments=[
                {"reset": 3600, "resource": "core",
                 "buckets": {"GET a@muse-ops": 100}},
                {"reset": 7200, "resource": "core",
                 "buckets": {"GET a@muse-ops": 50}}])
        self.assertAlmostEqual(
            reconcile.accounted([rec], 0, 3600)["accounted"], 100)
        self.assertAlmostEqual(
            reconcile.accounted([rec], 3600, 7200)["accounted"], 50)
        samples = [(t, t) for t in range(0, 7201, 300)]
        w1 = reconcile.reconcile_window(samples, [rec], 0, 3600)
        w2 = reconcile.reconcile_window(samples, [rec], 3600, 7200)
        self.assertAlmostEqual(w1["accounted"], 100)
        self.assertAlmostEqual(w2["accounted"], 50)
        self.assertGreaterEqual(w1["residual"], 0)
        self.assertGreaterEqual(w2["residual"], 0)
        # 旧格式（无 segments）行为不变：仍按区间时长分摊
        legacy = reconcile.stamp_record(
            "bai9", 900, 4500, {"GET a@muse-ops": 150})
        self.assertNotIn("segments", legacy)
        self.assertAlmostEqual(
            reconcile.accounted([legacy], 0, 3600)["accounted"], 112.5)

    def test_segmented_partial_windows_not_dropped(self):
        # 部分窗切中段跨度时按重叠比例分摊并披露，不整段
        # 丢弃；当前未结束窗的段（reset 在窗右界之后、调用
        # 已发生在记录区间内）整段入该部分窗。各部分窗之
        # 和恒等于记录总量。
        rec = reconcile.stamp_record(
            "bai9", 900, 4500, {"GET a@muse-ops": 150},
            segments=[
                {"reset": 3600, "resource": "core",
                 "buckets": {"GET a@muse-ops": 100}},
                {"reset": 7200, "resource": "core",
                 "buckets": {"GET a@muse-ops": 50}}])
        first = reconcile.accounted([rec], 0, 1800)
        self.assertAlmostEqual(first["accounted"], 100 / 3)
        self.assertAlmostEqual(first["segment_apportioned"], 100 / 3)
        self.assertAlmostEqual(
            reconcile.accounted([rec], 1800, 3600)["accounted"],
            200 / 3)
        tail = reconcile.accounted([rec], 3600, 4500)
        self.assertAlmostEqual(tail["accounted"], 50)
        self.assertAlmostEqual(tail["segment_apportioned"], 0)
        parts = sum(reconcile.accounted([rec], a, b)["accounted"]
                    for a, b in ((0, 1800), (1800, 3600),
                                 (3600, 4500)))
        self.assertAlmostEqual(parts, 150)
        whole = reconcile.accounted([rec], 0, 3600)
        self.assertAlmostEqual(whole["segment_apportioned"], 0)
        self.assertAlmostEqual(whole["segment_remainder"], 0)

    def test_segment_remainder_booked_and_disclosed(self):
        # 平桶 150、段合计 100：余量 50（升级前已计数未
        # 上报、无 reset 头响应等未入段部分）按记录区间
        # 分摊入账并单列披露，两窗合计恒等于平桶总量。
        rec = reconcile.stamp_record(
            "bai9", 900, 4500, {"GET a@muse-ops": 150},
            segments=[{"reset": 3600, "resource": "core",
                       "buckets": {"GET a@muse-ops": 100}}])
        w1 = reconcile.accounted([rec], 0, 3600)
        self.assertAlmostEqual(w1["accounted"], 137.5)
        self.assertAlmostEqual(w1["segment_remainder"], 37.5)
        w2 = reconcile.accounted([rec], 3600, 7200)
        self.assertAlmostEqual(w2["accounted"], 12.5)
        self.assertAlmostEqual(w2["segment_remainder"], 12.5)
        self.assertAlmostEqual(
            w1["accounted"] + w2["accounted"], 150)
        # 非 core 段不进 core 窗，但其量已入段、不算余量：
        # 平桶 130 = core 段 100 + search 段 20 + 余量 10。
        mixed = reconcile.stamp_record(
            "bai9", 900, 4500, {"GET a@muse-ops": 130},
            segments=[
                {"reset": 3600, "resource": "core",
                 "buckets": {"GET a@muse-ops": 100}},
                {"reset": 3600, "resource": "search",
                 "buckets": {"GET a@muse-ops": 20}}])
        out = reconcile.accounted([mixed], 900, 4500)
        self.assertAlmostEqual(out["accounted"], 110)
        self.assertAlmostEqual(out["segment_remainder"], 10)

    def test_segment_exceeding_flat_bucket_raises(self):
        # 段合计反超平桶是测量不一致：报错，不静默丢弃
        # 也不钳制。
        rec = reconcile.stamp_record(
            "bai9", 900, 4500, {"GET a@muse-ops": 100},
            segments=[{"reset": 3600, "resource": "core",
                       "buckets": {"GET a@muse-ops": 150}}])
        with self.assertRaises(ValueError):
            reconcile.accounted([rec], 0, 3600)

    def test_bucket_shared_single_point(self):
        # ops#677 分桶单点：只有 member/无前缀占共享池。
        self.assertTrue(reconcile.bucket_shared(
            "member|GET issues@muse-ops"))
        self.assertTrue(reconcile.bucket_shared("GET issues@muse-ops"))
        for b in ("clerk-pat|GET rate_limit@-",
                  "actions-token|PUT contents/{path}@muse-pings",
                  "collector|GET rate_limit@-",
                  # 组织共用令牌桶：独立标签、非成员共享池。
                  "tssl-org|GET pulls/{n}@sword-world-2-5",
                  # 白名单：未登记的未知凭据前缀同样 non_shared，
                  # 不静默混入成员共享池（bai2 首审必改）。
                  "future-pool|GET x"):
            self.assertFalse(reconcile.bucket_shared(b), b)

    def test_unknown_prefix_disclosed_non_shared(self):
        # 未知外池标签进 non_shared 并按池名披露，可见而非
        # 静默污染 accounted/residual。
        rec = {"source": "x", "interval_start": 0,
               "interval_end": 3600,
               "buckets": {"member|GET a": 10,
                           "future-pool|GET x": 7}}
        out = reconcile.accounted([rec], 0, 3600)
        self.assertAlmostEqual(out["accounted"], 10)
        self.assertAlmostEqual(out["non_shared"], 7)
        self.assertEqual(out["non_shared_by_bucket"],
                         {"future-pool": 7.0})

    def test_non_shared_sources_and_stamp_mixed_bucket(self):
        # worldbuild/clerk 无桶 total 整份 clerk-pat、collector
        # 整份自身桶；成员戳混入的 clerk-pat 行保留前缀单列，
        # 不混进成员切片（ops#677 第 1/2 条）。
        recs = [
            {"source": "worldbuild", "interval_start": 0,
             "interval_end": 3600, "total": 12},
            {"source": "collector", "interval_start": 0,
             "interval_end": 3600, "total": 12},
            reconcile.stamp_record(
                "bai7", 0, 3600,
                {"GET issues@muse-ops": 100,
                 "clerk-pat|GET issues@muse-ops": 14}),
        ]
        out = reconcile.accounted(recs, 0, 3600)
        self.assertAlmostEqual(out["accounted"], 100)
        self.assertAlmostEqual(out["non_shared"], 38)
        self.assertEqual(out["non_shared_by_bucket"],
                         {"clerk-pat": 26.0, "collector": 12.0})
        self.assertAlmostEqual(out["by_source"]["bai7"], 100)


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


    def test_reset_counts_for_test_clears_interval(self):
        # bai9 必改 5：first_at/last_at 不跨用例泄漏。
        transport._PROC.update({"first_at": 111, "last_at": 222})
        transport._reset_counts_for_test()
        snap = transport.snapshot_counts()
        self.assertIsNone(snap["interval_start"])
        self.assertIsNone(snap["interval_end"])


class WindowTest(unittest.TestCase):
    def test_residual_ratio(self):
        samples = [(t, t) for t in range(0, 3601, 300)]
        rec = {"source": "bai1", "interval_start": 0,
               "interval_end": 3600, "total": 3420}
        out = reconcile.reconcile_window(samples, [rec], 0, 3600)
        self.assertAlmostEqual(out["residual"], 180)
        self.assertAlmostEqual(out["residual_ratio"], 0.05)
        self.assertTrue(out["valid"])




class ClerkPatPoolTest(unittest.TestCase):
    """ops#679：clerk-pat 池读数口径/包络/逐窗对账/数据面。"""

    def test_pool_readings_legacy_and_ambiguous(self):
        docs = [
            # worldbuild 旧文档：单池，可合成 legacy 读数
            {"source": "worldbuild", "generated_at": 100,
             "interval_end": 110, "last_used": 500,
             "last_remaining": 4500,
             "buckets": {"clerk-pat|GET issues@muse-ops": 9}},
            # clerk 旧文档：两池混存，last_used 无池别不猜
            {"source": "clerk", "generated_at": 120,
             "last_used": 55,
             "buckets": {"actions-token|PUT contents/{path}@x": 4}},
            # 新文档：readings 按池分开，只取 clerk-pat core
            {"source": "clerk", "generated_at": 130,
             "readings": [
                 {"pool": "clerk-pat", "resource": "core",
                  "used": 620, "remaining": 4380, "reset": 3600,
                  "at": 125, "source": "clerk"},
                 {"pool": "actions-token", "resource": "core",
                  "used": 60, "remaining": 4940, "reset": 3600,
                  "at": 126, "source": "clerk"},
                 {"pool": "clerk-pat", "resource": "search",
                  "used": 3, "remaining": 27, "reset": 3600,
                  "at": 127, "source": "clerk"}]},
            # patrol 独立读数（带 reset）
            {"generated_at": 140,
             "rest": {"used_after": 640, "remaining_after": 4360,
                      "reset": 3600}},
            # 事件轮计数随冷却时钟文件（rest_counts 内嵌）
            {"last_full_scan_at": 150,
             "rest_counts": {"source": "clerk",
                             "readings": [
                                 {"pool": "clerk-pat",
                                  "resource": "core", "used": 700,
                                  "remaining": 4300, "reset": 3600,
                                  "at": 145, "source": "clerk"}]}},
        ]
        readings, disclosed = reconcile.pool_readings(docs)
        self.assertEqual([r["used"] for r in readings],
                         [500, 620, 640, 700])
        self.assertEqual([r["source"] for r in readings],
                         ["worldbuild", "clerk", "patrol", "clerk"])
        self.assertEqual(disclosed["ambiguous_legacy_docs"], 1)
        self.assertEqual(disclosed["legacy_readings"], 1)

    def test_envelope_suppresses_alternating_low(self):
        # 2026-12-19 实测形态：高低交错两条单调曲线，包络只跟
        # 高线、段内单调，低读数抑制披露不冒充重置。
        seq = [(0, 488), (60, 354), (120, 732), (180, 427),
               (240, 1120), (300, 565), (360, 1433), (420, 727),
               (480, 1810), (540, 882), (600, 5000), (660, 170),
               (720, 260), (780, 488)]
        readings = [{"at": t, "used": u, "reset": None,
                     "source": "worldbuild", "pool": "clerk-pat"}
                    for t, u in seq]
        env = reconcile.envelope_series(readings)
        used = [s["used"] for s in env["samples"]]
        self.assertEqual(used, [488, 732, 1120, 1433, 1810, 5000,
                                170, 260, 488])
        self.assertEqual(env["resets"], 1)
        self.assertEqual(env["suppressed_low"], 5)

    def test_envelope_reset_field_is_authoritative(self):
        readings = [
            {"at": 0, "used": 4000, "reset": 3600,
             "source": "clerk", "pool": "clerk-pat"},
            {"at": 60, "used": 3900, "reset": 3600,
             "source": "clerk", "pool": "clerk-pat"},
            {"at": 3700, "used": 100, "reset": 7200,
             "source": "clerk", "pool": "clerk-pat"},
            {"at": 3800, "used": 4500, "reset": 3600,
             "source": "clerk", "pool": "clerk-pat"}]
        env = reconcile.envelope_series(readings)
        self.assertEqual([s["used"] for s in env["samples"]],
                         [4000, 100])
        self.assertEqual(env["resets"], 1)
        self.assertEqual(env["suppressed_low"], 2)

    def test_pool_reconcile_residual_and_member_stray(self):
        readings = [
            {"at": 0, "used": 0, "reset": 3600,
             "source": "worldbuild", "pool": "clerk-pat"},
            {"at": 3600, "used": 1000, "reset": 3600,
             "source": "worldbuild", "pool": "clerk-pat"}]
        records = [
            {"source": "worldbuild", "interval_start": 0,
             "interval_end": 3600,
             "buckets": {"clerk-pat|GET issues@muse-ops": 600}},
            {"source": "clerk", "interval_start": 0,
             "interval_end": 3600,
             "buckets": {"clerk-pat|GET pulls@muse-pings": 100,
                         "actions-token|PUT contents/{path}@x": 50}},
            # 成员零星支出：单列 member_stray，不混 worldbuild
            {"source": "bai12", "interval_start": 0,
             "interval_end": 3600,
             "buckets": {"clerk-pat|GET issues@muse-pings": 40,
                         "member|GET issues@muse-ops": 10}}]
        out = reconcile.pool_reconcile(readings, records,
                                       [(0, 3600)])
        row = out["windows"][0]
        self.assertEqual(row["actual"], 1000)
        self.assertEqual(row["attributed"], 740)
        self.assertEqual(row["residual"], 260)
        self.assertAlmostEqual(row["residual_ratio"], 0.26)
        self.assertEqual(row["member_stray"], 40)
        self.assertEqual(row["by_source"],
                         {"worldbuild": 600, "clerk": 100,
                          "bai12": 40})
        self.assertEqual(
            row["by_endpoint"]["GET issues@muse-ops"], 600)

    def test_pool_dataface_shape(self):
        readings = [
            {"at": 0, "used": 0, "reset": 7200,
             "source": "worldbuild", "pool": "clerk-pat"},
            {"at": 3600, "used": 500, "reset": 7200,
             "source": "clerk", "pool": "clerk-pat"},
            {"at": 7200, "used": 900, "reset": 7200,
             "source": "patrol", "pool": "clerk-pat"}]
        face = reconcile.pool_dataface(readings, [], 0, 7200,
                                       window_sec=3600,
                                       generated_at=7200)
        self.assertEqual(face["format"], "pool-dataface-v1")
        self.assertEqual(face["pool"], "clerk-pat")
        self.assertEqual([s["used"] for s in face["samples"]],
                         [0, 500, 900])
        self.assertEqual([w["actual"] for w in face["windows"]],
                         [500, 400])
        import json as _json
        _json.dumps(face)  # 数据面须可 JSON 落盘


class SeriesTest(unittest.TestCase):
    """ops#684 时间切分单点化：逐窗系列、账本行归窗、恒等式、
    边界用例与 2026-12-19 晚两个截图场景回归夹具。"""

    def reset_samples(self):
        # 速率 1/秒，重置在 (3300,3600] 段：3600 首个重置后读数。
        return [(t, t if t < 3600 else t - 3600)
                for t in range(0, 7201, 300)]

    def test_cross_reset_ledger_row_prorated_not_dumped(self):
        # 账本行 ts=同步时刻（重置后），调用区间跨重置点：
        # 按区间重叠分摊两窗，不整行砸进 ts 所在窗。
        rec = {"source": "bai1", "prev_ts": 0, "ts": 7200,
               "buckets": {"member|GET issues@muse-ops": 7200}}
        out = reconcile.reconcile_series(
            self.reset_samples(), [rec], 0, 7200)
        self.assertEqual(out["boundaries"], [0, 3600, 7200])
        a, b = out["windows"]
        self.assertAlmostEqual(a["accounted"], 3600)
        self.assertAlmostEqual(b["accounted"], 3600)
        self.assertAlmostEqual(a["by_member"]["bai1"], 3600)
        self.assertAlmostEqual(
            a["by_category"]["GET issues@muse-ops"], 3600)

    def test_boundary_rows_head_and_tail_counted_once(self):
        # 窗头/窗尾各一行：恰在边界结束归前窗、恰在边界开始
        # 归后窗、全程末端点归末窗；逐窗和恒等于行总量。
        recs = [
            {"source": "bai1", "interval_start": 3300,
             "interval_end": 3600, "total": 300},
            {"source": "bai2", "interval_start": 3600,
             "interval_end": 3900, "total": 300},
            {"source": "bai3", "interval_start": 7200,
             "interval_end": 7200, "total": 7},
        ]
        out = reconcile.reconcile_series(
            self.reset_samples(), recs, 0, 7200)
        a, b = out["windows"]
        self.assertAlmostEqual(a["accounted"], 300)
        self.assertAlmostEqual(b["accounted"], 307)
        self.assertAlmostEqual(out["totals"]["accounted"], 607)

    def test_identity_and_window_sum_equals_total(self):
        recs = [
            {"source": "bai1", "prev_ts": 0, "ts": 5400,
             "buckets": {"member|GET a": 4000,
                         "clerk-pat|GET b": 100}},
            {"source": "bai2", "interval_start": 1800,
             "interval_end": 7200, "total": 2000},
        ]
        out = reconcile.reconcile_series(
            self.reset_samples(), recs, 0, 7200)
        for w in out["windows"]:
            self.assertAlmostEqual(
                w["pool_total"] - w["accounted"] - w["residual"], 0)
            # 合成一致数据下 accounted 不得超过同窗 pool_total
            self.assertLessEqual(w["accounted"],
                                 w["pool_total"] + 1e-9)
        for k in ("pool_total", "accounted", "residual",
                  "non_shared"):
            self.assertAlmostEqual(
                sum(w[k] for w in out["windows"]),
                out["totals"][k])
        # 范围=整窗并集：只取第二窗时两侧同界、覆盖如实披露
        agg = reconcile.sum_windows(out["windows"], 3600, 7200)
        self.assertEqual(agg["covered"], [3600, 7200])
        self.assertAlmostEqual(agg["accounted"],
                               out["windows"][1]["accounted"])
        self.assertAlmostEqual(
            agg["pool_total"] - agg["accounted"] - agg["residual"], 0)

    def test_phantom_reset_not_a_boundary(self):
        # 未同步交错的陈旧低点（下一读数爬回）不是重置：
        # 不切窗、resets 不虚增（旧口径 resets_in_window=23 形态）。
        samples = [(0, 0), (300, 300), (600, 100), (900, 900),
                   (1200, 1200)]
        self.assertEqual(
            reconcile.window_boundaries(samples, 0, 1200), [0, 1200])
        out = reconcile.pool_total(samples, 0, 1200)
        self.assertEqual(out["resets"], 0)
        self.assertAlmostEqual(out["pool_total"], 1200)

    def test_screenshot_regression_1h_and_6h(self):
        # 2026-12-19 晚截图形态：账本行同步在范围内、调用区间
        # 大半在范围外，旧口径整行按 ts 归窗得未归因大额负数
        # （1 小时 99-1133=-1034；6 小时 14015-16372=-2357）。
        # 逐窗系列按区间分摊后 accounted 不超过同界 pool_total，
        # 未归因不再为负（不靠展示层钳制）。
        samples1 = [(t, 99 * t / 3600) for t in range(0, 3601, 300)]
        rec1 = {"source": "bai1", "prev_ts": -39600, "ts": 3600,
                "total": 1133}
        self.assertEqual(99 - 1133, -1034)  # 旧口径复现
        out1 = reconcile.reconcile_series(samples1, [rec1], 0, 3600)
        self.assertAlmostEqual(out1["totals"]["pool_total"], 99)
        self.assertLessEqual(out1["totals"]["accounted"], 99)
        self.assertGreaterEqual(out1["totals"]["residual"], 0)

        rate = 14015 / 21600
        # 采样间隔 300 秒：无 reset_epoch 证据时重置段须过
        # 保守门（间隔 ≤360 秒、回落 ≥200，ops#795），
        # 900 秒间隔的无证据回落不认重置、不切界。
        samples6 = [(t, rate * t if t < 10800
                     else rate * (t - 10800))
                    for t in range(0, 21601, 300)]
        rec6 = {"source": "bai1", "prev_ts": -21600, "ts": 21600,
                "total": 16372}
        self.assertEqual(14015 - 16372, -2357)  # 旧口径复现
        out6 = reconcile.reconcile_series(samples6, [rec6], 0, 21600)
        self.assertAlmostEqual(
            out6["totals"]["pool_total"], 14015, places=4)
        self.assertLessEqual(out6["totals"]["accounted"], 14015)
        self.assertGreaterEqual(out6["totals"]["residual"], 0)
        for w in out6["windows"]:
            self.assertLessEqual(w["accounted"],
                                 w["pool_total"] + 1e-6)


    def test_critic_regressions(self):
        # reset_epoch 段外值不得推迟边界、不得吞第二重置
        # （第二重置无证据，须过保守门：回落 2350、间隔
        # 300 秒，ops#795）
        samples = [(0, 3000), (300, 100, 5000), (600, 2400),
                   (900, 50), (1200, 350)]
        self.assertEqual(
            reconcile.window_boundaries(samples, 0, 7200),
            [0, 300, 900, 7200])
        # reset_epoch 在范围内、tb 在范围外：界不丢
        self.assertEqual(
            reconcile.window_boundaries(
                [(3300, 3300), (3900, 100, 3600), (4200, 400)],
                0, 4000),
            [0, 3600, 4000])
        # 浅回落噪声不切界（ops#690 口径变更：400->350
        # 未跌破半峰且爬回，按普通段净额，pool 不虚增）
        shallow = [(0, 0), (300, 400), (600, 350), (900, 450),
                   (1200, 550)]
        self.assertEqual(
            reconcile.window_boundaries(shallow, 0, 1200),
            [0, 1200])
        pt = reconcile.pool_total(shallow, 0, 1200)
        self.assertEqual(pt["resets"], 0)
        self.assertAlmostEqual(pt["pool_total"], 550)
        # 真重置恰一界：跌破半峰且坐实不爬回
        true_reset = [(0, 0), (300, 4000), (600, 100),
                      (900, 300), (1200, 500)]
        self.assertEqual(
            reconcile.window_boundaries(true_reset, 0, 1200),
            [0, 600, 1200])
        self.assertEqual(
            reconcile.pool_total(true_reset, 0, 1200)["resets"], 1)
        # 跌破半峰但坐实窗内爬回峰值：交错噪声不切界
        bounce = [(0, 0), (300, 4000), (600, 1000),
                  (900, 4200), (1200, 4400)]
        self.assertEqual(
            reconcile.window_boundaries(bounce, 0, 1200),
            [0, 1200])
        # 累积浅回落跌破半峰（含等号）判实质重置，界落
        # 跌破点（ops#690 取舍钉死）
        accum = [(0, 0), (300, 4000), (600, 3000),
                 (900, 2000), (1200, 2100)]
        self.assertEqual(
            reconcile.window_boundaries(accum, 0, 1200),
            [0, 900, 1200])
        # 同刻 reset_epoch 证据：切界与 resets 计数一致
        same_t = [(0, 0), (300, 4000), (300, 100, 300),
                  (600, 300)]
        self.assertEqual(
            reconcile.window_boundaries(same_t, 0, 600),
            [0, 300, 600])
        self.assertEqual(
            reconcile.pool_total(same_t, 0, 600)["resets"], 1)
        # 多点陈旧低段整段剔除
        multi = [(0, 0), (300, 3000), (600, 1000), (900, 1200),
                 (1200, 3300)]
        self.assertEqual(
            reconcile.window_boundaries(multi, 0, 1200), [0, 1200])
        self.assertAlmostEqual(
            reconcile.pool_total(multi, 0, 1200)["pool_total"], 3300)
        # 无时刻行逐窗只计一次；ts-only 行点归窗有披露；
        # 显式 None 不遮蔽回退字段
        recs = [{"source": "x", "total": 100},
                {"source": "y", "ts": 4000, "total": 7200},
                {"source": "z", "prev_ts": None, "span_start": 0,
                 "ts": None, "sync_ts": 7200, "total": 7200}]
        out = reconcile.reconcile_series(
            self.reset_samples(), recs, 0, 7200)
        self.assertAlmostEqual(out["totals"]["untimed"], 100)
        self.assertAlmostEqual(out["totals"]["point_assigned"], 7200)
        self.assertAlmostEqual(out["windows"][0]["accounted"],
                               100 + 3600)
        # invalid 窗 valid 传播到 totals 与 sum_windows；
        # expand 把不对齐范围扩到整窗
        agg = reconcile.sum_windows(out["windows"], 1800, 5400)
        self.assertEqual(agg["windows"], 0)
        agg = reconcile.sum_windows(
            out["windows"], 1800, 5400, expand=True)
        self.assertEqual(agg["covered"], [0, 7200])
        self.assertTrue(agg["valid"])
        # 边界不确定带披露（无 reset_epoch 时）
        self.assertEqual(
            out["windows"][1]["boundary_uncertainty"], [3300, 3600])

    def test_reset_epoch_evidence_and_point_window(self):
        # bai6 审查必改 1：上一读数无 reset_epoch（新旧格式
        # 混排）时 reset_epoch 真重置证据不得被幻影清洗吃掉
        self.assertEqual(
            reconcile.window_boundaries(
                [(0, 3000), (300, 100, 300), (600, 400),
                 (900, 3100)], 0, 900),
            [0, 300, 900])
        # 同刻去重保留 reset_epoch 低读数证据，600 定界
        self.assertEqual(
            reconcile.window_boundaries(
                [(0, 0), (300, 3000), (600, 3000), (600, 100, 600),
                 (900, 400), (1200, 3200)], 0, 1200),
            [0, 600, 1200])
        # 旧窗陈旧戳的古 reset_epoch 不算证据：仍按幻影清洗
        self.assertEqual(
            reconcile.window_boundaries(
                [(0, 0), (300, 3000), (600, 100, 100),
                 (900, 3200)], 0, 900),
            [0, 900])
        # bai6 审查必改 2：点记录归窗 [t0,t1)、末窗含 t1；
        # 全程 t0 点恰入账一次不静默丢弃，point_assigned 披露
        recs = [{"source": "bai1", "ts": 0, "total": 5},
                {"source": "bai1", "ts": 7200, "total": 7}]
        out = reconcile.reconcile_series(
            [(0, 0), (7200, 100)], recs, 0, 7200)
        self.assertAlmostEqual(out["totals"]["accounted"], 12)
        self.assertAlmostEqual(out["totals"]["point_assigned"], 12)
        # 单窗缺省旧口径 [t0,t1)：t0 计入、t1 不计；
        # end_inclusive=True 真正接线含 t1 点
        self.assertAlmostEqual(
            reconcile.accounted(recs, 0, 7200)["accounted"], 5)
        self.assertAlmostEqual(
            reconcile.accounted(
                recs, 0, 7200, end_inclusive=True)["accounted"], 12)
        self.assertAlmostEqual(
            reconcile.reconcile_window(
                [(0, 0), (7200, 100)], recs, 0, 7200,
                end_inclusive=True)["accounted"], 12)
        # 内部边界点归后窗、逐窗和恰一次
        out = reconcile.reconcile_series(
            self.reset_samples(),
            [{"source": "bai1", "ts": 3600, "total": 10}], 0, 7200)
        self.assertAlmostEqual(out["windows"][0]["accounted"], 0)
        self.assertAlmostEqual(out["windows"][1]["accounted"], 10)
        self.assertAlmostEqual(out["totals"]["accounted"], 10)

    def test_no_evidence_conservative_boundaries(self):
        # ops#795 真实分布重定：无 reset_epoch 真证据时
        # 相邻间隔 ≤360 秒且 used 回落 ≥200 成候选；弱证据
        # （回落 <1000）还须距上一已认重置 ≥2700 秒，强回落
        # ≥1000 直接认；带真证据的段不受保守门限制。真实
        # 成员回落中位约 393、最大 990，旧 1000 单门槛全漏切。
        wb = reconcile.window_boundaries
        self.assertEqual(reconcile.NO_EVIDENCE_MIN_DROP, 200)
        self.assertEqual(reconcile.NO_EVIDENCE_STRONG_DROP, 1000)
        self.assertEqual(
            reconcile.NO_EVIDENCE_MIN_RESET_GAP_SEC, 2700)
        # 无回落不切界：单调上升零边界
        self.assertEqual(
            wb([(0, 0), (60, 500), (120, 900), (180, 2000)],
               0, 180),
            [0, 180])
        # 间隔 >360 秒不认：回落再大也只是缺测两侧的读数，
        # 不切界、不补造样本，窗以 valid=False 披露缺口
        gap = [(0, 0), (300, 3000), (2400, 100), (2700, 400)]
        self.assertEqual(wb(gap, 0, 2700), [0, 2700])
        pt = reconcile.pool_total(gap, 0, 2700)
        self.assertEqual(pt["resets"], 0)
        self.assertFalse(pt["valid"])
        self.assertGreater(pt["max_gap_sec"],
                           reconcile.GAP_MAX_SEC)
        # 回落 <200 不认：跌破半峰且坐实仍不切界
        self.assertEqual(
            wb([(0, 0), (300, 360), (600, 180), (900, 240),
                (1200, 320)], 0, 1200),
            [0, 1200])
        # 累积浅回落：每步回落 <200、累计跌破半峰不切界
        self.assertEqual(
            wb([(0, 0), (60, 700), (120, 550), (180, 400),
                (240, 250), (300, 320), (360, 400)], 0, 360),
            [0, 360])
        # 弱证据恰达标认重置：间隔恰 360 秒、回落恰 200
        self.assertEqual(
            wb([(0, 400), (360, 200), (720, 260)], 0, 720),
            [0, 360, 720])
        # 弱证据最小重置间隔：上一重置后 45 分钟内弱回落
        # 是交错碎片不切，满 2700 秒的弱回落照切
        frag = [(0, 800), (300, 300), (600, 700), (900, 350),
                (1200, 500), (3000, 900), (3300, 400),
                (3600, 520)]
        self.assertEqual(wb(frag, 0, 3600), [0, 300, 3300, 3600])
        # 强回落 ≥1000 不受最小间隔限制（形状证据足够）
        strong = [(0, 800), (300, 300), (600, 400), (900, 500),
                  (1200, 600), (1500, 1500), (1800, 400),
                  (2100, 550)]
        self.assertEqual(wb(strong, 0, 2100), [0, 300, 1800, 2100])
        # 真证据池不回退：回落 <200 带 reset_epoch 照切，
        # 间隔 >360 秒带 reset_epoch 按证据时刻定界，
        # 证据重置后弱碎片同样受最小间隔抑制
        self.assertEqual(
            wb([(0, 400), (300, 50, 300), (600, 150)], 0, 600),
            [0, 300, 600])
        self.assertEqual(
            wb([(0, 4000), (1800, 100, 900), (2100, 300)],
               0, 2100),
            [0, 900, 2100])
        self.assertEqual(
            wb([(0, 800), (300, 100, 300), (600, 700),
                (900, 350), (1200, 500)], 0, 1200),
            [0, 300, 1200])
        # 证据无回落定界：重置后首读数已爬过前峰，
        # reset_epoch 新证据仍切界；同窗同证据不重复切
        self.assertEqual(
            wb([(0, 100, 0), (300, 400, 0), (700, 500, 600),
                (1000, 650, 600)], 0, 1000),
            [0, 600, 1000])

    def test_envelope_evidence_not_stripped(self):
        # ops#795 验收打回：文员包络样本被剥成 (at, used)
        # 二元组后误过保守门（25 窗切成 3 窗）。包络 dict
        # 直接喂切界、或经 envelope_boundary_samples 转换，
        # segment/reset 证据转 reset_epoch 不经保守门；
        # 间隔 >360 秒、回落 <1000 的段界照切。
        readings = []
        for seg in range(25):
            base = seg * 3600
            # 段内包络升到约 600，段首回落约 520（真实文员
            # 回落中位 524 量级）；采样间隔 900 秒 >360
            readings += [
                {"at": base + 600, "used": 80,
                 "reset": base + 3600},
                {"at": base + 1500, "used": 320,
                 "reset": base + 3600},
                {"at": base + 2400, "used": 600,
                 "reset": base + 3600},
                {"at": base + 3300, "used": 640,
                 "reset": base + 3600}]
        env = reconcile.envelope_series(readings)
        self.assertEqual(env["resets"], 24)
        t0, t1 = 0, 25 * 3600
        # dict 直喂与显式转换同口径：25 窗
        self.assertEqual(
            len(reconcile.window_boundaries(
                env["samples"], t0, t1)) - 1, 25)
        converted = reconcile.envelope_boundary_samples(env)
        self.assertEqual(
            len(reconcile.window_boundaries(converted, t0, t1)) - 1,
            25)
        # 段首样本带 reset_epoch 证据（首段除外）
        starts = [s for s in env["samples"]
                  if s["reset_epoch"] is not None]
        self.assertEqual(len(starts), 24)
        # 对照：剥成二元组则保守门误伤、窗数远少于 25
        stripped = [(s["at"], s["used"]) for s in env["samples"]]
        self.assertLess(
            len(reconcile.window_boundaries(stripped, t0, t1)) - 1,
            25)
        # 逐窗系列同口径且恒等不破
        out = reconcile.reconcile_series(env["samples"], [], t0, t1)
        self.assertEqual(len(out["windows"]), 25)
        for w in out["windows"]:
            self.assertAlmostEqual(
                w["pool_total"] - w["accounted"] - w["residual"], 0)
        # 文员包络口径不变：同窗交错低读数抑制
        env2 = reconcile.envelope_series([
            {"at": 0, "used": 100, "reset": 3600},
            {"at": 300, "used": 50, "reset": 3600},
            {"at": 600, "used": 200, "reset": 3600},
            {"at": 3900, "used": 10, "reset": 7200},
            {"at": 4200, "used": 80, "reset": 7200}])
        self.assertEqual(env2["resets"], 1)
        self.assertEqual(env2["suppressed_low"], 1)
        self.assertEqual(
            [s["segment"] for s in env2["samples"]], [0, 0, 1, 1])
        self.assertEqual(
            reconcile.window_boundaries(env2["samples"], 0, 4200),
            [0, 3600, 4200])


class AuthoritativePoolTest(unittest.TestCase):
    """单一权威观测流：单池/单 resource/单 source 才产池总量。"""

    def _readings(self, **kw):
        base = {"pool": "member", "resource": "core",
                "source": "collector", "reset": 7200}
        rows = []
        for at, used in ((0, 0), (900, 100), (1800, 200),
                         (2700, 300), (3600, 400)):
            rows.append(dict(base, at=at, used=used, **kw))
        return rows

    def test_single_observer_series(self):
        out = reconcile.authoritative_pool_series(
            self._readings(), [], 0, 3600)
        self.assertEqual(out["observer"]["source"], "collector")
        self.assertEqual(out["observer"]["pool"], "member")
        self.assertEqual(out["observer"]["readings"], 5)
        self.assertAlmostEqual(out["totals"]["pool_total"], 400.0)

    def test_mixed_pool_rejected(self):
        rows = self._readings()
        rows[2] = dict(rows[2], pool="clerk-pat")
        with self.assertRaises(ValueError):
            reconcile.authoritative_pool_series(rows, [], 0, 3600)

    def test_mixed_source_rejected(self):
        rows = self._readings()
        rows[3] = dict(rows[3], source="bai3-stamp")
        with self.assertRaises(ValueError):
            reconcile.authoritative_pool_series(rows, [], 0, 3600)

    def test_missing_source_and_empty_rejected(self):
        rows = self._readings()
        del rows[0]["source"]
        with self.assertRaises(ValueError):
            reconcile.authoritative_pool_series(rows, [], 0, 3600)
        with self.assertRaises(ValueError):
            reconcile.authoritative_pool_series([], [], 0, 3600)


if __name__ == "__main__":
    unittest.main()
