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
        self.assertIn("pr_no_review_row", cats)  # exp#7 无 review 行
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

    def test_stuck_expected_waiting_not_counted(self):
        rows = [mkrow(1786, owner="pool", state="ready",
                      updated=NOW - 7200,
                      meta=teamlib.fmt_meta(
                          {"not_before": str(NOW + 2 * 3600)})),
                mkrow(1480, owner="pool", state="ready",
                      blocked_by=[1786], updated=NOW - 7200)]
        snap = snap_of(rows)
        snap["stamp_epochs"] = {}
        res = teamquery.stuck_result(
            snap, NOW, ages={1786: NOW - 5 * 3600}, xrepo={},
            gh_by_ref={})
        self.assertEqual(res["count"], 0)
        self.assertEqual(len(res["expected_waiting"]), 1)
        self.assertEqual(res["expected_waiting"][0]["row_id"], 1786)
        text = "\n".join(teamquery.fmt_stuck(res))
        self.assertIn("预期等待 1 项（不计卡住数）", text)
        self.assertIn("#1786", text)

    def test_stuck_broadcast_expected_waiting_not_counted(self):
        rows = [mkrow(1755, owner="pool", state="ready",
                      title="[全队] 同步，勿认领",
                      updated=NOW - 6 * 3600),
                mkrow(2002, owner="pool", state="ready",
                      updated=NOW - 6 * 3600)]
        snap = snap_of(rows)
        snap["stamp_epochs"] = {}
        res = teamquery.stuck_result(
            snap, NOW,
            ages={1755: NOW - 6 * 3600, 2002: NOW - 6 * 3600},
            xrepo={}, gh_by_ref={})
        self.assertEqual([f["row_id"] for f in res["findings"]], [2002])
        self.assertEqual(len(res["expected_waiting"]), 1)
        self.assertEqual(res["expected_waiting"][0]["kind"],
                         "broadcast")
        text = "\n".join(teamquery.fmt_stuck(res))
        self.assertIn("广播行按设计不认领", text)
        self.assertIn("未关再报", text)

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

    def test_stuck_pr_variants(self):
        # ops#131 两型经 stuck_result 拼合：打回＋新头＋无人接齐报；
        # 结论读不到的 PR 计数披露、不判卡
        rows = [mkrow(1, owner="bai1", state="done", kind="review",
                      ref="pings#37")]
        snap = snap_of(rows)
        snap["stamp_epochs"] = {}
        facts = [{"ref": "pings#37", "author": "bai2",
                  "verdicts": [{"action": "changes", "sha": "abc1234",
                                "reason": "冲突", "ts": NOW - 5000}],
                  "head_ts": NOW - 1000},
                 {"ref": "pings#40", "author": "bai1",
                  "verdicts": None, "head_ts": None}]
        res = teamquery.stuck_result(snap, NOW, ages={}, xrepo={},
                                     gh_by_ref={}, pr_facts=facts)
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("pr_changes_no_rework", cats)
        self.assertIn("pr_head_no_review", cats)
        self.assertEqual(res["disclosures"]["pr_facts_unknown"], 1)
        self.assertEqual(res["schema"], teamlib.QUERY_SCHEMA_VER)
        text = "\n".join(teamquery.fmt_stuck(res))
        self.assertIn("打回无人返工", text)
        self.assertIn("新头无人复审", text)
        self.assertIn("审查结论", text)  # unknown 披露行在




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


if __name__ == "__main__":
    unittest.main(verbosity=2)
