#!/usr/bin/env python3
"""teamgraph 纯函数单测（查询面第 1 步）：图索引、链指标四数、负载
分解、板侧 stuck 谓词。夹具含环、自环、归档行（有内容＋只有 id）、
自由文本门控、悬空门控、跨 gen 行、菱形依赖——口径见设计稿五节。
用法：python3 clerk/tests/teamgraph_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import teamgraph  # noqa: E402
import teamlib  # noqa: E402

NOW = 1796900000


def mkrow(rid, owner="bai1", state="ready", blocked_by=(), gen=1,
          kind="work", archived=False, **kw):
    r = {"id": rid, "owner": owner, "state": state,
         "blocked_by": list(blocked_by), "lease_until": 0, "gen": gen,
         "ref": "", "title": f"行{rid}", "updated": NOW - 100,
         "kind": kind, "src": "", "due": 0, "holder": "", "meta": ""}
    r.update(kw)
    if archived:
        r["archived"] = True
    return r


class ChainTest(unittest.TestCase):
    def test_linear_chain_four_numbers(self):
        # 1 <- 2 <- 3（3 等 2、2 等 1）；1 已 done、2 在办、3 ready
        rows = [mkrow(1, state="done"), mkrow(2, state="doing", blocked_by=[1]),
                mkrow(3, state="ready", blocked_by=[2])]
        idx = teamgraph.build_index(rows)
        m3 = teamgraph.chain_metrics(idx, 3)
        self.assertEqual(m3["fwd_depth"], 2)
        self.assertEqual(m3["fwd_total"], 2)
        self.assertEqual(m3["fwd_open"], 1)  # 只剩 2 未完（1 已 done）
        self.assertEqual(m3["back_total"], 0)
        m1 = teamgraph.chain_metrics(idx, 1)
        self.assertEqual(m1["back_depth"], 2)
        self.assertEqual(m1["back_total"], 2)
        self.assertEqual(m1["back_open"], 2)  # 2、3 都未完：一动解锁两行

    def test_depth_counts_done_nodes(self):
        # 深度只答链长：中间节点 done 也照计深度，未完数才剔除
        rows = [mkrow(1, state="done"), mkrow(2, state="done", blocked_by=[1]),
                mkrow(3, state="ready", blocked_by=[2])]
        m = teamgraph.chain_metrics(teamgraph.build_index(rows), 3)
        self.assertEqual(m["fwd_depth"], 2)
        self.assertEqual(m["fwd_open"], 0)

    def test_diamond(self):
        rows = [mkrow(1, state="done"),
                mkrow(2, blocked_by=[1]), mkrow(3, blocked_by=[1]),
                mkrow(4, blocked_by=[2, 3])]
        idx = teamgraph.build_index(rows)
        m = teamgraph.chain_metrics(idx, 4)
        self.assertEqual(m["fwd_depth"], 2)
        self.assertEqual(m["fwd_total"], 3)
        self.assertEqual(teamgraph.chain_metrics(idx, 1)["back_total"], 3)

    def test_cycle_flagged_and_terminates(self):
        rows = [mkrow(1, blocked_by=[2]), mkrow(2, blocked_by=[1]),
                mkrow(3, blocked_by=[2])]
        idx = teamgraph.build_index(rows)
        self.assertEqual(idx["cycles"], [[1, 2]])
        m = teamgraph.chain_metrics(idx, 3)
        self.assertFalse(m["in_cycle"])
        self.assertEqual(m["fwd_total"], 2)  # 祖先 {1, 2}，不含本人
        m1 = teamgraph.chain_metrics(idx, 1)
        self.assertTrue(m1["in_cycle"])
        self.assertEqual(m1["fwd_total"], 1)  # 环内只数对方

    def test_self_loop(self):
        idx = teamgraph.build_index([mkrow(1, blocked_by=[1])])
        self.assertEqual(idx["cycles"], [[1]])
        m = teamgraph.chain_metrics(idx, 1)
        self.assertTrue(m["in_cycle"])
        self.assertEqual(m["fwd_total"], 0)

    def test_archived_row_is_terminus(self):
        rows = [mkrow(1, state="done", archived=True),
                mkrow(2, blocked_by=[1])]
        idx = teamgraph.build_index(rows, archived_ids={1})
        m = teamgraph.chain_metrics(idx, 2)
        self.assertEqual(m["fwd_depth"], 1)
        self.assertEqual(m["fwd_open"], 0)

    def test_archived_id_without_row_is_virtual_done(self):
        idx = teamgraph.build_index([mkrow(2, blocked_by=[9])],
                                    archived_ids={9})
        m = teamgraph.chain_metrics(idx, 2)
        self.assertEqual(m["fwd_depth"], 1)
        self.assertEqual(m["fwd_total"], 1)
        self.assertEqual(m["fwd_open"], 0)
        self.assertEqual(m["dangling"], [])

    def test_dangling_not_counted_not_resolved(self):
        idx = teamgraph.build_index([mkrow(2, blocked_by=[77])])
        m = teamgraph.chain_metrics(idx, 2)
        self.assertEqual(m["fwd_depth"], 0)
        self.assertEqual(m["fwd_total"], 0)
        self.assertEqual(m["dangling"], [77])

    def test_free_text_gate_is_external_not_depth(self):
        rows = [mkrow(1, blocked_by=["bai0", 2]), mkrow(2, state="doing")]
        idx = teamgraph.build_index(rows)
        m = teamgraph.chain_metrics(idx, 1)
        self.assertEqual(m["ext_gates"], ["bai0"])
        self.assertEqual(m["fwd_depth"], 1)  # 只数行号边
        self.assertEqual(m["fwd_external"], 0)  # 本人门控不算祖先的
        rows2 = [mkrow(1, blocked_by=[2]), mkrow(2, blocked_by=["用户裁决"])]
        m2 = teamgraph.chain_metrics(teamgraph.build_index(rows2), 1)
        self.assertEqual(m2["fwd_external"], 1)

    def test_gen_does_not_affect_graph(self):
        # 跨 gen 行（多次转手）与 gen=1 同形：gen 不进口径
        rows = [mkrow(1, state="done", gen=5), mkrow(2, blocked_by=[1], gen=3)]
        m = teamgraph.chain_metrics(teamgraph.build_index(rows), 2)
        self.assertEqual((m["fwd_depth"], m["fwd_total"]), (1, 1))

    def test_missing_row_returns_none(self):
        idx = teamgraph.build_index([mkrow(1)])
        self.assertIsNone(teamgraph.chain_metrics(idx, 999))


def stamp(epoch, used=None, reset=None):
    raw = {}
    if used is not None:
        raw["used_pct"] = str(used)
    if reset is not None:
        raw["reset_at"] = reset
    return {"epoch": epoch, "used_pct": used, "reset_at": reset,
            "quota_rem": None, "team_ver": None, "brief_ver": None,
            "round_gap": None, "raw": raw}


class LoadTest(unittest.TestCase):
    def test_breakdown(self):
        rows = [mkrow(1, owner="bai8", state="doing", kind="work"),
                mkrow(2, owner="bai8", state="ready", kind="review"),
                mkrow(3, owner="bai8", state="ready", kind="work",
                      blocked_by=[1]),
                mkrow(4, owner="bai8", state="done"),
                mkrow(5, owner="bai8", state="ready", kind="ask",
                      due=NOW - 10),
                mkrow(6, owner="bai1", state="doing")]
        ages = {1: NOW - 3600, 6: NOW - 60}
        from datetime import datetime, timedelta
        reset = (datetime.fromtimestamp(NOW, teamlib.JST)
                 + timedelta(days=1)).strftime("%Y-%m-%d %H:%M JST")
        b = teamgraph.load_breakdown(rows, "bai8",
                                     stamp(NOW - 60, 10, reset),
                                     NOW, ages)
        self.assertEqual(b["total"], 4)  # ready+doing（teamlib 口径）
        self.assertEqual(b["by_state"],
                         {"doing": 1, "ready_free": 2, "ready_gated": 1})
        self.assertEqual(b["by_kind"]["review"], 1)
        self.assertEqual(b["review_open"], 1)
        self.assertEqual(b["due_open"], 1)
        self.assertEqual(b["doing_age"], {"oldest": 3600, "median": 3600})
        self.assertTrue(b["age_known"])
        self.assertTrue(b["stamp_fresh"])
        self.assertEqual(b["quota"]["state"], "ok")

    def test_stamp_fresh_ttl_by_tier(self):
        # 戳 TTL=2×(间隔+15 分钟)：非 bai0 恒定 15 分钟档
        # 1 小时（用量超线亦不放宽），bai0 快/慢档 2/4.5 小时。
        # 戳龄 90 分钟：非 bai0 不新鲜、bai0 慢档仍新鲜。
        from datetime import datetime, timedelta
        reset = (datetime.fromtimestamp(NOW, teamlib.JST)
                 + timedelta(days=3.5)).strftime("%Y-%m-%d %H:%M JST")
        rows = [mkrow(1, owner="bai8", state="doing")]
        over = teamgraph.load_breakdown(rows, "bai8",
                                        stamp(NOW - 5400, 95, reset),
                                        NOW, None)
        self.assertEqual(over["quota"]["state"], "over")
        self.assertFalse(over["stamp_fresh"])  # 恒定档 TTL 1 小时
        under = teamgraph.load_breakdown(rows, "bai8",
                                         stamp(NOW - 5400, 10, reset),
                                         NOW, None)
        self.assertFalse(under["stamp_fresh"])
        bai0 = teamgraph.load_breakdown(
            [mkrow(1, owner="bai0", state="doing")], "bai0",
            stamp(NOW - 5400, 95, reset), NOW, None)
        self.assertTrue(bai0["stamp_fresh"])

    def test_age_unknown_when_no_version_time(self):
        rows = [mkrow(1, owner="bai8", state="doing")]
        b = teamgraph.load_breakdown(rows, "bai8", None, NOW, None)
        self.assertIsNone(b["doing_age"])
        self.assertFalse(b["age_known"])
        self.assertEqual(b["quota"]["state"], "no_stamp")
        self.assertFalse(b["stamp_fresh"])

    def test_newcomer_bai8_in_derived_roster(self):
        # 名单外新代号：带戳＋板行即被现算成员集自动包含（用户裁定）
        rows = [mkrow(1, owner="bai8", state="doing")]
        members = teamlib.derive_members(rows, {"bai8"})
        self.assertIn("bai8", members)
        b = teamgraph.load_breakdown(rows, "bai8", stamp(NOW), NOW,
                                     {1: NOW - 5})
        self.assertEqual(b["total"], 1)


class FindingsTest(unittest.TestCase):
    def test_lease_expired_and_dispatch_exempt(self):
        rows = [mkrow(1, owner="bai1", state="doing", lease_until=NOW - 5),
                mkrow(2, owner="bai1", state="doing", lease_until=NOW - 5,
                      meta=teamlib.fmt_meta({"dispatched": str(NOW - 60)}))]
        idx = teamgraph.build_index(rows)
        f = teamgraph.board_findings(idx, rows, {"bai1": NOW}, NOW)
        cats = {(x["row_id"], x["category"]) for x in f}
        self.assertIn((1, "lease_expired"), cats)
        self.assertNotIn((2, "lease_expired"), cats)  # 派单标记保护中

    def test_dispatch_stale(self):
        rows = [mkrow(1, owner="bai1", state="doing",
                      meta=teamlib.fmt_meta(
                          {"dispatched": str(NOW - 7 * 3600)}))]
        f = teamgraph.board_findings(teamgraph.build_index(rows), rows,
                                     {"bai1": NOW}, NOW)
        self.assertEqual([x["category"] for x in f], ["dispatch_stale"])

    def test_gated_doing_activity_clock_paused(self):
        # 门控等待裁定：blocked_by 未解的 doing 行
        # progress/dispatch/lease 三类施工检出全停；成员
        # 存活（owner_silent）与催 blocker（blocker_idle）
        # 不豁免——豁免的是施工钟，不是存活与等待对象催办。
        blocker = mkrow(10, owner="bai6", state="doing",
                        updated=NOW - 7200)
        gated = mkrow(20, owner="bai2", state="doing",
                      blocked_by=[10], lease_until=NOW - 7200,
                      updated=NOW - 7200,
                      meta=teamlib.fmt_meta(
                          {"dispatched": str(NOW - 7 * 3600),
                           "progress": "/tmp/progress/20.json",
                           "progress_at": str(NOW - 7200)}))
        rows = [blocker, gated]
        f = teamgraph.board_findings(
            teamgraph.build_index(rows), rows,
            {"bai2": NOW - 7200, "bai6": NOW}, NOW)
        cats20 = {x["category"] for x in f if x["row_id"] == 20}
        self.assertNotIn("progress_stalled", cats20)
        self.assertNotIn("dispatch_stale", cats20)
        self.assertNotIn("lease_expired", cats20)
        self.assertIn("owner_silent", cats20)
        self.assertIn("blocker_idle",
                      {x["category"] for x in f})
        blocker["state"] = "done"
        blocker["updated"] = NOW - 600
        f = teamgraph.board_findings(
            teamgraph.build_index(rows), rows,
            {"bai2": NOW, "bai6": NOW}, NOW)
        cats20 = {x["category"] for x in f if x["row_id"] == 20}
        self.assertNotIn("lease_expired", cats20)
        self.assertNotIn("progress_stalled", cats20)
        blocker["updated"] = NOW - 7200
        gated["meta"] = teamlib.fmt_meta(
            {"dispatched": str(NOW - 7200),
             "progress": "/tmp/progress/20.json",
             "progress_at": str(NOW - 7200)})
        f = teamgraph.board_findings(
            teamgraph.build_index(rows), rows,
            {"bai2": NOW, "bai6": NOW}, NOW)
        cats20 = {x["category"] for x in f if x["row_id"] == 20}
        self.assertIn("progress_stalled", cats20)

    def test_owner_silent(self):
        rows = [mkrow(1, owner="bai2", state="doing")]
        f = teamgraph.board_findings(teamgraph.build_index(rows), rows,
                                     {"bai2": NOW - 7200}, NOW)
        self.assertIn("owner_silent", [x["category"] for x in f])

    def test_ready_unclaimed_needs_version_age(self):
        rows = [mkrow(1, owner="pool", state="ready")]
        idx = teamgraph.build_index(rows)
        f0 = teamgraph.board_findings(idx, rows, {}, NOW, ages=None)
        self.assertEqual(f0, [])  # 无版本时间不判（不拿 updated 冒充）
        f1 = teamgraph.board_findings(idx, rows, {}, NOW,
                                      ages={1: NOW - 5 * 3600})
        self.assertEqual([x["category"] for x in f1], ["ready_unclaimed"])
        f2 = teamgraph.board_findings(idx, rows, {}, NOW,
                                      ages={1: NOW - 3600})
        self.assertEqual(f2, [])  # 4h 阈值内不报（2026-12-11 裁定）

    def test_blocker_idle(self):
        # ops#261 Phase 0（#811 型重放）：被卡等待与 blocker 静默
        # 双超 1h 才报；任一侧未超、blocker 已 done、环内互卡不报
        rows = [mkrow(10, owner="bai6", state="doing",
                      updated=NOW - 7200),
                mkrow(20, owner="bai2", blocked_by=[10],
                      updated=NOW - 7200),
                mkrow(11, owner="bai6", state="doing",
                      updated=NOW - 600),
                mkrow(21, owner="bai2", blocked_by=[11],
                      updated=NOW - 7200),
                mkrow(12, owner="bai6", state="doing",
                      updated=NOW - 7200),
                mkrow(22, owner="bai2", blocked_by=[12],
                      updated=NOW - 600),
                mkrow(13, owner="bai6", state="done",
                      updated=NOW - 7200),
                mkrow(23, owner="bai2", blocked_by=[13],
                      updated=NOW - 7200)]
        f = teamgraph.board_findings(teamgraph.build_index(rows), rows,
                                     {"bai6": NOW, "bai2": NOW}, NOW)
        idle = [x for x in f if x["category"] == "blocker_idle"]
        self.assertEqual(len(idle), 1)
        self.assertEqual(idle[0]["row_id"], 20)
        self.assertEqual(idle[0]["owner"], "bai6")  # 责任人＝blocker owner
        self.assertIn("#20（owner bai2）等 #10（owner bai6", idle[0]["waiting_on"])
        self.assertIn("静默 120 分钟", idle[0]["waiting_on"])
        self.assertEqual(idle[0]["since"], NOW - 7200)
        # 环内互卡只报 cycle，不叠 blocker_idle
        cyc = [mkrow(1, blocked_by=[2], updated=NOW - 7200),
               mkrow(2, blocked_by=[1], updated=NOW - 7200)]
        f2 = teamgraph.board_findings(teamgraph.build_index(cyc), cyc,
                                      {}, NOW)
        cats = [x["category"] for x in f2]
        self.assertIn("cycle", cats)
        self.assertNotIn("blocker_idle", cats)

    def test_dangling_and_cycle_findings(self):
        rows = [mkrow(1, blocked_by=[2]), mkrow(2, blocked_by=[1]),
                mkrow(3, blocked_by=[77])]
        f = teamgraph.board_findings(teamgraph.build_index(rows), rows,
                                     {}, NOW)
        cats = [x["category"] for x in f]
        self.assertIn("cycle", cats)
        self.assertIn("dangling_block", cats)
        for x in f:  # EXP-0007 四件套齐
            self.assertTrue(x["waiting_on"])
            self.assertTrue(x["action"])


class ExpectedWaitingTest(unittest.TestCase):
    """等待期已删（ops#526 板行 3707）：存量残留不抑制报警；
    dangling 跳 done、blocker_idle 同根去重照旧。"""

    def nb(self, ts):
        return teamlib.fmt_meta({"not_before": str(ts)})

    def phase_rows(self, nb_ts):
        # 1786 形态根 + 1480 形态根行 + 下游链，全部静默超阈
        return [mkrow(1786, owner="pool", state="ready",
                      updated=NOW - 90 * 60, meta=self.nb(nb_ts)),
                mkrow(1480, owner="pool", state="ready",
                      blocked_by=[1786], updated=NOW - 5 * 3600),
                mkrow(1482, owner="pool", state="ready",
                      blocked_by=[1480], updated=NOW - 5 * 3600)]

    def test_wait_residue_does_not_suppress_chain(self):
        rows = self.phase_rows(NOW + 86400)
        idx = teamgraph.build_index(rows)
        f = teamgraph.board_findings(
            idx, rows, {}, NOW,
            ages={1786: NOW - 5 * 3600, 1480: NOW - 5 * 3600})
        cats = {(x["row_id"], x["category"]) for x in f}
        self.assertIn((1786, "ready_unclaimed"), cats)
        self.assertIn((1480, "blocker_idle"), cats)

    def test_dangling_skips_done_anchor_1548(self):
        rows = [mkrow(1548, owner="bai7", state="done",
                      blocked_by=[1546]),
                mkrow(9, owner="bai7", state="ready",
                      blocked_by=[1546])]
        f = teamgraph.board_findings(teamgraph.build_index(rows), rows,
                                     {}, NOW)
        dangling = [x["row_id"] for x in f
                    if x["category"] == "dangling_block"]
        self.assertEqual(dangling, [9])

    def test_blocker_idle_dedup_to_root(self):
        rows = [mkrow(10, owner="bai6", state="doing",
                      updated=NOW - 7200),
                mkrow(20, owner="bai2", blocked_by=[10],
                      updated=NOW - 7200),
                mkrow(30, owner="bai2", blocked_by=[20],
                      updated=NOW - 7200)]
        f = teamgraph.board_findings(teamgraph.build_index(rows), rows,
                                     {"bai6": NOW, "bai2": NOW}, NOW)
        idle = [x for x in f if x["category"] == "blocker_idle"]
        self.assertEqual(len(idle), 1)
        self.assertEqual(idle[0]["row_id"], 20)
        self.assertEqual(idle[0]["affected_row_ids"], [20, 30])

    def test_blocker_idle_bai0_relay_pending_and_24h_restore(self):
        # 板行 9681 裁定/9684：blocker owner=bai0 静默未超 24h
        # finding 保留标 relay_pending；非 bai0 照报不标；bai0
        # blocker 静默超 24h 恢复（relay_pending=False）。
        def idle_of(blocker_owner, blocker_age):
            rows = [mkrow(10, owner=blocker_owner, state="ready",
                          updated=NOW - blocker_age),
                    mkrow(20, owner="bai2", blocked_by=[10],
                          updated=NOW - 7200)]
            f = teamgraph.board_findings(
                teamgraph.build_index(rows), rows,
                {"bai2": NOW, blocker_owner: NOW}, NOW)
            return [x for x in f if x["category"] == "blocker_idle"]
        bai0 = idle_of("bai0", 7200)
        self.assertEqual(len(bai0), 1)  # 不删检出
        self.assertTrue(bai0[0]["relay_pending"])
        self.assertEqual(
            (bai0[0]["blocker_id"], bai0[0]["blocker_owner"]),
            (10, "bai0"))
        self.assertIn("relay-pending", bai0[0]["action"])
        other = idle_of("bai6", 7200)
        self.assertEqual(len(other), 1)
        self.assertFalse(other[0]["relay_pending"])
        self.assertEqual(other[0]["blocker_owner"], "bai6")
        self.assertTrue(idle_of("bai0", 24 * 3600)[0]["relay_pending"])
        overdue = idle_of("bai0", 24 * 3600 + 60)
        self.assertEqual(len(overdue), 1)
        self.assertFalse(overdue[0]["relay_pending"])


class BroadcastTest(unittest.TestCase):
    """广播行无预期等待窗（by940528-sudo/muse-ops#526 板行 3780，
    裁定评论 7770904485）：pool ready 广播行落行后下一轮即报
    ready_unclaimed，不等 24h 也不等普通池行 4h 线；
    锚点板行 1755/1824/1837/3596 形态。"""

    def rows(self, age_h=6):
        return [
            mkrow(1755, owner="pool", state="ready",
                  title="[全队] 同步 SOUL，勿认领",
                  updated=NOW - age_h * 3600),
            mkrow(1824, owner="pool", state="ready",
                  title="[全队] 核定时任务，勿认领",
                  updated=NOW - 4 * 3600),
            mkrow(1837, owner="pool", state="ready",
                  title="[通知] 全队核定时任务",
                  updated=NOW - 4 * 3600),
            mkrow(2001, owner="pool", state="ready",
                  title="普通池行标题无前缀",
                  meta=teamlib.fmt_meta({"broadcast": "1"}),
                  updated=NOW - 5 * 3600),
            mkrow(2002, owner="pool", state="ready",
                  title="普通 pool ready 行",
                  updated=NOW - 6 * 3600),
        ]

    def test_broadcast_reports_immediately(self):
        rows = self.rows()
        idx = teamgraph.build_index(rows)
        ages = {r["id"]: NOW - 6 * 3600 for r in rows}
        f = teamgraph.board_findings(idx, rows, {}, NOW, ages=ages)
        # 广播四行立即报 ready_unclaimed；普通行 updated 超 2h
        # 先触发 stale_unblocked（不与 ready_unclaimed 双报）
        self.assertEqual({(x["row_id"], x["category"]) for x in f},
                         {(1755, "ready_unclaimed"),
                          (1824, "ready_unclaimed"),
                          (1837, "ready_unclaimed"),
                          (2001, "ready_unclaimed"),
                          (2002, "stale_unblocked")})
        act = [x["action"] for x in f if x["row_id"] == 1755][0]
        self.assertIn("--close-broadcast", act)

    def test_fresh_broadcast_next_round_reports(self):
        # 判据：广播行落下后下一轮即见出声（updated 仅 1 分钟前，
        # 无版本龄也不等）
        rows = [mkrow(3596, owner="pool", state="ready",
                      title="[全队] 新广播，勿认领",
                      updated=NOW - 60)]
        idx = teamgraph.build_index(rows)
        f = teamgraph.board_findings(idx, rows, {}, NOW, ages=None)
        self.assertEqual([(x["row_id"], x["category"]) for x in f],
                         [(3596, "ready_unclaimed")])

    def test_broadcast_bad_updated_still_reports(self):
        # updated 缺失/0/未来/正常：无等待窗，一律照报不单列
        rows = [
            mkrow(2101, owner="pool", state="ready",
                  title="[全队] updated 缺失", updated=0),
            mkrow(2102, owner="pool", state="ready",
                  title="[通知] updated 在未来", updated=NOW + 3600),
            mkrow(2103, owner="pool", state="ready",
                  title="[全队] updated 正常", updated=NOW - 3600),
        ]
        idx = teamgraph.build_index(rows)
        f = teamgraph.board_findings(idx, rows, {}, NOW, ages=None)
        cats = {(x["row_id"], x["category"]) for x in f}
        self.assertEqual(cats, {(2101, "ready_unclaimed"),
                                (2102, "ready_unclaimed"),
                                (2103, "ready_unclaimed")})

    def test_broadcast_marker_and_prefix_only(self):
        self.assertTrue(teamlib.is_broadcast(
            {"title": "[全队] x", "meta": ""}))
        self.assertTrue(teamlib.is_broadcast(
            {"title": "[通知] x", "meta": ""}))
        self.assertTrue(teamlib.is_broadcast(
            {"title": "x", "meta": "broadcast=1"}))
        # 中段标记/普通行不算广播（普通池行走 4h 线，见下）
        self.assertFalse(teamlib.is_broadcast(
            {"title": "讨论 [全队] 写法", "meta": ""}))
        self.assertFalse(teamlib.is_broadcast(
            {"title": "[实施] 普通行", "meta": ""}))

    def test_normal_pool_row_4h_line_unchanged(self):
        # 不许动 ready 无人认领 4h 线：普通池行未满 4h 不报
        # ready_unclaimed（updated 新鲜避开 stale_unblocked）
        rows = [mkrow(2201, owner="pool", state="ready",
                      title="普通池行", updated=NOW - 60)]
        idx = teamgraph.build_index(rows)
        f = teamgraph.board_findings(
            idx, rows, {}, NOW, ages={2201: NOW - 3600})
        self.assertEqual(f, [])
        f = teamgraph.board_findings(
            idx, rows, {}, NOW, ages={2201: NOW - 5 * 3600})
        self.assertEqual([(x["row_id"], x["category"]) for x in f],
                         [(2201, "ready_unclaimed")])

    def test_broadcast_blocker_downstream_idle_reports(self):
        # 广播行作 blocker：无预期等待豁免，广播行本身
        # ready_unclaimed，下游 blocker_idle 照报（传递下游
        # 去重到直接下游一条）
        rows = [
            mkrow(2704, owner="pool", state="ready",
                  title="[全队] 同步模板，勿认领",
                  updated=NOW - 18 * 3600),
            mkrow(2705, owner="pool", state="ready",
                  blocked_by=[2704], updated=NOW - 18 * 3600),
            mkrow(2651, owner="pool", state="ready",
                  blocked_by=[2705], updated=NOW - 18 * 3600),
        ]
        idx = teamgraph.build_index(rows)
        f = teamgraph.board_findings(idx, rows, {}, NOW, ages=None)
        cats = {(x["row_id"], x["category"]) for x in f}
        self.assertIn((2704, "ready_unclaimed"), cats)
        idle = [x for x in f if x["category"] == "blocker_idle"]
        self.assertEqual([x["row_id"] for x in idle], [2705])

    def test_mixed_blockers_each_report(self):
        # 混合前置：广播 blocker 与普通静默 blocker 各报一条
        rows = [
            mkrow(2704, owner="pool", state="ready",
                  title="[全队] 同步模板，勿认领",
                  updated=NOW - 18 * 3600),
            mkrow(10, owner="bai6", state="doing",
                  updated=NOW - 7200),
            mkrow(20, owner="pool", state="ready",
                  blocked_by=[2704, 10], updated=NOW - 7200),
        ]
        f = teamgraph.board_findings(teamgraph.build_index(rows), rows,
                                     {"bai6": NOW}, NOW)
        idle = [x for x in f if x["category"] == "blocker_idle"]
        self.assertEqual(sorted(x["owner"] for x in idle),
                         ["bai6", "pool"])
        self.assertTrue(all(x["row_id"] == 20 for x in idle))


class PureWaitAndStaleTest(unittest.TestCase):
    """等待期已删（ops#526 板行 3707）：无 long_pure_wait 类、
    残留不单列不豁免；无阻塞 ready 超 2h 未动报
    stale_unblocked。"""

    def nb(self, ts, approved=""):
        d = {"not_before": str(ts)}
        if approved:
            d["not_before_approved"] = approved
        return teamlib.fmt_meta(d)

    def test_wait_residue_no_finding_no_expected(self):
        rows = [mkrow(1786, owner="pool", updated=NOW - 100,
                      meta=self.nb(NOW + 86400,
                                   "https://example/user-approval")),
                mkrow(1480, owner="pool", blocked_by=[1786],
                      updated=NOW - 7200)]
        idx = teamgraph.build_index(rows)
        f = teamgraph.board_findings(idx, rows, {}, NOW)
        self.assertNotIn("long_pure_wait",
                         [x["category"] for x in f])
        # 残留不豁免 stale_unblocked：无阻塞超 2h 照报
        rows = [mkrow(1, owner="bai3", updated=NOW - 2 * 3600 - 1,
                      meta=self.nb(NOW + 86400))]
        f = teamgraph.board_findings(
            teamgraph.build_index(rows), rows, {"bai3": NOW}, NOW)
        self.assertIn((1, "stale_unblocked"),
                      {(x["row_id"], x["category"]) for x in f})

    def test_stale_unblocked_named_and_pool_no_double(self):
        rows = [mkrow(1, owner="bai3", updated=NOW - 90 * 60 - 1),
                mkrow(2, owner="pool", updated=NOW - 6 * 3600),
                mkrow(3, owner="bai3", updated=NOW - 90 * 60),
                mkrow(4, owner="bai3", blocked_by=[1],
                      updated=NOW - 6 * 3600),
                mkrow(5, owner="pool", title="[全队] 同步",
                      updated=NOW - 6 * 3600),
                mkrow(6, owner="bai3", state="doing",
                      updated=NOW - 6 * 3600, lease_until=NOW + 3600)]
        f = teamgraph.board_findings(teamgraph.build_index(rows),
                                     rows, {"bai3": NOW}, NOW,
                                     ages={2: NOW - 6 * 3600})
        stale = {x["row_id"] for x in f
                 if x["category"] == "stale_unblocked"}
        self.assertEqual(stale, {1, 2})  # 恰好 1.5h/有前置/doing 不报；广播走 ready_unclaimed 不双报
        # pool 行只报 stale 一条，不与 ready_unclaimed 双报
        self.assertEqual([x["category"] for x in f if x["row_id"] == 2],
                         ["stale_unblocked"])
        act = [x["action"] for x in f
               if x["category"] == "stale_unblocked"][0]
        self.assertIn("归因＋修工具", act)


class AttributionSelfTriggerTest(unittest.TestCase):
    """归因行自指（ops#803 回路自指）：归因行自己久未更新
    同样被 stale_unblocked 命中，深度封顶一层防套娃；其余
    巡查机制行仍不自触发。"""

    def test_attribution_row_stale_self_triggers_once(self):
        rows = [
            mkrow(1, owner="pool", kind="check",
                  src="patrol-stale-entity:ops#900",
                  ref="ops#900", updated=NOW - 2 * 3600),
            mkrow(2, owner="pool", kind="check",
                  src="patrol-stale-row:1", ref="ops#900",
                  updated=NOW - 2 * 3600,
                  meta=teamlib.fmt_meta(
                      {"attribution_depth": "1"})),
            mkrow(3, owner="pool", kind="check", src="patrol-stuck",
                  ref="ops#286", updated=NOW - 2 * 3600),
        ]
        f = teamgraph.board_findings(
            teamgraph.build_index(rows), rows, {}, NOW)
        stale = {x["row_id"]: x for x in f
                 if x["category"] == "stale_unblocked"}
        self.assertEqual(set(stale), {1})
        self.assertEqual(stale[1]["attribution_row"], 1)
        self.assertIn("归因＋修工具", stale[1]["action"])



class SilenceChainCoverTest(unittest.TestCase):
    """静默链覆盖：指名 owner 已在静默链处置中（活问行/
    升级行）时 stale_unblocked 不叠归因行，静默行本身不
    自触发；问行超阈未升级（链断裂）/链终结/作废行照报；
    升级行 idle 脱离口为 ready_unclaimed；pool 行不受影响。"""

    def findings(self, rows, ages=None):
        return teamgraph.board_findings(
            teamgraph.build_index(rows), rows, {}, NOW, ages=ages)

    def stale_ids(self, rows):
        return {x["row_id"] for x in self.findings(rows)
                if x["category"] == "stale_unblocked"}

    def esc(self, updated, extra=None):
        meta = {"member": "bai7", "esc": "1", "exclude": "bai7"}
        meta.update(extra or {})
        return mkrow(3, owner="pool", kind="silence",
                     src="clerk-silence-esc-bai7",
                     updated=updated,
                     meta=teamlib.fmt_meta(meta))

    def work(self):
        return mkrow(1, owner="bai7", updated=NOW - 2 * 3600)

    def ask(self, updated, state="ready"):
        return mkrow(2, owner="bai7", kind="silence", state=state,
                     src="clerk-silence-bai7", updated=updated,
                     meta=teamlib.fmt_meta({"member": "bai7"}))

    def test_live_ask_covers_named_row(self):
        # 实证形态：问行活行（42 分钟）期间指名行 idle 超阈
        self.assertEqual(
            self.stale_ids([self.work(), self.ask(NOW - 42 * 60)]),
            set())

    def test_live_escalation_covers_named_row(self):
        self.assertEqual(
            self.stale_ids(
                [self.work(), self.esc(NOW - 10 * 60)]), set())

    def test_silence_row_itself_no_self_trigger(self):
        self.assertEqual(
            self.stale_ids([self.ask(NOW - 3 * 3600)]), set())

    def test_broken_chain_ask_too_old_reports(self):
        # 问行超 STALE_THRESHOLD_SEC 仍未升级＝链断裂，照报
        self.assertEqual(
            self.stale_ids([self.work(),
                            self.ask(NOW - 2 * 3600)]), {1})

    def test_chain_done_reports(self):
        self.assertEqual(
            self.stale_ids([self.work(),
                            self.ask(NOW - 42 * 60, state="done")]),
            {1})

    def test_cancelled_escalation_does_not_cover(self):
        # 作废升级行 state 未同步 done 也不得无限覆盖
        esc = self.esc(NOW - 10 * 60,
                       {"cancelled_by": "bai16"})
        self.assertEqual(
            self.stale_ids([self.work(), esc]), {1})

    def test_cancelled_ask_does_not_cover(self):
        ask = mkrow(2, owner="bai7", kind="silence",
                    src="clerk-silence-bai7",
                    updated=NOW - 42 * 60,
                    meta=teamlib.fmt_meta(
                        {"member": "bai7",
                         "cancelled_by": "bai16"}))
        self.assertEqual(
            self.stale_ids([self.work(), ask]), {1})

    def test_escalation_idle_ready_unclaimed_escape(self):
        # 升级行自身不报 stale_unblocked，脱离口是池面
        # ready_unclaimed 超 READY_UNCLAIMED_SEC 出声
        esc = self.esc(NOW - 5 * 3600)
        f = self.findings([self.work(), esc],
                          ages={3: NOW - 5 * 3600})
        self.assertEqual(
            {x["row_id"] for x in f
             if x["category"] == "stale_unblocked"}, set())
        self.assertEqual(
            {x["row_id"] for x in f
             if x["category"] == "ready_unclaimed"}, {3})

    def test_pool_row_not_covered(self):
        pool = mkrow(4, owner="pool", updated=NOW - 2 * 3600)
        self.assertEqual(
            self.stale_ids([pool, self.ask(NOW - 42 * 60)]), {4})


if __name__ == "__main__":
    unittest.main(verbosity=2)
