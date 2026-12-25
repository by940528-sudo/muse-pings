#!/usr/bin/env python3
"""pool 队列容量聚合夹具（板行 10070 裁定 A、板行 10093）。

2026-12-25 20:14 JST 板面形态：stuck 54 项中 pool 49 项
（stale_unblocked 39＝work 15＋行级归因 check 24、
blocker_idle 9 下游、progress_stalled 5 具名、
closed_issue_open_rows 1）复跑只产生一条聚合队列义务且
逐项清单不丢；同指纹两轮不新增巡查/归因行，新增/恶化/
超 24h/产能恢复再报，真卡死各类仍逐项报，等待功能标记
扫描仍红（ops#979 防复活）。
用法：python3 clerk/tests/pool_queue_test.py [-v]"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "gates"))

import mech_gates  # noqa: E402
import patrol  # noqa: E402
import poolqueue  # noqa: E402
import teamgraph  # noqa: E402
import teamlib  # noqa: E402

NOW = 1798199640  # 2026-12-25 20:14 JST 形态时刻


def mkrow(rid, owner="pool", state="ready", kind="work", ref=None,
          updated=NOW - 7200, blocked_by=(), meta="", src="",
          title=None, holder="", lease_until=0):
    return {"id": rid, "owner": owner, "state": state,
            "blocked_by": list(blocked_by), "lease_until": lease_until,
            "gen": 1, "ref": ref or f"ops#{1000 + rid}",
            "title": title or f"行 {rid}", "updated": updated,
            "kind": kind, "src": src, "due": 0, "holder": holder,
            "meta": meta, "branch": "", "next": "", "wo": ""}


def stamps(assignable=2, over=4, now=NOW):
    """成员戳：assignable 人额度 ok、over 人额度 over，戳新鲜。"""
    epochs, meta = {}, {}
    for i in range(1, assignable + over + 1):
        name = f"bai{i}"
        epochs[name] = now
        meta[name] = {"used_pct": "10" if i <= assignable else "90",
                      "reset_at": str(now + 6 * 86400)}
    return epochs, meta


def board_2014():
    """20:14 形态：work 15＋归因 check 24＋下游 9＋具名停滞 5。"""
    rows = [mkrow(100 + i) for i in range(15)]
    rows += [mkrow(200 + i, kind="check",
                   src=f"patrol-stale-row:{100 + i % 15}",
                   title=f"[行级久未动归因] 板行 #{100 + i % 15}")
             for i in range(24)]
    rows += [mkrow(300 + i, blocked_by=[100 + i]) for i in range(9)]
    rows += [mkrow(400 + i, owner=f"bai{5 + i % 2}", state="doing",
                   lease_until=NOW + 3600,
                   meta=teamlib.fmt_meta(
                       {"dispatched": str(NOW - 7200),
                        "progress": f"/tmp/progress/{400 + i}.json",
                        "progress_at": str(NOW - 7200)}))
             for i in range(5)]
    return rows


def stuck(rows, now=NOW, assignable=2, over=4, **kw):
    epochs, meta = stamps(assignable, over, now)
    findings, disc = teamgraph.stuck_findings(
        teamgraph.build_index(rows), rows, rows, epochs, now,
        stamp_meta=meta, **kw)
    return {"count": len(findings), "findings": findings,
            "disclosures": disc}


def write_board(board_dir, rows):
    os.makedirs(board_dir, exist_ok=True)
    for r in rows:
        with open(os.path.join(board_dir, f"{r['id']}.tsv"),
                  "w", encoding="utf-8") as fh:
            fh.write(teamlib.dump_row(r))


class AggregateShapeTest(unittest.TestCase):
    def test_2014_shape_one_obligation_items_kept(self):
        payload = stuck(board_2014())
        queue = payload["disclosures"]["pool_queue"]
        self.assertTrue(queue["constrained"])
        self.assertEqual(queue["pool_ready_depth"], 39)
        self.assertEqual(queue["assignable_count"], 2)
        self.assertEqual(queue["over_count"], 4)
        agg = [f for f in payload["findings"]
               if f.get("queue_aggregated")]
        # stale 39（原行 15＋归因行 24）＋blocker_idle 下游 9
        self.assertEqual(len(agg), 48)
        self.assertEqual(queue["aggregated_count"], 48)
        # 逐项清单不丢：findings 总数不因聚合减少
        cats = {}
        for f in payload["findings"]:
            cats[f["category"]] = cats.get(f["category"], 0) + 1
        self.assertEqual(cats["stale_unblocked"], 39)
        self.assertEqual(cats["blocker_idle"], 9)
        self.assertEqual(cats["progress_stalled"], 5)
        # 具名真卡死不聚合
        self.assertFalse(any(f.get("queue_aggregated") for f in
                             payload["findings"]
                             if f["category"] == "progress_stalled"))
        # 聚合项不进聚合巡查行重复唤醒
        self.assertFalse(patrol.aggregate_wake(
            {"findings": agg, "disclosures": {}}))
        wake, reasons = patrol.decide(payload)
        self.assertTrue(wake)
        self.assertTrue(any("合并一条聚合义务" in r
                            for r in reasons))

    def test_capacity_ample_no_aggregate(self):
        # 产能充足仍长期未认领：逐行照报、不聚合
        payload = stuck(board_2014(), assignable=20, over=0)
        queue = payload["disclosures"]["pool_queue"]
        self.assertFalse(queue["constrained"])
        self.assertEqual(queue["aggregated_count"], 0)
        self.assertFalse(any(f.get("queue_aggregated")
                             for f in payload["findings"]))

    def test_capacity_unknown_no_aggregate(self):
        rows = board_2014()
        findings, disc = teamgraph.stuck_findings(
            teamgraph.build_index(rows), rows, rows, {}, NOW)
        self.assertFalse(disc["pool_queue"]["known"])
        self.assertFalse(any(f.get("queue_aggregated")
                             for f in findings))

    def test_true_stuck_pool_rows_not_aggregated(self):
        rows = board_2014()
        rows.append(mkrow(500, ref="损坏ref"))            # ref 损坏
        rows.append(mkrow(501, meta=teamlib.fmt_meta(
            {"excluded": "bai1,bai2,bai3,bai4,bai5,bai6"})))
        rows.append(mkrow(502, holder="bai1"))           # 呈现异常
        rows.append(mkrow(503, meta=teamlib.fmt_meta(
            {"personal_owner": "bai1"})))                # 个人绑定
        payload = stuck(rows)
        agg_ids = {f["row_id"] for f in payload["findings"]
                   if f.get("queue_aggregated")}
        for rid in (500, 501, 502, 503):
            self.assertNotIn(rid, agg_ids)
            self.assertIn(rid, {f["row_id"] for f in
                                payload["findings"]
                                if f["category"] == "stale_unblocked"})

    def test_named_and_bai0_blocker_idle_not_aggregated(self):
        rows = board_2014()
        rows.append(mkrow(600, owner="bai1", state="doing",
                          lease_until=NOW + 3600))
        rows.append(mkrow(601, blocked_by=[600]))
        rows.append(mkrow(602, owner="bai0"))
        rows.append(mkrow(603, blocked_by=[602]))
        payload = stuck(rows)
        idle = {f["row_id"]: f for f in payload["findings"]
                if f["category"] == "blocker_idle"}
        self.assertFalse(idle[601].get("queue_aggregated"))
        # bai0 blocker 沿 relay-pending：窗内单列不聚合不唤醒
        self.assertTrue(idle[603]["relay_pending"])
        self.assertFalse(idle[603].get("queue_aggregated"))


class PatrolAggregateRowTest(unittest.TestCase):
    def run_patrol(self, board_dir, payload, now=NOW):
        queue_act = poolqueue.apply_row(board_dir, [], payload, now, patrol._latest_verified_done)
        stale_acts = patrol.apply_finding_rows(
            board_dir, [], payload, now, "stale_unblocked")
        agg_act = patrol.apply_board(
            board_dir, [], patrol.aggregate_wake(payload),
            patrol.findings_hash(payload), now,
            inputs=patrol.findings_inputs(payload))
        return queue_act, stale_acts, agg_act

    def test_two_rounds_same_fingerprint_no_new_rows(self):
        with tempfile.TemporaryDirectory() as td:
            board = os.path.join(td, "board")
            write_board(board, board_2014())
            payload = stuck(board_2014())
            q1, s1, _a1 = self.run_patrol(board, payload)
            self.assertEqual(q1["action"], "added")
            # 不逐行派生归因行：stale 落行动作只有存量收尾
            self.assertFalse(any(a["action"] == "added"
                                 for a in s1))
            n1 = len(os.listdir(board))
            # 第二轮：分钟数/静默时长变化不改指纹
            payload2 = stuck(board_2014(), now=NOW + 3600)
            q2, s2, _a2 = self.run_patrol(board, payload2,
                                          now=NOW + 3600)
            self.assertEqual(q2["action"], "exists")
            self.assertFalse(any(a["action"] == "added"
                                 for a in s2))
            self.assertEqual(len(os.listdir(board)), n1)
            # 存量同根归因行（200-223）已由聚合承接收尾
            rows = {r["id"]: r for r in
                    teamlib.load_board_dir(board)}
            for rid in range(200, 224):
                self.assertEqual(rows[rid]["state"], "done")
                self.assertIn("pool_queue_aggregated",
                              rows[rid]["meta"])

    def test_resolved_target_stock_closed_under_aggregation(self):
        # 存量归因行形态：目标（999）在聚合落地前已终结，
        # key 永不进聚合集；产能受限聚合承接中应由聚合
        # 义务收尾，不无限挂 ready。终结须有证据：活板
        # done 或归档行 done；不在活板又不在归档集（异常
        # 删除／从未存在）保留待查信号、不关。
        def stock(meta_extra=None, **kw):
            meta = {"stale_owner": "pool",
                    "resolved_at": str(NOW - 3600)}
            meta.update(meta_extra or {})
            return mkrow(900, kind="check",
                         src="patrol-stale-row:999",
                         title="[行级久未动归因] 板行 #999",
                         meta=teamlib.fmt_meta(meta), **kw)
        archived = [mkrow(999, state="done")]
        cases = [
            # (存量行, payload 参数, 归档行, 活板附加行, 期望)
            (stock(), {}, archived, [], "done"),
            # 目标活板 done：同样有终结证据
            (stock(), {}, [], [mkrow(999, state="done")],
             "done"),
            # 目标不在活板且不在归档集：不关，保留待查
            (stock(), {}, [], [], "ready"),
            # 归档行非 done：终结证据不成立，不关
            (stock(), {}, [mkrow(999, state="ready")], [],
             "ready"),
            # 产能充足：逐行归因义务保留，只标注不关
            (stock(), {"assignable": 20, "over": 0}, archived,
             [], "ready"),
            # 已登记 gap：认领者办结，不抢
            (stock({"gap_category": "missing_state"}), {},
             archived, [], "ready"),
            # 检出时具名 owner：非容量排队形态，不借聚合销账
            (stock({"stale_owner": "bai3"}), {}, archived, [],
             "ready"),
            # doing 已被认领：不抢
            (stock(owner="bai1", state="doing",
                   lease_until=NOW + 3600), {}, archived, [],
             "doing"),
        ]
        for row900, kw, archive, extra, want in cases:
            with tempfile.TemporaryDirectory() as td:
                board = os.path.join(td, "board")
                rows = board_2014() + extra + [row900]
                write_board(board, rows)
                patrol.apply_finding_rows(
                    board, archive, stuck(rows, **kw), NOW,
                    "stale_unblocked")
                got = {r["id"]: r for r in
                       teamlib.load_board_dir(board)}[900]
                self.assertEqual(got["state"], want, (kw, got))
                if want == "done":
                    self.assertIn("pool_queue_aggregated",
                                  got["meta"])

    def test_rereport_new_item_and_over_24h(self):
        with tempfile.TemporaryDirectory() as td:
            board = os.path.join(td, "board")
            write_board(board, board_2014())
            payload = stuck(board_2014())
            q1, _s, _a = self.run_patrol(board, payload)
            # 核销聚合行（人工 done）
            rows = teamlib.load_board_dir(board)
            agg = next(r for r in rows if r["id"] == q1["row_id"])
            agg["state"] = "done"
            agg["updated"] = NOW + 60
            write_board(board, [agg])
            # 同指纹 24h 内不重落
            act = poolqueue.apply_row(board, [], payload, NOW + 3600, patrol._latest_verified_done)
            self.assertEqual(act["action"], "suppressed_fp")
            # 超 24h 同项仍在再报
            act = poolqueue.apply_row(board, [], payload, NOW + 60 + 86400, patrol._latest_verified_done)
            self.assertEqual(act["action"], "added")
            # 核销后再有新增行：指纹变化立即再报
            rows = teamlib.load_board_dir(board)
            agg2 = next(r for r in rows
                        if r["id"] == act["row_id"])
            agg2["state"] = "done"
            agg2["updated"] = NOW + 90000
            write_board(board, [agg2])
            grown = board_2014() + [mkrow(700)]
            act = poolqueue.apply_row(
                board, [], stuck(grown, now=NOW + 90100),
                NOW + 90100, patrol._latest_verified_done)
            self.assertEqual(act["action"], "added")

    def test_capacity_recovered_per_row_resumes(self):
        with tempfile.TemporaryDirectory() as td:
            board = os.path.join(td, "board")
            write_board(board, board_2014())
            q1, _s, _a = self.run_patrol(board, stuck(board_2014()))
            self.assertEqual(q1["action"], "added")
            # 产能恢复后仍未认领：聚合行收尾、逐行归因恢复
            payload = stuck(board_2014(), assignable=20, over=0)
            act = poolqueue.apply_row(board, [], payload, NOW + 3600, patrol._latest_verified_done)
            self.assertEqual(act["action"], "closed")
            acts = patrol.apply_finding_rows(
                board, [], payload, NOW + 3600, "stale_unblocked")
            self.assertTrue(any(a["action"] == "added"
                                for a in acts))

    def test_inbox_keeps_items_and_queue_section(self):
        payload = stuck(board_2014())
        wake, reasons = patrol.decide(payload)
        inbox, files = patrol.build_inbox(payload, wake, reasons,
                                          NOW)
        md = files["inbox/patrol.md"]
        self.assertIn("pool 队列容量聚合（一条聚合义务）", md)
        self.assertIn("板行 100", md)   # 逐项清单保留
        self.assertIn("板行 300", md)   # blocker_idle 下游保留
        self.assertEqual(inbox["count"], payload["count"])


class ResolvedStockExitTest(unittest.TestCase):
    """存量归因行出口（板行 9899）：聚合归因已登记是历史
    承接事实，产能恢复后仍可收尾；未登记/旧轮次 gap
    不借销。"""

    def stock(self):
        return mkrow(9899, kind="check",
                     src="patrol-stale-row:9816",
                     meta="stale_owner=pool;detected_at=%d" % NOW,
                     title="[行级久未动归因] 板行 #9816")

    def payload(self, constrained=False, aggregated=0):
        return {"disclosures": {"pool_queue": {
            "constrained": constrained,
            "aggregated_count": aggregated}}}

    def agg(self, gap_at=None, state="done"):
        meta = "pool_queue=1"
        if gap_at is not None:
            meta += (";gap_category=missing_state"
                     ";gap_at=%d" % gap_at)
        return mkrow(9900, kind="check", state=state,
                     src=teamlib.POOL_QUEUE_SRC, meta=meta,
                     title="[pool 队列聚合归因]")

    def closeable(self, payload, rows, archive=()):
        return poolqueue.resolved_stock_closeable(
            payload, self.stock(), "9816",
            {r["id"]: r for r in rows},
            {r["id"]: r for r in archive})

    def test_discharged_aggregate_closes_after_recovery(self):
        target = mkrow(9816, owner="bai12", state="done")
        # 产能已恢复（本轮不受限），聚合行已登记 gap 且
        # gap_at 不早于存量行检出：出口成立（活板/归档同）
        self.assertTrue(self.closeable(
            self.payload(), [target, self.agg(NOW + 3600)]))
        self.assertTrue(self.closeable(
            self.payload(), [], [target, self.agg(NOW)]))

    def test_undischarged_or_stale_gap_keeps_row(self):
        target = mkrow(9816, owner="bai12", state="done")
        # 聚合行未登记 gap（仅产能恢复自动收尾）：不承接
        self.assertFalse(self.closeable(
            self.payload(), [target, self.agg()]))
        # 旧轮次 gap 早于本行检出：不销新一轮存量行
        self.assertFalse(self.closeable(
            self.payload(), [target, self.agg(NOW - 3600)]))
        # 无聚合行、产能充足：逐行归因义务保留
        self.assertFalse(self.closeable(
            self.payload(), [target]))
        # 目标未终结：即使聚合已承接也不关
        live = mkrow(9816, owner="bai12", state="doing")
        self.assertFalse(self.closeable(
            self.payload(), [live, self.agg(NOW + 3600)]))
        # 本轮受限聚合路径不回归
        self.assertTrue(self.closeable(
            self.payload(constrained=True, aggregated=3),
            [target]))


class CarriedStockDispatchTest(unittest.TestCase):
    """已被聚合承接的存量归因行派发面（板行 9991）：
    聚合 gap 已登记＋目标终结后 next/claim 共用派生不再
    派发；未登记/目标未终结/已登记 gap 的存量行不藏。"""

    def stock(self, **kw):
        base = dict(kind="check", src="patrol-stale-row:9819",
                    meta="stale_owner=pool;detected_at=%d" % NOW,
                    title="[行级久未动归因] 板行 #9819")
        base.update(kw)
        return mkrow(9991, **base)

    def agg(self, gap_at=None):
        meta = "pool_queue=1"
        if gap_at is not None:
            meta += (";gap_category=missing_state"
                     ";gap_at=%d" % gap_at)
        return mkrow(10204, kind="check", state="done",
                     src=teamlib.POOL_QUEUE_SRC, meta=meta,
                     title="[pool 队列聚合归因]")

    def test_carried_after_gap_registered(self):
        target = mkrow(9819, owner="bai16", state="done")
        rows = [self.stock(), self.agg(NOW + 3600)]
        # 目标在归档集（9991 形态）与活板 done 同判
        self.assertEqual(
            poolqueue.carried_stock_carriers(rows, [target]),
            {9991: 10204})
        self.assertEqual(
            poolqueue.carried_stock_carriers(
                rows + [target], []),
            {9991: 10204})

    def test_not_carried_keeps_dispatch(self):
        target = mkrow(9819, owner="bai16", state="done")
        # 聚合未登记 gap：归因未实际承接，不藏行
        self.assertEqual(poolqueue.carried_stock_carriers(
            [self.stock(), self.agg()], [target]), {})
        # 旧轮次 gap 早于检出：不销新行
        self.assertEqual(poolqueue.carried_stock_carriers(
            [self.stock(), self.agg(NOW - 3600)], [target]), {})
        # 目标未终结：逐行归因保留
        live = mkrow(9819, owner="bai16", state="doing")
        self.assertEqual(poolqueue.carried_stock_carriers(
            [self.stock(), self.agg(NOW + 3600), live], []), {})
        # 本行已登记 gap：patrol 不自动收尾，不藏行防永生
        noted = self.stock(
            meta="stale_owner=pool;detected_at=%d;"
                 "gap_category=missing_derivation" % NOW)
        self.assertEqual(poolqueue.carried_stock_carriers(
            [noted, self.agg(NOW + 3600)], [target]), {})
        # 具名静默（stale_owner 非 pool）：不借聚合销账
        named = self.stock(
            meta="stale_owner=bai9;detected_at=%d" % NOW)
        self.assertEqual(poolqueue.carried_stock_carriers(
            [named, self.agg(NOW + 3600)], [target]), {})


class NoWaitScanTest(unittest.TestCase):
    def test_wait_feature_scan_still_red(self):
        self.assertEqual(mech_gates.check_no_wait_feature(ROOT), [])
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "x.py"), "w") as fh:
                fh.write("def " + "expected_" + "wait(row):\n"
                         "    return None\n")
            self.assertTrue(mech_gates.check_no_wait_feature(td))


if __name__ == "__main__":
    unittest.main()
