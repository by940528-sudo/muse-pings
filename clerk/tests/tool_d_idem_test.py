#!/usr/bin/env python3
"""工具-D 单一出处加幂等键夹具（by940528-sudo/muse-ops#592 §3-D）。

用法：python3 clerk/tests/tool_d_idem_test.py [-v]
覆盖验收四项：①大小写/全称短名变体同义务只落一行（义务键单点、
文员落盘去重、derive 义务 id 归一）；②关联 PR 未终结不直关
（close_when A 级＋derive close 义务，缺环呈现）；③同指纹巡查
结论不重落行、指纹变化落行回明变化项；④评论＋落行双写同生、
行失败帖不发、帖失败重跑只补帖、形态不全响亮 failed。
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import reconciler  # noqa: E402
import derive as D  # noqa: E402,F401
from rules.close import close_rule  # noqa: E402
from reconciler import apply as iolive  # noqa: E402
import store  # noqa: E402
import patrol  # noqa: E402
import teamlib  # noqa: E402
import boardactivity  # noqa: E402

NOW = 1797000000


def row(**kw):
    r = {"id": 1, "owner": "pool", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "ops#592",
         "title": "工具 D 施工", "updated": NOW, "kind": "work",
         "src": "", "due": 0, "holder": "", "meta": "",
         "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


class ObligationKeyTest(unittest.TestCase):
    def test_ref_and_title_variants_same_key(self):
        base = teamlib.obligation_key(
            "pool", "ops#592", "[工具-D] 单一出处！", "work")
        for ref in ("by940528-sudo/muse-ops#592", "MUSE-OPS#592",
                    "Ops#592", "by940528-sudo/Muse-Ops#592"):
            self.assertEqual(
                teamlib.obligation_key(
                    "POOL", ref, "工具-d 单一出处", "WORK"), base, ref)

    def test_distinct_obligations_distinct_keys(self):
        a = teamlib.obligation_key("pool", "ops#592", "施工", "work")
        self.assertNotEqual(a, teamlib.obligation_key(
            "bai5", "ops#592", "施工", "work"))
        self.assertNotEqual(a, teamlib.obligation_key(
            "pool", "ops#593", "施工", "work"))
        self.assertNotEqual(a, teamlib.obligation_key(
            "pool", "ops#592", "施工", "check"))
        self.assertEqual(teamlib.obligation_key("pool", "", ""), "")

    def test_legacy_row_matched_by_recomputed_key(self):
        # 存量行无 meta.idem：现算键命中同义务变体
        legacy = row(ref="by940528-sudo/muse-ops#592",
                     title="工具 D 施工；" + teamlib.AUTO_ROW_ADVANCE_DUTY)
        key = teamlib.obligation_key("pool", "OPS#592", "工具-D 施工",
                                     "work")
        self.assertEqual(
            [r["id"] for r in teamlib.same_obligation_rows(
                [legacy], key)], [1])

    def test_explicit_idem_row_only_exact_key(self):
        # 首审返工 F2：显式区分行不被现算自动键误命中（add 合并/
        # done 批量销账/文员去重共用 same_obligation_rows 单点），
        # 精确显式键仍命中；存量旧哈希行维持现算兜底。
        auto = teamlib.obligation_key("pool", "ops#592", "工具 D 施工",
                                      "work")
        explicit = row(id=2, meta="idem=distinct-1;idem_explicit=1")
        legacy = row(id=3, meta="idem=oldhash00000000")
        self.assertEqual(
            [r["id"] for r in teamlib.same_obligation_rows(
                [explicit, legacy], auto)], [3])
        self.assertEqual(
            [r["id"] for r in teamlib.same_obligation_rows(
                [explicit, legacy], "distinct-1")], [2])

    def test_derive_obligation_id_normalized(self):
        a = D._ob("review", "pr", "by940528-sudo/muse-pings#220",
                  NOW, pool=True)
        b = D._ob("REVIEW", "PR", "PINGS#220", NOW, pool=True)
        self.assertEqual(a["id"], b["id"])


class FakeTransport:
    def __init__(self, put_status=201, post_status=201):
        self.files = {}
        self.comments = []
        self.put_status = put_status
        self.post_status = post_status

    def put_contents(self, repo, path, content, message, sha=None, branch=None):
        if self.put_status in (200, 201):
            self.files[path] = content
        return self.put_status, {}

    def list_comments(self, repo, number):
        return 200, [{"body": b} for b in self.comments]

    def post_comment(self, repo, number, body):
        if self.post_status in (200, 201):
            self.comments.append(body)
        return self.post_status, {}


def dw_action():
    return reconciler.double_write_action(
        "b-proposal", "提议双写",
        {"owner": "pool", "state": "ready", "ref": "ops#700",
         "kind": "check", "src": "b-proposal-700",
         "title": "[文员B级提议] ops#700 判关单提议"},
        {"repo": "muse-ops", "number": 700, "key": "dw-test-700",
         "body": "[文员] 提议正文"},
        draft="提议依据")


class IoliveDedupDoubleWriteTest(unittest.TestCase):
    def test_clerk_row_variant_deduped(self):
        # ①文员落盘：同义务大小写/全称变体已有活行，不落第二张
        existing = row(ref="ops#592", title="工具 D 施工")
        ft = FakeTransport()
        act = {"kind": "x", "text": "x", "writes": 1, "draft": None,
               "row": {"owner": "pool", "state": "ready",
                       "ref": "by940528-sudo/MUSE-OPS#592",
                       "kind": "work", "src": "other-src",
                       "title": "工具-D：施工！"}}
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([act], [existing], {}, NOW)
        self.assertEqual(res["written"], [])
        self.assertEqual(res["skipped_dup"], ["other-src"])
        self.assertEqual(ft.files, {})

    def test_clerk_new_row_stamps_created_at(self):
        # 板行 7338 归因回归：文员自动行须机械落 created_at
        # （与 team add 同口径），否则 substantive_activity_at=0、
        # 静默起算回退单据 updated_at，新生检查行出生即被判
        # 静默超阈值。已有 created_at 不覆盖。
        ft = FakeTransport()
        act = {"kind": "x", "text": "x", "writes": 1, "draft": None,
               "row": {"owner": "pool", "state": "ready",
                       "ref": "ops#856", "kind": "check",
                       "src": "origin-check-856",
                       "title": "[检] origin 机读头缺失"}}
        res = iolive.ActionApplier(
            store.Store(ft), board_branch="main").apply(
                [act], [], {}, NOW)
        self.assertEqual(len(res["written"]), 1)
        landed = res["rows"][-1]
        self.assertEqual(
            teamlib.parse_meta(landed["meta"]).get("created_at"),
            str(NOW))
        self.assertIn(f"created_at={NOW}",
                      list(ft.files.values())[0])
        # 静默起算认落行时刻，不回退到单据旧 updated_at
        activity, since = boardactivity.stale_baseline(
            NOW - 7200, [landed], {landed["id"]: landed}, (), NOW)
        self.assertEqual((activity, since), (NOW, NOW))
        # 载荷自带 created_at 时保留原值
        ft2 = FakeTransport()
        act2 = {"kind": "x", "text": "x", "writes": 1, "draft": None,
                "row": {"owner": "pool", "state": "ready",
                        "ref": "ops#857", "kind": "check",
                        "src": "origin-check-857",
                        "title": "[检] origin 机读头缺失二",
                        "meta": f"created_at={NOW - 60}"}}
        res2 = iolive.ActionApplier(
            store.Store(ft2), board_branch="main").apply(
                [act2], [], {}, NOW)
        self.assertEqual(
            teamlib.parse_meta(
                res2["rows"][-1]["meta"]).get("created_at"),
            str(NOW - 60))

    def test_double_write_row_and_comment_together(self):
        ft = FakeTransport()
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([dw_action()], [], {}, NOW)
        self.assertEqual(len(res["written"]), 1)
        self.assertEqual(res["commented"], [700])
        self.assertEqual(res["failed"], [])
        written = list(ft.files.values())[0]
        self.assertIn("idem=", written)
        self.assertIn("clerk:dw-test-700", ft.comments[0])

    def test_double_write_row_failure_no_comment(self):
        ft = FakeTransport(put_status=500)
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([dw_action()], [], {}, NOW)
        self.assertEqual(ft.comments, [])
        self.assertIn(("double-write", "row-failed-comment-skipped"),
                      res["failed_detail"])

    def test_double_write_comment_failure_retry_only_comment(self):
        ft = FakeTransport(post_status=500)
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([dw_action()], [], {}, NOW)
        self.assertEqual(len(res["written"]), 1)
        self.assertEqual(ft.comments, [])
        # 重跑同一动作：行去重命中不双落，只补帖
        ft.post_status = 201
        rows = [row(id=res["written"][0], ref="ops#700",
                    kind="check", src="b-proposal-700",
                    title="[文员B级提议] ops#700 判关单提议")]
        res2 = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([dw_action()], rows, {},
                                            NOW)
        self.assertEqual(res2["written"], [])
        self.assertEqual(res2["commented"], [700])
        self.assertEqual(len(ft.comments), 1)

    def test_double_write_invalid_shape_fails_loud(self):
        act = {"kind": "x", "text": "半截", "writes": 1,
               "row": {"owner": "pool", "title": "行"},
               "comment": {"number": 700, "body": "帖"}}  # 缺 key
        ft = FakeTransport()
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([act], [], {}, NOW)
        self.assertEqual(ft.files, {})
        self.assertEqual(ft.comments, [])
        self.assertIn(("double-write", "invalid-shape-row-or-comment"),
                      res["failed_detail"])
        with self.assertRaises(ValueError):
            reconciler.double_write_action(
                "x", "半截", {"owner": "pool"},
                {"number": 1, "body": "b", "key": "k"})


    def test_explicit_idem_payload_not_deduped_by_auto_row(self):
        # 首审返工 F2 文员面：载荷自带显式键与同标题自动行并存，
        # 落盘带显式标记；同显式键重跑去重。
        existing = row(ref="ops#592", title="工具 D 施工")
        ft = FakeTransport()
        act = {"kind": "x", "text": "x", "writes": 1, "draft": None,
               "row": {"owner": "pool", "state": "ready",
                       "ref": "ops#592", "kind": "work",
                       "src": "explicit-src", "title": "工具 D 施工",
                       "meta": "idem=distinct-9"}}
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([act], [existing], {}, NOW)
        self.assertEqual(len(res["written"]), 1)
        self.assertIn("idem_explicit=1", list(ft.files.values())[0])
        landed = row(id=res["written"][0],
                     meta="idem=distinct-9;idem_explicit=1")
        res2 = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([act], [landed], {}, NOW)
        self.assertEqual(res2["written"], [])
        self.assertEqual(res2["skipped_dup"], ["explicit-src"])

    def test_double_write_missing_repo_fails_loud(self):
        # 首审返工 F3：comment 缺 repo 两处同口径响亮失败，
        # 不静默回退本仓发帖。
        with self.assertRaises(ValueError):
            reconciler.double_write_action(
                "x", "半截", {"owner": "pool", "title": "行"},
                {"number": 700, "body": "帖", "key": "k"})
        act = {"kind": "x", "text": "半截", "writes": 1,
               "row": {"owner": "pool", "title": "行"},
               "comment": {"number": 700, "body": "帖", "key": "k"}}
        ft = FakeTransport()
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([act], [], {}, NOW)
        self.assertEqual(ft.files, {})
        self.assertEqual(ft.comments, [])
        self.assertIn(("double-write", "invalid-shape-row-or-comment"),
                      res["failed_detail"])


class ClosePrDimensionTest(unittest.TestCase):
    def test_open_linked_prs(self):
        prs = [{"repo": "by940528-sudo/muse-pings", "number": 220,
                "state": "open", "title": "施工",
                "body": "关联：by940528-sudo/muse-ops#592"},
               {"repo": "by940528-sudo/muse-pings", "number": 221,
                "state": "closed", "merged_at": "2026-12-18T00:00:00Z",
                "title": "已合", "body": "Closes "
                "by940528-sudo/muse-ops#592"},
               {"repo": "by940528-sudo/muse-pings", "number": 222,
                "state": "open", "title": "顺带提及 ops#592",
                "body": "正文提及 by940528-sudo/muse-ops#592 一句"}]
        self.assertEqual(
            close_rule({"prs": prs},
                       ref="by940528-sudo/muse-ops#592")
            ["open_linked_prs"],
            ["pings#220"])

    def test_close_when_blocked_by_open_linked_pr(self):
        # ②close_when 全真但关联 PR 未终结：不直关，noop 呈现缺环
        from close_when_test import ev, issue, merged_pr, kinds
        e = ev([issue(700)], comments={"700": []},
               merged={"muse-trpg": [merged_pr()]},
               open_prs={"muse-pings": [{
                   "number": 220, "title": "施工",
                   "body": "关联：by940528-sudo/muse-ops#700"}]})
        inputs = reconciler._close_scan_inputs(e, NOW)
        inputs["scan"]["board_done_ok"] = False
        a = close_rule(board=[], **inputs)["actions"]
        self.assertNotIn("close-issue", kinds(a))
        self.assertTrue(any("关联 PR 未终结" in x["text"]
                            and "pings#220" in x["text"] for x in a))


class PatrolFingerprintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.board = os.path.join(self.tmp.name, "board")
        self.arch = os.path.join(self.tmp.name, "board-archive")
        os.makedirs(self.board)
        os.makedirs(self.arch)

    def tearDown(self):
        self.tmp.cleanup()

    def payload(self, ref="ops#1"):
        return {"count": 1, "findings": [{
            "category": "stale_unblocked", "row_id": 9,
            "owner": "bai5", "ref": ref, "waiting_on": "等处置"}],
            "expected_waiting": [], "disclosures": {}}

    def test_same_fp_suppressed_changed_redrops_with_diff(self):
        p1 = self.payload()
        h1 = patrol.findings_hash(p1)
        act = patrol.apply_board(self.board, teamlib.load_board_dir(self.arch), True, h1, NOW,
                                 inputs=patrol.findings_inputs(p1))
        self.assertEqual(act["action"], "added")
        # 人工核销 done 后同指纹不重落
        rows = teamlib.load_board_dir(self.board)
        rows[0]["state"] = "done"
        with open(os.path.join(self.board, f"{rows[0]['id']}.tsv"),
                  "w", encoding="utf-8") as f:
            f.write(teamlib.dump_row(rows[0]))
        act2 = patrol.apply_board(self.board, teamlib.load_board_dir(self.arch), True, h1,
                                  NOW + 60,
                                  inputs=patrol.findings_inputs(p1))
        self.assertEqual(act2["action"], "suppressed_fp")
        # 指纹变化落新行并回明变化项
        p2 = self.payload(ref="ops#2")
        h2 = patrol.findings_hash(p2)
        act3 = patrol.apply_board(self.board, teamlib.load_board_dir(self.arch), True, h2,
                                  NOW + 120,
                                  inputs=patrol.findings_inputs(p2))
        self.assertEqual(act3["action"], "added")
        new = [r for r in teamlib.load_board_dir(self.board)
               if r["id"] == act3["row_id"]][0]
        meta = teamlib.parse_meta(new["meta"])
        self.assertEqual(meta.get("patrol_changed"), "findings")
        self.assertIn("变化项", new["next"])

    def test_finding_row_fp_suppressed(self):
        p = {"findings": [{"category": "stale_entity",
                           "ref": "ops#77", "entity_kind": "issue",
                           "entity_title": "久未更新单",
                           "entity_updated_at": NOW - 9000}],
             "disclosures": {}}
        acts = patrol.apply_finding_rows(self.board, teamlib.load_board_dir(self.arch), p,
                                         NOW, "stale_entity")
        self.assertEqual([a["action"] for a in acts], ["added"])
        rows = teamlib.load_board_dir(self.board)
        rows[0]["state"] = "done"
        with open(os.path.join(self.board, f"{rows[0]['id']}.tsv"),
                  "w", encoding="utf-8") as f:
            f.write(teamlib.dump_row(rows[0]))
        acts2 = patrol.apply_finding_rows(self.board, teamlib.load_board_dir(self.arch), p,
                                          NOW + 60, "stale_entity")
        self.assertEqual([a["action"] for a in acts2],
                         ["suppressed_fp"])


if __name__ == "__main__":
    unittest.main()
