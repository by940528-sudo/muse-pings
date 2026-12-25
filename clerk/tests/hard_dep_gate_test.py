#!/usr/bin/env python3
"""硬依赖门控挂审查行单测（by940528-sudo/muse-ops#415 裁定，板行
2274/2353）：teamlib.hard_dep_warnings 落门控提示三支 +
review_done_block 解锁校验（工作行 done、PR 未合入下游不解锁；
PR 合入、审查行 done 自动解锁；关闭未合入拒解锁）。
用法：python3 clerk/tests/hard_dep_gate_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
import teamlib  # noqa: E402
from rules.harddep import work_done_downstream_notice  # noqa: E402


def row(**kw):
    r = {"id": 1, "owner": "pool", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "", "title": "x",
         "updated": 0, "kind": "", "src": "", "due": "", "holder": "",
         "meta": ""}
    r.update(kw)
    return r


class HardDepWarningsTest(unittest.TestCase):
    def setUp(self):
        self.work = row(id=10, owner="bai1", state="doing",
                        ref="ops#414", title="[M5a] 世界结构迁移")
        self.review = row(id=11, kind="review", ref="trpg#371",
                          title="[审] muse-trpg PR #371（ops#414）")
        self.rows = [self.work, self.review]

    def test_work_row_with_live_review_warns_rehang(self):
        warns = teamlib.hard_dep_warnings(
            self.rows, "[M5b] 世界丰富（硬依赖 M5a）", [10])
        self.assertEqual(len(warns), 1)
        self.assertIn("#11", warns[0])
        self.assertIn("改挂审查行", warns[0])

    def test_review_row_target_no_warn(self):
        self.assertEqual(teamlib.hard_dep_warnings(
            self.rows, "硬依赖 M5a", [11]), [])

    def test_decide_check_targets_no_warn(self):
        rows = [row(id=20, kind="decide", title="裁硬依赖"),
                row(id=21, kind="check", title="核硬依赖")]
        self.assertEqual(teamlib.hard_dep_warnings(
            rows, "硬依赖", [20, 21]), [])

    def test_hard_semantics_no_review_warns_placeholder(self):
        warns = teamlib.hard_dep_warnings(
            [self.work], "下游（硬依赖上游合入后开工）", [10])
        self.assertEqual(len(warns), 1)
        self.assertIn("占位", warns[0])
        self.assertIn("待 PR 开出改挂审查行", warns[0])

    def test_soft_dep_no_semantics_no_warn(self):
        self.assertEqual(teamlib.hard_dep_warnings(
            [self.work], "下游等上游结论", [10]), [])

    def test_done_target_and_text_block_no_warn(self):
        done = row(id=10, state="done", title="硬依赖")
        self.assertEqual(teamlib.hard_dep_warnings(
            [done], "硬依赖", [10, "bai0"]), [])


class ReviewDoneBlockTest(unittest.TestCase):
    def setUp(self):
        self.review = row(id=11, kind="review", ref="trpg#371",
                          title="[审] PR #371")
        self.down = row(id=12, blocked_by=[11], title="下游")

    def test_work_done_pr_open_downstream_not_unlocked(self):
        # 夹具一：工作行 done、PR 未合入——下游挂审查行不解锁，
        # 且审查行此时 done 被拒（打回/返工不得误解锁）
        work = row(id=10, state="done", title="上游交件")
        by_id = {10: work, 11: self.review, 12: self.down}
        self.assertFalse(teamlib.blocked_resolved([11], by_id))
        refuse, msg = teamlib.review_done_block(
            self.review, [12],
            {"is_pr": True, "state": "open", "merged": False})
        self.assertTrue(refuse)
        self.assertIn("改挂", msg)

    def test_pr_merged_review_done_unlocks(self):
        # 夹具二：PR 合入、审查行 done——下游自动解锁
        refuse, msg = teamlib.review_done_block(
            self.review, [12],
            {"is_pr": True, "state": "closed", "merged": True})
        self.assertFalse(refuse)
        self.assertEqual(msg, "")
        done_review = dict(self.review, state="done")
        by_id = {11: done_review, 12: self.down}
        self.assertTrue(teamlib.blocked_resolved([11], by_id))

    def test_pr_closed_unmerged_refuses(self):
        refuse, msg = teamlib.review_done_block(
            self.review, [12],
            {"is_pr": True, "state": "closed", "merged": False})
        self.assertTrue(refuse)
        self.assertIn("已关闭未合入", msg)

    def test_no_downstream_or_unknown_status_not_refused(self):
        refuse, _ = teamlib.review_done_block(
            self.review, [],
            {"is_pr": True, "state": "open", "merged": False})
        self.assertFalse(refuse)
        refuse, msg = teamlib.review_done_block(self.review, [12], None)
        self.assertFalse(refuse)
        self.assertIn("未读到", msg)


class WorkDoneDownstreamNoticeTest(unittest.TestCase):
    """工作行 done 转换点派生下游改挂义务：下游挂工作行、标题无
    硬依赖语义、审查行标题未带工作行号/ref 时，落门控提示与
    对应审查行认读双双不触发，done 时须点名下游。"""

    def setUp(self):
        self.work = row(id=9776, owner="bai17", state="doing",
                        kind="work", ref="ops#1033",
                        title="[SW2.5][F27a] 伝説を冒険に入れる")
        self.down = row(id=9777, blocked_by=[9776], kind="work",
                        ref="ops#1034",
                        title="[SW2.5][F31] 出来事incident")

    def test_no_recognizable_review_names_downstream(self):
        review = row(id=9878, kind="review", ref="tssl#203",
                     title="[SW2.5][审查] tssl#203 F27a 伝説")
        msg = work_done_downstream_notice(
            [self.work, self.down, review], self.work, [9777])
        self.assertIn("#9777", msg)
        self.assertIn("假 ready", msg)
        self.assertIn("team gate", msg)
        self.assertIn("软依赖", msg)

    def test_live_review_gives_rehang_command(self):
        review = row(id=9878, kind="review", ref="tssl#203",
                     title="[审查] tssl#203（板行9776）")
        msg = work_done_downstream_notice(
            [self.work, self.down, review], self.work, [9777])
        self.assertIn("#9878", msg)
        self.assertIn("team gate 9777 --blocked-by 9878", msg)

    def test_no_downstream_review_and_decide_no_notice(self):
        self.assertEqual(work_done_downstream_notice(
            [self.work], self.work, []), "")
        review = row(id=11, kind="review", title="[审] PR")
        self.assertEqual(work_done_downstream_notice(
            [review], review, [9777]), "")
        decide = row(id=12, kind="decide", title="裁定")
        self.assertEqual(work_done_downstream_notice(
            [decide], decide, [9777]), "")


if __name__ == "__main__":
    unittest.main()
