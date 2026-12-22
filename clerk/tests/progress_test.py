#!/usr/bin/env python3
"""长任务进度约定单测（by940528-sudo/muse-ops#594 板行 4248）：
进度文件契约校验、停滞判据、stuck 呈现与冷却、patrol 落行、
team dispatch/note/progress、长跑模板超时落盘与接续。
用法：python3 clerk/tests/progress_test.py [-v]"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import longrun_template  # noqa: E402
import boardactivity  # noqa: E402
import patrol  # noqa: E402
import teamgraph  # noqa: E402
import teamlib  # noqa: E402
import render  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

NOW = 1796900000


def mkrow(rid=5, **kw):
    r = {"id": rid, "owner": "bai5", "state": "doing",
         "blocked_by": [], "lease_until": NOW + 3600, "gen": 2,
         "ref": "ops#594", "title": "长任务", "updated": NOW - 100,
         "kind": "work", "src": "", "due": 0, "holder": "",
         "meta": "", "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


def dispatched_row(progress_at=None, dispatched_ago=3600, **kw):
    meta = {"dispatched": str(NOW - dispatched_ago),
            "progress": "/tmp/progress/5.json"}
    if progress_at is not None:
        meta.update({"progress_at": str(progress_at),
                     "progress_stage": "施工", "progress_done": "3",
                     "progress_total": "10"})
    return mkrow(meta=teamlib.fmt_meta(meta), **kw)


def snap_of(rows):
    return {"rows": list(rows), "archived_rows": [],
            "all_rows": list(rows), "stamps": {}, "stamp_epochs": {},
            "stamp_meta": {}, "archived_ids": set(), "bad_files": [],
            "members": [],
            "is_review_row": lambda r: False,
            "index": teamgraph.build_index(list(rows), set())}


class ValidateProgressTest(unittest.TestCase):
    def test_valid_and_missing_fields_loud(self):
        ok = {"row_id": 5, "stage": "施工", "done_count": 3,
              "total_count": 10, "updated_at": NOW, "next": "测试",
              "state": {"k": 1}}
        self.assertEqual(teamlib.validate_progress(ok), [])
        errs = teamlib.validate_progress({"stage": "施工"})
        joined = "；".join(errs)
        for field in ("row_id", "done_count", "updated_at", "next"):
            self.assertIn(field, joined)

    def test_bad_values_and_unknown_field(self):
        bad = {"row_id": 5, "stage": "", "done_count": -1,
               "total_count": 0, "updated_at": "now", "next": "x",
               "bogus": 1, "state": []}
        joined = "；".join(teamlib.validate_progress(bad))
        for frag in ("未知字段 bogus", "stage", "done_count",
                     "updated_at", "state"):
            self.assertIn(frag, joined)
        over = {"row_id": 5, "stage": "s", "done_count": 11,
                "total_count": 10, "updated_at": NOW, "next": "x"}
        self.assertIn("total_count 小于 done_count",
                      "；".join(teamlib.validate_progress(over)))

    def test_file_roundtrip_and_bad_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "5.json")
            obj = teamlib.checkpoint_progress(
                path, 5, "施工", 3, "测试", total_count=10,
                state={"a": [1]}, now=NOW)
            self.assertEqual(teamlib.read_progress_file(path), obj)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"stage": "施工"}, fh)
            with self.assertRaises(ValueError) as cm:
                teamlib.read_progress_file(path)
            self.assertIn("done_count", str(cm.exception))
            with self.assertRaises(ValueError):
                teamlib.read_progress_file(
                    os.path.join(d, "missing.json"))
            with self.assertRaises(ValueError):
                teamlib.write_progress_file(path, {"stage": "x"})


class ProgressStallTest(unittest.TestCase):
    def test_stall_after_threshold_with_last_progress(self):
        row = dispatched_row(progress_at=NOW - 3600)
        stall = teamlib.progress_stall(row, NOW)
        self.assertEqual(stall["last_at"], NOW - 3600)
        self.assertEqual((stall["stage"], stall["done"],
                          stall["total"]), ("施工", 3, 10))

    def test_fresh_progress_no_stall(self):
        row = dispatched_row(progress_at=NOW - 600)
        self.assertIsNone(teamlib.progress_stall(row, NOW))

    def test_no_progress_yet_baseline_is_dispatch(self):
        row = dispatched_row(dispatched_ago=1801)
        stall = teamlib.progress_stall(row, NOW)
        self.assertEqual(stall["last_at"], NOW - 1801)
        self.assertIsNone(stall["done"])
        fresh = dispatched_row(dispatched_ago=1800)
        self.assertIsNone(teamlib.progress_stall(fresh, NOW))

    def test_exemptions(self):
        # 无指针存量行不判；held 豁免；超派单上限归 dispatch_stale
        no_ptr = mkrow(meta=teamlib.fmt_meta(
            {"dispatched": str(NOW - 3600)}))
        self.assertIsNone(teamlib.progress_stall(no_ptr, NOW))
        held = dispatched_row(progress_at=NOW - 3600)
        meta = teamlib.parse_meta(held["meta"])
        meta["hold"] = "等 bai5 恢复"
        held["meta"] = teamlib.fmt_meta(meta)
        self.assertIsNone(teamlib.progress_stall(held, NOW))
        ancient = dispatched_row(progress_at=NOW - 7 * 3600,
                                 dispatched_ago=7 * 3600)
        self.assertIsNone(teamlib.progress_stall(ancient, NOW))
        ready = dispatched_row(progress_at=NOW - 3600, state="ready")
        self.assertIsNone(teamlib.progress_stall(ready, NOW))

    def test_gated_waiting_pauses_and_resume_clock(self):
        # 门控等待裁定：blocked_by 未解的 doing 行
        # 不是施工，进度钟暂停不判停滞（5020 型：门控等待
        # 试点验收被反复检出）；解锁后基准并入解锁时刻，
        # 满阈值仍无进度照报真停滞，门控时长不计入。
        blocker = mkrow(rid=6, owner="pool", state="ready",
                        updated=NOW - 7200)
        gated = dispatched_row(progress_at=NOW - 7200,
                               dispatched_ago=7200, blocked_by=[6])
        by_id = {5: gated, 6: blocker}
        self.assertIsNone(
            teamlib.progress_stall(gated, NOW, by_id))
        text_gated = dispatched_row(progress_at=NOW - 7200,
                                    dispatched_ago=7200,
                                    blocked_by=["bai0"])
        self.assertIsNone(
            teamlib.progress_stall(text_gated, NOW, by_id))
        blocker["state"] = "done"
        blocker["updated"] = NOW - 600
        self.assertIsNone(
            teamlib.progress_stall(gated, NOW, by_id))
        blocker["updated"] = NOW - 1860
        stall = teamlib.progress_stall(gated, NOW, by_id)
        self.assertEqual(stall["last_at"], NOW - 1860)
        cleared = dispatched_row(progress_at=NOW - 7200,
                                 dispatched_ago=7200)
        meta = teamlib.parse_meta(cleared["meta"])
        meta["unblocked_at"] = str(NOW - 600)
        cleared["meta"] = teamlib.fmt_meta(meta)
        self.assertIsNone(teamlib.progress_stall(cleared, NOW, {}))


class StuckProgressTest(unittest.TestCase):
    def test_stuck_reports_stall_with_moment(self):
        row = dispatched_row(progress_at=NOW - 3600)
        snap = snap_of([row])
        snap["stamp_epochs"] = {"bai5": NOW}
        res = render.stuck_result(snap, NOW, ages={})
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("progress_stalled", cats)
        f = next(f for f in res["findings"]
                 if f["category"] == "progress_stalled")
        self.assertEqual(f["progress_at"], NOW - 3600)
        self.assertEqual(f["since"], NOW - 3600)
        text = "\n".join(render.fmt_stuck(res))
        self.assertIn("进度停滞", text)
        self.assertIn("施工", text)

    def test_cooldown_after_manual_done(self):
        row = dispatched_row(progress_at=NOW - 3600)
        check = mkrow(rid=9, owner="pool", state="done", kind="check",
                      ref="ops#594", updated=NOW - 600,
                      src=teamlib.PROGRESS_STALLED_SRC_PREFIX + "5",
                      meta=teamlib.fmt_meta(
                          {"detected_at": str(NOW - 1800)}))
        snap = snap_of([row, check])
        snap["stamp_epochs"] = {"bai5": NOW}
        res = render.stuck_result(snap, NOW, ages={})
        self.assertNotIn("progress_stalled",
                         [f["category"] for f in res["findings"]])

    def test_row_view_progress(self):
        row = dispatched_row(progress_at=NOW - 600)
        view = render.row_view(snap_of([row])["index"], row, NOW)
        self.assertEqual(view["progress"]["stage"], "施工")
        self.assertEqual(view["progress"]["done"], 3)


class PatrolProgressTest(unittest.TestCase):
    def test_apply_rows_add_exists_close(self):
        payload = {"count": 1, "findings": [{
            "category": "progress_stalled", "row_id": 5,
            "owner": "bai5", "ref": "ops#594",
            "progress_at": NOW - 3600, "progress_stage": "施工",
            "progress_done": 3}]}
        with tempfile.TemporaryDirectory() as d:
            board = os.path.join(d, "board")
            arch = os.path.join(d, "board-archive")
            os.makedirs(board)
            os.makedirs(arch)
            acts = patrol.apply_finding_rows(
                board, teamlib.load_board_dir(arch), payload, NOW, "progress_stalled")
            self.assertEqual([a["action"] for a in acts], ["added"])
            rows = teamlib.load_board_dir(board)
            self.assertEqual(rows[0]["src"],
                             "patrol-progress-stalled:5")
            self.assertEqual(rows[0]["owner"], "pool")
            acts = patrol.apply_finding_rows(
                board, teamlib.load_board_dir(arch), payload, NOW + 60, "progress_stalled")
            self.assertEqual([a["action"] for a in acts], ["exists"])
            # 进度恢复（finding 消解）自动收尾未认领检查行
            acts = patrol.apply_finding_rows(
                board, teamlib.load_board_dir(arch), {"count": 0, "findings": []},
                NOW + 120, "progress_stalled")
            self.assertEqual([a["action"] for a in acts], ["closed"])
            rows = teamlib.load_board_dir(board)
            self.assertEqual(rows[0]["state"], "done")
            self.assertIn("progress_resumed", rows[0]["meta"])
        self.assertIn("progress_stalled", patrol.ROW_CATEGORIES)
        self.assertFalse(patrol.aggregate_wake(payload))


class TeamProgressCmdTest(unittest.TestCase):
    def run_cmd(self, fn_call, rows):
        orig = (team.begin, team.transact_rows)
        out = io.StringIO()
        team.begin = lambda m, write_stamp=False: NOW

        def fake_transact(fn, message):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        team.transact_rows = fake_transact
        try:
            with contextlib.redirect_stdout(out):
                rc = fn_call()
        finally:
            team.begin, team.transact_rows = orig
        return rc, out.getvalue()

    def test_dispatch_sets_default_pointer(self):
        row = mkrow()
        rc, out = self.run_cmd(lambda: team.cmd_dispatch("bai5", 5),
                               [row])
        self.assertEqual(rc, 0)
        prog = teamlib.row_progress(row)
        self.assertTrue(prog["pointer"].endswith(
            os.path.join("team-next", "progress", "5.json")))
        self.assertIn("进度文件", out)

    def test_progress_writes_file_and_mirrors_meta(self):
        row = dispatched_row(dispatched_ago=600)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "5.json")
            rc, out = self.run_cmd(
                lambda: team.cmd_progress(
                    "bai5", 5, stage="施工", done="3", total="10",
                    next_step="跑测试", file=path), [row])
            self.assertEqual(rc, 0)
            obj = teamlib.read_progress_file(path)
            self.assertEqual((obj["stage"], obj["done_count"]),
                             ("施工", 3))
        prog = teamlib.row_progress(row)
        self.assertEqual((prog["at"], prog["stage"], prog["done"],
                          prog["total"]), (NOW, "施工", 3, 10))
        self.assertEqual(row["next"], "跑测试")
        self.assertEqual(row["lease_until"], NOW + team.LEASE)

    def test_progress_from_file_and_check(self):
        row = dispatched_row(dispatched_ago=600)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "5.json")
            teamlib.checkpoint_progress(path, 5, "长跑", 7, "接续",
                                        total_count=9, now=NOW - 60)
            rc, out = self.run_cmd(
                lambda: team.cmd_progress("bai5", 5, check=True,
                                          file=path), [row])
            self.assertIn("progress ok #5", out)
            self.run_cmd(lambda: team.cmd_progress(
                "bai5", 5, from_file=path), [row])
            prog = teamlib.row_progress(row)
            self.assertEqual((prog["at"], prog["done"]),
                             (NOW - 60, 7))
            # row_id 不符响亮拒绝
            teamlib.checkpoint_progress(path, 6, "长跑", 7, "接续",
                                        now=NOW)
            with self.assertRaises(team.BusinessError):
                team.cmd_progress("bai5", 5, check=True, file=path)

    def test_progress_refused_cases(self):
        row = mkrow(owner="bai4")
        with self.assertRaises(team.BusinessError):
            self.run_cmd(lambda: team.cmd_progress(
                "bai5", 5, stage="s", done="1", next_step="n",
                file="/tmp/x.json"), [row])
        with self.assertRaises(team.BusinessError):
            team.cmd_progress("bai5", 5, stage="s")  # 缺 done/next

    def test_progress_wait_next_guard(self):
        # progress --next 等待散文无机读依赖表达须拒（同 note
        # 判据）；已有 blocked_by 放行，行面 next 不被改写。
        row = dispatched_row()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "5.json")
            with self.assertRaises(team.BusinessError):
                self.run_cmd(lambda: team.cmd_progress(
                    "bai5", 5, stage="s", done="1",
                    next_step="等对方确认", file=path), [row])
            self.assertEqual(row["next"], "")
            row["blocked_by"] = [7]
            rc, out = self.run_cmd(lambda: team.cmd_progress(
                "bai5", 5, stage="s", done="1",
                next_step="等对方确认", file=path), [row])
            self.assertEqual(rc, 0)
            self.assertEqual(row["next"], "等对方确认")

    def test_note_clear_wait_pair_with_wait_next_refused(self):
        # note 同动作清空双件又写等待 next：双件消失后无机读
        # 依赖表达，须拒且双件保留。
        meta = {"expected_wait_until": str(NOW + 86400),
                "expected_wait_evidence": "https://e.com/x"}
        row = mkrow(meta=teamlib.fmt_meta(meta))
        with self.assertRaises(team.BusinessError):
            self.run_cmd(lambda: team.cmd_note(
                "bai5", 5, next_step="等对方确认",
                wait_until="", wait_evidence=""), [row])
        self.assertIn("expected_wait_until", row["meta"])

    def test_note_progress_set_and_clear(self):
        row = dispatched_row(progress_at=NOW - 60)
        self.run_cmd(lambda: team.cmd_note(
            "bai5", 5, progress="/tmp/other.json"), [row])
        self.assertEqual(teamlib.row_progress(row)["pointer"],
                         "/tmp/other.json")
        self.run_cmd(lambda: team.cmd_note("bai5", 5, progress=""),
                     [row])
        self.assertIsNone(teamlib.row_progress(row))


class LongrunTemplateTest(unittest.TestCase):
    def test_timeout_checkpoint_then_resume(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "5.json")
            clock = [1000.0]

            def step(i, state):
                clock[0] += 10  # 每步耗 10 秒
                return longrun_template.work_one(i, state)

            rc, obj = longrun_template.run(
                5, 10, deadline_sec=25, path=path,
                now_fn=lambda: clock[0], step_fn=step)
            self.assertEqual(rc, longrun_template.EXIT_TIMEOUT)
            self.assertEqual(obj["done_count"], 3)
            self.assertEqual(obj["stage"], "timeout-checkpoint")
            saved = teamlib.read_progress_file(path)
            self.assertEqual(saved["state"]["processed"], [1, 2, 3])
            # 下一轮接续：不重跑已完成步
            rc, obj = longrun_template.run(
                5, 10, deadline_sec=1000, path=path,
                now_fn=lambda: clock[0], step_fn=step)
            self.assertEqual(rc, longrun_template.EXIT_DONE)
            self.assertEqual(obj["done_count"], 10)
            self.assertEqual(obj["state"]["processed"],
                             list(range(1, 11)))
            # 已完成再跑不重做
            rc, obj = longrun_template.run(
                5, 10, deadline_sec=1000, path=path,
                now_fn=lambda: clock[0], step_fn=step)
            self.assertEqual(rc, longrun_template.EXIT_DONE)
            self.assertEqual(obj["state"]["processed"],
                             list(range(1, 11)))


class ExpectedWaitTest(unittest.TestCase):
    # 5357 裁定 ops#692 板行 5362：hold＋机读到期/证据
    def _row(self, until, evidence="https://example.com/ruling",
             hold="等 bai5 本机放行"):
        row = dispatched_row(progress_at=NOW - 8 * 3600,
                             dispatched_ago=8 * 3600,
                             lease_until=NOW - 3600)
        meta = teamlib.parse_meta(row["meta"])
        if hold:
            meta["hold"] = hold
        meta["expected_wait_until"] = str(until)
        meta["expected_wait_evidence"] = evidence
        row["meta"] = teamlib.fmt_meta(meta)
        return row

    def test_active_suppresses_dispatch_lease_progress(self):
        row = self._row(NOW + 7 * 86400)
        self.assertTrue(boardactivity.expected_wait_active(row, NOW))
        self.assertIsNone(boardactivity.activity_finding(
            row, NOW, {5: row}, (), 6 * 3600))
        self.assertIsNone(teamlib.progress_stall(row, NOW))

    def test_expired_finding_and_no_suppress(self):
        row = self._row(NOW - 60)
        self.assertFalse(boardactivity.expected_wait_active(row, NOW))
        idx = teamgraph.build_index([row], set())
        cats = [f["category"] for f in teamgraph.board_findings(
            idx, [row], {"bai5": NOW}, NOW)]
        self.assertIn("expected_wait_expired", cats)
        self.assertNotIn("expected_wait_expired", [
            f["category"] for f in teamgraph.board_findings(
                idx, [self._row(NOW + 3600)], {"bai5": NOW}, NOW)])

    def test_presentation_requires_double_piece_not_hold(self):
        # ops#715 板行 5542：双件齐全未 hold 同样成立（note
        # 登记不写 hold，存量行 5443 形态）；缺一/坏值不成立。
        self.assertEqual(boardactivity.expected_wait(
            self._row(NOW + 3600, hold="")),
            (NOW + 3600, "https://example.com/ruling"))
        self.assertIsNone(boardactivity.expected_wait(
            self._row(NOW + 3600, evidence="无链接")))
        self.assertIsNone(boardactivity.expected_wait(
            self._row("soon")))

    def test_no_hold_active_suppresses_progress_owner(self):
        # 未 hold＋双件未到期：progress_stalled/owner_silent/
        # dispatch_stale/lease_expired 全抑制（5443 实证形态：
        # 派单 8h、进度停滞、租约过期、owner 戳过期）。
        row = dispatched_row(progress_at=NOW - 2 * 3600,
                             dispatched_ago=2 * 3600,
                             lease_until=NOW - 3600)
        meta = teamlib.parse_meta(row["meta"])
        meta["expected_wait_until"] = str(NOW + 86400)
        meta["expected_wait_evidence"] = \
            "https://example.com/ruling"
        row["meta"] = teamlib.fmt_meta(meta)
        # 对照：无双件同形态必报 progress_stalled
        bare = dispatched_row(progress_at=NOW - 2 * 3600,
                              dispatched_ago=2 * 3600,
                              lease_until=NOW - 3600)
        self.assertIsNotNone(teamlib.progress_stall(bare, NOW))
        self.assertIsNone(teamlib.progress_stall(row, NOW))
        idx = teamgraph.build_index([row], set())
        cats = [f["category"] for f in teamgraph.board_findings(
            idx, [row], {}, NOW)]
        for cat in ("progress_stalled", "owner_silent",
                    "dispatch_stale", "lease_expired",
                    "expected_wait_expired"):
            self.assertNotIn(cat, cats)

    def test_no_hold_expired_decide_and_detection_resumes(self):
        # 到期：expected_wait_expired 照报（patrol 落 pool
        # decide），行级检出恢复常态（owner_silent 照报）。
        row = self._row(NOW - 60, hold="")
        idx = teamgraph.build_index([row], set())
        cats = [f["category"] for f in teamgraph.board_findings(
            idx, [row], {}, NOW)]
        self.assertIn("expected_wait_expired", cats)
        self.assertIn("owner_silent", cats)


if __name__ == "__main__":
    unittest.main()
