#!/usr/bin/env python3
"""工具-C（by940528-sudo/muse-ops#591 板行 4245）行为夹具：
默认身份/克隆、help 瘦身、只读免护栏、origin 机械带入与补登、
done 幂等。断言钉行为不钉措辞（EXP-0011），help 长度上限除外
（验收明文要求）。"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import execsnap  # noqa: E402
import teamlib  # noqa: E402
import wakebrief  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_c", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_c", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

T = 1796837700
REASON = "https://github.com/by940528-sudo/muse-ops/issues/591"


def mkrow(**kw):
    r = {"id": 1, "owner": "bai2", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "", "title": "x",
         "updated": T, "kind": "", "src": "", "due": "", "holder": "",
         "meta": "", "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


class OriginSinglePointTest(unittest.TestCase):
    def test_ref_row_origin_is_ref(self):
        self.assertEqual(teamlib.row_origin(mkrow(ref="ops#591")),
                         "ops#591")

    def test_design_beats_ref_and_meta_origin_beats_both(self):
        r = mkrow(ref="ops#1", meta="design=https%3A%2F%2Fx")
        self.assertEqual(teamlib.row_origin(r), "https://x")
        r = mkrow(ref="ops#1", meta="design=d;origin=o")
        self.assertEqual(teamlib.row_origin(r), "o")

    def test_true_missing_empty(self):
        self.assertEqual(teamlib.row_origin(mkrow()), "")

    def test_with_origin_meta_fills_and_is_idempotent(self):
        r = mkrow(ref="ops#591", meta="broadcast=1")
        teamlib.with_origin_meta(r)
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["origin"], "ops#591")
        before = r["meta"]
        teamlib.with_origin_meta(r)
        self.assertEqual(r["meta"], before)

    def test_with_origin_meta_true_missing_no_fake(self):
        r = mkrow()
        teamlib.with_origin_meta(r)
        self.assertEqual(r["meta"], "")

    def test_presentation_warns_only_true_missing(self):
        self.assertNotIn("缺失", wakebrief.origin_line(
            row=mkrow(ref="ops#591")))
        self.assertIn("缺失", wakebrief.origin_line(row=mkrow()))
        self.assertNotIn("缺失", wakebrief.origin_line(
            obligation={"ref": "ops#591"}))
        self.assertIn("缺失", wakebrief.origin_line(obligation={}))


class CorrectMetaOriginTest(unittest.TestCase):
    def test_backfill_origin_leaves_trace(self):
        rows = [mkrow(id=7)]
        r, old, new, waived = team.apply_correct_meta(
            rows, "bai5", 7, "origin", "ops#591", REASON, T)
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual((old, new, waived), ("", "ops#591", False))
        self.assertEqual(meta["origin"], "ops#591")
        self.assertEqual(meta["corrected_by"], "bai5")
        self.assertEqual(meta["corrected_reason"], REASON)
        self.assertEqual(r["gen"], 1)
        self.assertNotIn("缺失", wakebrief.origin_line(row=r))

    def test_backfill_design_url(self):
        rows = [mkrow(id=7, ref="ops#1")]
        r, _o, _n, _w = team.apply_correct_meta(
            rows, "bai5", 7, "design", "https://example.com/plan",
            REASON, T)
        self.assertEqual(teamlib.row_origin(r),
                         "https://example.com/plan")

    def test_noop_and_bad_value_refused(self):
        rows = [mkrow(id=7, meta="origin=ops%23591")]
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta(rows, "bai5", 7, "origin",
                                    "ops#591", REASON, T)
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta([mkrow(id=7)], "bai5", 7,
                                    "origin", "随便写", REASON, T)
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta([mkrow(id=7)], "bai5", 7,
                                    "origin", "ops#591", "", T)


class HelpSlimTest(unittest.TestCase):
    def _guard_out(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, _args, _g = team._cli_guard(argv)
        return rc, buf.getvalue()

    def test_top_help_short_no_history(self):
        rc, out = self._guard_out(["--help"])
        self.assertEqual(rc, 0)
        self.assertLessEqual(len(out.splitlines()), 40)
        self.assertNotIn("v89", out)
        self.assertNotIn("版本沿革", out)
        self.assertIn("team next", out)

    def test_subcommand_help_usage_and_example(self):
        rc, out = self._guard_out(["add", "--help"])
        self.assertEqual(rc, 0)
        self.assertIn("usage: team add", out)
        self.assertIn("示例:", out)
        self.assertLessEqual(len(out.splitlines()), 5)


class DefaultIdentityTest(unittest.TestCase):
    def test_git_identity_shape_gate(self):
        with mock.patch.dict(os.environ, {"TEAM_GIT_USER": "bai5"}):
            self.assertEqual(team.default_identity(), "bai5")
        with mock.patch.dict(os.environ, {"TEAM_GIT_USER": "someone"}):
            self.assertEqual(team.default_identity(), "")
        with mock.patch.dict(os.environ, {"TEAM_GIT_USER": ""}):
            self.assertEqual(team.default_identity(), "")


class ReadonlyGuardTest(unittest.TestCase):
    def test_readonly_invocations(self):
        for argv in (["--help"], ["help", "add"], ["show", "1"],
                     ["find", "ops#1"], ["add", "--help"],
                     ["--as", "bai5", "stuck"], ["quota"], ["doctor"]):
            self.assertTrue(execsnap.is_readonly_invocation(argv), argv)

    def test_write_invocations_not_readonly(self):
        for argv in (["next"], ["add", "标题"], ["done", "1"],
                     ["note", "1", "--next", "--help"],
                     ["claim", "1"]):
            self.assertFalse(execsnap.is_readonly_invocation(argv), argv)


class DoneIdempotentTest(unittest.TestCase):
    def _run_done(self, rows, tid, archived=()):
        def fake_commit(fn, _msg):
            writes, result = fn(rows, {}, {})
            return result, rows, {}
        buf = io.StringIO()
        with mock.patch.object(team, "begin", return_value=T), \
                mock.patch.object(team, "commit", fake_commit), \
                mock.patch.object(team, "ARCHIVED_IDS", set(archived)), \
                contextlib.redirect_stdout(buf):
            rc = team.cmd_done("bai5", tid)
        return rc, buf.getvalue()

    def test_already_done_other_owner_idempotent(self):
        rows = [mkrow(id=7, owner="bai2", state="done")]
        rc, out = self._run_done(rows, 7)
        self.assertEqual(rc, 0)
        self.assertIn("已办结", out)
        self.assertIn("owner=bai2", out)

    def test_archived_idempotent(self):
        with mock.patch.object(team, "_archived_row", return_value={
                "id": 7, "owner": "bai2", "state": "done",
                "title": "x", "updated": T}):
            rc, out = self._run_done([], 7, archived={7})
        self.assertEqual(rc, 0)
        self.assertIn("board-archive/7.tsv", out)

    def test_missing_row_human_error(self):
        with self.assertRaises(team.BusinessError) as cm:
            self._run_done([], 7)
        self.assertIn("不存在", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
