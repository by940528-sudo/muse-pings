"""等待功能禁令回归测试（出处见 rules.registry）。

等待不合法：不许用时间挂活。预期等待功能曾删后复活，
本测试钉死三件事：①生产代码与模板无等待功能标记
（mech_gates 门禁单点，人为加回即红）；②判据层无等待
抑制入口，存量 meta 残留不抑制任何检出；③CLI 等待
登记参数只剩已删除拒绝桩。受阻只认 blocked_by 指
具体承接行/责任人并主动推进。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "gates"))

import boardactivity  # noqa: E402
import mech_gates  # noqa: E402
import stuckloop  # noqa: E402
import teamgraph  # noqa: E402

NOW = 1798120000
LEGACY_META = ("exp" + "ected_wa" + "it_until=" + str(NOW + 86400)
               + ";exp" + "ected_wa" + "it_evidence=https://e.com/x")


class NoWaitFeatureTest(unittest.TestCase):
    def test_gate_clean_on_repo(self):
        self.assertEqual(mech_gates.check_no_wait_feature(ROOT), [])

    def test_gate_red_when_feature_returns(self):
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "x.py"), "w") as fh:
                fh.write("def " + "expected_" + "wait(row):\n"
                         "    return None\n")
            errs = mech_gates.check_no_wait_feature(td)
            self.assertTrue(errs)

    def test_no_wait_criterion_entry_points(self):
        for mod in (boardactivity, stuckloop, teamgraph):
            for name in dir(mod):
                self.assertNotIn("expected_" + "wait", name,
                                 f"{mod.__name__}.{name}")

    def test_legacy_meta_does_not_suppress_stale(self):
        row = {"id": 1, "owner": "bai5", "state": "ready",
               "blocked_by": [], "updated": NOW - 7200,
               "meta": LEGACY_META, "kind": "work", "ref": "ops#1",
               "title": "x"}
        self.assertTrue(teamgraph._stale_unblocked(
            row, NOW, {1: row}, ()))

    def test_title_wait_guard_only_blocked_by_excuses(self):
        title = "待事件发生后处置"
        self.assertIsNotNone(
            boardactivity.add_title_wait_guard(title, []))
        self.assertIsNone(
            boardactivity.add_title_wait_guard(title, [7]))

    def test_title_wait_guard_user_facing_forms(self):
        # 板行 9615：合入后部署/需令牌/向用户请示三形态
        # 无机读依赖时拒落裸 ready，挂 blocked_by 放行。
        for title, owner in (
                ("[部署] tssl#162 合入后开发环境部署", "bai0"),
                ("部署并验证开桌（需 Supabase 令牌）", "bai0"),
                ("bai0向用户请示停工后处置并回单", "bai0")):
            self.assertIsNotNone(
                boardactivity.add_title_wait_guard(
                    title, [], owner=owner), title)
            self.assertIsNone(
                boardactivity.add_title_wait_guard(
                    title, [7], owner=owner), title)
        # 「需…令牌/凭据」只对 bai0 名下拒落：实施标题述及
        # 令牌/凭据校验是可独立办的活，不误伤（PR #468 审查）。
        for title, owner in (
                ("实现需令牌校验的登录门", "pool"),
                ("修复需凭据字段校验", "bai9")):
            self.assertIsNone(
                boardactivity.add_title_wait_guard(
                    title, [], owner=owner), title)

    def test_stale_suppressed_only_when_owner_quota_exhausted(self):
        row = {"id": 1, "owner": "bai0", "state": "ready",
               "blocked_by": [], "updated": NOW - 7200,
               "meta": "", "kind": "work", "ref": "ops#1",
               "title": "x"}
        exhausted = {"bai0": {"used_pct": "99",
                              "reset_at": str(NOW + 86400)}}
        self.assertFalse(teamgraph._stale_unblocked(
            row, NOW, {1: row}, (), stamp_meta=exhausted))
        # 真实戳 reset_at 形状为 JST 字符串（NOW 为
        # 2026-12-24 22:46 JST）：未来抑制、已过照报。
        self.assertFalse(teamgraph._stale_unblocked(
            row, NOW, {1: row}, (), stamp_meta={"bai0": {
                "used_pct": "99",
                "reset_at": "2026-12-25 22:46 JST"}}))
        self.assertTrue(teamgraph._stale_unblocked(
            row, NOW, {1: row}, (), stamp_meta={"bai0": {
                "used_pct": "99",
                "reset_at": "2026-12-24 22:45 JST"}}))
        # 重置已过/未达线/额度未知：照常检出。
        for meta in ({"used_pct": "99",
                      "reset_at": str(NOW - 60)},
                     {"used_pct": "94",
                      "reset_at": str(NOW + 86400)},
                     {"used_pct": "unknown",
                      "reset_at": str(NOW + 86400)}, {}):
            self.assertTrue(teamgraph._stale_unblocked(
                row, NOW, {1: row}, (),
                stamp_meta={"bai0": meta}), meta)

    def test_stale_entity_suppressed_only_when_all_stale_owners_exhausted(self):
        # 板行 9666：行级抑制后单级不得反噬再报。静默可行动
        # 行全部 owner 硬耗尽才抑制；重置已过/混合 owner/额度
        # 未知/无行单照报。
        from datetime import datetime, timezone
        iso = datetime.fromtimestamp(
            NOW - 7200, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def row(i, owner):
            return {"id": i, "owner": owner, "state": "ready",
                    "blocked_by": [], "updated": NOW - 7200,
                    "meta": "", "kind": "work", "ref": "ops#974",
                    "title": "部署（需令牌）", "src": "",
                    "lease_until": 0}

        def run(rows, meta):
            snap = {"all_rows": rows}
            index = {"by_id": {r["id"]: r for r in rows},
                     "archived_ids": ()}
            xrepo = {"muse-ops": {"open_issues": [
                {"number": 974, "title": "单",
                 "updated_at": iso}], "open_prs": []}}
            findings, _ = teamgraph._stale_entity_findings(
                snap, index, NOW, xrepo, [], stamp_meta=meta)
            return findings

        exhausted = {"bai0": {"used_pct": "100",
                              "reset_at": str(NOW + 86400)}}
        self.assertEqual(run([row(1, "bai0")], exhausted), [])
        self.assertEqual(len(run([row(1, "bai0")], {"bai0": {
            "used_pct": "100",
            "reset_at": str(NOW - 60)}})), 1)
        self.assertEqual(len(run(
            [row(1, "bai0"), row(2, "bai1")], exhausted)), 1)
        self.assertEqual(len(run([row(1, "bai0")], {})), 1)
        self.assertEqual(len(run([], exhausted)), 1)

    def test_stale_bai0_user_facing_pending_window(self):
        # 板行 10469：bai0 用户面标记（relay/user-action/
        # human-confirm）静默未超 24h relay 窗时行级与单级
        # 双面抑制；超窗、非用户面标记、无标记、非 bai0
        # 照常检出。
        from datetime import datetime, timezone

        def row(reason="", age=5 * 3600, owner="bai0"):
            meta = f"bai0_reason={reason}" if reason else ""
            return {"id": 1, "owner": owner, "state": "ready",
                    "blocked_by": [], "updated": NOW - age,
                    "meta": meta, "kind": "work", "ref": "ops#1054",
                    "title": "Q45转达", "src": "", "lease_until": 0}

        for reason in ("relay", "user-action", "human-confirm"):
            r = row(reason)
            self.assertFalse(teamgraph._stale_unblocked(
                r, NOW, {1: r}, ()), reason)
        for reason in ("self-channel", "user-direct",
                       "milestone", ""):
            r = row(reason)
            self.assertTrue(teamgraph._stale_unblocked(
                r, NOW, {1: r}, ()), reason)
        r = row("relay", owner="bai1")
        self.assertTrue(teamgraph._stale_unblocked(
            r, NOW, {1: r}, ()))
        # 窗界：恰 24h 抑制、超 24h 照报
        r = row("relay", age=24 * 3600)
        self.assertFalse(teamgraph._stale_unblocked(
            r, NOW, {1: r}, ()))
        r = row("relay", age=24 * 3600 + 60)
        self.assertTrue(teamgraph._stale_unblocked(
            r, NOW, {1: r}, ()))

        iso = datetime.fromtimestamp(
            NOW - 5 * 3600, timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ")

        def run(rows):
            snap = {"all_rows": rows}
            index = {"by_id": {r["id"]: r for r in rows},
                     "archived_ids": ()}
            xrepo = {"muse-ops": {"open_issues": [
                {"number": 1054, "title": "单",
                 "updated_at": iso}], "open_prs": []}}
            findings, _ = teamgraph._stale_entity_findings(
                snap, index, NOW, xrepo, [])
            return findings

        self.assertEqual(run([row("relay")]), [])
        self.assertEqual(len(run([row("self-channel")])), 1)
        self.assertEqual(
            len(run([row("relay", age=25 * 3600)])), 1)
        mixed = row("relay")
        other = dict(row("", owner="bai1"), id=2)
        self.assertEqual(len(run([mixed, other])), 1)

    def test_stale_entity_covered_by_progress_stalled_check(self):
        # doing 行静默段已被行级活动检查覆盖（活 finding /
        # 活检查行 / 冷却内人工终结且进度基准未推进）时单级
        # 不叠归因行；冷却过（含 archived/cancelled 终结行）、
        # 有新进度、混合覆盖、patrol 自动收尾照报。单据在
        # 最后进度之后更新不算进度推进，冷却内仍不叠行。
        from datetime import datetime, timezone

        def iso(epoch):
            return datetime.fromtimestamp(
                epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def work(i, progress_at=None):
            meta = (f"progress_at={progress_at}"
                    if progress_at is not None else "")
            return {"id": i, "owner": "bai7", "state": "doing",
                    "blocked_by": [], "updated": NOW - 7200,
                    "meta": meta, "kind": "work", "ref": "ops#1048",
                    "title": "F26", "src": "", "lease_until": 0}

        def check(state="done", progress_at=NOW - 7200,
                  detected_at=NOW - 3600, patrol_closed=False,
                  cancelled=False):
            meta = (f"progress_stalled=1;progress_row_id=1;"
                    f"progress_at={progress_at};"
                    f"detected_at={detected_at}")
            if patrol_closed:
                meta += ";patrol_closed=progress_resumed"
            if cancelled:
                meta += ";cancelled_by=bai7"
            return {"id": 90, "owner": "pool", "state": state,
                    "blocked_by": [], "updated": detected_at + 60,
                    "meta": meta, "kind": "check",
                    "ref": "ops#1048", "title": "进度停滞检查",
                    "src": "patrol-progress-stalled:1",
                    "lease_until": 0}

        def run(rows, prior=(), entity_updated=NOW - 7200):
            snap = {"all_rows": rows}
            index = {"by_id": {r["id"]: r for r in rows},
                     "archived_ids": ()}
            xrepo = {"muse-ops": {"open_issues": [
                {"number": 1048, "title": "单",
                 "updated_at": iso(entity_updated)}],
                "open_prs": []}}
            findings, _ = teamgraph._stale_entity_findings(
                snap, index, NOW, xrepo, list(prior))
            return findings

        self.assertEqual(run([work(1), check()]), [])
        self.assertEqual(run([work(1), check(state="ready")]), [])
        self.assertEqual(run([work(1)], prior=[
            {"category": "progress_stalled", "row_id": 1}]), [])
        self.assertEqual(run([work(1)], prior=[
            {"category": "dispatch_stale", "row_id": 1}]), [])
        # 单据 updated 晚于最后进度、冷却内：不叠行
        self.assertEqual(run(
            [work(1, progress_at=NOW - 7200), check()],
            entity_updated=NOW - 6000), [])
        self.assertEqual(len(run([work(1), check(
            detected_at=NOW - 7200)])), 1)
        # 终结态检查行只走冷却：archived/cancelled 冷却过照报
        self.assertEqual(len(run([work(1), check(
            state="archived", detected_at=NOW - 7200)])), 1)
        self.assertEqual(len(run([work(1), check(
            state="ready", cancelled=True,
            detected_at=NOW - 7200)])), 1)
        # 有新进度（当前 progress_at 晚于检查行）＝新一段照报；
        # 原 progress_at=NOW-9000 用例按此口径重述
        self.assertEqual(len(run([
            work(1, progress_at=NOW - 7200),
            check(progress_at=NOW - 9000)])), 1)
        self.assertEqual(len(run([work(1), check(
            patrol_closed=True)])), 1)
        self.assertEqual(len(run([work(1), work(2), check()])), 1)
        self.assertEqual(len(run([work(1)])), 1)

    def test_stale_entity_capability_confirmed_only_suppresses_entity(self):
        # 板行 10530：pool ready＋meta capability 合法 slug
        # （confirmed）只抑制单级 stale_entity 叠行，行级
        # stale_unblocked 不变；混合/suspected/具名/坏 slug
        # 照报。行 updated 取近期（非实质刷新形态，行级未满
        # 阈值）而单据久静默，复刻 10496 形态：covered_refs
        # 为空时单级不得独立触发。
        from datetime import datetime, timezone
        iso = datetime.fromtimestamp(
            NOW - 7200, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def row(i, owner="pool", meta="", title="部署确认"):
            return {"id": i, "owner": owner, "state": "ready",
                    "blocked_by": [], "updated": NOW - 600,
                    "meta": meta, "kind": "work", "ref": "ops#1035",
                    "title": title, "src": "", "lease_until": 0}

        def run(rows):
            snap = {"all_rows": rows}
            index = {"by_id": {r["id"]: r for r in rows},
                     "archived_ids": ()}
            xrepo = {"muse-ops": {"open_issues": [
                {"number": 1035, "title": "单",
                 "updated_at": iso}], "open_prs": []}}
            findings, _ = teamgraph._stale_entity_findings(
                snap, index, NOW, xrepo, [])
            return findings

        cap = "capability=supabase-mcp-deploy"
        self.assertEqual(run([row(1, meta=cap)]), [])
        self.assertEqual(run([row(1, meta=cap),
                              row(2, meta=cap)]), [])
        self.assertEqual(len(run([row(1, meta=cap), row(2)])), 1)
        self.assertEqual(len(run([row(
            1, title="game-command デプロイ確認")])), 1)
        self.assertEqual(len(run([row(
            1, owner="bai7", meta=cap)])), 1)
        self.assertEqual(len(run([row(
            1, meta="capability=Bad Slug")])), 1)
        # 行级有界抑制（板行 10630）：capability confirmed
        # 静默段窗内（24h）不派生 stale_unblocked，超窗照报；
        # 坏 slug/suspected/具名照报。
        stale = row(1, meta=cap)
        stale["updated"] = NOW - 7200
        self.assertFalse(teamgraph._stale_unblocked(
            stale, NOW, {1: stale}, ()))
        over = row(1, meta=cap)
        over["updated"] = NOW - 25 * 3600
        self.assertTrue(teamgraph._stale_unblocked(
            over, NOW, {1: over}, ()))
        bad = row(1, meta="capability=Bad Slug")
        bad["updated"] = NOW - 7200
        self.assertTrue(teamgraph._stale_unblocked(
            bad, NOW, {1: bad}, ()))
        susp = row(1, title="実機確認（スマホ）")
        susp["updated"] = NOW - 7200
        self.assertTrue(teamgraph._stale_unblocked(
            susp, NOW, {1: susp}, ()))
        named = row(1, owner="bai7", meta=cap)
        named["updated"] = NOW - 7200
        self.assertTrue(teamgraph._stale_unblocked(
            named, NOW, {1: named}, ()))
        import poolqueue
        self.assertIs(poolqueue.valid_capability_slug,
                      boardactivity.valid_capability_slug)
        self.assertTrue(poolqueue.capability_suspected(
            row(1, title="実機確認")))
        self.assertTrue(poolqueue.capability_suspected(
            row(1, title="スマホで確認")))
        self.assertTrue(boardactivity.capability_gate_pending(
            row(1, meta=cap)))
        self.assertTrue(boardactivity.capability_gate_pending(
            stale, NOW, stale["updated"]))
        self.assertFalse(boardactivity.capability_gate_pending(
            over, NOW, over["updated"]))
        self.assertFalse(boardactivity.capability_gate_pending(
            row(1, meta="capability=Bad Slug")))

    def test_next_wait_guard_only_blocked_by_excuses(self):
        self.assertIsNotNone(stuckloop.note_next_wait_guard(
            "等对方确认", []))
        self.assertIsNone(stuckloop.note_next_wait_guard(
            "等对方确认", [7]))


if __name__ == "__main__":
    unittest.main()
