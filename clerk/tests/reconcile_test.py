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
import team_transport as transport  # noqa: E402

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
                     "reconcile_window", "bucket_shared"):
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

    def test_bucket_shared_single_point(self):
        # ops#677 分桶单点：只有 member/无前缀占共享池。
        self.assertTrue(reconcile.bucket_shared(
            "member|GET issues@muse-ops"))
        self.assertTrue(reconcile.bucket_shared("GET issues@muse-ops"))
        for b in ("clerk-pat|GET rate_limit@-",
                  "actions-token|PUT contents/{path}@muse-pings",
                  "collector|GET rate_limit@-",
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

if __name__ == "__main__":
    unittest.main()
