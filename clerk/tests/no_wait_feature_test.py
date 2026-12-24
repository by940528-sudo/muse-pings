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

    def test_next_wait_guard_only_blocked_by_excuses(self):
        self.assertIsNotNone(stuckloop.note_next_wait_guard(
            "等对方确认", []))
        self.assertIsNone(stuckloop.note_next_wait_guard(
            "等对方确认", [7]))


if __name__ == "__main__":
    unittest.main()
