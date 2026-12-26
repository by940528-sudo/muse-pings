#!/usr/bin/env python3
"""pool 可认领性状态表达四项夹具（板行 10331 裁定、10337 实施，
证据 by940528-sudo/muse-ops#286 归因帖 8073201492 与裁定帖
8073625929）：
①correct-meta ref_anchor=evidence 补登（10155 形态）；
②poolqueue 容量分列归因存量/能力门 confirmed+suspected/
真可认领、team add --capability 与 correct-meta capability；
③assignable/over 排除 bai0；
④审查行 ref PR 已 merged 自动派生 escape close 提议
（10289 形态）。
用法：python3 clerk/tests/pool_claimability_test.py [-v]"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)

import boardactivity  # noqa: E402
import patrol  # noqa: E402
import poolqueue  # noqa: E402
import stuckloop  # noqa: E402
import teamgraph  # noqa: E402
import teamlib  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

NOW = 1798204800  # 2026-12-26 03:20 JST 前后形态时刻
REASON = ("https://github.com/by940528-sudo/muse-ops/issues/286"
          "#issuecomment-8073201492")


def mkrow(rid, owner="pool", state="ready", kind="work", ref=None,
          updated=NOW - 7200, blocked_by=(), meta="", src="",
          title=None, holder="", lease_until=0):
    return {"id": rid, "owner": owner, "state": state,
            "blocked_by": list(blocked_by),
            "lease_until": lease_until, "gen": 1,
            "ref": ref or f"ops#{1000 + rid}",
            "title": title or f"行 {rid}", "updated": updated,
            "kind": kind, "src": src, "due": 0, "holder": holder,
            "meta": meta, "branch": "", "next": "", "wo": ""}


def stuck(rows, gh_by_ref=None, stamps=None):
    epochs, meta = stamps or ({}, {})
    findings, disc = teamgraph.stuck_findings(
        teamgraph.build_index(rows), rows, rows, epochs, NOW,
        stamp_meta=meta, gh_by_ref=gh_by_ref)
    return findings, disc


class RefAnchorBackfillTest(unittest.TestCase):
    """① 10155 形态：行 created 早于 ref 关闭、义务存活，
    补标前 board_gh_conflict、补标后消解。"""

    def row10155(self):
        return mkrow(10155, ref="tssl#230", title="F53 dev 部署确认",
                     meta=teamlib.fmt_meta(
                         {"created_at": str(NOW - 86400)}))

    def gh(self):
        return {"tssl#230": {"state": "closed", "merged": False,
                             "is_pr": True,
                             "closed_at": "2026-12-25T12:00:00Z"}}

    def test_10155_backfill_clears_conflict(self):
        rows = [self.row10155()]
        findings, _ = stuck(rows, self.gh())
        self.assertIn("board_gh_conflict",
                      [f["category"] for f in findings])
        r, old, new, _w = team.apply_correct_meta(
            rows, "bai8", 10155, "ref_anchor", "evidence",
            reason=REASON, t=NOW)
        self.assertEqual((old, new), ("", "evidence"))
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["ref_anchor"], "evidence")
        self.assertEqual(meta["corrected_key"], "ref_anchor")
        self.assertEqual(meta["corrected_by"], "bai8")
        self.assertEqual(meta["corrected_reason"], REASON)
        findings, _ = stuck(rows, self.gh())
        self.assertNotIn("board_gh_conflict",
                         [f["category"] for f in findings])

    def test_illegal_noop_done_and_reason_guards(self):
        rows = [self.row10155()]
        for bad in ("delivery", "", "Evidence", "none"):
            with self.assertRaises(team.BusinessError):
                team.apply_correct_meta(
                    rows, "bai8", 10155, "ref_anchor", bad,
                    reason=REASON, t=NOW)
        with self.assertRaises(team.BusinessError):  # reason 必填链接
            team.apply_correct_meta(
                rows, "bai8", 10155, "ref_anchor", "evidence",
                reason="", t=NOW)
        team.apply_correct_meta(rows, "bai8", 10155, "ref_anchor",
                                "evidence", reason=REASON, t=NOW)
        with self.assertRaises(team.BusinessError):  # no-op 硬拒
            team.apply_correct_meta(
                rows, "bai8", 10155, "ref_anchor", "evidence",
                reason=REASON, t=NOW)
        done = [mkrow(7, state="done")]
        with self.assertRaises(team.BusinessError):  # done 硬拒
            team.apply_correct_meta(
                done, "bai8", 7, "ref_anchor", "evidence",
                reason=REASON, t=NOW)


class CapabilityMarkerTest(unittest.TestCase):
    """② 标记入口：add --capability 落 meta、correct-meta
    capability 补登转 confirmed，非法 slug 硬拒。"""

    def test_correct_meta_capability(self):
        rows = [mkrow(9932, title="migration 部署需 Supabase MCP")]
        r, _o, new, _w = team.apply_correct_meta(
            rows, "bai8", 9932, "capability",
            "supabase-mcp-deploy", reason=REASON, t=NOW)
        self.assertEqual(new, "supabase-mcp-deploy")
        self.assertEqual(teamlib.parse_meta(r["meta"])["capability"],
                         "supabase-mcp-deploy")
        with self.assertRaises(team.BusinessError):  # no-op
            team.apply_correct_meta(
                rows, "bai8", 9932, "capability",
                "supabase-mcp-deploy", reason=REASON, t=NOW)
        # 多 slug 补登规范化去重排序落行（板行 10710）
        rows2 = [mkrow(10484, title="再部署＋GM/PL 确认")]
        r, _o, new, _w = team.apply_correct_meta(
            rows2, "bai8", 10484, "capability",
            "sw25-pl-dev-login,supabase-mcp-deploy,"
            "sw25-pl-dev-login", reason=REASON, t=NOW)
        self.assertEqual(
            new, "supabase-mcp-deploy,sw25-pl-dev-login")
        self.assertEqual(teamlib.parse_meta(r["meta"])["capability"],
                         new)
        with self.assertRaises(team.BusinessError):  # 规范同值 no-op
            team.apply_correct_meta(
                rows2, "bai8", 10484, "capability",
                "sw25-pl-dev-login,supabase-mcp-deploy",
                reason=REASON, t=NOW)
        for bad in ("Supabase MCP", "-x", "a b", "", "a--b",
                    "supabase-mcp-deploy,Bad Slug",
                    "supabase-mcp-deploy,", ",supabase-mcp-deploy"):
            with self.assertRaises(team.BusinessError):
                team.apply_correct_meta(
                    [mkrow(1)], "bai8", 1, "capability", bad,
                    reason=REASON, t=NOW)
        with self.assertRaises(team.BusinessError):  # done 硬拒
            team.apply_correct_meta(
                [mkrow(2, state="done")], "bai8", 2, "capability",
                "supabase-mcp-deploy", reason=REASON, t=NOW)

    def test_add_capability_marker_and_guard(self):
        orig = (team.begin, team.transact_rows)
        rows = []
        team.begin = lambda me, write_stamp=False: NOW

        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}
        team.transact_rows = fake_transact
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = team.cmd_add(
                    "bai8", "pool", "dev migration 部署", "ops#1037",
                    [], kind="work",
                    capability="supabase-mcp-deploy")
            self.assertEqual(rc, 0)
            self.assertEqual(
                teamlib.parse_meta(rows[-1]["meta"])["capability"],
                "supabase-mcp-deploy")
            self.assertIn("capability", out.getvalue())
            self.assertIn("--capability",
                          team.COMMANDS["add"].usage)
            self.assertIn("--capability",
                          team.COMMANDS["add"].value_flags)
            with self.assertRaises(team.BusinessError):
                team.cmd_add("bai8", "pool", "x", "ops#1", [],
                             capability="Bad Slug")
            with self.assertRaises(team.BusinessError):
                team.cmd_add(
                    "bai8", "pool", "y", "ops#1", [],
                    capability="supabase-mcp-deploy,Bad Slug")
            # 多 slug add 规范化落行
            with contextlib.redirect_stdout(io.StringIO()):
                team.cmd_add(
                    "bai8", "pool", "再部署＋GM/PL 确认", "ops#1072",
                    [], kind="work",
                    capability="sw25-pl-dev-login,"
                               "supabase-mcp-deploy")
            self.assertEqual(
                teamlib.parse_meta(rows[-1]["meta"])["capability"],
                "supabase-mcp-deploy,sw25-pl-dev-login")
        finally:
            team.begin, team.transact_rows = orig


class ExcludedBackfillTest(unittest.TestCase):
    """⑤ correct-meta excluded 只增不减补登（板行 10714）：
    存量行作者排除只在标题散文时补进 meta 机读面。"""

    REASON = ("https://github.com/by940528-sudo/muse-ops"
              "/issues/1068#issuecomment-8088805601")

    def test_10624_backfill_merges_dedups_and_holders(self):
        rows = [mkrow(10624, kind="check", meta=teamlib.fmt_meta(
            {"excluded": "bai15",
             "capability": "sw25-dev-gm-pl-login"}))]
        r, old, new, _w = team.apply_correct_meta(
            rows, "bai15", 10624, "excluded", "bai12,bai15,bai12",
            reason=self.REASON, t=NOW)
        self.assertEqual((old, new), ("bai15", "bai15,bai12"))
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["excluded"], "bai15,bai12")
        self.assertEqual(meta["corrected_key"], "excluded")
        self.assertEqual(meta["corrected_from"], "bai15")
        self.assertEqual(meta["corrected_reason"], self.REASON)
        self.assertEqual(teamlib.row_excluded(r), ["bai15", "bai12"])
        epochs = {"bai9": NOW, "bai12": NOW}
        smeta = {n: {"capability_slugs": "sw25-dev-gm-pl-login",
                     "used_pct": "10",
                     "reset_at": str(NOW + 6 * 86400)}
                 for n in epochs}
        self.assertEqual(boardactivity.capability_holders(
            "sw25-dev-gm-pl-login", epochs, smeta, NOW,
            excluded=teamlib.row_excluded(r)), ["bai9"])

    def test_removal_rejected_row_unchanged(self):
        row = mkrow(7, meta=teamlib.fmt_meta(
            {"excluded": "bai15,bai9"}))
        before = row["meta"]
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta(
                [row], "bai8", 7, "excluded", "bai12,bai15",
                reason=self.REASON, t=NOW)
        self.assertEqual(row["meta"], before)

    def test_illegal_values_rejected(self):
        for bad in ("", "bai", "bai12,", ",bai12", "bai12,,bai15",
                    "pool", "Bai12", "bai-1", "bai12 bai15",
                    "bai12;bai15"):
            with self.assertRaises(team.BusinessError, msg=bad):
                team.apply_correct_meta(
                    [mkrow(1)], "bai8", 1, "excluded", bad,
                    reason=self.REASON, t=NOW)

    def test_noop_done_and_reason_guards(self):
        rows = [mkrow(7, meta=teamlib.fmt_meta(
            {"excluded": "bai15"}))]
        for value in ("bai15", "bai15,bai15"):
            with self.assertRaises(team.BusinessError):  # no-op
                team.apply_correct_meta(
                    rows, "bai8", 7, "excluded", value,
                    reason=self.REASON, t=NOW)
        with self.assertRaises(team.BusinessError):  # reason 必填
            team.apply_correct_meta(
                rows, "bai8", 7, "excluded", "bai12,bai15",
                reason="", t=NOW)
        with self.assertRaises(team.BusinessError):  # done 硬拒
            team.apply_correct_meta(
                [mkrow(8, state="done")], "bai8", 8, "excluded",
                "bai12", reason=self.REASON, t=NOW)

    def test_legacy_exclude_folded_and_protected(self):
        rows = [mkrow(9, meta=teamlib.fmt_meta(
            {"excluded": "bai15", "exclude": "bai9"}))]
        with self.assertRaises(team.BusinessError):  # 缺存量 bai9
            team.apply_correct_meta(
                rows, "bai8", 9, "excluded", "bai12,bai15",
                reason=self.REASON, t=NOW)
        r, old, new, _w = team.apply_correct_meta(
            rows, "bai8", 9, "excluded", "bai9,bai12,bai15",
            reason=self.REASON, t=NOW)
        self.assertEqual((old, new),
                         ("bai15,bai9", "bai15,bai9,bai12"))
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["excluded"], "bai15,bai9,bai12")
        self.assertNotIn("exclude", meta)

    def test_empty_existing_backfill(self):
        rows = [mkrow(10)]
        r, old, new, _w = team.apply_correct_meta(
            rows, "bai8", 10, "excluded", "bai12",
            reason=self.REASON, t=NOW)
        self.assertEqual((old, new), ("", "bai12"))
        self.assertEqual(teamlib.row_excluded(r), ["bai12"])


def stamps(names_ok=(), names_over=()):
    epochs, meta = {}, {}
    for name in names_ok:
        epochs[name] = NOW
        meta[name] = {"used_pct": "10",
                      "reset_at": str(NOW + 6 * 86400)}
    for name in names_over:
        epochs[name] = NOW
        meta[name] = {"used_pct": "90",
                      "reset_at": str(NOW + 6 * 86400)}
    return epochs, meta


class CapacityBreakdownTest(unittest.TestCase):
    """②③ 容量分列互斥求和、suspected 不抑制认领、
    assignable/over 排除 bai0、constrained 分子不改。"""

    def board50(self):
        """归因帖 50 行形态：部署能力门 18（2 confirmed＋
        16 suspected）＋归因存量 9＋真可认领 23。"""
        rows = []
        for i in range(9):  # 归因存量
            rows.append(mkrow(
                200 + i, kind="check",
                src=f"patrol-stale-row:{900 + i}",
                title=f"[行级久未动归因] 板行 #{900 + i}"))
        for i in range(2):  # confirmed 能力门
            rows.append(mkrow(
                300 + i, title=f"dev 部署确认 {i}",
                meta=teamlib.fmt_meta(
                    {"capability": "supabase-mcp-deploy"})))
        for i in range(16):  # suspected 能力门
            rows.append(mkrow(320 + i,
                              title=f"migration 適用とデプロイ {i}"))
        for i in range(23):  # 真可认领
            rows.append(mkrow(400 + i, title=f"实质 work {i}"))
        return rows

    def test_breakdown_sums_to_depth(self):
        rows = self.board50()
        epochs, meta = stamps(("bai0", "bai8", "bai9", "bai13"),
                              ("bai1", "bai2"))
        cap = poolqueue.pool_queue_capacity(rows, epochs, meta, NOW)
        self.assertEqual(cap["pool_ready_depth"], 50)
        self.assertEqual(cap["attribution_count"], 9)
        self.assertEqual(cap["capability_confirmed_count"], 2)
        self.assertEqual(cap["capability_suspected_count"], 16)
        self.assertEqual(cap["capability_count"], 18)
        self.assertEqual(cap["claimable_count"], 23)
        self.assertEqual(
            cap["attribution_count"] + cap["capability_count"]
            + cap["claimable_count"], cap["pool_ready_depth"])
        self.assertEqual(len(cap["capability_suspected_row_ids"]), 16)

    def test_attribution_precedence_and_bad_capability(self):
        rows = [mkrow(1, kind="check", src="patrol-stale-row:9",
                      title="[行级久未动归因] migration 部署",
                      meta=teamlib.fmt_meta(
                          {"capability": "supabase-mcp-deploy"})),
                mkrow(2, title="普通活",
                      meta=teamlib.fmt_meta(
                          {"capability": "Bad Slug"}))]
        bd = poolqueue.queue_breakdown(rows)
        # 归因优先于能力门；坏 slug 不冒充 confirmed
        self.assertEqual(bd["attribution_row_ids"], [1])
        self.assertEqual(bd["claimable_row_ids"], [2])
        # 多 slug confirmed 分列；任一分量坏整值不 confirmed
        rows = [mkrow(3, title="双能力活", meta=teamlib.fmt_meta(
                    {"capability": "supabase-mcp-deploy,"
                                   "sw25-pl-dev-login"})),
                mkrow(4, title="坏分量活", meta=teamlib.fmt_meta(
                    {"capability": "supabase-mcp-deploy,Bad"}))]
        bd = poolqueue.queue_breakdown(rows)
        self.assertEqual(bd["capability_confirmed_row_ids"], [3])
        self.assertEqual(bd["claimable_row_ids"], [4])

    def test_suspected_not_suppressed_from_claim(self):
        row = mkrow(320, title="migration 適用とデプロイ")
        self.assertTrue(poolqueue.capability_suspected(row))
        # 実機/スマホ标题进 suspected 分列（出处见 registry）
        self.assertTrue(poolqueue.capability_suspected(
            mkrow(321, title="実機確認")))
        self.assertTrue(poolqueue.capability_suspected(
            mkrow(322, title="スマホで確認")))
        # 登录/ログイン标题进 suspected 分列（出处见 registry）
        self.assertTrue(poolqueue.capability_suspected(
            mkrow(323, title="需已存登录持有者确认")))
        self.assertTrue(poolqueue.capability_suspected(
            mkrow(324, title="ログイン済みブラウザで確認")))
        ok, no = team.pool_split([row], "bai8", None, NOW)
        self.assertEqual([r["id"] for r in ok], [320])
        self.assertEqual(no, [])

    def test_bai0_excluded_assignable_and_over(self):
        rows = self.board50()
        # bai0 戳新鲜额度 ok、bai1 over、bai8 可派
        epochs, meta = stamps(("bai0", "bai8"), ("bai1",))
        epochs["bai0"] = NOW
        cap = poolqueue.pool_queue_capacity(rows, epochs, meta, NOW)
        self.assertEqual(cap["assignable"], ["bai8"])
        self.assertNotIn("bai0", cap["over"])
        # bai0 也 over 时同样排除
        epochs, meta = stamps(("bai8",), ("bai0", "bai1"))
        cap = poolqueue.pool_queue_capacity(rows, epochs, meta, NOW)
        self.assertEqual(cap["over"], ["bai1"])
        # constrained 分子仍总深度：深度 50 > 4×可派 1
        self.assertTrue(cap["constrained"])

    def test_breakdown_presented_in_lines_and_title(self):
        rows = self.board50()
        epochs, meta = stamps(("bai8",), ("bai1", "bai2"))
        findings, disc = stuck(rows, stamps=(epochs, meta))
        queue = disc["pool_queue"]
        self.assertTrue(queue["constrained"])
        for line in (poolqueue.stuck_line(queue),
                     poolqueue.decide_reason(queue),
                     "\n".join(poolqueue.inbox_lines(queue))):
            self.assertIn("归因存量 9", line)
            self.assertIn("能力门 18", line)
            self.assertIn("真可认领 23", line)
        with tempfile.TemporaryDirectory() as td:
            board = os.path.join(td, "board")
            act = poolqueue.apply_row(
                board, [], {"disclosures": {"pool_queue": queue}},
                NOW, lambda *a: {})
            self.assertEqual(act["action"], "added")
            agg = teamlib.load_board_dir(board)[0]
            self.assertIn("归因存量 9", agg["title"])
            self.assertIn("真可认领 23", agg["title"])
            ameta = teamlib.parse_meta(agg["meta"])
            self.assertEqual(ameta["claimable_count"], "23")
            self.assertEqual(ameta["capability_suspected_count"],
                             "16")


class MergedReviewEscapeTest(unittest.TestCase):
    """④ 10289 形态：复审行 ref 已 merged 自动派生 escape
    close 提议，confirm 后 done 解锁下游；反例不派生。"""

    def board(self):
        return [
            # 板面 kind 登记表只有 review（复审行同落 review），
            # re-review 是 derive 义务 kind、候选判读两认
            mkrow(10289, kind="review", ref="tssl#233",
                  title="复审 tssl#233"),
            mkrow(10221, blocked_by=[10289], title="F31-B 下游"),
        ]

    def gh(self, merged=True, state="closed"):
        return {"tssl#233": {"state": state, "merged": merged,
                             "is_pr": True,
                             "closed_at": "2026-12-25T16:48:00Z"}}

    def write_board(self, board, rows):
        os.makedirs(board, exist_ok=True)
        for r in rows:
            with open(os.path.join(board, f"{r['id']}.tsv"), "w",
                      encoding="utf-8") as fh:
                fh.write(teamlib.dump_row(r))

    def test_10289_proposal_then_confirm_done(self):
        rows = self.board()
        findings, disc = stuck(rows, self.gh())
        cands = disc["merged_review_escape_candidates"]
        self.assertEqual([c["row_id"] for c in cands], [10289])
        self.assertTrue(cands[0]["pr_url"].endswith("/pull/233"))
        with tempfile.TemporaryDirectory() as td:
            board = os.path.join(td, "board")
            self.write_board(board, rows)
            acts = stuckloop.derive_merged_review_escape(
                board, cands, NOW)
            self.assertEqual(acts[0]["action"], "proposed")
            row = {r["id"]: r
                   for r in teamlib.load_board_dir(board)}[10289]
            meta = teamlib.parse_meta(row["meta"])
            self.assertEqual(meta["escape_proposal_mode"], "close")
            self.assertEqual(meta["escape_proposal_by"], "patrol")
            self.assertTrue(
                meta["escape_proposal_reason"].endswith("/pull/233"))
            self.assertEqual(row["state"], "ready")  # 只提议不自动关
            # 幂等：再派生不覆盖、不重复
            acts = stuckloop.derive_merged_review_escape(
                board, cands, NOW + 60)
            self.assertEqual(acts[0]["action"], "exists")
            # 提议待确认期间不再报 board_gh_conflict
            rows2 = teamlib.load_board_dir(board)
            findings, disc2 = stuck(rows2, self.gh())
            self.assertNotIn(
                "board_gh_conflict",
                [f["category"] for f in findings
                 if f.get("row_id") == 10289])
            self.assertNotIn("merged_review_escape_candidates",
                             disc2)
            # 第二名成员 confirm 生效 done，下游解锁
            rows3 = teamlib.load_board_dir(board)
            r = {x["id"]: x for x in rows3}[10289]
            m = teamlib.parse_meta(r["meta"])
            changed, _new, _closed = stuckloop._escape_confirm(
                rows3, r, m, "bai8", NOW + 120,
                team.BusinessError, ())
            self.assertEqual(r["state"], "done")
            self.assertIn(10289, changed)
            downstream = {x["id"]: x for x in rows3}[10221]
            self.assertTrue(
                teamgraph._unblocked(
                    downstream, {x["id"]: x for x in rows3}, ()))

    def test_stock_row_auto_closed_post_merge_review_kept(self):
        # 板行 10798：合入前存量审查行自动 done；合入后落行
        # 的补审行义务保留不进候选；合入前落行但题含补审
        # 只提议不自动关。
        closed = 1798217280  # 2026-12-25T16:48:00Z
        rows = [
            mkrow(1, kind="review", ref="tssl#233",
                  title="复审 tssl#233",
                  meta=teamlib.fmt_meta(
                      {"created_at": str(closed - 3600)})),
            mkrow(2, kind="review", ref="tssl#233",
                  title="[补审] tssl#233 合入后补审",
                  meta=teamlib.fmt_meta(
                      {"created_at": str(closed + 3600)})),
            mkrow(3, kind="review", ref="tssl#233",
                  title="[补审] tssl#233",
                  meta=teamlib.fmt_meta(
                      {"created_at": str(closed - 3600)})),
        ]
        _f, disc = stuck(rows, self.gh())
        cands = disc["merged_review_escape_candidates"]
        self.assertEqual(
            [(c["row_id"], c["auto_close"]) for c in cands],
            [(1, True), (3, False)])
        with tempfile.TemporaryDirectory() as td:
            board = os.path.join(td, "board")
            self.write_board(board, rows)
            acts = stuckloop.derive_merged_review_escape(
                board, cands, NOW)
            self.assertEqual([a["action"] for a in acts],
                             ["auto_closed", "proposed"])
            after = {r["id"]: r
                     for r in teamlib.load_board_dir(board)}
            self.assertEqual(after[1]["state"], "done")
            self.assertIn(
                "merged_review_auto_closed",
                teamlib.parse_meta(after[1]["meta"]))
            self.assertEqual(after[2]["state"], "ready")
            self.assertEqual(after[3]["state"], "ready")

    def test_re_review_kind_candidate_in_memory(self):
        rows = [mkrow(1, kind="re-review", ref="tssl#233")]
        _f, disc = stuck(rows, self.gh())
        self.assertEqual(
            [c["row_id"] for c in
             disc["merged_review_escape_candidates"]], [1])

    def test_negative_cases_no_candidate(self):
        cases = [
            # closed 未合入不派生
            ([mkrow(1, kind="review", ref="tssl#233")],
             self.gh(merged=False)),
            # doing 不派生
            ([mkrow(1, kind="review", ref="tssl#233",
                    owner="bai8", state="doing",
                    lease_until=NOW + 3600)], self.gh()),
            # 已有人工提议不覆盖
            ([mkrow(1, kind="review", ref="tssl#233",
                    meta=teamlib.fmt_meta(
                        {"escape_proposal_mode": "decide",
                         "escape_proposal_by": "bai6"}))],
             self.gh()),
            # work 行不派生（义务可能存活）
            ([mkrow(1, kind="work", ref="tssl#233")], self.gh()),
            # 证据锚审查行不派生
            ([mkrow(1, kind="review", ref="tssl#233",
                    meta=teamlib.fmt_meta(
                        {"ref_anchor": "evidence"}))], self.gh()),
            # ref 是 issue 不是 PR
            ([mkrow(1, kind="review", ref="tssl#233")],
             {"tssl#233": {"state": "closed", "merged": True,
                           "is_pr": False}}),
        ]
        for rows, gh in cases:
            _f, disc = stuck(rows, gh)
            self.assertNotIn("merged_review_escape_candidates",
                             disc, rows[0]["title"])

    def test_derive_rechecks_board_state(self):
        # 候选产出后行被认领（doing）或已有提议：落笔复核不派生
        rows = [mkrow(5, kind="review", ref="tssl#233",
                      owner="bai8", state="doing",
                      lease_until=NOW + 3600),
                mkrow(6, kind="review", ref="tssl#234",
                      meta=teamlib.fmt_meta(
                          {"escape_proposal_mode": "close",
                           "escape_proposal_by": "bai6",
                           "escape_proposal_reason": REASON}))]
        with tempfile.TemporaryDirectory() as td:
            board = os.path.join(td, "board")
            self.write_board(board, rows)
            acts = stuckloop.derive_merged_review_escape(
                board,
                [{"row_id": 5, "ref": "tssl#233",
                  "pr_url": "https://example.com/pull/233"},
                 {"row_id": 6, "ref": "tssl#234",
                  "pr_url": "https://example.com/pull/234"}],
                NOW)
            self.assertEqual([a["action"] for a in acts],
                             ["skipped", "exists"])
            after = {r["id"]: r
                     for r in teamlib.load_board_dir(board)}
            self.assertNotIn(
                "escape_proposal_mode",
                teamlib.parse_meta(after[5]["meta"]))
            self.assertEqual(
                teamlib.parse_meta(after[6]["meta"])
                ["escape_proposal_by"], "bai6")


if __name__ == "__main__":
    unittest.main()
