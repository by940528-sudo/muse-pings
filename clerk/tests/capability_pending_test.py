#!/usr/bin/env python3
"""capability_pending 单列与 relay gate 并入夹具（板行 10600，
裁定 ops#286 评论 8085788420）：confirmed pool 行 stale 改单列
按 slug 分组、不计卡住/不唤醒/不进 pool_queue 聚合，超 24h 或
机读持有者可派超 4h 按 slug 合并复报；suspected/坏 slug/具名/
真缺陷照报。doing 行全 gate 于 bai0 用户面 relay 行时
owner_silent 并入 relay-pending 单列，混合/超窗/解锁/改派恢复。
用法：python3 clerk/tests/capability_pending_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(
    os.path.abspath(__file__)), "..", ".."))
import boardactivity  # noqa: E402
import doorbell  # noqa: E402
import patrol  # noqa: E402
import poolqueue  # noqa: E402
import render  # noqa: E402
import teamgraph  # noqa: E402
import teamlib  # noqa: E402

NOW = 1796900000
SLUG = "supabase-mcp-deploy"


def mkrow(rid, owner="bai1", state="ready", blocked_by=(), **kw):
    r = {"id": rid, "owner": owner, "state": state,
         "blocked_by": list(blocked_by), "lease_until": 0, "gen": 1,
         "ref": "ops#286", "title": f"行{rid}",
         "updated": NOW - 7200, "kind": "work", "src": "",
         "due": 0, "holder": "", "meta": ""}
    r.update(kw)
    return r


def caprow(rid, age=7200, **kw):
    kw.setdefault("meta", f"capability={SLUG}")
    return mkrow(rid, owner="pool", updated=NOW - age, **kw)


def findings(rows, stamps=None, stamp_meta=None):
    return teamgraph.board_findings(
        teamgraph.build_index(rows), rows, stamps or {}, NOW,
        stamp_meta=stamp_meta)


def cats(fs, cat):
    return [f for f in fs if f["category"] == cat]


def holder_meta(used=10, reset_days=1, slugs=SLUG):
    return {"capability_slugs": slugs, "used_pct": str(used),
            "reset_at": str(NOW + reset_days * 86400)}


class CapabilityPendingTest(unittest.TestCase):
    def test_confirmed_single_listed_not_active(self):
        rows = [caprow(1), caprow(2),
                mkrow(3, owner="bai2", blocked_by=[1])]
        fs = findings(rows, {"bai2": NOW})
        cap = cats(fs, "capability_pending")
        self.assertEqual([f["row_id"] for f in cap], [1, 2])
        self.assertTrue(all(f["capability_pending"] for f in cap))
        self.assertTrue(all(f["capability_slug"] == SLUG
                            for f in cap))
        self.assertEqual(cats(fs, "stale_unblocked"), [])
        # 下游 blocker_idle 同单列
        idle = cats(fs, "blocker_idle")
        self.assertEqual(len(idle), 1)
        self.assertTrue(idle[0]["capability_pending"])
        # 不唤醒、不计卡住数
        wake, reasons = patrol.decide(
            {"findings": fs, "disclosures": {}})
        self.assertFalse(wake, reasons)
        self.assertFalse(patrol.aggregate_wake(
            {"findings": fs, "disclosures": {}}))
        text = "\n".join(render.fmt_stuck(
            {"findings": fs, "disclosures": {}}))
        self.assertIn("无聚合卡住项", text)
        self.assertIn("capability-pending 3 项", text)
        self.assertIn(f"{SLUG}×3", text)
        # 单列集合增减不改变巡查结论指纹（不落巡查行）
        self.assertEqual(
            patrol.findings_hash({"findings": fs,
                                  "disclosures": {}}),
            patrol.findings_hash({"findings": [],
                                  "disclosures": {}}))

    def test_suspected_bad_slug_named_attribution_reported(self):
        rows = [
            mkrow(1, owner="pool", title="migration 部署确认"),
            mkrow(2, owner="pool", meta="capability=Bad_Slug"),
            mkrow(3, owner="bai2", meta=f"capability={SLUG}"),
            caprow(4, src="patrol-stale-row:99",
                   title="[行级久未动归因] 板行 #99"),
        ]
        fs = findings(rows, {"bai2": NOW})
        stale = cats(fs, "stale_unblocked")
        self.assertEqual(sorted(f["row_id"] for f in stale),
                         [1, 2, 3, 4])
        self.assertEqual(cats(fs, "capability_pending"), [])

    def test_true_defect_not_masked(self):
        rows = [
            caprow(1, title="等板行 1503 合入后部署"),
            mkrow(1503, owner="bai1", state="doing",
                  updated=NOW - 60),
            caprow(2, meta=f"capability={SLUG};excluded=bai1,bai2"),
        ]
        fs = findings(rows, {"bai1": NOW, "bai2": NOW})
        self.assertEqual(
            [f["row_id"] for f in cats(fs, "title_gate_mismatch")],
            [1])
        self.assertEqual(
            sorted(f["row_id"]
                   for f in cats(fs, "stale_unblocked")), [1, 2])
        self.assertEqual(cats(fs, "capability_pending"), [])

    def test_over_24h_realert_merged_by_slug(self):
        rows = [caprow(1, age=25 * 3600), caprow(2, age=26 * 3600),
                caprow(3, age=7200)]
        fs = findings(rows)
        cap = cats(fs, "capability_pending")
        self.assertEqual(len(cap), 1)
        self.assertFalse(cap[0]["capability_pending"])
        self.assertEqual(cap[0]["row_ids"], [1, 2, 3])
        self.assertEqual(cap[0]["capability_realert"], ["over_24h"])
        wake, reasons = patrol.decide(
            {"findings": fs, "disclosures": {}})
        self.assertTrue(wake)
        self.assertIn("capability_pending×1", reasons[0])

    def test_holder_dispatchable_over_4h_realert(self):
        rows = [caprow(1, age=5 * 3600), caprow(2, age=5 * 3600)]
        fs = findings(rows, {"bai3": NOW - 60},
                      {"bai3": holder_meta()})
        cap = cats(fs, "capability_pending")
        self.assertEqual(len(cap), 1)
        self.assertFalse(cap[0]["capability_pending"])
        self.assertEqual(cap[0]["holders"], ["bai3"])
        self.assertEqual(cap[0]["capability_realert"],
                         ["holder_dispatchable"])
        self.assertEqual(cap[0]["row_ids"], [1, 2])

    def test_no_holder_evidence_no_realert(self):
        # 有可派成员但无 capability_slugs 自报：不冒充持有者
        rows = [caprow(1, age=5 * 3600)]
        fs = findings(rows, {"bai3": NOW - 60},
                      {"bai3": holder_meta(slugs="")})
        cap = cats(fs, "capability_pending")
        self.assertEqual(len(cap), 1)
        self.assertTrue(cap[0]["capability_pending"])

    def test_holder_not_dispatchable_no_realert(self):
        rows = [caprow(1, age=5 * 3600)]
        cases = [
            # 戳过期
            ({"bai3": NOW - 7200}, {"bai3": holder_meta()}),
            # 额度 over
            ({"bai3": NOW - 60},
             {"bai3": holder_meta(used=90, reset_days=6)}),
            # 额度硬耗尽
            ({"bai3": NOW - 60},
             {"bai3": {"capability_slugs": SLUG, "used_pct": "99",
                       "reset_at": str(NOW + 3600)}}),
            # 额度未知
            ({"bai3": NOW - 60},
             {"bai3": {"capability_slugs": SLUG}}),
        ]
        for stamps, meta in cases:
            fs = findings(rows, stamps, meta)
            cap = cats(fs, "capability_pending")
            self.assertEqual(len(cap), 1)
            self.assertTrue(cap[0]["capability_pending"], meta)
        # 行 excluded 持有者
        rows = [caprow(1, age=5 * 3600,
                       meta=f"capability={SLUG};excluded=bai3")]
        fs = findings(rows, {"bai3": NOW - 60, "bai2": NOW},
                      {"bai3": holder_meta()})
        self.assertTrue(
            cats(fs, "capability_pending")[0]["capability_pending"])

    def test_holder_young_row_no_realert(self):
        rows = [caprow(1, age=2 * 3600)]
        fs = findings(rows, {"bai3": NOW - 60},
                      {"bai3": holder_meta()})
        self.assertTrue(
            cats(fs, "capability_pending")[0]["capability_pending"])

    def test_multi_slug_all_hold_semantics(self):
        # 板行 10710：capability 多 slug 为 AND 全持——规范串
        # 分组、任一分量坏整值作废照报、分持不触发复报、
        # 全持可派超 4h 复报、超 24h 照常合并复报。
        multi = f"{SLUG},sw25-pl-dev-login"
        canon = "supabase-mcp-deploy,sw25-pl-dev-login"
        self.assertEqual(
            boardactivity.parse_capability_value(
                "sw25-pl-dev-login, supabase-mcp-deploy,"
                "sw25-pl-dev-login"),
            ("supabase-mcp-deploy", "sw25-pl-dev-login"))
        for bad in (f"{SLUG},Bad_Slug", f"{SLUG},", ",",
                    f"{SLUG},,sw25-pl-dev-login"):
            self.assertEqual(
                boardactivity.parse_capability_value(bad), (), bad)
            self.assertFalse(
                boardactivity.valid_capability_value(bad), bad)
        rows = [caprow(1, meta=f"capability={multi}"),
                caprow(2, meta="capability=sw25-pl-dev-login,"
                               f"{SLUG}")]
        fs = findings(rows)
        cap = cats(fs, "capability_pending")
        self.assertEqual([f["row_id"] for f in cap], [1, 2])
        self.assertTrue(all(f["capability_slug"] == canon
                            for f in cap))
        self.assertIn("supabase-mcp-deploy＋sw25-pl-dev-login",
                      cap[0]["waiting_on"])
        # 坏分量：不进单列，照报 stale_unblocked
        fs = findings([caprow(1, meta=f"capability={SLUG},Bad")])
        self.assertEqual(cats(fs, "capability_pending"), [])
        self.assertEqual(
            [f["row_id"] for f in cats(fs, "stale_unblocked")],
            [1])
        # 分持：bai3 只持其一、bai4 只持另一，超 4h 不复报
        rows = [caprow(1, age=5 * 3600,
                       meta=f"capability={multi}")]
        fs = findings(
            rows, {"bai3": NOW - 60, "bai4": NOW - 60},
            {"bai3": holder_meta(slugs=SLUG),
             "bai4": holder_meta(slugs="sw25-pl-dev-login")})
        cap = cats(fs, "capability_pending")
        self.assertEqual(len(cap), 1)
        self.assertTrue(cap[0]["capability_pending"])
        # 全持：bai3 双持可派超 4h 合并复报
        fs = findings(
            rows, {"bai3": NOW - 60},
            {"bai3": holder_meta(slugs=multi)})
        cap = cats(fs, "capability_pending")
        self.assertEqual(len(cap), 1)
        self.assertFalse(cap[0]["capability_pending"])
        self.assertEqual(cap[0]["holders"], ["bai3"])
        self.assertEqual(cap[0]["capability_realert"],
                         ["holder_dispatchable"])
        self.assertEqual(cap[0]["capability_slug"], canon)
        # 超 24h 无持有者照常复报
        fs = findings([caprow(1, age=25 * 3600,
                              meta=f"capability={multi}")])
        cap = cats(fs, "capability_pending")
        self.assertEqual(cap[0]["capability_realert"],
                         ["over_24h"])

    def test_not_in_pool_queue_aggregate(self):
        rows = [caprow(i) for i in range(1, 16)] + [
            mkrow(20, owner="bai2", blocked_by=[1])]
        fs = findings(rows, {"bai2": NOW})
        cap = poolqueue.annotate(fs, rows, {"bai2": NOW}, {}, NOW)
        self.assertEqual(cap["items"], [])
        self.assertFalse(any(f.get("queue_aggregated") for f in fs))


class RelayGateTest(unittest.TestCase):
    def rows(self, blocker_age=7200, reason="relay",
             blocker_owner="bai0", extra_blockers=()):
        return [
            mkrow(5, owner="bai9", state="doing",
                  blocked_by=[6, *extra_blockers]),
            mkrow(6, owner=blocker_owner,
                  updated=NOW - blocker_age,
                  meta=f"bai0_reason={reason}" if reason else ""),
        ]

    def test_full_relay_gate_merged_single(self):
        fs = findings(self.rows(), {"bai9": NOW - 7200})
        relay = [f for f in fs if f.get("relay_pending")]
        self.assertEqual(len(relay), 1)
        self.assertIn("owner 戳过期、行 gate 中",
                      relay[0]["waiting_on"])
        self.assertEqual(
            [f for f in cats(fs, "owner_silent")
             if not f.get("relay_pending")], [])
        wake, _ = patrol.decide({"findings": fs, "disclosures": {}})
        self.assertFalse(wake)

    def test_relay_gate_without_blocker_idle(self):
        # blocker 刚更新（blocker_idle 未达阈）：owner_silent
        # relay 项保留单列，不丢信息
        fs = findings(self.rows(blocker_age=600),
                      {"bai9": NOW - 7200})
        relay = [f for f in fs if f.get("relay_pending")]
        self.assertEqual(len(relay), 1)
        self.assertEqual(relay[0]["category"], "owner_silent")
        self.assertEqual(relay[0]["blocker_id"], 6)

    def test_mixed_blocker_reported(self):
        rows = self.rows(extra_blockers=[7]) + [
            mkrow(7, owner="bai2", updated=NOW - 7200)]
        fs = findings(rows, {"bai9": NOW - 7200, "bai2": NOW})
        silent = cats(fs, "owner_silent")
        self.assertEqual(len(silent), 1)
        self.assertFalse(silent[0].get("relay_pending"))

    def test_over_window_restores(self):
        fs = findings(self.rows(blocker_age=25 * 3600),
                      {"bai9": NOW - 7200})
        silent = cats(fs, "owner_silent")
        self.assertEqual(len(silent), 1)
        self.assertFalse(silent[0].get("relay_pending"))
        idle = cats(fs, "blocker_idle")
        self.assertFalse(idle[0]["relay_pending"])

    def test_unlocked_or_reassigned_restores(self):
        # blocker 已 done 解锁
        rows = self.rows()
        rows[1]["state"] = "done"
        fs = findings(rows, {"bai9": NOW - 7200})
        silent = cats(fs, "owner_silent")
        self.assertEqual(len(silent), 1)
        self.assertFalse(silent[0].get("relay_pending"))
        # blocker 改派非 bai0 / bai0_reason 非用户面
        for kw in ({"blocker_owner": "bai2"},
                   {"reason": "self-channel"}):
            fs = findings(self.rows(**kw), {"bai9": NOW - 7200})
            silent = cats(fs, "owner_silent")
            self.assertEqual(len(silent), 1, kw)
            self.assertFalse(silent[0].get("relay_pending"), kw)

    def test_owner_other_row_still_reported(self):
        rows = self.rows() + [
            mkrow(8, owner="bai9", state="doing")]
        fs = findings(rows, {"bai9": NOW - 7200})
        silent = cats(fs, "owner_silent")
        self.assertEqual([f["row_id"] for f in silent], [8])
        self.assertFalse(silent[0].get("relay_pending"))


class StampCapabilitySlugsTest(unittest.TestCase):
    def test_parse_stamp_and_slugs(self):
        st = teamlib.parse_stamp(
            f"{NOW}\ncapability_slugs: {SLUG},other-cap\n")
        self.assertEqual(st["capability_slugs"],
                         f"{SLUG},other-cap")
        self.assertEqual(st["raw"]["capability_slugs"],
                         f"{SLUG},other-cap")
        self.assertEqual(
            boardactivity.parse_capability_slugs(
                f" {SLUG} ,Bad_Slug,{SLUG},"),
            (SLUG,))

    def test_doorbell_preserve_normalize_clear(self):
        prev = teamlib.parse_stamp(
            f"{NOW - 900}\ncapability_slugs: {SLUG}\n")
        report = {"used_pct": 9, "quota_rem": "unknown",
                  "reset_at": "unknown"}
        content = doorbell.heartbeat_content(NOW, report, {}, prev)
        self.assertIn(f"capability_slugs: {SLUG}\n", content)
        content = doorbell.heartbeat_content(
            NOW, report,
            {"capability_slugs": f"Bad_Slug,{SLUG}"}, prev)
        self.assertIn(f"capability_slugs: {SLUG}\n", content)
        self.assertNotIn("Bad_Slug", content)
        content = doorbell.heartbeat_content(
            NOW, report, {"capability_slugs": ""}, prev)
        self.assertNotIn("capability_slugs", content)


if __name__ == "__main__":
    unittest.main()
