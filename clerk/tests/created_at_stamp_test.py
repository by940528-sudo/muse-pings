#!/usr/bin/env python3
"""落行时刻 created_at 统一落痕测试（by940528-sudo/muse-ops#803
板行 7336/7337 归因）：文员/patrol 落行此前不落 meta created_at，
新生可行动检查行静默段退回单据 updated、出生即超阈误报归因行
（实证板行 7313/7314 落行约 33 秒后被 stale_entity 检出）。

用法：python3 clerk/tests/created_at_stamp_test.py [-v]
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import boardactivity  # noqa: E402
import patrol  # noqa: E402
import store  # noqa: E402
import teamlib  # noqa: E402
from reconciler import apply as iolive  # noqa: E402

NOW = 1797880499          # 实证检出时刻（2026-12-21T19:14:59Z）
ISSUE_UPDATED = 1797874091  # 实证 ops#854 建单/最后更新时刻


class FakeTransport:
    def __init__(self):
        self.files = {}

    def put_contents(self, repo, path, content, message, sha=None,
                     branch=None):
        self.files[path] = content
        return 201, {}


class WithCreatedAtMetaTest(unittest.TestCase):
    def test_stamps_when_absent_preserves_existing(self):
        row = {"meta": "idem=x"}
        teamlib.with_origin_meta(row, NOW)
        self.assertEqual(teamlib.parse_meta(row["meta"])["created_at"],
                         str(NOW))
        teamlib.with_origin_meta(row, NOW + 3600)
        self.assertEqual(teamlib.parse_meta(row["meta"])["created_at"],
                         str(NOW))  # 已有值不覆盖

    def test_bad_created_at_repaired_at_new_row_point(self):
        row = {"meta": "created_at=garbage"}
        teamlib.with_origin_meta(row, NOW)
        self.assertEqual(teamlib.parse_meta(row["meta"])["created_at"],
                         str(NOW))

    def test_nonpositive_now_no_stamp(self):
        row = {"meta": ""}
        teamlib.with_origin_meta(row, 0)
        self.assertNotIn("created_at", teamlib.parse_meta(row["meta"]))


class ClerkRowStampTest(unittest.TestCase):
    def test_clerk_new_row_carries_created_at(self):
        ft = FakeTransport()
        act = {"kind": "origin-check-row", "text": "x", "writes": 1,
               "draft": None,
               "row": {"owner": "pool", "state": "ready",
                       "ref": "ops#854", "kind": "check",
                       "src": "origin-check:muse-ops#854",
                       "title": "[检] 缺 origin", "meta": ""}}
        res = iolive.ActionApplier(
            store.Store(ft), board_branch="main").apply(
                [act], [], {}, NOW)
        self.assertEqual(res["failed"], [])
        self.assertEqual(len(res["written"]), 1)
        written = teamlib.parse_board(list(ft.files.values())[0])[0]
        self.assertEqual(
            teamlib.parse_meta(written["meta"])["created_at"], str(NOW))


class PatrolRowStampTest(unittest.TestCase):
    def test_stale_entity_row_carries_created_at(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = os.path.join(tmp, "board")
            arch = os.path.join(tmp, "board-archive")
            os.makedirs(board)
            os.makedirs(arch)
            payload = {"count": 1, "disclosures": {}, "findings": [{
                "category": "stale_entity", "row_id": None,
                "owner": "pool", "ref": "ops#854",
                "entity_kind": "issue",
                "entity_updated_at": ISSUE_UPDATED,
                "entity_title": "久未更新的单",
                "board_activity_at": None,
                "stale_row_ids": [7313],
                "waiting_on": "ops#854 静默超 1.5 小时",
                "since": ISSUE_UPDATED, "action": "归因＋修工具"}]}
            acts = patrol.apply_stale_entity_rows(
                board, teamlib.load_board_dir(arch), payload, NOW)
            self.assertEqual([a["action"] for a in acts], ["added"])
            row = teamlib.load_board_dir(board)[0]
            self.assertEqual(
                teamlib.parse_meta(row["meta"])["created_at"], str(NOW))


class StaleSegmentTest(unittest.TestCase):
    """静默段：新生检查行自落行时刻起算，未满阈值不报。"""

    def _row(self, meta):
        return {"id": 7313, "owner": "pool", "state": "ready",
                "blocked_by": [], "meta": meta}

    def test_newborn_check_row_segment_starts_at_creation(self):
        row = self._row(f"created_at={NOW - 33}")
        _, segments = boardactivity.stale_segments(
            ISSUE_UPDATED, [row], {}, (), NOW)
        self.assertEqual(segments, [(7313, NOW - 33)])
        self.assertLessEqual(NOW - segments[0][1],
                             teamlib.STALE_ENTITY_SEC)

    def test_row_silent_full_threshold_still_reports(self):
        born = NOW - teamlib.STALE_ENTITY_SEC - 1
        row = self._row(f"created_at={born}")
        _, segments = boardactivity.stale_segments(
            ISSUE_UPDATED, [row], {}, (), NOW)
        self.assertGreater(NOW - segments[0][1],
                           teamlib.STALE_ENTITY_SEC)


if __name__ == "__main__":
    unittest.main()
