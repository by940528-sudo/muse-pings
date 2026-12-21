#!/usr/bin/env python3
"""文员机械化三件测试（板行 1187：ops#211 之 2.5 轻单抽查哈希、
ops#212 之 3.1 状态块板况刷新、3.5 复盘计数校验）。

用法：python3 clerk/tests/mech_test.py [-v]
"""
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import bookkeep  # noqa: E402
import reconciler as clerk_mod  # noqa: E402
import mech  # noqa: E402
import gh  # noqa: E402

NOW = mech.LIGHT_T0 + 3600
AFTER_T0 = "2026-12-12T11:00:00Z"  # 20:00 JST，LIGHT_T0 后
BEFORE_T0 = "2026-12-12T09:00:00Z"  # 18:00 JST，LIGHT_T0 前


def row(id, owner="bai8", state="doing", ref="ops#203"):
    return {"id": id, "owner": owner, "state": state, "blocked_by": [],
            "lease_until": 0, "gen": 1, "ref": ref, "title": "[活]",
            "updated": NOW, "kind": "task", "src": "", "due": 0,
            "holder": "", "meta": ""}


class LightSampleTest(unittest.TestCase):
    def test_hash_mod3_deterministic(self):
        for n in (203, 211, 212, 300):
            expect = int(hashlib.sha256(
                f"muse-ops#{n}".encode()).hexdigest(), 16) % 3 == 0
            self.assertEqual(mech.light_sampled("muse-ops", n), expect)
        self.assertTrue(mech.light_sampled("muse-ops", 203))
        self.assertFalse(mech.light_sampled("muse-ops", 211))

    def test_delivery_marker(self):
        self.assertTrue(mech.is_light_delivery("[bai8] 轻单交件：证据见上"))
        self.assertFalse(mech.is_light_delivery("> 轻单交件（引用模板）"))
        self.assertFalse(mech.is_light_delivery(
            "[clerk] 轻单抽查判定：未抽中，可自关"))
        self.assertFalse(mech.is_light_delivery("普通交件评论"))

    def _ev(self, number, comments):
        return {"xrepo": {"muse-ops": {
            "open_issues": [{"number": number, "title": "轻单", "body": ""}],
            "issue_comments": {str(number): comments}}},
            "archived_srcs": []}

    def test_sampled_posts_verdict_and_pool_row(self):
        ev = self._ev(203, [{"id": 1, "body": "[bai8] 轻单交件",
                             "created_at": AFTER_T0}])
        actions = clerk_mod.reconcile_light_sample_scan(
            ev, [row(1), row(2, owner="bai1", state="ready")], NOW, {})
        kinds = [a["kind"] for a in actions]
        self.assertEqual(kinds, ["light-sample-verdict", "light-sample-row"])
        self.assertIn("抽中", actions[0]["comment"]["body"])
        self.assertEqual(actions[1]["row"]["src"],
                         "light-sample-check:muse-ops#203")
        self.assertEqual(actions[1]["row"]["owner"], "pool")
        self.assertIn("exclude=bai8", actions[1]["row"]["meta"])

    def test_unsampled_verdict_only(self):
        ev = self._ev(211, [{"id": 1, "body": "[bai8] 轻单交件",
                             "created_at": AFTER_T0}])
        actions = clerk_mod.reconcile_light_sample_scan(ev, [row(1)], NOW, {})
        self.assertEqual([a["kind"] for a in actions],
                         ["light-sample-verdict"])
        self.assertIn("未抽中", actions[0]["comment"]["body"])

    def test_idempotent_and_t0(self):
        judged = self._ev(203, [
            {"id": 1, "body": "[bai8] 轻单交件", "created_at": AFTER_T0},
            {"id": 2, "body": "判定\n\n<!-- clerk:light-sample:muse-ops#203 -->",
             "created_at": AFTER_T0}])
        # 判定评论已发不重发；抽中落行缺失时下轮只补行（部分失败自愈）
        acts = clerk_mod.reconcile_light_sample_scan(judged, [row(1)], NOW, {})
        self.assertEqual([a["kind"] for a in acts], ["light-sample-row"])
        old = self._ev(203, [{"id": 1, "body": "[bai8] 轻单交件",
                              "created_at": BEFORE_T0}])
        self.assertEqual(clerk_mod.reconcile_light_sample_scan(
            old, [row(1)], NOW, {}), [])


class StatusBlockSituationTest(unittest.TestCase):
    def test_refresh_situation_preserve_narrative(self):
        body = "> 交件待审 ｜ 板行 100\n\n正文\n"
        out = bookkeep.splice_status_block(body, [1187], None,
                                           rows=[row(1187)])
        self.assertIn("> 交件待审〔板况：bai8 doing〕 ｜ 板行 1187", out)
        # 幂等：同板况重拼返回 None
        self.assertIsNone(bookkeep.splice_status_block(
            out, [1187], None, rows=[row(1187)]))
        # 板况变了只换机械段，不叠加、不动人工叙事
        out2 = bookkeep.splice_status_block(
            out, [1187], None, rows=[row(1187, owner="bai6", state="ready")])
        self.assertIn("> 交件待审〔板况：bai6 ready〕 ｜ 板行 1187", out2)
        self.assertEqual(out2.count("板况"), 1)

    def test_insert_missing_block_with_situation(self):
        out = bookkeep.splice_status_block("正文\n", [1187], None,
                                           rows=[row(1187)])
        self.assertTrue(out.startswith("> 板况：bai8 doing ｜ 板行 1187"))

    def test_inserted_block_idempotent_and_refreshes(self):
        out = bookkeep.splice_status_block("正文\n", [1187], None,
                                           rows=[row(1187)])
        self.assertIsNone(bookkeep.splice_status_block(
            out, [1187], None, rows=[row(1187)]))
        out2 = bookkeep.splice_status_block(
            out, [1187], None, rows=[row(1187, owner="bai6", state="ready")])
        self.assertIn("> 板况：bai6 ready ｜ 板行 1187", out2)
        self.assertEqual(out2.count("板况"), 1)
        out3 = bookkeep.splice_status_block(
            out2, [1187], None, rows=[row(1187, state="done")])
        self.assertIn("> 板况：已 done ｜ 板行 1187", out3)
        self.assertEqual(out3.count("板况"), 1)

    def test_situation_shows_wait_progress_next(self):
        # 预期等待/进度/next 只落板行不回写单据时页面静默
        r = row(5020, owner="bai12")
        r["meta"] = ("expected_wait_until=1797847500;"
                     "progress_stage=第三步门控观察;progress_done=4;"
                     "progress_total=5;holder=secret")
        r["next"] = "等观察期满后实施第三步"
        out = bookkeep.splice_status_block("正文\n", [5020], None,
                                           rows=[r])
        self.assertIn("bai12 doing（预期等待至 12-21 19:05 JST；"
                      "进度 第三步门控观察 4/5）"
                      "·下一步：等观察期满后实施第三步", out)
        self.assertIsNone(bookkeep.splice_status_block(
            out, [5020], None, rows=[r]))
        r2 = dict(r, next="观察期满，实施第三步")
        out2 = bookkeep.splice_status_block(out, [5020], None, rows=[r2])
        self.assertIn("·下一步：观察期满，实施第三步", out2)
        self.assertEqual(out2.count("板况"), 1)
        # planner 快照只带呈现所需 meta 子集，不带整段 meta
        act = clerk_mod.status_block_action("muse-ops", 685, "正文\n", [r])
        snap = act["patch_body"]["rows"][0]
        self.assertIn("expected_wait_until=1797847500", snap["meta"])
        self.assertNotIn("holder", snap["meta"])
        self.assertEqual(snap["next"], "等观察期满后实施第三步")
        self.assertEqual(snap["blocked_by"], [])
        r3 = dict(r, blocked_by=[6068])
        out3 = bookkeep.splice_status_block("正文\n", [5020], None,
                                            rows=[r3])
        self.assertIn("bai12 doing·等#6068（预期等待至 12-21 19:05 JST；"
                      "进度 第三步门控观察 4/5）"
                      "·下一步：等观察期满后实施第三步", out3)
        # 坏值 fail-closed：超大 epoch 不崩溃、不呈现；非数字进度不拼入
        r_bad = row(5021, owner="bai12")
        r_bad["meta"] = ("expected_wait_until=99999999999999999;"
                         "progress_stage=观察;progress_done=1〕evil;"
                         "progress_total=x")
        out_bad = bookkeep.splice_status_block(
            "正文\n", [5021], None, rows=[r_bad])
        self.assertIn("bai12 doing（进度 观察）", out_bad)
        self.assertNotIn("evil", out_bad)
        self.assertNotIn("预期等待至", out_bad)

    def test_situation_shows_blocked_by_and_next(self):
        # ops#799 复盘（板行 6134）：blocked 的 pool ready 与可认领行
        # 单面须可区分，doing 的下一步须回写；且幂等不叠加。
        r = row(6071, owner="pool", state="ready")
        r["blocked_by"] = [6068]
        out = bookkeep.splice_status_block("正文\n", [6071], None, rows=[r])
        self.assertIn("> 板况：pool ready·等#6068 ｜ 板行 6071", out)
        r2 = row(6071, owner="bai13", state="doing")
        r2["next"] = "等审查6131+decide6132裁定后合入"
        out2 = bookkeep.splice_status_block(out, [6071], None, rows=[r2])
        self.assertIn("bai13 doing·下一步：等审查6131+decide6132裁定后合入",
                      out2)
        self.assertEqual(out2.count("板况"), 1)
        self.assertIsNone(bookkeep.splice_status_block(
            out2, [6071], None, rows=[r2]))

    def test_no_rows_keeps_old_behavior(self):
        body = "> 交件待审 ｜ 板行 1187\n\n正文\n"
        self.assertIsNone(bookkeep.splice_status_block(body, [1187], None))


class RecapReportTest(unittest.TestCase):
    def _item(self, n, body):
        return {"number": n, "body": body, "closed_at": AFTER_T0}

    def test_parse_and_clean_report(self):
        items = [
            self._item(10, "归口：停跳复盘｜计数增量：+1｜证据指针：run-1｜计数至：5\n正文"),
            self._item(11, "归口：停跳复盘｜计数增量：+1｜证据指针：run-2｜计数至：6"),
            self._item(12, "普通单正文，无结构化行"),
        ]
        rep = mech.recap_report(items)
        self.assertEqual(rep["checked"], 2)
        self.assertEqual(rep["anomalies"], [])
        self.assertEqual(rep["totals"], {"停跳复盘": 2})

    def test_anomalies(self):
        items = [
            self._item(10, "归口：停跳复盘｜计数增量：+1｜证据指针：run-1｜计数至：5"),
            self._item(11, "归口：停跳复盘｜计数增量：+2｜证据指针：run-1｜计数至：9"),
            self._item(12, "计数增量：0｜证据指针："),
        ]
        rep = mech.recap_report(items)
        self.assertEqual(rep["checked"], 3)
        by_num = {a["number"]: "；".join(a["problems"])
                  for a in rep["anomalies"]}
        self.assertIn("重复", by_num[11])
        self.assertIn("算术不符", by_num[11])  # 5+2 != 9
        self.assertIn("归口为空", by_num[12])
        self.assertIn("非正整数", by_num[12])
        self.assertIn("证据指针为空", by_num[12])

    def test_chain_sorted_by_closed_at_not_number(self):
        a = self._item(11, "归口：停跳复盘｜计数增量：+1｜证据指针：run-1｜计数至：5")
        b = self._item(10, "归口：停跳复盘｜计数增量：+1｜证据指针：run-2｜计数至：6")
        a["closed_at"] = "2026-12-12T10:00:00Z"
        b["closed_at"] = "2026-12-12T11:00:00Z"
        rep = mech.recap_report([b, a])
        self.assertEqual(rep["anomalies"], [])

    def test_bad_increment_does_not_cascade(self):
        items = [
            self._item(10, "归口：停跳复盘｜计数增量：+1｜证据指针：run-1｜计数至：5"),
            self._item(11, "归口：停跳复盘｜计数增量：x｜证据指针：run-2｜计数至：6"),
            self._item(12, "归口：停跳复盘｜计数增量：+1｜证据指针：run-3｜计数至：7"),
        ]
        rep = mech.recap_report(items)
        self.assertEqual([a["number"] for a in rep["anomalies"]], [11])

    def test_missing_declared_advances_anchor(self):
        # 中间单缺可选计数至：锚点以 prev＋增量推定推进，下一单不误报
        items = [
            self._item(10, "归口：停跳复盘｜计数增量：+1｜证据指针：run-1｜计数至：5"),
            self._item(11, "归口：停跳复盘｜计数增量：+2｜证据指针：run-2"),
            self._item(12, "归口：停跳复盘｜计数增量：+1｜证据指针：run-3"),
            self._item(13, "归口：停跳复盘｜计数增量：+1｜证据指针：run-4｜计数至：9"),
        ]
        rep = mech.recap_report(items)
        self.assertEqual(rep["anomalies"], [])

    def test_bad_declared_advances_anchor(self):
        # 中间单计数至非整数/非正整数：只报该单，锚点推定推进不级联
        for bad in ("六", "0", "-3"):
            items = [
                self._item(10, "归口：停跳复盘｜计数增量：+1｜证据指针：run-1｜计数至：5"),
                self._item(11, f"归口：停跳复盘｜计数增量：+1｜证据指针：run-2｜计数至：{bad}"),
                self._item(12, "归口：停跳复盘｜计数增量：+1｜证据指针：run-3｜计数至：7"),
            ]
            rep = mech.recap_report(items)
            self.assertEqual([a["number"] for a in rep["anomalies"]], [11],
                             bad)
            self.assertIn("计数至非正整数", rep["anomalies"][0]["problems"][0])

    def test_inferred_anchor_still_catches_real_mismatch(self):
        # 推定锚点仍承重：缺声明后下一单声明真写错照样报（EXP-0011）
        items = [
            self._item(10, "归口：停跳复盘｜计数增量：+1｜证据指针：run-1｜计数至：5"),
            self._item(11, "归口：停跳复盘｜计数增量：+1｜证据指针：run-2"),
            self._item(12, "归口：停跳复盘｜计数增量：+1｜证据指针：run-3｜计数至：9"),
        ]
        rep = mech.recap_report(items)
        self.assertEqual([a["number"] for a in rep["anomalies"]], [12])
        self.assertIn("前计数至（推定） 6", rep["anomalies"][0]["problems"][0])

    def test_broken_chain_reanchors_without_cascade(self):
        # 增量与计数至都不可信：断链失效旧锚点，下一声明重锚不查旧算术，
        # 重锚后链式校验恢复（再下一单真写错仍报）
        items = [
            self._item(10, "归口：停跳复盘｜计数增量：+1｜证据指针：run-1｜计数至：5"),
            self._item(11, "归口：停跳复盘｜计数增量：x｜证据指针：run-2"),
            self._item(12, "归口：停跳复盘｜计数增量：+1｜证据指针：run-3｜计数至：7"),
            self._item(13, "归口：停跳复盘｜计数增量：+1｜证据指针：run-4｜计数至：9"),
        ]
        rep = mech.recap_report(items)
        self.assertEqual([a["number"] for a in rep["anomalies"]], [11, 13])

    def test_window_start_without_declared_reanchors(self):
        # 窗内首单无计数至（或写坏）：无锚点可推，下一声明重锚不误报
        for first in ("归口：停跳复盘｜计数增量：+1｜证据指针：run-1",
                      "归口：停跳复盘｜计数增量：+1｜证据指针：run-1｜计数至：五"):
            items = [
                self._item(10, first),
                self._item(11, "归口：停跳复盘｜计数增量：+1｜证据指针：run-2｜计数至：7"),
                self._item(12, "归口：停跳复盘｜计数增量：+1｜证据指针：run-3｜计数至：8"),
            ]
            rep = mech.recap_report(items)
            self.assertNotIn(11, [a["number"] for a in rep["anomalies"]])
            self.assertNotIn(12, [a["number"] for a in rep["anomalies"]])

    def test_plan_recap_scan_report_and_rows(self):
        ev = {"xrepo": {"muse-ops": {"closed_issues": [
            self._item(10, "归口：停跳复盘｜计数增量：+1｜证据指针：run-1"),
            self._item(11, "归口：停跳复盘｜计数增量：x｜证据指针：run-2"),
        ]}}, "archived_srcs": []}
        actions = clerk_mod.reconcile_recap_scan(
            ev, [row(1), row(2, owner="bai1", state="ready")], NOW, {})
        self.assertEqual(actions[0]["kind"], "noop")
        self.assertIn("校验 2 单，异常 1 单", actions[0]["text"])
        self.assertEqual([a["kind"] for a in actions[1:]],
                         ["recap-check-row"])
        self.assertEqual(actions[1]["row"]["src"], "recap-check:muse-ops#11")
        # 已落行（src 在板）不重复建，报告仍出
        existing = row(3)
        existing["src"] = "recap-check:muse-ops#11"
        actions2 = clerk_mod.reconcile_recap_scan(ev, [existing], NOW, {})
        self.assertEqual([a["kind"] for a in actions2], ["noop"])


class ClosedIssuesSnapshotTest(unittest.TestCase):
    def test_closed_issues_from_same_list(self):
        def fake_api(method, repo_full, path):
            if "state=open" in path:
                return 200, []
            if "state=closed" in path:
                return 200, [
                    {"number": 10, "title": "复盘", "body": "归口：x",
                     "closed_at": AFTER_T0},
                    {"number": 11, "title": "PR", "body": "",
                     "pull_request": {"merged_at": AFTER_T0}},
                ]
            return 200, []
        snap = gh.XRepoSource(api=fake_api).build_snapshot(
            repos=("muse-ops",), now=NOW)
        closed = snap["muse-ops"]["closed_issues"]
        self.assertEqual([c["number"] for c in closed], [10])
        self.assertEqual(closed[0]["closed_at"], AFTER_T0)


if __name__ == "__main__":
    unittest.main()
