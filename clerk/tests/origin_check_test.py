#!/usr/bin/env python3
"""二档-B5 文员落 check 行测试（板行 3500）：拆分/派生/续办单缺
origin 检出落 pool check 行、幂等防重复、补齐/关单自动销行、
非派生单不误报、T0/宽限/快照失败不误报不误销。

用法：python3 clerk/tests/origin_check_test.py [-v]
"""
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import boardactivity  # noqa: E402
import reconciler as clerk_mod  # noqa: E402
import teamlib  # noqa: E402

T0 = clerk_mod.ORIGIN_CHECK_T0
NOW = T0 + 7200


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def issue(n=600, title="[子单] 拆分件", body="正文。", created=None):
    return {"number": n, "title": title, "body": body,
            "created_at": iso(T0 + 60 if created is None else created)}


def ev(issues, archived_srcs=()):
    return {"xrepo": {"muse-ops": {"open_issues": issues}},
            "archived_srcs": list(archived_srcs)}


def check_row(id=900, n=600, state="ready", owner="pool"):
    return {"id": id, "owner": owner, "state": state, "blocked_by": [],
            "lease_until": 0, "gen": 1, "ref": f"ops#{n}",
            "title": "[检] 缺 origin", "updated": NOW, "kind": "check",
            "src": f"origin-check:muse-ops#{n}", "due": 0,
            "holder": "", "meta": ""}


HEAD_OK = "```yaml wo\nwo: 1\norigin: by940528-sudo/muse-ops#505\n```\n正文。"
HEAD_NO_ORIGIN = "```yaml wo\nwo: 1\nsize: M\n```\n正文。"


class OriginMissingTest(unittest.TestCase):
    def test_derived_marks(self):
        for title in ("[子单] x", "拆分：x", "派生件", "续办 x",
                      "Phase 3 子任务", "返工 x", "按设计实施"):
            self.assertTrue(clerk_mod.origin_missing(title, "正文。"), title)

    def test_non_derived_no_report(self):
        self.assertIsNone(clerk_mod.origin_missing("修一个错别字", "正文。"))
        self.assertIsNone(clerk_mod.origin_missing("新工具", HEAD_NO_ORIGIN))

    def test_origin_forms(self):
        for body in (HEAD_OK,
                     "```yaml wo\norigin: by940528-sudo/muse-ops#505 §9\n```",
                     "```yaml wo\norigin: https://github.com/"
                     "by940528-sudo/muse-ops/issues/505#issuecomment-1\n```",
                     "```yaml wo\norigin: 'by940528-sudo/muse-ops#505'\n```"):
            self.assertIsNone(
                clerk_mod.origin_missing("[子单] x", body), body)
        for body in (HEAD_NO_ORIGIN, "正文无机读头。",
                     "```yaml wo\norigin: ops#505\n```",
                     "```yaml wo\norigin:\n```",
                     "```yaml wo\norigin: 待补\n```"):
            self.assertTrue(
                clerk_mod.origin_missing("[子单] x", body), body)


class PlanOriginCheckScanTest(unittest.TestCase):
    def plan(self, issues, rows=(), now=NOW, archived_srcs=()):
        return clerk_mod.reconcile_origin_check_scan(
            ev(issues, archived_srcs), list(rows), now)

    def test_missing_origin_builds_pool_check_row(self):
        acts = self.plan([issue(body="[bai9] 正文。")])
        self.assertEqual(len(acts), 1)
        row = acts[0]["row"]
        self.assertEqual((row["owner"], row["state"], row["kind"],
                          row["ref"], row["src"]),
                         ("pool", "ready", "check", "ops#600",
                          "origin-check:muse-ops#600"))
        self.assertIn("bai9", row["title"])  # 催开单人
        self.assertIn("origin", row["title"])

    def test_idempotent_live_and_archived(self):
        self.assertEqual(self.plan([issue()], rows=[check_row()]), [])
        self.assertEqual(
            self.plan([issue()],
                      archived_srcs=["origin-check:muse-ops#600"]), [])

    def test_filled_origin_closes_ready_row(self):
        acts = self.plan([issue(body=HEAD_OK)], rows=[check_row()])
        self.assertEqual([(a["kind"], a["done"]) for a in acts],
                         [("row-done", 900)])

    def test_closed_issue_closes_ready_row(self):
        acts = self.plan([], rows=[check_row()])
        self.assertEqual([(a["kind"], a["done"]) for a in acts],
                         [("row-done", 900)])

    def test_still_missing_keeps_row_and_no_duplicate(self):
        self.assertEqual(self.plan([issue()], rows=[check_row()]), [])

    def test_doing_row_not_auto_closed(self):
        acts = self.plan([issue(body=HEAD_OK)],
                         rows=[check_row(state="doing", owner="bai3")])
        self.assertEqual(acts, [])

    def test_non_derived_and_filled_no_row(self):
        self.assertEqual(self.plan([issue(title="普通单")]), [])
        self.assertEqual(self.plan([issue(body=HEAD_OK)]), [])

    def test_t0_and_grace(self):
        self.assertEqual(
            self.plan([issue(created=T0 - 60)]), [])  # 存量不回扫
        self.assertEqual(
            self.plan([issue()], now=T0 + 60 + 60), [])  # 宽限窗内

    def test_snapshot_error_no_build_no_close(self):
        bad = {"xrepo": {"muse-ops": {"error": "boom"}}}
        self.assertEqual(
            clerk_mod.reconcile_origin_check_scan(bad, [check_row()], NOW), [])
        self.assertEqual(
            clerk_mod.reconcile_origin_check_scan({}, [check_row()], NOW), [])

    def test_indented_and_duplicate_origin_mirror_lint(self):
        # 缩进键 lint 不认、重复字段取末值：两例 lint 仍红，须报缺
        self.assertTrue(clerk_mod.origin_missing(
            "[子单] x",
            "```yaml wo\n  origin: by940528-sudo/muse-ops#505\n```"))
        self.assertTrue(clerk_mod.origin_missing(
            "[子单] x",
            "```yaml wo\norigin: by940528-sudo/muse-ops#505\n"
            "origin: 待补\n```"))
        self.assertIsNone(clerk_mod.origin_missing(
            "[子单] x",
            "```yaml wo\norigin: 待补\n"
            "origin: by940528-sudo/muse-ops#505\n```"))

    def test_degraded_snapshot_absence_not_closed(self):
        # 截断/降级快照里缺席不证明已关闭：不销行；有 closed 正
        # 证据才销；open_issues 形态不全整段跳过
        degraded = {"xrepo": {"muse-ops": {
            "open_issues": [], "degraded": ["open 列表截断"]}}}
        self.assertEqual(clerk_mod.reconcile_origin_check_scan(
            degraded, [check_row()], NOW), [])
        closed = {"xrepo": {"muse-ops": {
            "open_issues": [], "degraded": ["open 列表截断"],
            "closed_issues": [{"number": 600}]}}}
        acts = clerk_mod.reconcile_origin_check_scan(closed, [check_row()], NOW)
        self.assertEqual([(a["kind"], a["done"]) for a in acts],
                         [("row-done", 900)])
        malformed = {"xrepo": {"muse-ops": {"open_issues": None}}}
        self.assertEqual(clerk_mod.reconcile_origin_check_scan(
            malformed, [check_row()], NOW), [])

    def test_src_ref_mismatch_not_closed(self):
        row = check_row()
        row["ref"] = "ops#601"
        self.assertEqual(self.plan([], rows=[row]), [])


class StampCreatedTest(unittest.TestCase):
    """ops#841 板行 7324 回归：自动落行无 created_at 时新生
    可行动行被 stale_entity 当作自单据 updated 起静默误报；
    stamp_created 盖戳后起算自落行时刻，满阈值照报。"""

    def test_stamp_and_stale_segment(self):
        row = check_row()
        boardactivity.stamp_created(row, NOW)
        meta = teamlib.parse_meta(row["meta"])
        self.assertEqual(meta["created_at"], str(NOW))
        # 单据 updated 早于落行 2h：段起算取落行时刻，不误报
        _, segs = boardactivity.stale_segments(
            NOW - 7200, [row], {row["id"]: row}, (), NOW)
        self.assertEqual(segs, [(row["id"], NOW)])
        # 落行后静默满阈值：起算不变、照报（段龄超阈值）
        _, segs = boardactivity.stale_segments(
            NOW - 7200, [row], {row["id"]: row}, (), NOW + 7200)
        self.assertEqual(segs, [(row["id"], NOW)])

    def test_existing_created_at_not_overwritten(self):
        row = check_row()
        row["meta"] = "created_at=123"
        boardactivity.stamp_created(row, NOW)
        self.assertEqual(
            teamlib.parse_meta(row["meta"])["created_at"], "123")


if __name__ == "__main__":
    unittest.main()
