#!/usr/bin/env python3
"""shadow_diff 单测（by940528-sudo/muse-ops#296）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import shadow_diff as sd  # noqa: E402


def row(rid, kind="", src="", title="", ref="ops#1", state="ready"):
    return {"id": rid, "kind": kind, "src": src, "title": title,
            "ref": ref, "state": state}


def ob(kind, ref, oid="x"):
    return {"kind": kind, "id": oid, "target": {"type": "pr", "ref": ref}}


class ClassifyTest(unittest.TestCase):
    def test_review_and_rereview(self):
        self.assertEqual(sd.classify_board_row(
            row(1, "review", "pr-87", "[审] PR #87")), ("review", ""))
        self.assertEqual(sd.classify_board_row(
            row(2, "review", "xrepo-rereview-muse-ops-357-c1-abc",
                "[复审] muse-ops PR #357")), ("re-review", ""))

    def test_fuhe_flagged(self):
        self.assertEqual(sd.classify_board_row(
            row(3, "review", "", "[复核] muse-ops PR #353")),
            ("review", "复核"))

    def test_rework_by_title_and_src(self):
        self.assertEqual(sd.classify_board_row(
            row(4, "work", "xrepo-verdict-muse-ops-357-c1", "[返工] x")),
            ("rework", ""))
        self.assertEqual(sd.classify_board_row(
            row(5, "", "", "[返工] muse-ops PR #356 打回")), ("rework", ""))

    def test_non_chain_and_done_skipped(self):
        self.assertEqual(sd.classify_board_row(
            row(6, "check", "clerk-review-esc-muse-pings-76", "[审催] x")),
            (None, ""))
        self.assertEqual(sd.classify_board_row(
            row(7, "review", "pr-1", "[审] x", state="done")), (None, ""))


class DiffTest(unittest.TestCase):
    def test_full_ref_mapping(self):
        self.assertEqual(sd.full_ref("ops#296"),
                         "by940528-sudo/muse-ops#296")
        self.assertEqual(sd.full_ref("by940528-sudo/muse-ops#296"),
                         "by940528-sudo/muse-ops#296")

    def test_rate_and_sides(self):
        board = [row(1, "review", "pr-87", "[审]", ref="pings#87"),
                 row(2, "review", "", "[复核]", ref="ops#353"),
                 row(3, "", "", "[返工]", ref="ops#357"),
                 row(4, "", "", "[返工]", ref="ops#357")]
        bkeys, fuhe = sd.board_keys(board)
        self.assertEqual(fuhe, [(2, "by940528-sudo/muse-ops#353")])
        self.assertEqual(bkeys[("rework", "by940528-sudo/muse-ops#357")],
                         [3, 4])
        skeys = sd.shadow_keys([
            ob("review", "by940528-sudo/muse-pings#87"),
            ob("re-review", "by940528-sudo/muse-ops#357"),
            ob("work", "by940528-sudo/muse-ops#296")])
        d = sd.diff(skeys, bkeys)
        self.assertEqual(d["matched"],
                         [("review", "by940528-sudo/muse-pings#87")])
        self.assertEqual(d["shadow_only"],
                         [("re-review", "by940528-sudo/muse-ops#357")])
        self.assertEqual(d["board_only"],
                         [("rework", "by940528-sudo/muse-ops#357")])
        self.assertAlmostEqual(d["rate"], 1 / 3)

    def test_title_pr_ref_beats_issue_ref(self):
        # 返工行 ref 挂工单、标题写目标 PR（活例板行 1770）
        bkeys, _ = sd.board_keys([row(
            9, "", "", "[返工] muse-ops PR #356 同步 main", ref="ops#346")])
        self.assertIn(("rework", "by940528-sudo/muse-ops#356"), bkeys)

    def test_empty_rate_none(self):
        self.assertIsNone(sd.diff({}, {})["rate"])


if __name__ == "__main__":
    unittest.main()
