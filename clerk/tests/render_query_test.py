#!/usr/bin/env python3
"""render 用例层单测：show 结果 dict 与文本同源（EXP-0012）。
快照与版本由夹具注入，不碰网络与真实板。
用法：python3 clerk/tests/render_query_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import teamgraph  # noqa: E402
import teamlib  # noqa: E402
from rules import policy  # noqa: E402 阈值单点（ops#661）
import render  # noqa: E402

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
        res = render.show_result(snap, 2, NOW, versions=versions,
                                    with_chain=True)
        self.assertEqual(res["schema"], teamlib.QUERY_SCHEMA_VER)
        self.assertEqual(res["row"]["blocked"][0]["status"], "resolved")
        self.assertEqual(res["chain"]["fwd_depth"], 1)
        self.assertEqual(res["version_time"]["entered_at"], NOW - 3600)
        self.assertEqual([s["id"] for s in res["siblings"]], [1, 3])
        self.assertEqual([s["id"] for s in res["chain_rows"]["ancestors"]],
                         [1])
        text = "\n".join(render.fmt_show(res))
        self.assertIn("前链深度 1", text)
        self.assertIn("同 ref 兄弟行", text)

    def test_show_missing_and_no_history(self):
        snap = snap_of([mkrow(1)])
        self.assertIsNone(render.show_result(snap, 999, NOW))
        res = render.show_result(snap, 1, NOW, versions=None)
        self.assertIsNone(res["history"])
        self.assertEqual(res["disclosures"]["history"], "unavailable")


class FindTest(unittest.TestCase):
    def setUp(self):
        self.rows = [mkrow(10, state="doing", ref="exp#16", kind="work"),
                     mkrow(11, state="ready", ref="exp#16", kind="review"),
                     mkrow(12, state="ready", ref="ops#116")]
        self.snap = snap_of(self.rows)

    def test_resolve_modes(self):
        p = render.resolve_query(self.snap, "exp#16")
        self.assertEqual(p["mode"], "ref")
        self.assertEqual(sorted(p["row_ids"]), [10, 11])
        p = render.resolve_query(
            self.snap, "https://github.com/by940528-sudo/muse-exp/pull/16")
        self.assertEqual(p["mode"], "url")
        self.assertEqual(p["refs"], ["exp#16"])
        p = render.resolve_query(self.snap, "12")
        self.assertEqual(p["mode"], "row")
        p = render.resolve_query(self.snap, "16")
        self.assertEqual(p["mode"], "number_refs")
        self.assertEqual(p["refs"], ["exp#16"])
        p = render.resolve_query(self.snap, "行1")
        self.assertEqual(p["mode"], "keyword")
        self.assertTrue(p["row_ids"])

    def test_find_result_with_gh(self):
        gh = {"exp#16": {"status": {"state": "closed", "title": "考试层",
                                    "first_line": "", "head": "abc",
                                    "merged": True, "is_pr": True},
                         "verdicts": [{"action": "approve", "sha": "abc",
                                       "reason": "好"}]}}
        res = render.find_result(self.snap, "exp#16", NOW, gh_by_ref=gh)
        e = res["entities"][0]
        self.assertTrue(e["has_verdict"])
        self.assertEqual(e["review_rows"], [11])
        text = "\n".join(render.fmt_find(res))
        self.assertIn("审查结论（/verdict）：有", text)

    def test_find_gh_unknown_disclosed(self):
        res = render.find_result(self.snap, "exp#16", NOW,
                                    gh_by_ref={"exp#16": {"status": None,
                                                          "verdicts": None}})
        self.assertEqual(res["disclosures"]["gh_unknown_refs"], 1)
        self.assertIn("gh unknown", "\n".join(render.fmt_find(res)))


class ChainLoadStuckTest(unittest.TestCase):
    def test_chain_by_ref_picks_main_row(self):
        rows = [mkrow(1, state="done", ref="ops#9"),
                mkrow(2, state="ready", ref="ops#9", blocked_by=[1]),
                mkrow(3, state="doing", ref="ops#9")]
        res = render.chain_result(snap_of(rows), "ops#9", NOW)
        self.assertEqual(res["row"]["id"], 2)  # 未 done 最小行号为主行
        self.assertEqual(res["chain"]["fwd_depth"], 1)
        self.assertIsNone(render.chain_result(snap_of(rows), "ops#404",
                                                 NOW))

    def test_load_table_and_pool(self):
        rows = [mkrow(1, owner="bai8", state="doing"),
                mkrow(2, owner="pool", state="ready", kind="review"),
                mkrow(3, owner="pool", state="ready", kind="work")]
        snap = snap_of(rows)
        snap["members"] = ["bai8", "pool"]
        res = render.load_result(snap, NOW, ages={1: NOW - 120})
        self.assertEqual(res["people"]["bai8"]["total"], 1)
        self.assertEqual(res["pool"]["review_open"], 1)
        self.assertEqual(res["pool"]["total"], 2)
        text = "\n".join(render.fmt_load(res))
        self.assertIn("池待审单列", text)

    def test_fmt_load_member_numeric_order(self):
        # bai10/bai11 数值序：字典序会排到 bai2 前（PR 一审打回补测）
        snap = snap_of([])
        snap["members"] = ["bai11", "bai2", "bai10", "bai9", "pool"]
        res = render.load_result(snap, NOW)
        names = [ln.split("：")[0] for ln in render.fmt_load(res)[1:-1]]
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
        res = render.stuck_result(snap, NOW, ages={}, xrepo=xrepo,
                                     gh_by_ref=gh)
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("lease_expired", cats)
        # 板行 3053：open PR 无待审行类已删，derive review 义务替代
        self.assertNotIn("pr_no_review_row", cats)
        self.assertIn("board_gh_conflict", cats)  # ops#9 已合入行未 done
        self.assertEqual(res["disclosures"]["xrepo_error_repos"],
                         ["muse-ops"])
        text = "\n".join(render.fmt_stuck(res))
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
        res = render.stuck_result(snap, NOW, ages={}, xrepo={},
                                     gh_by_ref={})
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("blocker_idle", cats)
        self.assertEqual(res["count"], len(res["findings"]))
        self.assertGreaterEqual(res["count"], 1)
        text = "\n".join(render.fmt_stuck(res))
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
        res = render.stuck_result(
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
        res = render.stuck_result(
            snap, NOW,
            ages={1755: NOW - 60, 2002: NOW - 6 * 3600},
            xrepo={}, gh_by_ref={})
        cats = {(f["row_id"], f["category"]) for f in res["findings"]}
        self.assertIn((1755, "ready_unclaimed"), cats)
        self.assertEqual(res["expected_waiting"], [])
        text = "\n".join(render.fmt_stuck(res))
        self.assertIn("广播行未关", text)
        self.assertIn("无预期等待窗", text)

    def test_row_view_note_columns(self):
        # ops#261 Phase 0：row_view 带 branch/next/wo，show 文本呈现
        rows = [mkrow(1, state="doing", branch="work/bai1/x",
                      next="等复审", wo="ops#261")]
        snap = snap_of(rows)
        res = render.show_result(snap, 1, NOW, versions=None)
        self.assertEqual((res["row"]["branch"], res["row"]["next"],
                          res["row"]["wo"]),
                         ("work/bai1/x", "等复审", "ops#261"))
        text = "\n".join(render.fmt_show(res))
        self.assertIn("分支 work/bai1/x", text)
        self.assertIn("工单 ops#261", text)

    def test_row_view_expected_wait(self):
        # 板行 8838：row_view 呈现 expected_wait 双件读回面，
        # 无双件为 null；show 文本同步呈现机读双件。
        rows = [mkrow(1, state="ready", owner="bai0",
                      meta=teamlib.fmt_meta(
                          {"expected_wait_until": str(NOW + 86400),
                           "expected_wait_evidence":
                               "https://example/ops894"})),
                mkrow(2, state="ready", owner="bai0")]
        snap = snap_of(rows)
        res = render.show_result(snap, 1, NOW, versions=None)
        self.assertEqual(res["row"]["expected_wait"],
                         {"until": NOW + 86400,
                          "evidence": "https://example/ops894"})
        text = "\n".join(render.fmt_show(res))
        self.assertIn("预期等待至", text)
        self.assertIn("https://example/ops894", text)
        res2 = render.show_result(snap, 2, NOW, versions=None)
        self.assertIsNone(res2["row"]["expected_wait"])

    def test_stuck_clean(self):
        snap = snap_of([mkrow(1, state="done")])
        snap["stamp_epochs"] = {}
        res = render.stuck_result(snap, NOW, ages={}, xrepo={},
                                     gh_by_ref={})
        self.assertEqual(res["count"], 0)



class BoardDoneNoFindingTest(unittest.TestCase):
    """板行全终结单未关（ops#559）：文员直关承接，巡查 findings
    不再报本类（原 zombie_issue 类已撤），stale_entity 也不叠
    报；常驻/总单形态文员不直关，久未更新照报 stale。"""

    def _res(self, rows, open_issues, repo="muse-ops"):
        snap = snap_of(rows)
        snap["stamp_epochs"] = {}
        xrepo = {repo: {"open_prs": [], "open_issues": open_issues,
                        "merged_prs": [], "issue_bodies": {},
                        "issue_states": {}}}
        return render.stuck_result(snap, NOW, ages={}, xrepo=xrepo,
                                      gh_by_ref={})

    def _issue(self, n, title):
        return {"number": n, "title": title, "body": "",
                "created_at": "",
                "updated_at": "2020-01-01T00:00:00Z"}

    def test_all_done_not_reported_no_grace_no_stale(self):
        # 行刚 done（原宽限内）与久 done 都不报：无宽限概念，
        # 文员下一轮直关，巡查不落行不叠 stale。
        for age in (60, 4 * 3600, 90 * 86400):
            rows = [mkrow(1, state="done", ref="ops#407", kind="",
                          updated=NOW - age),
                    mkrow(2, state="ready", ref="ops#407",
                          updated=NOW - age,
                          meta=teamlib.fmt_meta(
                              {"cancelled_by": "bai1"}))]
            res = self._res(rows, [self._issue(407, "工作单")])
            cats = [f["category"] for f in res["findings"]]
            self.assertNotIn("zombie_issue", cats)
            self.assertNotIn("stale_entity", cats)

    def test_archive_mention_not_exempt_from_direct_close_path(self):
        # 标题顺带提及「档案」不是档案单（ops#547 形态）：归
        # 文员直关，巡查不报（旧子串口径曾双通道整类压掉）。
        rows = [mkrow(3934, state="done", ref="ops#547",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows, [self._issue(
            547, "[游戏] 测试工作台修法：读者带档案")])
        self.assertEqual(res["findings"], [])

    def test_standing_title_still_stale_reported(self):
        # 总单/档案形态文员不直关：行全终结＋久未更新照报
        # stale_entity 落检查行给人判（档案标题另有 stale
        # 豁免，不在此列）。
        rows = [mkrow(1, state="done", ref="ops#10",
                      updated=NOW - 90 * 86400)]
        res = self._res(rows, [self._issue(10, "改造总单")])
        stale = [f for f in res["findings"]
                 if f["category"] == "stale_entity"]
        self.assertEqual([f["ref"] for f in stale], ["ops#10"])



class StuckBudgetDisclosureTest(unittest.TestCase):
    """时延预算降级披露（ops#379 板行 3832）：unknown_segments
    恒 present，文本明示未读不当干净，本地段先行呈现。"""

    def test_unknown_segments_disclosed_not_clean(self):
        snap = snap_of([])
        res = render.stuck_result(
            snap, NOW, ages={}, xrepo={}, gh_by_ref={},
            unknown_segments=["xrepo:muse-ops", "ref:ops#1"],
            budget_sec=55, elapsed_sec=55.04)
        d = res["disclosures"]
        self.assertEqual(d["unknown_segments"],
                         ["xrepo:muse-ops", "ref:ops#1"])
        self.assertEqual(d["budget_sec"], 55)
        self.assertEqual(d["elapsed_sec"], 55.0)
        text = "\n".join(render.fmt_stuck(res))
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
        res = render.stuck_result(
            snap, NOW, ages={}, xrepo={},
            gh_by_ref={"ops#310": None},
            unknown_segments=["local:ages", "ref:ops#310"],
            budget_sec=5, elapsed_sec=5.0)
        self.assertEqual(res["disclosures"]["unknown_segments"],
                         ["local:ages", "ref:ops#310"])
        self.assertEqual(res["disclosures"]["gh_unknown_refs"], 1)
        self.assertNotIn("closed_issue_open_rows",
                         [f["category"] for f in res["findings"]])
        res = render.stuck_result(
            snap, NOW, ages={}, xrepo={},
            gh_by_ref={"ops#310": {"state": "closed", "title": "总单",
                                   "merged": False, "is_pr": False,
                                   "closed_at": ""}},
            unknown_segments=[], budget_sec=55, elapsed_sec=1.0)
        closed = [f for f in res["findings"]
                  if f["category"] == "closed_issue_open_rows"]
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["row_ids"], [1, 2])

    def test_unknown_error_originals_disclosed(self):
        # ops#666：xrepo 单仓失败与 ref 读失败的错误原文进
        # disclosures（截断脱敏），不再只有仓名/计数；文本同呈现。
        rows = [mkrow(1, state="doing", ref="ops#310", kind="work")]
        snap = snap_of(rows)
        snap["stamp_epochs"] = {"bai1": NOW}
        secret = "ghp_" + "A" * 30
        res = render.stuck_result(
            snap, NOW, ages={},
            xrepo={"muse-ops": {"error":
                                f"RuntimeError: GET issues -> 403 "
                                f"secondary rate limit {secret}"}},
            gh_by_ref={"ops#310": None},
            gh_errors={"ops#310": "issues/310 HTTP 503: "
                                  "Service Unavailable"})
        d = res["disclosures"]
        self.assertEqual(d["xrepo_error_repos"], ["muse-ops"])
        self.assertIn("403", d["xrepo_errors"]["muse-ops"])
        self.assertIn("secondary rate limit",
                      d["xrepo_errors"]["muse-ops"])
        self.assertNotIn(secret, d["xrepo_errors"]["muse-ops"])
        self.assertEqual(d["gh_unknown_refs"], 1)
        self.assertIn("HTTP 503", d["gh_unknown_detail"]["ops#310"])
        text = "\n".join(render.fmt_stuck(res))
        self.assertIn("secondary rate limit", text)
        self.assertIn("ops#310：issues/310 HTTP 503", text)
        self.assertNotIn(secret, text)

    def test_no_unknown_empty_list_and_local_segment(self):
        snap = snap_of([])
        res = render.stuck_result(snap, NOW, ages={})
        self.assertEqual(res["disclosures"]["unknown_segments"], [])
        local = "\n".join(render.fmt_stuck(res, local_only=True))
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
        return render.stuck_result(snap, NOW, ages={}, xrepo=xrepo,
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
        self.assertIn("反向僵尸", "\n".join(render.fmt_stuck(res)))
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


class EvidenceAnchorStuckTest(unittest.TestCase):
    """证据锚 follow-up 与交付忘收口区分（ops#667 板行 4688，
    实证板行 4682 ref=pings#257 落行前已合入）：证据锚行不报
    board_gh_conflict/closed_issue_open_rows，真忘收口照报。"""

    def _iso(self, epoch):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(
            epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _res(self, rows, gh, ages=None, closed_issues=()):
        snap = snap_of(rows)
        snap["stamp_epochs"] = {"bai1": NOW, "bai9": NOW}
        xrepo = {"muse-pings": {"open_prs": [], "open_issues": [],
                                "closed_issues": list(closed_issues),
                                "merged_prs": [], "issue_bodies": {},
                                "issue_states": {}},
                 "muse-ops": {"open_prs": [], "open_issues": [],
                              "closed_issues": list(closed_issues),
                              "merged_prs": [], "issue_bodies": {},
                              "issue_states": {}}}
        return render.stuck_result(snap, NOW, ages=ages or {},
                                      xrepo=xrepo, gh_by_ref=gh)

    def _cats(self, res, cat):
        return [f["row_id"] for f in res["findings"]
                if f["category"] == cat]

    def _merged(self, closed_epoch):
        return {"state": "closed", "title": "", "first_line": "",
                "head": "", "merged": True, "is_pr": True,
                "closed_at": self._iso(closed_epoch)}

    def test_followup_created_after_merge_no_conflict(self):
        # 4682 形态：行落行（created_at）晚于 ref 合入
        closed = NOW - 7200
        rows = [mkrow(4682, owner="pool", state="ready",
                      ref="pings#257", kind="work",
                      meta=teamlib.fmt_meta(
                          {"created_at": str(closed + 600)}))]
        res = self._res(rows, {"pings#257": self._merged(closed)})
        self.assertEqual(self._cats(res, "board_gh_conflict"), [])

    def test_forgotten_delivery_created_before_merge_conflict(self):
        # 真忘收口：落行早于合入、合入后行仍 doing 无标记
        closed = NOW - 7200
        rows = [mkrow(1, owner="bai1", state="doing",
                      lease_until=NOW + 3600, ref="pings#257",
                      kind="work",
                      meta=teamlib.fmt_meta(
                          {"created_at": str(closed - 600)}))]
        res = self._res(rows, {"pings#257": self._merged(closed)},
                        ages={1: closed - 600})
        self.assertEqual(self._cats(res, "board_gh_conflict"), [1])
        f = [x for x in res["findings"]
             if x["category"] == "board_gh_conflict"][0]
        self.assertEqual(f["since"], closed)
        self.assertIn("--evidence-anchor", f["action"])

    def test_explicit_marker_no_conflict_without_closed_at(self):
        # 显式机读标记：关闭时刻读不到也认标记（落行者明示）
        rows = [mkrow(2, owner="pool", state="ready",
                      ref="pings#257", kind="work",
                      meta=teamlib.fmt_meta(
                          {"ref_anchor": "evidence"}))]
        gh = {"pings#257": {"state": "closed", "title": "",
                            "first_line": "", "head": "",
                            "merged": True, "is_pr": True,
                            "closed_at": ""}}
        res = self._res(rows, gh)
        self.assertEqual(self._cats(res, "board_gh_conflict"), [])

    def test_legacy_row_ages_fallback(self):
        # 存量行无 created_at：进入当前组合晚于合入（关闭后
        # 被认领的 follow-up）不报；早于合入（忘收口）照报
        closed = NOW - 7200
        rows = [mkrow(3, owner="bai9", state="doing",
                      lease_until=NOW + 3600, ref="pings#257",
                      kind="work"),
                mkrow(4, owner="bai1", state="doing",
                      lease_until=NOW + 3600, ref="pings#258",
                      kind="work")]
        gh = {"pings#257": self._merged(closed),
              "pings#258": self._merged(closed)}
        res = self._res(rows, gh,
                        ages={3: closed + 600, 4: closed - 600})
        self.assertEqual(self._cats(res, "board_gh_conflict"), [4])

    def test_closed_issue_evidence_anchor_excluded(self):
        # 反向僵尸同口径：证据锚行不算实质行；同单另有实质行
        # 照常报且 row_ids 只列实质行；全证据锚则不报
        closed = NOW - 7200
        ev = mkrow(5, owner="pool", state="ready", ref="ops#310",
                   kind="work",
                   meta=teamlib.fmt_meta(
                       {"created_at": str(closed + 600)}))
        real = mkrow(6, owner="bai1", state="doing",
                     lease_until=NOW + 3600, ref="ops#310",
                     kind="work",
                     meta=teamlib.fmt_meta(
                         {"created_at": str(closed - 600)}))
        gh = {"ops#310": {"state": "closed", "title": "总单",
                          "merged": False, "is_pr": False,
                          "closed_at": self._iso(closed)}}
        res = self._res([ev, real], gh)
        closed_f = [f for f in res["findings"]
                    if f["category"] == "closed_issue_open_rows"]
        self.assertEqual(len(closed_f), 1)
        self.assertEqual(closed_f[0]["row_ids"], [6])
        res = self._res([ev], gh)
        self.assertEqual(
            self._cats(res, "closed_issue_open_rows"), [])
        self.assertEqual(self._cats(res, "board_gh_conflict"), [])


    def test_old_closed_issue_followup_vs_stock_and_unknown(self):
        # 板行 5118 验收三形态（实证 5112/5113）：窗外老关单
        # closed_at 在场时关单后新建行不报、关单前存量行照报；
        # closed_at 缺失时照报并披露 unknown（豁免只认显式标记）。
        closed = NOW - 5 * 86400
        ev = mkrow(5112, owner="bai4", state="doing",
                   lease_until=NOW + 3600, ref="ops#499",
                   kind="work",
                   meta=teamlib.fmt_meta(
                       {"created_at": str(NOW - 600)}))
        stock = mkrow(7, owner="bai1", state="doing",
                      lease_until=NOW + 3600, ref="ops#499",
                      kind="work",
                      meta=teamlib.fmt_meta(
                          {"created_at": str(closed - 600)}))
        gh = {"ops#499": {"state": "closed", "title": "老关单",
                          "merged": False, "is_pr": False,
                          "closed_at": self._iso(closed)}}
        res = self._res([ev], gh)
        self.assertEqual(
            self._cats(res, "closed_issue_open_rows"), [])
        self.assertEqual(self._cats(res, "board_gh_conflict"), [])
        res = self._res([ev, stock], gh)
        f = [x for x in res["findings"]
             if x["category"] == "closed_issue_open_rows"]
        self.assertEqual([x["row_ids"] for x in f], [[7]])
        self.assertFalse(f[0]["closed_at_unknown"])
        gh_unknown = {"ops#499": dict(gh["ops#499"],
                                      closed_at="")}
        res = self._res([ev], gh_unknown)
        f = [x for x in res["findings"]
             if x["category"] == "closed_issue_open_rows"]
        self.assertEqual([x["row_ids"] for x in f], [[5112]])
        self.assertTrue(f[0]["closed_at_unknown"])
        self.assertEqual(
            res["disclosures"]["closed_at_unknown_refs"],
            ["ops#499"])
        self.assertIn("closed_at unknown",
                      "\n".join(render.fmt_stuck(res)))


class StaleRowCooldownTest(unittest.TestCase):
    """stale_unblocked 自动落行配套（ops#537）：检查行人工
    done 后冷却；归因行自指一层（ops#803）。"""

    def _res(self, rows, arch=()):
        snap = snap_of(rows, arch=arch)
        snap["stamp_epochs"] = {}
        return render.stuck_result(snap, NOW, ages={}, xrepo={},
                                      gh_by_ref={})

    def test_stale_row_reported_with_ref(self):
        rows = [mkrow(7, state="ready", ref="ops#537", kind="work",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows)
        stale = [f for f in res["findings"]
                 if f["category"] == "stale_unblocked"]
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["ref"], "ops#537")

    def test_attribution_row_self_triggers_depth_capped(self):
        # ops#803 回路自指：归因行自己久未更新同样被命中；
        # 深度 1 的归因的归因行封顶不套娃，其余巡查行不自触发。
        rows = [mkrow(8, owner="pool", state="ready", ref="ops#537",
                      kind="check", src="patrol-stale-row:7",
                      updated=NOW - 9 * 3600)]
        res = self._res(rows)
        stale = [f for f in res["findings"]
                 if f["category"] == "stale_unblocked"]
        self.assertEqual([f["row_id"] for f in stale], [8])
        self.assertEqual(stale[0]["attribution_row"], 1)
        rows[0]["meta"] = teamlib.fmt_meta(
            {"attribution_depth": "1"})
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
    updated_at 超 2h 报 stale_entity，含无行单/doing/PR；与
    stale_unblocked 去重、板行全终结让文员直关，阻塞与预期等待抑制；
    等待期残留不抑制（ops#526）。"""

    def _iso(self, epoch):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(
            epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _res(self, rows, issues=(), prs=(), repo="muse-ops",
             arch=()):
        snap = snap_of(rows, arch=arch)
        # doing 行 owner 戳新鲜，免 owner_silent 干扰断言
        snap["stamp_epochs"] = {r["owner"]: NOW for r in rows}
        xrepo = {repo: {"open_prs": list(prs),
                        "open_issues": list(issues),
                        "merged_prs": [], "issue_bodies": {},
                        "issue_states": {}}}
        return render.stuck_result(snap, NOW, ages={}, xrepo=xrepo,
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
            self._issue(499, 4), self._issue(500, 1.5),
            self._issue(501, 30, title="【档案】长期记录"),
            {"number": 502, "title": "无时刻", "body": "",
             "created_at": "", "updated_at": ""}],
            prs=[self._issue(465, 20, title="PR")])
        stale = self._stale(res)
        self.assertEqual([(f["ref"], f["entity_kind"]) for f in stale],
                         [("ops#465", "pr"), ("ops#499", "issue")])
        self.assertIn("归因＋修工具", stale[0]["action"])
        self.assertEqual(
            res["disclosures"]["stale_entity_unknown_updated"], 1)
        self.assertIn("久未更新", "\n".join(render.fmt_stuck(res)))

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

    def test_cross_ref_expected_wait_cover_not_stale(self):
        # ops#925 板行 8887：等待行挂他单 ref、双件齐全且题内
        # 写明到期处置本单时，本单无同 ref 实质行不报 stale。
        wait = teamlib.fmt_meta({
            "expected_wait_until": str(NOW + 3 * 86400),
            "expected_wait_evidence":
                "https://github.com/by940528-sudo/muse-ops/issues/927"})
        rows = [mkrow(8854, owner="bai8", state="doing",
                      ref="tssl#120", lease_until=NOW + 3600,
                      title="数据侧投入;到期收口关ops#927",
                      meta=wait)]
        res = self._res(rows, issues=[self._issue(927, 5)])
        self.assertEqual(self._stale(res), [])
        # 裸号带关闭处置语境（行 8868 形态）：sw#101 不误报
        wait2 = teamlib.fmt_meta({
            "expected_wait_until": str(NOW + 3 * 86400),
            "expected_wait_evidence":
                "https://github.com/TSSL-ISI/sword-world-2-5-1/"
                "issues/119#issuecomment-1"})
        rows = [mkrow(8868, owner="bai15", state="ready",
                      ref="tssl#119",
                      title="本番適用担当・個人仓重复单#101关闭可否",
                      meta=wait2)]
        res = self._res(rows, issues=[self._issue(101, 5)],
                        repo="sword-world-2-5")
        self.assertEqual(self._stale(res), [])
        # 裸「关」紧贴裸号的动词形态仍认承接
        for title in ("到期关#927", "#927关可否"):
            rows = [mkrow(8868, owner="bai15", state="ready",
                          ref="tssl#119", title=title,
                          meta=teamlib.fmt_meta({
                              "expected_wait_until":
                                  str(NOW + 3 * 86400),
                              "expected_wait_evidence":
                                  "https://example.invalid/wait"}))]
            res = self._res(rows, issues=[self._issue(927, 5)])
            self.assertEqual(self._stale(res), [], title)
        # 反例：双件缺一、普通提及裸号、异仓同号显式引用、
        # 裸号与等待行自身 ref 同号，均不认承接、照报；
        # 「关注/关于/相关」等普通提及里的「关」不是关闭
        # 处置（by940528-sudo/muse-pings#443 一审返工）
        for title, meta, ref in (
                ("到期收口关ops#927", "", "tssl#120"),
                ("参考 #927 的做法", wait, "tssl#120"),
                ("关注 #927 进展", wait, "tssl#120"),
                ("关于 #927 的等待", wait, "tssl#120"),
                ("#927 相关事项等待中", wait, "tssl#120"),
                ("相关 #927 事项", wait, "tssl#120"),
                ("有关 #927 的记录", wait, "tssl#120"),
                ("到期处置 sw#927", wait, "tssl#120"),
                ("处置#927 关闭可否", wait, "tssl#927")):
            rows = [mkrow(7, owner="bai8", state="doing", ref=ref,
                          lease_until=NOW + 3600, title=title,
                          meta=meta)]
            if meta:
                rows[0]["meta"] = teamlib.fmt_meta({
                    "expected_wait_until": str(NOW + 3 * 86400),
                    "expected_wait_evidence":
                        "https://example.invalid/wait"})
            res = self._res(rows, issues=[self._issue(927, 5)])
            self.assertEqual([f["ref"] for f in self._stale(res)],
                             ["ops#927"], title)
        # 本单自有可行动行静默：跨 ref 等待不掩盖真停滞
        rows = [mkrow(8854, owner="bai8", state="doing",
                      ref="tssl#120", lease_until=NOW + 3600,
                      title="到期收口关ops#927", meta=wait),
                mkrow(8, owner="bai1", state="doing", ref="ops#927",
                      lease_until=NOW + 3600)]
        res = self._res(rows, issues=[self._issue(927, 5)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#927"])
    def test_cross_ref_expected_wait_covers_duplicate_issue(self):
        # 正本 ref 等待行 covers_refs 覆盖重复单，
        # 重复单无实质行也不误报 stale；双件缺一/覆盖行终结照报
        def wait_row(state="ready", **meta):
            base = {"covers_refs": "ops#31",
                    "expected_wait_until": str(NOW + 86400),
                    "expected_wait_evidence": "https://e.com/x"}
            base.update(meta)
            return mkrow(9, owner="bai15", state=state, ref="ops#30",
                         updated=NOW - 3600,
                         meta=teamlib.fmt_meta(base))
        res = self._res([wait_row()], issues=[self._issue(31, 9)])
        self.assertEqual(self._stale(res), [])
        res = self._res([wait_row(expected_wait_evidence="")],
                        issues=[self._issue(31, 9)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#31"])
        res = self._res([wait_row(state="done")],
                        issues=[self._issue(31, 9)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#31"])

    def test_dedup_stale_unblocked_board_done(self):
        # stale_unblocked：ready 行超 2h 未动，单也超 2h，只报行级
        rows = [mkrow(1, owner="pool", state="ready", ref="ops#20",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows, issues=[self._issue(20, 5)])
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("stale_unblocked", cats)
        self.assertEqual(self._stale(res), [])
        # 板行全终结：文员直关承接，巡查不报 zombie 也不叠 stale
        rows = [mkrow(1, state="done", ref="ops#21",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows, issues=[self._issue(21, 9)])
        cats = [f["category"] for f in res["findings"]]
        self.assertNotIn("zombie_issue", cats)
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

    def test_clerk_check_row_not_actionable_when_work_blocked(self):
        # 实证 ops#842 等六单：实质工作行 blocked_by 未解，文员
        # origin 检查行刚落即被算可行动行，单被误报非阻塞久未
        # 更新、归因行随即叠落。机制检查行不算实质行后全阻塞
        # 抑制；工作行可行动时照报且静默行只列工作行。
        rows = [mkrow(2, owner="pool", state="ready", ref="ops#842",
                      blocked_by=[3], updated=NOW - 5 * 3600),
                mkrow(3, owner="pool", state="ready", ref="ops#841",
                      updated=NOW - 5 * 3600),
                mkrow(4, owner="pool", state="ready", ref="ops#842",
                      kind="check", src="origin-check:muse-ops#842",
                      updated=NOW - 60)]
        res = self._res(rows, issues=[self._issue(842, 5)])
        self.assertEqual(self._stale(res), [])
        rows[0] = mkrow(2, owner="bai1", state="doing", ref="ops#842",
                        lease_until=NOW + 3600,
                        updated=NOW - 5 * 3600,
                        meta=teamlib.fmt_meta(
                            {"claimed_at": NOW - 5 * 3600}))
        res = self._res(rows, issues=[self._issue(842, 5)])
        stale = self._stale(res)
        self.assertEqual([f["ref"] for f in stale], ["ops#842"])
        self.assertEqual(stale[0]["stale_row_ids"], [2])

    def test_norow_row_and_cooldown_suppress_then_retrigger(self):
        rows = [mkrow(1, owner="pool", state="ready", ref="ops#30",
                      kind="check", src="ops-issue-norow-30",
                      updated=NOW - 600)]
        res = self._res(rows, issues=[self._issue(30, 5)])
        self.assertEqual(self._stale(res), [])
        # 检查行 done 后冷却 2h 内不重复触发，静默再满 2h 再报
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
        # 审查必改 2（pings#166）：检查耗时超阈值，done 后仍
        # 冷却满阈值（基准 max(detected_at, 行 updated)）。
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

    def test_board_activity_baseline_unblock_claim_dispatch(self):
        # ops#650 板行 4698 ①：长阻塞刚解除＋已认领派工有进度、
        # 单据 updated_at 旧 -> 不报（实证 4564/4691 形态）。
        meta = teamlib.fmt_meta({
            "unblocked_at": NOW - 240, "claimed_at": NOW - 180,
            "dispatched": NOW - 120, "progress": "/tmp/p.json",
            "progress_at": NOW - 60})
        rows = [mkrow(1, owner="bai12", state="doing", ref="ops#650",
                      lease_until=NOW + 3600, meta=meta,
                      updated=NOW - 120)]
        res = self._res(rows, issues=[self._issue(650, 3)])
        self.assertEqual(self._stale(res), [])
        # reap 未及清板：blocked_by 尚在、前置刚 done，
        # 解除时刻由前置终结时刻推导，同样不报。
        rows = [mkrow(1, owner="pool", state="ready", ref="ops#651",
                      blocked_by=[2], updated=NOW - 3 * 3600),
                mkrow(2, state="done", ref="ops#649",
                      updated=NOW - 240)]
        res = self._res(rows, issues=[self._issue(651, 3)])
        self.assertEqual(self._stale(res), [])

    def test_unblocked_pool_ready_long_unclaimed_reported_once(self):
        # ②：解除后 pool ready 久未认领超阈值 -> 照报，且与
        # stale_unblocked 去重只报行级一张。
        meta = teamlib.fmt_meta({"unblocked_at": NOW - 3 * 3600})
        rows = [mkrow(1, owner="pool", state="ready", ref="ops#652",
                      meta=meta, updated=NOW - 3 * 3600)]
        res = self._res(rows, issues=[self._issue(652, 5)])
        cats = [f["category"] for f in res["findings"]
                if f["category"] in ("stale_unblocked",
                                     "stale_entity")]
        self.assertEqual(cats, ["stale_unblocked"])
        # 行 updated 被 note 类刷新（stale_unblocked 不触发）时
        # stale_entity 仍按解除时刻照报：刷新不掩盖真静默。
        rows[0] = mkrow(1, owner="pool", state="ready",
                        ref="ops#652", meta=meta, updated=NOW - 60)
        res = self._res(rows, issues=[self._issue(652, 5)])
        stale = self._stale(res)
        self.assertEqual([f["ref"] for f in stale], ["ops#652"])
        self.assertEqual(stale[0]["board_activity_at"],
                         NOW - 3 * 3600)
        self.assertEqual(stale[0]["since"], NOW - 3 * 3600)

    def test_doing_no_progress_since_claim_reported(self):
        # ③：doing 自认领后无进度/单据更新超阈值 -> 照报；
        # lease 续期与行 updated 刷新不作活动基准。
        meta = teamlib.fmt_meta({"claimed_at": NOW - 3 * 3600,
                                 "dispatched": NOW - 3 * 3600})
        rows = [mkrow(1, owner="bai12", state="doing", ref="ops#653",
                      lease_until=NOW + 3600, meta=meta,
                      updated=NOW - 60)]
        res = self._res(rows, issues=[self._issue(653, 5)])
        stale = self._stale(res)
        self.assertEqual([f["ref"] for f in stale], ["ops#653"])
        self.assertEqual(stale[0]["board_activity_at"],
                         NOW - 3 * 3600)
        # ready 行上一手 claimed_at 残留不作基准
        rows = [mkrow(1, owner="bai12", state="ready", ref="ops#654",
                      meta=teamlib.fmt_meta(
                          {"claimed_at": NOW - 60}),
                      updated=NOW - 60)]
        res = self._res(rows, issues=[self._issue(654, 5)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#654"])

    def test_no_row_issue_baseline_unchanged(self):
        # ④：无行单口径不变——只看单据 updated_at。
        res = self._res([], issues=[self._issue(655, 3),
                                    self._issue(656, 1)])
        stale = self._stale(res)
        self.assertEqual([f["ref"] for f in stale], ["ops#655"])
        self.assertIsNone(stale[0]["board_activity_at"])
        self.assertEqual(stale[0]["since"], NOW - 3 * 3600)

    def test_pr_all_rows_done_still_reported(self):
        rows = [mkrow(1, state="done", ref="ops#40", kind="review",
                      updated=NOW - 4 * 3600)]
        res = self._res(rows, prs=[self._issue(40, 6, title="PR")])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#40"])

    def test_just_unblocked_not_reported_until_threshold(self):
        # ops#668 板行 4716（实证 4710/4711）：长 blocked 后刚
        # 解锁＋单据旧 updated，blocked 期间不计非阻塞静默，
        # stale_entity 与行级 stale_unblocked 均不报；解锁后
        # 静默满阈值仍未更新照报，since=解锁时刻。
        def rows(pred_updated, state="doing"):
            return [mkrow(1, owner="pool" if state == "ready"
                          else "bai1", state=state, ref="ops#70",
                          blocked_by=[2], updated=NOW - 4 * 3600,
                          lease_until=NOW + 3600),
                    mkrow(2, state="done", ref="ops#99",
                          updated=pred_updated)]
        for state in ("ready", "doing"):
            res = self._res(rows(NOW - 69, state),
                            issues=[self._issue(70, 5)])
            self.assertEqual(self._stale(res), [], state)
            self.assertNotIn(
                "stale_unblocked",
                [f["category"] for f in res["findings"]], state)
        # 解锁恰满阈值未超：不报；超 1 秒：照报且 since=解锁
        thr = policy.STALE_ENTITY_SEC
        res = self._res(rows(NOW - thr),
                        issues=[self._issue(70, 5)])
        self.assertEqual(self._stale(res), [])
        res = self._res(rows(NOW - thr - 1),
                        issues=[self._issue(70, 5)])
        stale = self._stale(res)
        self.assertEqual([f["ref"] for f in stale], ["ops#70"])
        self.assertEqual(stale[0]["since"], NOW - thr - 1)
        # 行级同型：解锁满阈值 ready 行照报 stale_unblocked
        res = self._res(rows(NOW - 2 * 3600, "ready"),
                        issues=[self._issue(70, 5)])
        row_f = [f for f in res["findings"]
                 if f["category"] == "stale_unblocked"]
        self.assertEqual([f["since"] for f in row_f],
                         [NOW - 2 * 3600])

    def test_unblock_since_multi_pred_archive_and_no_masking(self):
        # 多前置取最晚终结时刻起算（ops#668 夹具④）
        def rows(latest):
            return [mkrow(1, state="doing", ref="ops#71",
                          blocked_by=[2, 3],
                          updated=NOW - 6 * 3600,
                          lease_until=NOW + 3600),
                    mkrow(2, state="done", ref="ops#98",
                          updated=NOW - 5 * 3600),
                    mkrow(3, state="done", ref="ops#99",
                          updated=latest)]
        res = self._res(rows(NOW - 600),
                        issues=[self._issue(71, 6)])
        self.assertEqual(self._stale(res), [])
        res = self._res(rows(NOW - 2 * 3600),
                        issues=[self._issue(71, 6)])
        self.assertEqual([f["since"] for f in self._stale(res)],
                         [NOW - 2 * 3600])
        # 前置已归档：归档行 updated 同为终结时刻
        res = self._res(
            [mkrow(1, state="doing", ref="ops#72", blocked_by=[9],
                   updated=NOW - 6 * 3600,
                   lease_until=NOW + 3600)],
            issues=[self._issue(72, 6)],
            arch=[mkrow(9, state="done", ref="ops#97",
                        updated=NOW - 600)])
        self.assertEqual(self._stale(res), [])
        # 从未阻塞的旧单照报（回归③）；同单另有刚解锁行不掩盖
        # 早已可行动行的真静默
        rows = [mkrow(1, state="doing", ref="ops#73",
                      lease_until=NOW + 3600),
                mkrow(2, state="doing", ref="ops#73",
                      blocked_by=[3], lease_until=NOW + 3600),
                mkrow(3, state="done", ref="ops#96",
                      updated=NOW - 600)]
        res = self._res(rows, issues=[self._issue(73, 5)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#73"])

    def test_merged_unblocked_at_and_activity_no_masking(self):
        # 合并口径（ops#650＋ops#668，QUERY_SCHEMA_VER=25）：
        # reap 已清 blocked_by 并落 unblocked_at、行 updated 旧
        # （未被 reap 刷新形态）-> 行级与单级均不误报；满阈值
        # 后照报。另一行刚派工活动不掩盖从未阻塞行的真静默。
        meta = teamlib.fmt_meta({"unblocked_at": NOW - 69})
        rows = [mkrow(1, owner="pool", state="ready", ref="ops#74",
                      meta=meta, updated=NOW - 4 * 3600)]
        res = self._res(rows, issues=[self._issue(74, 5)])
        self.assertEqual(self._stale(res), [])
        self.assertNotIn("stale_unblocked",
                         [f["category"] for f in res["findings"]])
        rows[0] = mkrow(
            1, owner="pool", state="ready", ref="ops#74",
            meta=teamlib.fmt_meta(
                {"unblocked_at": NOW - 2 * 3600}),
            updated=NOW - 4 * 3600)
        res = self._res(rows, issues=[self._issue(74, 5)])
        self.assertEqual(
            [f["since"] for f in res["findings"]
             if f["category"] == "stale_unblocked"],
            [NOW - 2 * 3600])
        rows = [mkrow(1, state="doing", ref="ops#75",
                      lease_until=NOW + 3600),
                mkrow(2, state="doing", ref="ops#75",
                      lease_until=NOW + 3600,
                      meta=teamlib.fmt_meta(
                          {"dispatched": NOW - 60}))]
        res = self._res(rows, issues=[self._issue(75, 5)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#75"])


    def test_new_row_created_at_baseline_both_directions(self):
        # ops#499 板行 5112（实证 ops#661 板行 5111）：返工指名
        # ready 行新建 1 分钟、单据 updated_at 停在落行前数小时，
        # 不报 stale_entity/stale_unblocked；行 updated 故意设旧
        # 以隔离 created_at 候选（只靠它抑制）。创建后静默满
        # 阈值照报，since/board_activity_at=created_at，行
        # updated 被 note 类刷新不掩盖。新建行不掩盖同单早已
        # 可行动行的真静默；未来 created_at 是坏数据不宽限。
        thr = teamlib.STALE_ENTITY_SEC
        rows = [mkrow(1, owner="bai13", state="ready",
                      ref="ops#661", updated=NOW - 4 * 3600,
                      meta=teamlib.fmt_meta(
                          {"created_at": NOW - 60}))]
        res = self._res(rows, issues=[self._issue(661, 4)])
        self.assertEqual(self._stale(res), [])
        self.assertNotIn("stale_unblocked",
                         [f["category"] for f in res["findings"]])
        # 创建恰满阈值未超：不报；超 1 秒：照报
        for created, expect in ((NOW - thr, []),
                                (NOW - thr - 1, ["ops#661"])):
            rows[0] = mkrow(
                1, owner="bai13", state="ready", ref="ops#661",
                updated=NOW - 60,
                meta=teamlib.fmt_meta({"created_at": created}))
            stale = self._stale(
                self._res(rows, issues=[self._issue(661, 4)]))
            self.assertEqual([f["ref"] for f in stale], expect)
            if expect:
                self.assertEqual(stale[0]["since"], created)
                self.assertEqual(stale[0]["board_activity_at"],
                                 created)
        # 行级同口径：created_at 旧于行 updated 时 since 取
        # created_at（stale_unblocked 照报且只报行级一张）
        rows[0] = mkrow(
            1, owner="pool", state="ready", ref="ops#662",
            updated=NOW - 4 * 3600,
            meta=teamlib.fmt_meta({"created_at": NOW - 2 * 3600}))
        res = self._res(rows, issues=[self._issue(662, 5)])
        self.assertEqual(
            [f["since"] for f in res["findings"]
             if f["category"] == "stale_unblocked"],
            [NOW - 2 * 3600])
        self.assertEqual(self._stale(res), [])
        # 不掩盖：同单另有早已可行动行，新建行不压住真静默
        rows = [mkrow(1, state="doing", ref="ops#663",
                      lease_until=NOW + 3600,
                      updated=NOW - 4 * 3600),
                mkrow(2, owner="bai13", state="ready",
                      ref="ops#663", updated=NOW - 60,
                      meta=teamlib.fmt_meta(
                          {"created_at": NOW - 60}))]
        res = self._res(rows, issues=[self._issue(663, 5)])
        stale = self._stale(res)
        self.assertEqual([f["ref"] for f in stale], ["ops#663"])
        # 静默行只列超阈值段的行，新建行不入列；活动最大值另披露
        self.assertEqual(stale[0]["stale_row_ids"], [1])
        self.assertEqual(stale[0]["since"], NOW - 5 * 3600)
        self.assertEqual(stale[0]["board_activity_at"], NOW - 60)
        self.assertIn("静默可行动行 #1", stale[0]["waiting_on"])
        # 未来 created_at 不作起算（坏数据不换无限宽限）
        rows = [mkrow(1, state="doing", ref="ops#664",
                      lease_until=NOW + 3600,
                      updated=NOW - 4 * 3600,
                      meta=teamlib.fmt_meta(
                          {"created_at": NOW + 3600}))]
        stale = self._stale(
            self._res(rows, issues=[self._issue(664, 5)]))
        self.assertEqual([f["ref"] for f in stale], ["ops#664"])
        self.assertIsNone(stale[0]["board_activity_at"])


class StaleThresholdUnifiedTest(unittest.TestCase):
    """静默检出阈值统一 2h（ops#577 板行 4168）：单一正本
    policy.STALE_THRESHOLD_SEC，行级/单级/巡查冷却同引一处，
    防散改漂移。"""

    def test_threshold_single_source_two_hours(self):
        self.assertEqual(policy.STALE_THRESHOLD_SEC, 90 * 60)
        self.assertEqual(teamlib.stale_threshold_label(), "1.5 小时")
        self.assertEqual(policy.STALE_UNBLOCKED_SEC,
                         policy.STALE_THRESHOLD_SEC)
        self.assertEqual(policy.STALE_ENTITY_SEC,
                         policy.STALE_THRESHOLD_SEC)
        self.assertEqual(policy.PATROL_COOLDOWN_SEC,
                         policy.STALE_ENTITY_SEC)


class HeldOnlyIssueTest(StaleEntityTest):
    """活干完只剩 held 行（ops#571 板行 4144，实证 ops#563）：
    实质行已有终结、剩余活行全 /hold 超 2h -> held_only_issue；
    hold 豁免 stale_entity 有 2h 上限，不再无限掩盖。"""

    def _held(self, res):
        return [f for f in res["findings"]
                if f["category"] == "held_only_issue"]

    def _hold_meta(self, age_h):
        return teamlib.fmt_meta(
            {"hold": "等未来窗复测", "hold_by": "bai1",
             "hold_at": NOW - int(age_h * 3600)})

    def test_ops563_shape_reported_not_stale(self):
        rows = [mkrow(4067, state="done", ref="ops#563"),
                mkrow(4074, state="done", ref="ops#563"),
                mkrow(4071, state="doing", ref="ops#563",
                      kind="check", lease_until=NOW + 3600,
                      meta=self._hold_meta(4))]
        # 单刚更新（评论刷新 updated）也不掩盖：判据看 hold 年龄
        res = self._res(rows, issues=[self._issue(563, 1)])
        held = self._held(res)
        self.assertEqual([f["ref"] for f in held], ["ops#563"])
        self.assertEqual(held[0]["row_ids"], [4071])
        self.assertIn("不许挂未来时间窗", held[0]["action"])
        self.assertIn("活干完只剩 held 行", "\n".join(render.fmt_stuck(res)))
        # 单也静默超窗时只报 held_only，不与 stale_entity 双报
        res = self._res(rows, issues=[self._issue(563, 9)])
        self.assertEqual([f["ref"] for f in self._held(res)],
                         ["ops#563"])
        self.assertEqual(self._stale(res), [])

    def test_fresh_hold_live_work_no_terminal_standing_not(self):
        base = [mkrow(1, state="done", ref="ops#60")]
        # hold 恰满 1.5h 未超：声明暂停宽限内不报
        rows = base + [mkrow(2, state="doing", ref="ops#60",
                             lease_until=NOW + 3600,
                             meta=self._hold_meta(1.5))]
        self.assertEqual(self._held(self._res(
            rows, issues=[self._issue(60, 1)])), [])
        # 还有未 held 活行：有人在办，不报
        rows = base + [mkrow(2, state="doing", ref="ops#60",
                             lease_until=NOW + 3600,
                             meta=self._hold_meta(4)),
                       mkrow(3, state="ready", ref="ops#60")]
        self.assertEqual(self._held(self._res(
            rows, issues=[self._issue(60, 1)])), [])
        # 无终结行（活没干完）：不属本类
        rows = [mkrow(2, state="doing", ref="ops#60",
                      lease_until=NOW + 3600,
                      meta=self._hold_meta(4))]
        self.assertEqual(self._held(self._res(
            rows, issues=[self._issue(60, 1)])), [])
        # 常驻/档案形态豁免
        rows = base + [mkrow(2, state="doing", ref="ops#60",
                             lease_until=NOW + 3600,
                             meta=self._hold_meta(4))]
        self.assertEqual(self._held(self._res(
            rows, issues=[self._issue(60, 1,
                                      title="【档案】长期记录")])), [])

    def _ew_meta(self, until, evidence=True, with_until=True):
        meta = {"hold": "预期等待", "hold_by": "bai1",
                "hold_at": NOW - 4 * 3600}
        if with_until:
            meta["expected_wait_until"] = until
        if evidence:
            meta["expected_wait_evidence"] = (
                "https://github.com/by940528-sudo/muse-ops/"
                "issues/692#issuecomment-7884472382")
        return teamlib.fmt_meta(meta)

    def test_expected_wait_active_no_held_only_no_stale(self):
        # ops#709（板行 5452 实证）：双件齐全未到期，hold 已
        # 超窗、单已静默超窗也不派生 held_only/stale 检查行
        rows = [mkrow(1, state="done", ref="ops#709"),
                mkrow(2, state="ready", ref="ops#709",
                      meta=self._ew_meta(NOW + 7 * 86400))]
        res = self._res(rows, issues=[self._issue(709, 9)])
        self.assertEqual(self._held(res), [])
        self.assertEqual(self._stale(res), [])
        self.assertNotIn("expected_wait_expired",
                         [f["category"] for f in res["findings"]])

    def test_expected_wait_no_hold_no_stale_no_stale_unblocked(self):
        # ops#715 板行 5542：双件齐全未 hold、未到期 ready 行，
        # stale_entity 与 stale_unblocked 均不报；到期只报
        # expected_wait_expired，不叠 stale 双报。
        meta = teamlib.fmt_meta({
            "expected_wait_until": NOW + 7 * 86400,
            "expected_wait_evidence":
                "https://github.com/by940528-sudo/muse-ops/"
                "issues/715"})
        rows = [mkrow(1, state="done", ref="ops#715"),
                mkrow(2, state="ready", ref="ops#715",
                      updated=NOW - 9 * 3600, meta=meta)]
        res = self._res(rows, issues=[self._issue(715, 9)])
        cats = [f["category"] for f in res["findings"]]
        self.assertEqual(self._held(res), [])
        self.assertEqual(self._stale(res), [])
        self.assertNotIn("stale_unblocked", cats)
        self.assertNotIn("expected_wait_expired", cats)
        meta = teamlib.fmt_meta({
            "expected_wait_until": NOW - 60,
            "expected_wait_evidence":
                "https://github.com/by940528-sudo/muse-ops/"
                "issues/715"})
        rows[1] = mkrow(2, state="ready", ref="ops#715",
                        updated=NOW - 9 * 3600, meta=meta)
        res = self._res(rows, issues=[self._issue(715, 9)])
        cats = [f["category"] for f in res["findings"]]
        self.assertEqual(self._stale(res), [])
        self.assertIn("expected_wait_expired", cats)

    def test_expected_wait_missing_piece_still_held_only(self):
        # 双件缺一（只有 until / 只有 evidence）不抑制，
        # 无证据 hold 照常检出（ops#571 检出面不放宽）
        for meta in (self._ew_meta(NOW + 7 * 86400,
                                   evidence=False),
                     self._ew_meta(NOW + 7 * 86400,
                                   with_until=False)):
            rows = [mkrow(1, state="done", ref="ops#709"),
                    mkrow(2, state="ready", ref="ops#709",
                          meta=meta)]
            res = self._res(rows, issues=[self._issue(709, 1)])
            self.assertEqual(
                [f["ref"] for f in self._held(res)], ["ops#709"])
        # 混合：一条双件未到期 + 一条无双件 hold，照常报
        rows = [mkrow(1, state="done", ref="ops#709"),
                mkrow(2, state="ready", ref="ops#709",
                      meta=self._ew_meta(NOW + 7 * 86400)),
                mkrow(3, state="ready", ref="ops#709",
                      meta=self._hold_meta(4))]
        res = self._res(rows, issues=[self._issue(709, 1)])
        self.assertEqual([f["ref"] for f in self._held(res)],
                         ["ops#709"])

    def test_expected_wait_expired_decide_not_held_only(self):
        # 双件齐全已到期：只报 expected_wait_expired（patrol
        # 落 pool decide 再裁），不叠 held_only/stale 双报
        rows = [mkrow(1, state="done", ref="ops#709"),
                mkrow(2, state="ready", ref="ops#709",
                      meta=self._ew_meta(NOW - 60))]
        res = self._res(rows, issues=[self._issue(709, 9)])
        self.assertEqual(self._held(res), [])
        self.assertEqual(self._stale(res), [])
        self.assertIn("expected_wait_expired",
                      [f["category"] for f in res["findings"]])

    def test_missing_hold_at_and_cooldown(self):
        rows = [mkrow(1, state="done", ref="ops#61"),
                mkrow(2, state="doing", ref="ops#61",
                      lease_until=NOW + 3600,
                      meta=teamlib.fmt_meta({"hold": "暂停"}))]
        res = self._res(rows, issues=[self._issue(61, 1)])
        self.assertEqual([f["ref"] for f in self._held(res)],
                         ["ops#61"])
        # 检查行人工 done 后冷却内不叠行，冷却满再报
        def check(detected):
            return mkrow(9, owner="pool", state="done",
                         ref="ops#62", kind="check",
                         src="patrol-held-only:ops#62",
                         updated=detected + 600,
                         meta=teamlib.fmt_meta(
                             {"held_only": "1",
                              "detected_at": detected}))
        rows = [mkrow(1, state="done", ref="ops#62"),
                mkrow(2, state="doing", ref="ops#62",
                      lease_until=NOW + 3600,
                      meta=self._hold_meta(6)),
                check(NOW - 3600)]
        self.assertEqual(self._held(self._res(
            rows, issues=[self._issue(62, 1)])), [])
        rows[-1] = check(NOW - 4 * 3600)
        self.assertEqual([f["ref"] for f in self._held(self._res(
            rows, issues=[self._issue(62, 1)]))], ["ops#62"])

    def test_stale_hold_exemption_expires(self):
        # 无终结行不属 held_only，但 hold 超 1.5h 后 stale 豁免
        # 失效：单静默超窗照报 stale_entity（兜底整类长 hold）
        rows = [mkrow(1, state="doing", ref="ops#63",
                      lease_until=NOW + 3600,
                      meta=self._hold_meta(4))]
        res = self._res(rows, issues=[self._issue(63, 5)])
        self.assertEqual([f["ref"] for f in self._stale(res)],
                         ["ops#63"])
        rows[0] = mkrow(1, state="doing", ref="ops#63",
                        lease_until=NOW + 3600,
                        meta=self._hold_meta(1.5))
        res = self._res(rows, issues=[self._issue(63, 5)])
        self.assertEqual(self._stale(res), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
