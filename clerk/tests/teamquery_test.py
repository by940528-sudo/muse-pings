#!/usr/bin/env python3
"""teamquery 用例层单测：show 结果 dict 与文本同源（EXP-0012）。
快照与版本由夹具注入，不碰网络与真实板。
用法：python3 clerk/tests/teamquery_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import teamgraph  # noqa: E402
import teamlib  # noqa: E402
import teamquery  # noqa: E402

NOW = 1796900000


def mkrow(rid, owner="bai1", state="ready", blocked_by=(), ref="", **kw):
    r = {"id": rid, "owner": owner, "state": state,
         "blocked_by": list(blocked_by), "lease_until": 0, "gen": 1,
         "ref": ref, "title": f"行{rid}", "updated": NOW - 100,
         "kind": "work", "src": "", "due": 0, "holder": "", "meta": ""}
    r.update(kw)
    return r


def snap_of(rows, arch=()):
    all_rows = list(rows) + list(arch)
    return {"rows": list(rows), "archived_rows": list(arch),
            "all_rows": all_rows, "stamps": {}, "stamp_epochs": {},
            "stamp_meta": {}, "archived_ids": {r["id"] for r in arch},
            "bad_files": [], "members": [],
            "is_review_row": lambda r: (r.get("kind") or "") == "review",
            "index": teamgraph.build_index(
                all_rows, {r["id"] for r in arch})}


class ShowTest(unittest.TestCase):
    def test_show_full(self):
        rows = [mkrow(1, state="done", ref="ops#9"),
                mkrow(2, state="doing", blocked_by=[1], ref="ops#9"),
                mkrow(3, state="ready", ref="ops#9")]
        snap = snap_of(rows)
        versions = [(NOW - 7200, mkrow(2, state="ready")),
                    (NOW - 3600, mkrow(2, state="doing"))]
        res = teamquery.show_result(snap, 2, NOW, versions=versions,
                                    with_chain=True)
        self.assertEqual(res["schema"], teamlib.QUERY_SCHEMA_VER)
        self.assertEqual(res["row"]["blocked"][0]["status"], "resolved")
        self.assertEqual(res["chain"]["fwd_depth"], 1)
        self.assertEqual(res["version_time"]["entered_at"], NOW - 3600)
        self.assertEqual([s["id"] for s in res["siblings"]], [1, 3])
        self.assertEqual([s["id"] for s in res["chain_rows"]["ancestors"]],
                         [1])
        text = "\n".join(teamquery.fmt_show(res))
        self.assertIn("前链深度 1", text)
        self.assertIn("同 ref 兄弟行", text)

    def test_show_missing_and_no_history(self):
        snap = snap_of([mkrow(1)])
        self.assertIsNone(teamquery.show_result(snap, 999, NOW))
        res = teamquery.show_result(snap, 1, NOW, versions=None)
        self.assertIsNone(res["history"])
        self.assertEqual(res["disclosures"]["history"], "unavailable")


class FindTest(unittest.TestCase):
    def setUp(self):
        self.rows = [mkrow(10, state="doing", ref="exp#16", kind="work"),
                     mkrow(11, state="ready", ref="exp#16", kind="review"),
                     mkrow(12, state="ready", ref="ops#116")]
        self.snap = snap_of(self.rows)

    def test_resolve_modes(self):
        p = teamquery.resolve_query(self.snap, "exp#16")
        self.assertEqual(p["mode"], "ref")
        self.assertEqual(sorted(p["row_ids"]), [10, 11])
        p = teamquery.resolve_query(
            self.snap, "https://github.com/by940528-sudo/muse-exp/pull/16")
        self.assertEqual(p["mode"], "url")
        self.assertEqual(p["refs"], ["exp#16"])
        p = teamquery.resolve_query(self.snap, "12")
        self.assertEqual(p["mode"], "row")
        p = teamquery.resolve_query(self.snap, "16")
        self.assertEqual(p["mode"], "number_refs")
        self.assertEqual(p["refs"], ["exp#16"])
        p = teamquery.resolve_query(self.snap, "行1")
        self.assertEqual(p["mode"], "keyword")
        self.assertTrue(p["row_ids"])

    def test_find_result_with_gh(self):
        gh = {"exp#16": {"status": {"state": "closed", "title": "考试层",
                                    "first_line": "", "head": "abc",
                                    "merged": True, "is_pr": True},
                         "verdicts": [{"action": "approve", "sha": "abc",
                                       "reason": "好"}]}}
        res = teamquery.find_result(self.snap, "exp#16", NOW, gh_by_ref=gh)
        e = res["entities"][0]
        self.assertTrue(e["has_verdict"])
        self.assertEqual(e["review_rows"], [11])
        text = "\n".join(teamquery.fmt_find(res))
        self.assertIn("审查结论（/verdict）：有", text)

    def test_find_gh_unknown_disclosed(self):
        res = teamquery.find_result(self.snap, "exp#16", NOW,
                                    gh_by_ref={"exp#16": {"status": None,
                                                          "verdicts": None}})
        self.assertEqual(res["disclosures"]["gh_unknown_refs"], 1)
        self.assertIn("gh unknown", "\n".join(teamquery.fmt_find(res)))


class ChainLoadStuckTest(unittest.TestCase):
    def test_chain_by_ref_picks_main_row(self):
        rows = [mkrow(1, state="done", ref="ops#9"),
                mkrow(2, state="ready", ref="ops#9", blocked_by=[1]),
                mkrow(3, state="doing", ref="ops#9")]
        res = teamquery.chain_result(snap_of(rows), "ops#9", NOW)
        self.assertEqual(res["row"]["id"], 2)  # 未 done 最小行号为主行
        self.assertEqual(res["chain"]["fwd_depth"], 1)
        self.assertIsNone(teamquery.chain_result(snap_of(rows), "ops#404",
                                                 NOW))

    def test_load_table_and_pool(self):
        rows = [mkrow(1, owner="bai8", state="doing"),
                mkrow(2, owner="pool", state="ready", kind="review"),
                mkrow(3, owner="pool", state="ready", kind="work")]
        snap = snap_of(rows)
        snap["members"] = ["bai8", "pool"]
        res = teamquery.load_result(snap, NOW, ages={1: NOW - 120})
        self.assertEqual(res["people"]["bai8"]["total"], 1)
        self.assertEqual(res["pool"]["review_open"], 1)
        self.assertEqual(res["pool"]["total"], 2)
        text = "\n".join(teamquery.fmt_load(res))
        self.assertIn("池待审单列", text)

    def test_fmt_load_member_numeric_order(self):
        # bai10/bai11 数值序：字典序会排到 bai2 前（PR 一审打回补测）
        snap = snap_of([])
        snap["members"] = ["bai11", "bai2", "bai10", "bai9", "pool"]
        res = teamquery.load_result(snap, NOW)
        names = [ln.split("：")[0] for ln in teamquery.fmt_load(res)[1:-1]]
        self.assertEqual(names, ["bai2", "bai9", "bai10", "bai11"])

    def test_stuck_merges_board_and_gh(self):
        rows = [mkrow(1, owner="bai1", state="doing",
                      lease_until=NOW - 5, ref="ops#9"),
                mkrow(2, owner="bai1", state="ready", ref="exp#7")]
        snap = snap_of(rows)
        snap["stamp_epochs"] = {"bai1": NOW}
        xrepo = {"muse-exp": {"open_prs": [{"number": 7, "title": "t",
                                            "body": ""}],
                              "merged_prs": [], "issue_bodies": {},
                              "issue_states": {}},
                 "muse-ops": {"error": "boom"}}
        gh = {"ops#9": {"state": "closed", "title": "", "first_line": "",
                        "head": "", "merged": True, "is_pr": True},
              "exp#7": {"state": "open", "title": "", "first_line": "",
                        "head": "", "merged": False, "is_pr": True}}
        res = teamquery.stuck_result(snap, NOW, ages={}, xrepo=xrepo,
                                     gh_by_ref=gh)
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("lease_expired", cats)
        # 板行 3053：open PR 无待审行类已删，derive review 义务替代
        self.assertNotIn("pr_no_review_row", cats)
        self.assertIn("board_gh_conflict", cats)  # ops#9 已合入行未 done
        self.assertEqual(res["disclosures"]["xrepo_error_repos"],
                         ["muse-ops"])
        text = "\n".join(teamquery.fmt_stuck(res))
        self.assertIn("只报告不处置", text)

    def test_stuck_blocker_idle_counted(self):
        # ops#261 Phase 0：blocker_idle 进 findings 与 count
        # （--strict 退出码按 count 判，新判据自动纳入）
        rows = [mkrow(10, owner="bai6", state="doing",
                      updated=NOW - 7200),
                mkrow(20, owner="bai2", blocked_by=[10],
                      updated=NOW - 7200)]
        snap = snap_of(rows)
        snap["stamp_epochs"] = {"bai6": NOW, "bai2": NOW}
        res = teamquery.stuck_result(snap, NOW, ages={}, xrepo={},
                                     gh_by_ref={})
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("blocker_idle", cats)
        self.assertEqual(res["count"], len(res["findings"]))
        self.assertGreaterEqual(res["count"], 1)
        text = "\n".join(teamquery.fmt_stuck(res))
        self.assertIn("blocker 静默卡人", text)

    def test_stuck_wait_residue_not_hidden(self):
        # 等待期已删（ops#526）：残留行照常报卡住、不进预期等待
        rows = [mkrow(1786, owner="pool", state="ready",
                      updated=NOW - 7200,
                      meta=teamlib.fmt_meta(
                          {"not_before": str(NOW + 86400)})),
                mkrow(1480, owner="pool", state="ready",
                      blocked_by=[1786], updated=NOW - 7200)]
        snap = snap_of(rows)
        snap["stamp_epochs"] = {}
        res = teamquery.stuck_result(
            snap, NOW, ages={1786: NOW - 5 * 3600}, xrepo={},
            gh_by_ref={})
        self.assertGreaterEqual(res["count"], 1)
        self.assertEqual(res["expected_waiting"], [])
        self.assertNotIn("long_pure_wait",
                         [f["category"] for f in res["findings"]])

    def test_stuck_broadcast_reports_immediately(self):
        # 广播行无预期等待窗（ops#526 板行 3780）：落行下一轮即
        # 报 ready_unclaimed，expected_waiting 恒空
        rows = [mkrow(1755, owner="pool", state="ready",
                      title="[全队] 同步，勿认领",
                      updated=NOW - 60),
                mkrow(2002, owner="pool", state="ready",
                      updated=NOW - 6 * 3600)]
        snap = snap_of(rows)
        snap["stamp_epochs"] = {}
        res = teamquery.stuck_result(
            snap, NOW,
            ages={1755: NOW - 60, 2002: NOW - 6 * 3600},
            xrepo={}, gh_by_ref={})
        cats = {(f["row_id"], f["category"]) for f in res["findings"]}
        self.assertIn((1755, "ready_unclaimed"), cats)
        self.assertEqual(res["expected_waiting"], [])
        text = "\n".join(teamquery.fmt_stuck(res))
        self.assertIn("广播行未关", text)
        self.assertIn("无预期等待窗", text)

    def test_row_view_note_columns(self):
        # ops#261 Phase 0：row_view 带 branch/next/wo，show 文本呈现
        rows = [mkrow(1, state="doing", branch="work/bai1/x",
                      next="等复审", wo="ops#261")]
        snap = snap_of(rows)
        res = teamquery.show_result(snap, 1, NOW, versions=None)
        self.assertEqual((res["row"]["branch"], res["row"]["next"],
                          res["row"]["wo"]),
                         ("work/bai1/x", "等复审", "ops#261"))
        text = "\n".join(teamquery.fmt_show(res))
        self.assertIn("分支 work/bai1/x", text)
        self.assertIn("工单 ops#261", text)

    def test_stuck_clean(self):
        snap = snap_of([mkrow(1, state="done")])
        snap["stamp_epochs"] = {}
        res = teamquery.stuck_result(snap, NOW, ages={}, xrepo={},
                                     gh_by_ref={})
        self.assertEqual(res["count"], 0)



class ZombieIssueTest(unittest.TestCase):
    """僵尸单（ops#379 板行 2365）：板行全 done 但 issue 仍 open。
    三例形态：公告单 kind 空/silence（ops#407）、自查单 kind
    空/check/ask（ops#382）——旧判据只认 work/review 永不触发；
    无板行单（ops#417）归 clerk ops#84 B，不在本类重复报。"""

    def _res(self, rows, open_issues, repo="muse-ops"):
        snap = snap_of(rows)
        snap["stamp_epochs"] = {}
        xrepo = {repo: {"open_prs": [], "open_issues": open_issues,
                        "merged_prs": [], "issue_bodies": {},
                        "issue_states": {}}}
        return teamquery.stuck_result(snap, NOW, ages={}, xrepo=xrepo,
                                      gh_by_ref={})

    def _zombies(self, res):
        return [f for f in res["findings"]
                if f["category"] == "zombie_issue"]

    def test_all_done_any_kind_reported_once_per_issue(self):
        rows = [mkrow(2151, state="done", ref="ops#407", kind="",
                      updated=NOW - 4 * 3600),
                mkrow(2153, state="done", ref="ops#407", kind="silence",
                      updated=NOW - 4 * 3600),
                mkrow(2160, state="done", ref="ops#407", kind="check",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows, [{"number": 407, "title": "【公告】改名",
                                "body": "", "created_at": ""}])
        z = self._zombies(res)
        self.assertEqual(len(z), 1)  # 一单一报，不逐行重复
        self.assertEqual(z[0]["ref"], "ops#407")
        self.assertEqual(z[0]["row_ids"], [2151, 2153, 2160])
        self.assertIn("核关闭条件", z[0]["action"])
        self.assertIn("僵尸单", "\n".join(teamquery.fmt_stuck(res)))

    def test_not_reported_within_grace_or_rows_open(self):
        rows = [mkrow(1, state="done", ref="ops#382", kind="ask",
                      updated=NOW - 3600)]  # 宽限 3h 内
        res = self._res(rows, [{"number": 382, "title": "自查",
                                "body": "", "created_at": ""}])
        self.assertEqual(self._zombies(res), [])
        rows.append(mkrow(2, state="ready", ref="ops#382", kind="",
                          updated=NOW - 9 * 3600))
        rows[0]["updated"] = NOW - 9 * 3600
        res = self._res(rows, [{"number": 382, "title": "自查",
                                "body": "", "created_at": ""}])
        self.assertEqual(self._zombies(res), [])  # 还有未 done 行

    def test_no_row_issue_not_reported_here(self):
        # ops#417 形态：无板行 open issue 归 clerk ops#84 B 检出，
        # stuck 不重复报（防双落行）。
        res = self._res([], [{"number": 417, "title": "team next 崩溃",
                              "body": "", "created_at": ""}])
        self.assertEqual(self._zombies(res), [])

    def test_archive_exempt_and_old_zombie_still_reported(self):
        rows = [mkrow(1, state="done", ref="ops#10", kind="",
                      updated=NOW - 90 * 86400),
                mkrow(2, state="done", ref="ops#11", kind="",
                      updated=NOW - 90 * 86400)]
        res = self._res(rows, [
            {"number": 10, "title": "【档案】长期记录", "body": "",
             "created_at": ""},
            {"number": 11, "title": "老僵尸", "body": "",
             "created_at": ""}])
        # 档案豁免；90 天老僵尸照报（旧 30d 窗外不可见已撤）
        self.assertEqual([f["ref"] for f in self._zombies(res)],
                         ["ops#11"])

    def test_archive_mention_not_exempt_cancelled_terminal(self):
        # ops#549 实例形态：标题顺带提及「档案」不是档案单，
        # 不豁免（旧子串口径把 ops#547 双通道整类压掉）；
        # cancelled 残留态（state 未同步 done）同列终结。
        rows = [mkrow(3934, state="done", ref="ops#547",
                      updated=NOW - 4 * 3600),
                mkrow(3935, state="ready", ref="ops#547",
                      updated=NOW - 4 * 3600,
                      meta=teamlib.fmt_meta(
                          {"cancelled_by": "bai1"}))]
        res = self._res(rows, [{
            "number": 547,
            "title": "[游戏] 测试工作台修法：读者带档案",
            "body": "", "created_at": "",
            "updated_at": "2020-01-01T00:00:00Z"}])
        z = self._zombies(res)
        self.assertEqual([f["ref"] for f in z], ["ops#547"])
        self.assertEqual(z[0]["entity_title"],
                         "[游戏] 测试工作台修法：读者带档案")
        # 去重：同单不再叠 stale_entity（ops#499 通道让位本类）
        self.assertEqual(
            [f for f in res["findings"]
             if f["category"] == "stale_entity"], [])

    def test_closeout_row_cooldown_after_manual_done(self):
        # 收尾行人工 done（判未齐已落行补齐）后冷却内不重报；
        # patrol 自动收尾（patrol_closed）不启动冷却。
        base = [mkrow(1, state="done", ref="ops#547",
                      updated=NOW - 9 * 3600)]
        issue = [{"number": 547, "title": "工作单", "body": "",
                  "created_at": ""}]
        check = mkrow(2, owner="pool", state="done", ref="ops#547",
                      kind="check", updated=NOW - 3600,
                      src="patrol-zombie-issue:ops#547",
                      meta=teamlib.fmt_meta(
                          {"zombie_issue": "1",
                           "detected_at": NOW - 7200}))
        self.assertEqual(
            self._zombies(self._res(base + [check], issue)), [])
        check["meta"] = teamlib.fmt_meta(
            {"zombie_issue": "1", "detected_at": NOW - 7200,
             "patrol_closed": "zombie_resolved"})
        self.assertEqual(
            len(self._zombies(self._res(base + [check], issue))), 1)

    def test_gh_by_ref_fallback_when_no_xrepo(self):
        rows = [mkrow(1, state="done", ref="ops#407", kind="",
                      updated=NOW - 4 * 3600)]
        snap = snap_of(rows)
        snap["stamp_epochs"] = {}
        gh = {"ops#407": {"state": "open", "title": "公告",
                           "first_line": "", "head": "",
                           "merged": False, "is_pr": False}}
        res = teamquery.stuck_result(snap, NOW, ages={}, xrepo=None,
                                     gh_by_ref=gh)
        self.assertEqual(len(self._zombies(res)), 1)




class StuckBudgetDisclosureTest(unittest.TestCase):
    """时延预算降级披露（ops#379 板行 3832）：unknown_segments
    恒 present，文本明示未读不当干净，本地段先行呈现。"""

    def test_unknown_segments_disclosed_not_clean(self):
        snap = snap_of([])
        res = teamquery.stuck_result(
            snap, NOW, ages={}, xrepo={}, gh_by_ref={},
            unknown_segments=["xrepo:muse-ops", "ref:ops#1"],
            budget_sec=55, elapsed_sec=55.04)
        d = res["disclosures"]
        self.assertEqual(d["unknown_segments"],
                         ["xrepo:muse-ops", "ref:ops#1"])
        self.assertEqual(d["budget_sec"], 55)
        self.assertEqual(d["elapsed_sec"], 55.0)
        text = "\n".join(teamquery.fmt_stuck(res))
        self.assertIn("unknown", text)
        self.assertNotIn("都干净", text)

    def test_all_kind_ref_budget_unknown_and_closed_read(self):
        # 首审必改 1：查询面全 kind（check/decide），预算耗尽
        # 时 ref 进 unknown_segments 且 gh_unknown 计数；未耗尽
        # 读到已关单时 closed_issue_open_rows 照常判读。
        rows = [mkrow(1, state="ready", ref="ops#310", kind="check"),
                mkrow(2, state="doing", ref="ops#310", kind="decide")]
        self.assertEqual(teamlib.stuck_gh_query_refs(rows),
                         ["ops#310"])
        snap = snap_of(rows)
        res = teamquery.stuck_result(
            snap, NOW, ages={}, xrepo={},
            gh_by_ref={"ops#310": None},
            unknown_segments=["local:ages", "ref:ops#310"],
            budget_sec=5, elapsed_sec=5.0)
        self.assertEqual(res["disclosures"]["unknown_segments"],
                         ["local:ages", "ref:ops#310"])
        self.assertEqual(res["disclosures"]["gh_unknown_refs"], 1)
        self.assertNotIn("closed_issue_open_rows",
                         [f["category"] for f in res["findings"]])
        res = teamquery.stuck_result(
            snap, NOW, ages={}, xrepo={},
            gh_by_ref={"ops#310": {"state": "closed", "title": "总单",
                                   "merged": False, "is_pr": False,
                                   "closed_at": ""}},
            unknown_segments=[], budget_sec=55, elapsed_sec=1.0)
        closed = [f for f in res["findings"]
                  if f["category"] == "closed_issue_open_rows"]
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["row_ids"], [1, 2])

    def test_no_unknown_empty_list_and_local_segment(self):
        snap = snap_of([])
        res = teamquery.stuck_result(snap, NOW, ages={})
        self.assertEqual(res["disclosures"]["unknown_segments"], [])
        local = "\n".join(teamquery.fmt_stuck(res, local_only=True))
        self.assertIn("本地板面段", local)
        self.assertIn("跨仓段进行中", local)


class ClosedIssueOpenRowsTest(unittest.TestCase):
    """反向僵尸（ops#537 板行 3830）：issue 已 closed 名下仍有
    open 实质行。实例形态 muse-ops#310 关单时 7 行还 open。"""

    def _res(self, rows, closed_issues=(), gh=None, arch=()):
        snap = snap_of(rows, arch=arch)
        snap["stamp_epochs"] = {}
        xrepo = {"muse-ops": {"open_prs": [], "open_issues": [],
                              "closed_issues": list(closed_issues),
                              "merged_prs": [], "issue_bodies": {},
                              "issue_states": {}}}
        return teamquery.stuck_result(snap, NOW, ages={}, xrepo=xrepo,
                                      gh_by_ref=gh or {})

    def _closed(self, res):
        return [f for f in res["findings"]
                if f["category"] == "closed_issue_open_rows"]

    def test_closed_issue_open_rows_any_kind_once_per_issue(self):
        rows = [mkrow(1497, state="ready", ref="ops#310", kind="",
                      updated=NOW - 9 * 3600),
                mkrow(1500, state="doing", ref="ops#310", kind="check",
                      updated=NOW - 100),
                mkrow(1501, state="done", ref="ops#310", kind="work"),
                # 巡查机制行与 cancelled 行不算实质行
                mkrow(1502, state="ready", ref="ops#310", kind="check",
                      src="patrol-closed-issue:ops#310"),
                mkrow(1503, state="ready", ref="ops#310", kind="work",
                      meta=teamlib.fmt_meta(
                          {"cancelled_by": "bai1"}))]
        res = self._res(rows, [{"number": 310, "title": "总单",
                                "closed_at": ""}])
        c = self._closed(res)
        self.assertEqual(len(c), 1)  # 一单一报，不逐行重复
        self.assertEqual(c[0]["ref"], "ops#310")
        self.assertEqual(c[0]["row_ids"], [1497, 1500])
        self.assertEqual(c[0]["owner"], "pool")
        self.assertIn("done/cancel", c[0]["action"])
        self.assertIn("回帖", c[0]["action"])
        self.assertIn("反向僵尸", "\n".join(teamquery.fmt_stuck(res)))
        # 去重：同行不再报 stale_unblocked（1497 已静默 9h）
        cats = {(f["row_id"], f["category"])
                for f in res["findings"]}
        self.assertNotIn((1497, "stale_unblocked"), cats)

    def test_gh_by_ref_old_closed_and_pr_not_counted(self):
        # 窗外老关单靠逐 ref 正证据；已关 PR 不是已关单
        rows = [mkrow(1, state="ready", ref="ops#99", kind="ask"),
                mkrow(2, state="ready", ref="ops#100", kind="review")]
        gh = {"ops#99": {"state": "closed", "title": "老单",
                         "merged": False, "is_pr": False,
                         "closed_at": ""},
              "ops#100": {"state": "closed", "title": "PR",
                          "merged": True, "is_pr": True,
                          "closed_at": ""}}
        res = self._res(rows, gh=gh)
        self.assertEqual([f["ref"] for f in self._closed(res)],
                         ["ops#99"])
        # work/review 行的 board_gh_conflict 不与反向僵尸双报
        conflicts = [f for f in res["findings"]
                     if f["category"] == "board_gh_conflict"]
        self.assertEqual([f["row_id"] for f in conflicts], [2])

    def test_gh_unknown_counts_all_kinds_query_surface(self):
        # 板行 3847 一审必改：gh_unknown 计数须与 cmd_stuck
        # 逐 ref 查询面同口径（ready/doing 实质行全 kind，
        # 排除巡查/cancelled），按 ref 去重；只数 work/review
        # 时 check/decide/ask 行的读失败披露为 0。
        rows = [mkrow(1, state="ready", ref="ops#310", kind="check"),
                mkrow(2, state="doing", ref="ops#310", kind="decide"),
                mkrow(3, state="ready", ref="ops#311", kind="ask"),
                mkrow(4, state="ready", ref="ops#312", kind="check",
                      src="patrol-closed-issue:ops#312"),
                mkrow(5, state="ready", ref="ops#313", kind="work",
                      meta=teamlib.fmt_meta(
                          {"cancelled_by": "bai1"})),
                mkrow(6, state="done", ref="ops#314", kind="work")]
        gh = {"ops#310": None, "ops#311": None, "ops#312": None,
              "ops#313": None, "ops#314": None}
        res = self._res(rows, gh=gh)
        self.assertEqual(res["disclosures"]["gh_unknown_refs"], 2)
        self.assertEqual(self._closed(res), [])

    def test_silence_rows_exempt_closed_ref(self):
        # ops#557 板行 4014：无活行成员静默问行/升级行 ref 回退
        # SILENCE_REF（ops#198 已关单），巡查不因该行落关单收尾
        # 行（否则收尾-再生循环）；借挂活行 ref、该单随后关闭
        # 同口径。xrepo 近窗与逐 ref 正证据两路都豁免。
        rows = [mkrow(4005, owner="bai2", state="ready",
                      ref="ops#198", kind="silence",
                      src="clerk-silence-bai2"),
                mkrow(4007, owner="pool", state="ready",
                      ref="ops#198", kind="silence",
                      src="clerk-silence-esc-bai12"),
                # kind 丢失、只剩 src 的机制行同样豁免
                mkrow(4008, owner="bai7", state="ready",
                      ref="ops#198", kind="",
                      src="clerk-silence-bai7")]
        res = self._res(rows, [{"number": 198, "title": "退避",
                                "closed_at": ""}])
        self.assertEqual(self._closed(res), [])
        gh = {"ops#198": {"state": "closed", "title": "退避",
                          "merged": False, "is_pr": False,
                          "closed_at": ""}}
        self.assertEqual(self._closed(self._res(rows, gh=gh)), [])
        # 查询面同口径：只有静默行的 ref 不进逐 ref 查询
        self.assertEqual(teamlib.stuck_gh_query_refs(rows), [])

    def test_silence_mixed_with_substantive_row(self):
        # 同单另有实质行时照常报反向僵尸，row_ids 只列实质行
        # （收尾者无权销他人静默行，不进收尾义务清单）；标题含
        # 「静默」的实质行不靠标题豁免。
        rows = [mkrow(1, state="ready", ref="ops#198",
                      kind="silence", src="clerk-silence-bai2"),
                mkrow(2, state="doing", ref="ops#198", kind="work",
                      title="静默阈值调整")]
        res = self._res(rows, [{"number": 198, "title": "退避",
                                "closed_at": ""}])
        c = self._closed(res)
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["row_ids"], [2])
        self.assertEqual(teamlib.stuck_gh_query_refs(rows),
                         ["ops#198"])

    def test_open_issue_and_all_done_not_reported(self):
        rows = [mkrow(1, state="ready", ref="ops#99", kind="work"),
                mkrow(2, state="done", ref="ops#98", kind="work")]
        res = self._res(rows, [{"number": 98, "title": "已收完",
                                "closed_at": ""}])
        self.assertEqual(self._closed(res), [])

    def test_cooldown_after_human_done_check_row(self):
        rows = [mkrow(1, state="ready", ref="ops#310", kind="work")]
        done_check = mkrow(
            9, owner="pool", state="done", ref="ops#310",
            kind="check", src="patrol-closed-issue:ops#310",
            updated=NOW - 600,
            meta=teamlib.fmt_meta(
                {"closed_issue": "1",
                 "detected_at": str(NOW - 3600)}))
        closed = [{"number": 310, "title": "总单", "closed_at": ""}]
        res = self._res(rows, closed, arch=[done_check])
        self.assertEqual(self._closed(res), [])  # 冷却窗内不重报
        # patrol 自动收尾不启动冷却：消解后复发照报
        auto = dict(done_check)
        auto["meta"] = teamlib.fmt_meta(
            {"closed_issue": "1", "detected_at": str(NOW - 3600),
             "patrol_closed": "closed_rows_resolved"})
        res = self._res(rows, closed, arch=[auto])
        self.assertEqual(len(self._closed(res)), 1)
        # 冷却窗满仍 open 再报（新一段）
        old = dict(done_check)
        old["updated"] = NOW - 4 * 3600
        old["meta"] = teamlib.fmt_meta(
            {"closed_issue": "1",
             "detected_at": str(NOW - 5 * 3600)})
        res = self._res(rows, closed, arch=[old])
        self.assertEqual(len(self._closed(res)), 1)


class StaleRowCooldownTest(unittest.TestCase):
    """stale_unblocked 自动落行配套（ops#537）：检查行人工
    done 后冷却、巡查机制行不自触发。"""

    def _res(self, rows, arch=()):
        snap = snap_of(rows, arch=arch)
        snap["stamp_epochs"] = {}
        return teamquery.stuck_result(snap, NOW, ages={}, xrepo={},
                                      gh_by_ref={})

    def test_stale_row_reported_with_ref(self):
        rows = [mkrow(7, state="ready", ref="ops#537", kind="work",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows)
        stale = [f for f in res["findings"]
                 if f["category"] == "stale_unblocked"]
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["ref"], "ops#537")

    def test_patrol_check_row_not_self_triggering(self):
        rows = [mkrow(8, owner="pool", state="ready", ref="ops#537",
                      kind="check", src="patrol-stale-row:7",
                      updated=NOW - 9 * 3600)]
        res = self._res(rows)
        self.assertNotIn("stale_unblocked",
                         [f["category"] for f in res["findings"]])

    def test_cooldown_after_human_done(self):
        rows = [mkrow(7, state="ready", ref="ops#537", kind="work",
                      updated=NOW - 9 * 3600)]
        done_check = mkrow(
            9, owner="pool", state="done", ref="ops#537",
            kind="check", src="patrol-stale-row:7",
            updated=NOW - 600,
            meta=teamlib.fmt_meta(
                {"stale_row": "1",
                 "detected_at": str(NOW - 3600)}))
        res = self._res(rows, arch=[done_check])
        self.assertNotIn("stale_unblocked",
                         [f["category"] for f in res["findings"]])
        # 行在检出后又动过又静默超窗：新一段照报（检查行
        # done 虽近，基准 updated 晚于检出时刻不冷却）
        rows[0]["updated"] = NOW - 4 * 3600
        done_check["meta"] = teamlib.fmt_meta(
            {"stale_row": "1",
             "detected_at": str(NOW - 8 * 3600)})
        res = self._res(rows, arch=[done_check])
        self.assertIn("stale_unblocked",
                      [f["category"] for f in res["findings"]])


class StaleEntityTest(unittest.TestCase):
    """单/PR 级久未更新（ops#499 板行 3417）：非阻塞 open 单/PR
    updated_at 超 3h 报 stale_entity，含无行单/doing/PR；与
    stale_unblocked/zombie_issue 去重，阻塞与预期等待抑制；
    等待期残留不抑制（ops#526）。"""

    def _iso(self, epoch):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(
            epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _res(self, rows, issues=(), prs=(), repo="muse-ops"):
        snap = snap_of(rows)
        # doing 行 owner 戳新鲜，免 owner_silent 干扰断言
        snap["stamp_epochs"] = {r["owner"]: NOW for r in rows}
        xrepo = {repo: {"open_prs": list(prs),
                        "open_issues": list(issues),
                        "merged_prs": [], "issue_bodies": {},
                        "issue_states": {}}}
        return teamquery.stuck_result(snap, NOW, ages={}, xrepo=xrepo,
                                      gh_by_ref={})

    def _stale(self, res):
        return [f for f in res["findings"]
                if f["category"] == "stale_entity"]

    def _issue(self, n, age_h, title="单"):
        return {"number": n, "title": title, "body": "",
                "created_at": self._iso(NOW - 86400),
                "updated_at": self._iso(NOW - int(age_h * 3600))}

    def test_no_row_issue_and_pr_reported_fresh_and_archive_not(self):
        res = self._res([], issues=[
            self._issue(499, 4), self._issue(500, 2),
            self._issue(501, 30, title="【档案】长期记录"),
            {"number": 502, "title": "无时刻", "body": "",
             "created_at": "", "updated_at": ""}],
            prs=[self._issue(465, 20, title="PR")])
        stale = self._stale(res)
        self.assertEqual([(f["ref"], f["entity_kind"]) for f in stale],
                         [("ops#465", "pr"), ("ops#499", "issue")])
        self.assertIn("工具问题", stale[0]["action"])
        self.assertEqual(
            res["disclosures"]["stale_entity_unknown_updated"], 1)
        self.assertIn("久未更新", "\n".join(teamquery.fmt_stuck(res)))

    def test_doing_reported_blocked_and_expected_waiting_suppressed(self):
        rows = [mkrow(1, state="doing", ref="ops#10",
                      lease_until=NOW + 3600),
                mkrow(2, state="ready", ref="ops#11", blocked_by=[3]),
                mkrow(3, state="doing", ref="ops#99",
                      lease_until=NOW + 3600),
                mkrow(4, state="ready", ref="ops#12",
                      meta=teamlib.fmt_meta(
                          {"not_before": NOW + 3600}))]
        res = self._res(rows, issues=[self._issue(10, 5),
                                      self._issue(11, 5),
                                      self._issue(12, 5)])
        # ops#12 只有等待期残留：不抑制，照报 stale_entity
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#10", "ops#12"])

    def test_dedup_stale_unblocked_zombie(self):
        # stale_unblocked：ready 行超 3h 未动，单也超 3h，只报行级
        rows = [mkrow(1, owner="pool", state="ready", ref="ops#20",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows, issues=[self._issue(20, 5)])
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("stale_unblocked", cats)
        self.assertEqual(self._stale(res), [])
        # zombie：行全 done 超宽限，只报 zombie；宽限内都不报
        rows = [mkrow(1, state="done", ref="ops#21",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows, issues=[self._issue(21, 9)])
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("zombie_issue", cats)
        self.assertEqual(self._stale(res), [])
        rows = [mkrow(1, state="done", ref="ops#21",
                      updated=NOW - 3600)]
        res = self._res(rows, issues=[self._issue(21, 9)])
        self.assertEqual(self._stale(res), [])
        # 等待期残留：无 long_pure_wait 类，stale_entity 照报
        rows = [mkrow(1, state="ready", ref="ops#22",
                      meta=teamlib.fmt_meta(
                          {"not_before": NOW + 5 * 3600}))]
        res = self._res(rows, issues=[self._issue(22, 5)])
        cats = [f["category"] for f in res["findings"]]
        self.assertNotIn("long_pure_wait", cats)
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#22"])

    def test_norow_row_and_cooldown_suppress_then_retrigger(self):
        rows = [mkrow(1, owner="pool", state="ready", ref="ops#30",
                      kind="check", src="ops-issue-norow-30",
                      updated=NOW - 600)]
        res = self._res(rows, issues=[self._issue(30, 5)])
        self.assertEqual(self._stale(res), [])
        # 检查行 done 后冷却 3h 内不重复触发，静默再满 3h 再报
        def check_row(detected):
            return mkrow(2, owner="pool", state="done", ref="ops#31",
                         kind="check",
                         src="patrol-stale-entity:ops#31",
                         updated=detected + 600,
                         meta=teamlib.fmt_meta(
                             {"stale_entity": "1",
                              "detected_at": detected}))
        res = self._res([check_row(NOW - 3600)],
                        issues=[self._issue(31, 5)])
        self.assertEqual(self._stale(res), [])
        res = self._res([check_row(NOW - 4 * 3600)],
                        issues=[self._issue(31, 8)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#31"])

    def test_blocked_substantive_with_live_check_row_suppressed(self):
        # 审查必改 1（pings#166）：非阻塞判定排除检查行本身，
        # 实质行全阻塞＋同 ref ready 检查行 -> 无 finding，
        # patrol 随即自动收尾该检查行；仅检查行（无实质行）
        # 照报保 exists 幂等。
        check = mkrow(9, owner="pool", state="ready", ref="ops#32",
                      kind="check",
                      src="patrol-stale-entity:ops#32",
                      updated=NOW - 600,
                      meta=teamlib.fmt_meta(
                          {"stale_entity": "1",
                           "detected_at": NOW - 600}))
        rows = [mkrow(1, state="ready", ref="ops#32",
                      blocked_by=[2]),
                mkrow(2, state="doing", ref="ops#99",
                      lease_until=NOW + 3600),
                check]
        res = self._res(rows, issues=[self._issue(32, 5)])
        self.assertEqual(self._stale(res), [])
        # 等待期残留不抑制：实质行无阻塞，照报
        rows[0] = mkrow(1, state="ready", ref="ops#32",
                        meta=teamlib.fmt_meta(
                            {"not_before": NOW + 3600}))
        res = self._res(rows, issues=[self._issue(32, 5)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#32"])
        # 仅检查行、无实质行：照报
        res = self._res([check], issues=[self._issue(32, 5)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#32"])

    def test_cooldown_from_done_time_not_detection(self):
        # 审查必改 2（pings#166）：检查耗时超 3h，done 后仍
        # 冷却 3h（基准 max(detected_at, 行 updated)）。
        def check_row(detected, updated, **meta):
            m = {"stale_entity": "1", "detected_at": detected}
            m.update(meta)
            return mkrow(2, owner="pool", state="done", ref="ops#33",
                         kind="check",
                         src="patrol-stale-entity:ops#33",
                         updated=updated,
                         meta=teamlib.fmt_meta(m))
        res = self._res(
            [check_row(NOW - 4 * 3600, NOW - 600)],
            issues=[self._issue(33, 8)])
        self.assertEqual(self._stale(res), [])
        res = self._res(
            [check_row(NOW - 8 * 3600, NOW - 4 * 3600)],
            issues=[self._issue(33, 12)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#33"])
        # patrol 自动收尾不启动冷却（转阻塞解除后照报）
        res = self._res(
            [check_row(NOW - 4 * 3600, NOW - 600,
                       patrol_closed="entity_updated")],
            issues=[self._issue(33, 8)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#33"])

    def test_pr_all_rows_done_still_reported(self):
        rows = [mkrow(1, state="done", ref="ops#40", kind="review",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows, prs=[self._issue(40, 6, title="PR")])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#40"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
