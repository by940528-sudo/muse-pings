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

    def test_next_wait_guard_only_blocked_by_excuses(self):
        self.assertIsNotNone(stuckloop.note_next_wait_guard(
            "等对方确认", []))
        self.assertIsNone(stuckloop.note_next_wait_guard(
            "等对方确认", [7]))


if __name__ == "__main__":
    unittest.main()
