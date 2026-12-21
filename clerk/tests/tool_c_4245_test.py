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
import render  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "clerk"))
from reconciler import apply as iolive  # noqa: E402
import store  # noqa: E402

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

    def test_with_origin_meta_now_stamps_created_at(self):
        # 板行 7333：新建行落行点传 now 补 created_at（静默起算
        # 认此为实质活动）；已有有效值不覆盖；不传 now（既有行
        # 补 origin）绝不回填，防刷活动时刻掩盖真静默。
        r = mkrow(ref="ops#851", meta="")
        teamlib.with_origin_meta(r, now=T)
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["created_at"], str(T))
        self.assertEqual(meta["origin"], "ops#851")
        teamlib.with_origin_meta(r, now=T + 9999)
        self.assertEqual(
            teamlib.parse_meta(r["meta"])["created_at"], str(T))
        r2 = mkrow(ref="ops#851", meta="")
        teamlib.with_origin_meta(r2)
        self.assertNotIn("created_at", teamlib.parse_meta(r2["meta"]))
        # 坏值按缺失补戳
        r3 = mkrow(ref="ops#851", meta="created_at=abc")
        teamlib.with_origin_meta(r3, now=T)
        self.assertEqual(
            teamlib.parse_meta(r3["meta"])["created_at"], str(T))

    def test_with_origin_meta_true_missing_no_fake(self):
        r = mkrow()
        teamlib.with_origin_meta(r)
        self.assertEqual(r["meta"], "")

    def test_presentation_warns_only_true_missing(self):
        self.assertNotIn("缺失", render.origin_line(
            row=mkrow(ref="ops#591")))
        self.assertIn("缺失", render.origin_line(row=mkrow()))
        self.assertNotIn("缺失", render.origin_line(
            obligation={"ref": "ops#591"}))
        self.assertIn("缺失", render.origin_line(obligation={}))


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
        self.assertNotIn("缺失", render.origin_line(row=r))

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
            rc, _args, _g = team.COMMANDS.cli_guard(argv)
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
        # TEAM_GIT_USER env 覆盖面 D8 无人在用已删（ops#645），
        # 身份只认 git config --global user.name 形状门。
        def fake(value):
            class R: stdout = value + "\n"
            return lambda cmd, **kw: R()
        for value, want in (("bai5", "bai5"), ("someone", ""),
                            ("", "")):
            with mock.patch.object(team.subprocess, "run",
                                   fake(value)):
                self.assertEqual(team.default_identity(), want)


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
        def fake_transact(fn, _msg):
            writes, result = fn(rows, {}, {})
            return result, rows, {}
        buf = io.StringIO()
        with mock.patch.object(team, "begin", return_value=T), \
                mock.patch.object(team, "transact_rows", fake_transact), \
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


class Rework228Test(unittest.TestCase):
    """首审返工（by940528-sudo/muse-pings#228 评论 7835558628）：
    默认身份只认全局 git 配置、origin 落行漏口补齐。"""

    def test_default_identity_reads_global_config(self):
        # 本机 git 包装器强制注入全局配置，临时 HOME 集成断言
        # 不成立；改 mock subprocess 断言取数参数含 --global
        # （不认 cwd 所在仓 local 配置，防认错身份）。
        calls = []
        class R: stdout = "bai2\n"
        def fake_run(cmd, **kw):
            calls.append(cmd)
            return R()
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(team.subprocess, "run", fake_run):
            self.assertEqual(team.default_identity(), "bai2")
        self.assertEqual(calls, [["git", "config", "--global",
                                  "--get", "user.name"]])

    def test_iolive_draft_row_keeps_origin(self):
        class Fake:
            def __init__(self): self.files = {}
            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.files[path] = content
                return 201, {}
            def get_contents(self, repo, path, branch=None):
                return 404, None, None
        ft = Fake()
        row = mkrow(id=0, owner="pool", ref="ops#591",
                    title="[核] x", kind="check", src="test-draft-origin")
        act = {"kind": "check", "text": "x", "writes": 1,
               "draft": "提示 {row_id}", "row": row}
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([act], [], {}, T)
        self.assertEqual(res["failed"], [])
        stored = teamlib.parse_board(
            list(ft.files.values())[0])[0]
        meta = teamlib.parse_meta(stored["meta"])
        self.assertEqual(meta.get("origin"), "ops#591")
        self.assertIn("提示", meta.get("note", ""))
        # 文员物化新建行同落 created_at（板行 7333），draft 重建
        # meta 后不丢戳
        self.assertEqual(meta.get("created_at"), str(T))

    def test_patrol_wholeskip_rows_carry_origin(self):
        import patrol
        import wholeskip
        for mod, ref in ((patrol, "ops#286"), (wholeskip, wholeskip.REF)):
            row = mkrow(ref=ref, meta="x=1")
            teamlib.with_origin_meta(row)
            self.assertEqual(
                teamlib.parse_meta(row["meta"])["origin"], ref)
        # 直落点源码同调单点（防漏口回归）
        for name in ("patrol.py", "wholeskip.py"):
            with open(os.path.join(ROOT, name)) as fh:
                src = fh.read()
            self.assertIn("teamlib.with_origin_meta(row, now=now)", src, name)


if __name__ == "__main__":
    unittest.main()
