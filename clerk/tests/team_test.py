#!/usr/bin/env python3
"""team 单测（外部评审 §3）：holder 会话锁、ready SLA、claim 额度门
（含关行豁免）、cancel 销行／retype 转类型。
team 是无扩展名脚本，用 importlib 按路径加载；只测纯函数，不碰网络。"""
import ast
import contextlib
import importlib.util
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import schema  # noqa: E402
from rules import policy  # noqa: E402 阈值单点（ops#661）
import store  # noqa: E402
import teamlib  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import boardactivity  # noqa: E402 离线差集判读单点
sys.path.insert(0, HERE)
from reap_helper import reap  # noqa: E402

import importlib.machinery  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(spec)
spec.loader.exec_module(team)

T = 1796837700


def mkrow(**kw):
    r = {"id": 1, "owner": "bai2", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "trpg#1", "title": "x",
         "updated": T, "kind": "", "src": "", "due": "", "holder": "",
         "meta": ""}
    r.update(kw)
    return r



def _store_of(fake_cas):
    """fake_cas(path, content, message, expect) -> (ok, status, detail)
    适配为 store 后端（put_contents 形），注入 team.STORE。"""
    class Backend:
        def put_contents(self, repo, path, content, message, sha=None,
                         branch=None):
            _ok, status, detail = fake_cas(path, content, message, sha)
            return status, {"message": detail}
    return store.Store(Backend(), sleep=lambda attempt: None)

class HolderTest(unittest.TestCase):
    def test_conflict_only_other_session(self):
        self.assertIsNone(team.holder_conflict(mkrow(), "bai4"))
        self.assertIsNone(team.holder_conflict(
            mkrow(holder=team.my_holder("bai4")), "bai4"))
        self.assertEqual(team.holder_conflict(
            mkrow(holder="bai4/deadbeef"), "bai4"), "bai4/deadbeef")


class StableSessionTest(unittest.TestCase):
    """ops#350：未设 TEAM_SESSION 时跨进程同一稳定会话号（claim→
    dispatch/done 的 holder 判定不冲突）；显式不同值仍互拦；
    稳定源不可用时确定性回退、不随机。"""

    def _run_proc(self, code, env_extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("TEAM_SESSION", "TEAM_SESSION_FILE")}
        env.update(env_extra)
        loader = (
            "import importlib.machinery, importlib.util, os, sys;"
            f"sys.path.insert(0, {ROOT!r});"
            "ld = importlib.machinery.SourceFileLoader("
            f"'team_mod', os.path.join({ROOT!r}, 'team'));"
            "spec = importlib.util.spec_from_loader('team_mod', ld);"
            "team = importlib.util.module_from_spec(spec);"
            "spec.loader.exec_module(team);")
        out = subprocess.run([sys.executable, "-c", loader + code],
                             capture_output=True, text=True, env=env,
                             timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def test_unset_cross_process_same_holder_no_conflict(self):
        # 验收 1：两个独立进程先后取 holder（claim 写、dispatch/done
        # 判冲突）必须同一值且无冲突
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "session")
            env = {"TEAM_SESSION_FILE": path}
            holder = self._run_proc("print(team.my_holder('bai2'))", env)
            verdict = self._run_proc(
                f"print(team.holder_conflict({{'holder': {holder!r}}},"
                " 'bai2'))", env)
            self.assertEqual(verdict, "None")
            again = self._run_proc("print(team.my_holder('bai2'))", env)
            self.assertEqual(again, holder)

    def test_explicit_different_sessions_still_conflict(self):
        # 验收 2：显式不同 TEAM_SESSION 仍互拦（--takeover 路径未改，
        # 仍以 holder_conflict 为唯一判定入口）
        holder = self._run_proc("print(team.my_holder('bai2'))",
                                {"TEAM_SESSION": "aaa"})
        self.assertEqual(holder, "bai2/aaa")
        verdict = self._run_proc(
            f"print(team.holder_conflict({{'holder': {holder!r}}}, 'bai2'))",
            {"TEAM_SESSION": "bbb"})
        self.assertEqual(verdict, "bai2/aaa")

    def test_stable_file_created_once_and_reused(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "session")
            first = team._stable_session(path)
            self.assertTrue(os.path.exists(path))
            self.assertEqual(team._stable_session(path), first)
            other = team._stable_session(os.path.join(d, "other"))
            self.assertNotEqual(other, first)

    def test_unusable_stable_source_falls_back_deterministically(self):
        # 验收 3：父目录不存在（不可写）与内容不合法都回退确定性
        # 派生并向 stderr 提示，两次取值相同（不随机）
        with tempfile.TemporaryDirectory() as d:
            missing = os.path.join(d, "no-such-dir", "session")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                a = team._stable_session(missing)
                b = team._stable_session(missing)
            self.assertEqual(a, b)
            self.assertTrue(a.startswith("host-"))
            self.assertIn("回退", err.getvalue())
            bad = os.path.join(d, "bad")
            with open(bad, "w", encoding="utf-8") as f:
                f.write("not a session!!\n")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(team._stable_session(bad), a)

    def test_explicit_env_wins_over_stable_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "session")
            with mock.patch.dict(os.environ,
                                 {"TEAM_SESSION": "explicit-1",
                                  "TEAM_SESSION_FILE": path}):
                self.assertEqual(team.resolve_session(), "explicit-1")
            self.assertFalse(os.path.exists(path))


class SlaTest(unittest.TestCase):
    def test_ready_sla_nudge_then_return_to_pool(self):
        rows = [mkrow(id=7, owner="bai2", updated=T - 10000)]
        changes, changed = reap(rows, {"bai2": T}, T)
        self.assertIn(7, changed)
        self.assertTrue(any("已 nudge" in c for c in changes))
        meta = teamlib.parse_meta(rows[0]["meta"])
        self.assertEqual(meta.get("sla_nudged"), str(T))
        t2 = T + 2 * policy.T1_SEC + 1
        reap(rows, {"bai2": t2}, t2)
        self.assertEqual(rows[0]["owner"], "pool")
        self.assertEqual(rows[0]["gen"], 2)

    def test_ready_sla_skips_stale_owner(self):
        rows = [mkrow(id=8, owner="bai2", updated=T - 10000)]
        changes, _ = reap(rows, {"bai2": T - 100000}, T)
        self.assertFalse(any("SLA" in c for c in changes))


class ReapBai0ExemptTest(unittest.TestCase):
    """板行 623：bai0 不常落戳，ready 指名行豁免回收。"""

    def test_bai0_ready_stale_stamp_not_reassigned(self):
        rows = [mkrow(id=9, owner="bai0", gen=3,
                      updated=T - policy.T1_SEC - 1)]
        # bai0 戳过期且有新鲜适格者 bai5，仍不改派、gen 不变
        changes, changed = reap(
            rows, {"bai0": T - policy.T1_SEC - 1, "bai5": T}, T)
        self.assertEqual(rows[0]["owner"], "bai0")
        self.assertEqual(rows[0]["gen"], 3)
        self.assertNotIn(9, changed)
        self.assertEqual(changes, [])

    def test_bai0_ready_over_sla_no_nudge_no_pool(self):
        rows = [mkrow(id=10, owner="bai0", gen=3,
                      updated=T - 2 * policy.T1_SEC - 1),
                mkrow(id=11, owner="bai0", gen=4,
                      updated=T - 2 * policy.T1_SEC - 1,
                      meta=f"sla_nudged={T - 2 * policy.T1_SEC}")]
        changes, changed = reap(rows, {"bai0": T}, T)
        # 戳新鲜超 SLA：未 nudge 的不 nudge，已 nudge 满期也不退 pool
        self.assertEqual([r["owner"] for r in rows], ["bai0", "bai0"])
        self.assertEqual([r["gen"] for r in rows], [3, 4])
        self.assertEqual(changed, set())
        self.assertEqual(changes, [])
        self.assertNotIn("sla_nudged",
                         teamlib.parse_meta(rows[0]["meta"]))

    def test_non_bai0_ready_stale_stamp_still_reassigned(self):
        rows = [mkrow(id=12, owner="bai2", gen=1,
                      updated=T - policy.T1_SEC - 1)]
        changes, changed = reap(
            rows, {"bai2": T - policy.T1_SEC - 1, "bai5": T}, T)
        self.assertEqual(rows[0]["owner"], "bai5")
        self.assertEqual(rows[0]["gen"], 2)
        self.assertIn(12, changed)
        self.assertTrue(any("改派 bai5" in c for c in changes))


class ReapPersonalRow5511Test(unittest.TestCase):
    """ops#704 板行 5511：改派候选不含 bai0；个人机绑定行
    （meta personal_owner 机读标记，不靠标题）不改派/不退池；
    存量误改派行补登标记后机械回绑定人。"""

    def test_bai0_never_reassign_candidate(self):
        # 只有 bai0 戳新鲜：不改派（落 bai0 即死行），原 owner 不变
        rows = [mkrow(id=20, owner="bai12", gen=1,
                      updated=T - policy.T1_SEC - 1)]
        changes, changed = reap(
            rows, {"bai12": T - policy.T1_SEC - 1, "bai0": T}, T)
        self.assertEqual((rows[0]["owner"], rows[0]["gen"]),
                         ("bai12", 1))
        self.assertNotIn(20, changed)
        # bai0 与 bai5 都新鲜且 bai0 更闲：选 bai5 不选 bai0
        rows = [mkrow(id=21, owner="bai12", gen=1,
                      updated=T - policy.T1_SEC - 1),
                mkrow(id=22, owner="bai5", gen=1, updated=T)]
        reap(rows, {"bai12": T - policy.T1_SEC - 1,
                    "bai0": T, "bai5": T - 10}, T)
        self.assertEqual(rows[0]["owner"], "bai5")

    def test_personal_row_not_reassigned_nor_pooled(self):
        meta = teamlib.fmt_meta({"personal_owner": "bai12"})
        rows = [mkrow(id=23, owner="bai12", gen=1, meta=meta,
                      updated=T - policy.T1_SEC - 1)]
        changes, changed = reap(
            rows, {"bai12": T - policy.T1_SEC - 1, "bai5": T}, T)
        self.assertEqual((rows[0]["owner"], rows[0]["gen"]),
                         ("bai12", 1))
        self.assertNotIn(23, changed)
        # SLA 面：戳新鲜超 SLA 也不 nudge 退池
        rows = [mkrow(id=24, owner="bai12", gen=1, meta=meta,
                      updated=T - 2 * policy.T1_SEC - 1)]
        changes, changed = reap(rows, {"bai12": T}, T)
        self.assertEqual(rows[0]["owner"], "bai12")
        self.assertEqual(changes, [])

    def test_misassigned_personal_row_restored(self):
        # 存量三例形态：5455 owner=bai0、5441/5453 owner=他人，
        # 补登标记后 ready 行回绑定人 gen+1（bai0 豁免不挡恢复）
        for owner in ("bai0", "bai9", "pool"):
            rows = [mkrow(id=25, owner=owner, gen=2,
                          meta=teamlib.fmt_meta(
                              {"personal_owner": "bai12"}),
                          updated=T)]
            changes, changed = reap(rows, {"bai5": T}, T)
            self.assertEqual((rows[0]["owner"], rows[0]["gen"]),
                             ("bai12", 3), owner)
            self.assertIn(25, changed)
            self.assertTrue(any("回绑定人" in c for c in changes))

    def test_title_alone_is_not_personal(self):
        # 禁标题匹配：标题写个人收口但无 meta 标记，照常改派
        rows = [mkrow(id=26, owner="bai12", gen=1,
                      title="[个人收口] bai12 薄壳",
                      updated=T - policy.T1_SEC - 1)]
        reap(rows, {"bai12": T - policy.T1_SEC - 1, "bai5": T}, T)
        self.assertEqual(rows[0]["owner"], "bai5")
        self.assertFalse(teamlib.is_personal_row(rows[0]))
        # 坏标记值不锁行
        bad = mkrow(meta=teamlib.fmt_meta(
            {"personal_owner": "nobody"}))
        self.assertEqual(teamlib.personal_owner(bad), "")

    def test_add_personal_marker_and_guards(self):
        orig = (team.begin, team.transact_rows)
        rows = []
        team.begin = lambda me, write_stamp=False: T
        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}
        team.transact_rows = fake_transact
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                team.cmd_add("bai2", "bai12", "bai12 薄壳个人收口",
                             "ops#704", [], kind="work",
                             personal_owner="bai12")
            self.assertEqual(
                teamlib.personal_owner(rows[-1]), "bai12")
            self.assertIn("--personal",
                          team.COMMANDS["add"].bool_flags)
            self.assertIn("--personal-owner",
                          team.COMMANDS["add"].value_flags)
            self.assertIn("--personal",
                          team.COMMANDS["add"].usage)
            # owner != 绑定人 / pool 落个人行：当场拒不落行
            for owner in ("bai5", "pool"):
                with self.assertRaises(team.BusinessError):
                    team.cmd_add("bai2", owner, "x", "ops#704", [],
                                 personal_owner="bai12")
            self.assertEqual(len(rows), 1)
        finally:
            team.begin, team.transact_rows = orig

    def test_correct_meta_backfills_personal_owner(self):
        rows = [mkrow(id=5455, owner="bai0", gen=2, ref="ops#704")]
        r, old, new, _w = team.apply_correct_meta(
            rows, "bai2", 5455, "personal_owner", "bai12",
            reason="https://github.com/by940528-sudo/muse-ops/"
                   "issues/704", t=T)
        self.assertEqual((old, new), ("", "bai12"))
        self.assertEqual(teamlib.personal_owner(r), "bai12")
        self.assertEqual((r["owner"], r["gen"]), ("bai0", 2))
        # 补登后文员恢复面接手（与上一测同链）
        reap(rows, {"bai5": T}, T)
        self.assertEqual((rows[0]["owner"], rows[0]["gen"]),
                         ("bai12", 3))
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta(
                rows, "bai2", 5455, "personal_owner", "nobody",
                reason="https://example.com/x", t=T)

    def test_personal_claim_blocked_for_others(self):
        row = mkrow(id=27, owner="pool",
                    meta=teamlib.fmt_meta(
                        {"personal_owner": "bai12"}))
        ok, no = team.pool_split([row], "bai5", None, T)
        self.assertEqual(ok, [])
        self.assertIn("个人机绑定", no[0][1])
        ok, no = team.pool_split([row], "bai12", None, T)
        self.assertEqual([r["id"] for r in ok], [27])


class QuotaGateTest(unittest.TestCase):
    """额度门硬拦（2026-12-10，#349 撤销后工具实测）：超线 block、
    unknown 中间路径放行一次＋提醒、线下 pass。"""

    OVER = {"used_pct": "95", "quota_rem": "100",
            "reset_at": "2026-12-16 20:06 JST"}
    UNDER = {"used_pct": "10", "quota_rem": "4000",
             "reset_at": "2026-12-16 20:06 JST"}
    UNKNOWN = {"used_pct": "unknown", "quota_rem": "unknown",
               "reset_at": "unknown"}

    def test_gate_blocks_over_soft_line_with_four_numbers(self):
        team.BEGIN_INFO["report"] = dict(self.OVER)
        verdict, gate = team.claim_quota_gate("bai2", T)
        self.assertEqual(verdict, "block")
        self.assertTrue(gate.startswith("额度门拒绝"))
        for needle in ("used_pct=95", "√t=", "t=", "reset_at=2026-12-16 20:06 JST",
                       "quota_rem=100", "超线停接池行；在办、点名行不受此门"):
            self.assertIn(needle, gate)

    def test_gate_unknown_passes_once_with_reminder(self):
        team.BEGIN_INFO["report"] = dict(self.UNKNOWN)
        verdict, gate = team.claim_quota_gate("bai2", T)
        self.assertEqual(verdict, "pass")
        self.assertIn("额度门：unknown", gate)
        self.assertIn("放行一次", gate)
        # unknown 提醒改为查直读接口，不再要求自报补报
        self.assertIn("subscription-status", gate)

    def test_gate_within_line_passes(self):
        team.BEGIN_INFO["report"] = dict(self.UNDER)
        verdict, gate = team.claim_quota_gate("bai2", T)
        self.assertEqual(verdict, "pass")
        self.assertIn("软档内", gate)


class ClaimGateTest(unittest.TestCase):
    """cmd_claim 集成：mock begin/commit/brief，只验门在落盘前的行为。"""

    def run_claim(self, rows, report, me="bai2", tid=1, ref_status=None, **kw):
        import contextlib
        import io
        orig = (team.begin, team.transact_rows, team.print_task_brief,
                team.fetch_ref_status)
        out = io.StringIO()

        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = report
            return T

        def fake_transact(fn, message):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        team.begin, team.transact_rows = fake_begin, fake_transact
        team.print_task_brief = lambda *a, **k: None
        team.fetch_ref_status = lambda ref: ref_status
        try:
            with contextlib.redirect_stdout(out):
                rc = team.cmd_claim(me, tid, **kw)
        finally:
            (team.begin, team.transact_rows, team.print_task_brief,
             team.fetch_ref_status) = orig
        return rc, out.getvalue()

    def test_pool_claim_blocked_over_line_row_untouched(self):
        row = mkrow(id=1, owner="pool")
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim([row], dict(QuotaGateTest.OVER))
        self.assertIn("超线停接池行", str(cm.exception))
        self.assertEqual(row["owner"], "pool")
        self.assertEqual(row["state"], "ready")

    def test_reclaim_own_doing_does_not_renew_lease(self):
        # 板行 2705：claim 续租退役，重 claim 本人 doing 不续
        # lease_until（续期靠分支推送/team note/dispatch）。
        row = mkrow(id=1, owner="bai2", state="doing",
                    lease_until=T + 600, holder="bai2/sess")
        orig_holder = team.my_holder
        team.my_holder = lambda me: "bai2/sess"
        try:
            rc, _out = self.run_claim([row], dict(QuotaGateTest.UNDER))
        finally:
            team.my_holder = orig_holder
        self.assertEqual(rc, 0)
        self.assertEqual(row["lease_until"], T + 600)

    def test_takeover_other_doing_stale_lease(self):
        # ops#969：他人 doing 租约过期且无派单保护，--takeover
        # 换手 gen+1、清上一手进度/派单标记、留 takeover_from。
        row = mkrow(id=1, owner="bai13", state="doing", gen=2,
                    lease_until=T - 60,
                    meta=f"dispatched={T - 7 * 3600};progress_at={T - 3600}")
        rc, out = self.run_claim([row], dict(QuotaGateTest.UNDER),
                                 takeover=True)
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("bai2", "doing", 3))
        self.assertIn("takeover_from=bai13", row["meta"])
        self.assertNotIn("dispatched=", row["meta"])
        self.assertNotIn("progress_at=", row["meta"])
        self.assertIn("接管", out)

    def test_takeover_other_doing_dispatch_protected_rejected(self):
        # ops#969/9333 形态：租约刚过期但刚重新派单，6 小时保护
        # 期内接管被拒，信息写明保护到期，行不被改动。
        row = mkrow(id=1, owner="bai13", state="doing", gen=2,
                    lease_until=T - 60, meta=f"dispatched={T - 60}")
        with self.assertRaises(team.ContentionError) as cm:
            self.run_claim([row], dict(QuotaGateTest.UNDER),
                           takeover=True)
        self.assertIn("派单保护至", str(cm.exception))
        self.assertEqual((row["owner"], row["gen"]), ("bai13", 2))

    def test_claim_other_doing_without_takeover_explains(self):
        row = mkrow(id=1, owner="bai13", state="doing", gen=2,
                    lease_until=T - 60)
        with self.assertRaises(team.ContentionError) as cm:
            self.run_claim([row], dict(QuotaGateTest.UNDER))
        self.assertIn("--takeover", str(cm.exception))
        self.assertEqual(row["owner"], "bai13")

    def test_claim_other_row_refused_escape_hint(self):
        # 他人行 claim 拒绝（ready 指名行与 doing 无 takeover
        # 两路）文案须指向 escape close 出口，不等回收。
        row = mkrow(id=1, owner="bai13", state="ready", gen=1)
        with self.assertRaises(team.ContentionError) as cm:
            self.run_claim([row], dict(QuotaGateTest.UNDER))
        self.assertIn("team escape 1 --mode close",
                      str(cm.exception))
        self.assertEqual((row["owner"], row["state"]),
                         ("bai13", "ready"))
        doing = mkrow(id=1, owner="bai13", state="doing", gen=2,
                      lease_until=T + 600)
        with self.assertRaises(team.ContentionError) as cm:
            self.run_claim([doing], dict(QuotaGateTest.UNDER))
        self.assertIn("team escape 1 --mode close",
                      str(cm.exception))
        self.assertEqual((doing["owner"], doing["gen"]),
                         ("bai13", 2))

    def test_takeover_over_line_rejected_row_untouched(self):
        # 接管同走认领门：额度超线接管 stale 行被拒、行不被改动
        row = mkrow(id=1, owner="bai13", state="doing", gen=2,
                    lease_until=T - 60)
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim([row], dict(QuotaGateTest.OVER),
                           takeover=True)
        self.assertIn("超线停接池行", str(cm.exception))
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("bai13", "doing", 2))

    def test_takeover_by_bai0_rejected_row_untouched(self):
        # 接管同走认领门：bai0 不认领池任务硬拦同样适用于接管
        row = mkrow(id=1, owner="bai13", state="doing", gen=2,
                    lease_until=T - 60)
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim([row], dict(QuotaGateTest.UNDER),
                           me="bai0", takeover=True)
        self.assertIn("不认领池任务", str(cm.exception))
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("bai13", "doing", 2))

    def test_bai0_pool_claim_hard_blocked_named_allowed(self):
        # ops#361：bai0 认领池行硬拦（额度软档内也拦）、行不被改动；
        # 点名行 owner=bai0 照常认领
        row = mkrow(id=1, owner="pool")
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim([row], dict(QuotaGateTest.UNDER), me="bai0")
        self.assertIn("不认领池任务", str(cm.exception))
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))
        named = mkrow(id=1, owner="bai0")
        rc, _out = self.run_claim([named], dict(QuotaGateTest.OVER),
                                  me="bai0")
        self.assertEqual(rc, 0)
        self.assertEqual((named["owner"], named["state"]),
                         ("bai0", "doing"))

    def test_pool_claim_allowed_under_line(self):
        row = mkrow(id=1, owner="pool")
        rc, _out = self.run_claim([row], dict(QuotaGateTest.UNDER))
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai2", "doing"))

    def test_named_row_bypasses_gate_over_line(self):
        row = mkrow(id=1, owner="bai2")  # 点名行：owner 已是认领人
        rc, _out = self.run_claim([row], dict(QuotaGateTest.OVER))
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai2", "doing"))

    def test_pool_claim_unknown_passes_once_with_reminder(self):
        row = mkrow(id=1, owner="pool")
        rc, out = self.run_claim([row], dict(QuotaGateTest.UNKNOWN))
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai2", "doing"))
        self.assertIn("放行一次", out)

    def test_pool_claim_over_line_merged_pr_close_row_exempt(self):
        """关行豁免（用户 2026-12-10 16:20 亲示）：超线但 ref PR 已合入，
        claim 放行关行，输出注明豁免。"""
        row = mkrow(id=1, owner="pool", ref="pings#16")
        st = {"state": "closed", "merged": True, "is_pr": True,
              "head": "abcd1234", "first_line": ""}
        rc, out = self.run_claim([row], dict(QuotaGateTest.OVER),
                                 ref_status=st)
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai2", "doing"))
        self.assertIn("额度门豁免（关行）", out)
        self.assertIn("已合入", out)

    def test_pool_claim_over_line_closed_unmerged_pr_exempt(self):
        row = mkrow(id=1, owner="pool", ref="pings#13")
        st = {"state": "closed", "merged": False, "is_pr": True,
              "head": "abcd1234", "first_line": ""}
        rc, out = self.run_claim([row], dict(QuotaGateTest.OVER),
                                 ref_status=st)
        self.assertEqual(rc, 0)
        self.assertIn("已关闭", out)

    def test_pool_claim_over_line_open_pr_still_blocked(self):
        row = mkrow(id=1, owner="pool", ref="pings#99")
        st = {"state": "open", "merged": False, "is_pr": True,
              "head": "abcd1234", "first_line": ""}
        with self.assertRaises(team.BusinessError):
            self.run_claim([row], dict(QuotaGateTest.OVER), ref_status=st)
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))

    def test_pool_claim_over_line_closed_issue_not_exempt(self):
        """ref 是已关 issue（非 PR）不豁免：豁免只认 PR 合入/关闭。"""
        row = mkrow(id=1, owner="pool", ref="ops#4")
        st = {"state": "closed", "merged": False, "is_pr": False,
              "head": "", "first_line": ""}
        with self.assertRaises(team.BusinessError):
            self.run_claim([row], dict(QuotaGateTest.OVER), ref_status=st)
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))




class BroadcastClaimTest(unittest.TestCase):
    """板行 3597：team claim 广播行默认硬拒（meta broadcast=1
    无前缀/标题前缀两形态）、行状态不变，明示广播行勿认领、
    全员齐后带显式 flag 关行；--close-broadcast 放行认领关行；
    claim <ref> 认领既有广播行同口径。"""

    def test_board_claim_broadcast_refused_flag_allows(self):
        gate = ClaimGateTest("test_pool_claim_allowed_under_line")
        for row in (mkrow(id=3596, owner="pool", title="全队同步件",
                          meta="broadcast=1"),
                    mkrow(id=3596, owner="pool",
                          title="[全队] 同步，勿认领")):
            with self.assertRaises(team.BusinessError) as cm:
                gate.run_claim([row], dict(QuotaGateTest.UNDER),
                               tid=3596)
            self.assertIn("广播行勿认领",
                          str(cm.exception))
            self.assertIn("--close-broadcast", str(cm.exception))
            self.assertEqual((row["owner"], row["state"], row["gen"]),
                             ("pool", "ready", 1))
            rc, _out = gate.run_claim(
                [row], dict(QuotaGateTest.UNDER), tid=3596,
                close_broadcast=True)
            self.assertEqual(rc, 0)
            self.assertEqual((row["owner"], row["state"]),
                             ("bai2", "doing"))

    def test_ref_claim_existing_broadcast_row_refused_flag_allows(self):
        def run(me, row, **kw):
            rows = [row]
            orig = (team.begin, team.transact_rows, team.print_task_brief,
                    team._claim_fresh_block)
            ob = {"id": "ob-3597", "kind": "review", "pool": True,
                  "target": {"type": "pr", "ref": "pings#180"},
                  "excluded": [], "suspended": False,
                  "presentation": "expanded", "presented_to": []}
            def fake_begin(m, write_stamp=False):
                team.BEGIN_INFO["report"] = dict(QuotaGateTest.UNDER)
                team.BEGIN_INFO["rows_at_begin"] = rows
                return T
            team.begin = fake_begin
            team.transact_rows = lambda fn, msg: (fn(rows, {}, {})[1], rows, {})
            team.print_task_brief = lambda *a, **k: None
            team._claim_fresh_block = lambda *a, **k: None
            import doorbell
            orig_world = inbox.world_inbox_full
            inbox.world_inbox_full = (
                lambda root, m, t: {"pool": [ob], "suspended": []})
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    return team.cmd_claim_ref(me, "pings#180", **kw)
            finally:
                inbox.world_inbox_full = orig_world
                (team.begin, team.transact_rows, team.print_task_brief,
                 team._claim_fresh_block) = orig
        row = mkrow(id=3596, owner="pool", ref="pings#180",
                    title="[全队] 同步，勿认领", kind="review",
                    meta="broadcast=1")
        with self.assertRaises(team.BusinessError) as cm:
            run("bai8", row)
        self.assertIn("广播行勿认领", str(cm.exception))
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("pool", "ready", 1))
        self.assertEqual(run("bai8", row, close_broadcast=True), 0)
        self.assertEqual((row["owner"], row["state"]),
                         ("bai8", "doing"))


class BroadcastRosterTest(unittest.TestCase):
    """板行 3831（ops#379 方案 A）：名册份额机械判据——未齐
    --close-broadcast 硬拒列缺席、team share 自记/豁免/幂等、
    名册外登记拒、cancel 未齐须 reason、存量无名册旧口径。"""

    def _share(self, me, rows, **kw):
        orig = (team.begin, team.transact_rows)
        team.begin = lambda m, write_stamp=False: T
        team.transact_rows = lambda fn, msg: (fn(rows, {}, {})[1], rows, {})
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = team.cmd_share(me, 3831, **kw)
            return rc, out.getvalue()
        finally:
            team.begin, team.transact_rows = orig

    def test_missing_gate_share_waive_and_close(self):
        row = mkrow(id=3831, owner="pool", title="[全队] 同步",
                    meta=teamlib.fmt_meta(
                        {"broadcast": "1",
                         "roster": "bai1,bai2,bai10"}))
        self.assertEqual(teamlib.broadcast_missing(row),
                         ["bai1", "bai2", "bai10"])
        block = teamlib.broadcast_claim_block(row, True)
        self.assertIn("缺席 bai1、bai2、bai10", block)
        # 无证据链接拒登记；名册外拒登记
        with self.assertRaises(team.BusinessError):
            self._share("bai1", [row], evidence="回帖了")
        with self.assertRaises(team.BusinessError):
            self._share("bai9", [row],
                        evidence="https://example.com/c1")
        rc, out = self._share(
            "bai1", [row], evidence="https://example.com/c1")
        self.assertEqual(rc, 0)
        self.assertIn("仍缺席 bai2、bai10", out)
        # 幂等重复登记不重复写
        meta_before = row["meta"]
        self._share("bai1", [row],
                    evidence="https://example.com/c1")
        self.assertEqual(row["meta"], meta_before)
        # 豁免须 reason 链接；豁免后只剩 bai10
        with self.assertRaises(team.BusinessError):
            self._share("bai1", [row], waive=["bai2"])
        self._share("bai1", [row], waive=["bai2"],
                    reason="https://example.com/decide")
        self.assertEqual(teamlib.broadcast_missing(row), ["bai10"])
        self.assertIn("缺席 bai10",
                      teamlib.broadcast_claim_block(row, True))
        self._share("bai10", [row],
                    evidence="https://example.com/c10")
        self.assertEqual(teamlib.broadcast_missing(row), [])
        self.assertIsNone(teamlib.broadcast_claim_block(row, True))

    def test_cancel_unfinished_broadcast_needs_reason(self):
        row = mkrow(id=3831, owner="pool", title="[全队] 同步",
                    meta=teamlib.fmt_meta(
                        {"broadcast": "1", "roster": "bai1,bai2",
                         "shares_done": "bai1"}))
        orig = (team.begin, team.transact_rows)
        team.begin = lambda m, write_stamp=False: T
        team.transact_rows = lambda fn, msg: (fn([row], {}, {})[1], [row], {})
        try:
            with self.assertRaises(team.BusinessError) as cm:
                team.cmd_cancel("bai1", 3831)
            self.assertIn("缺席 bai2", str(cm.exception))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(team.cmd_cancel(
                    "bai1", 3831,
                    reason="https://example.com/dup"), 0)
        finally:
            team.begin, team.transact_rows = orig
        self.assertEqual(row["state"], "done")
        self.assertEqual(teamlib.parse_meta(row["meta"]).get(
            "cancelled_reason"), "https://example.com/dup")

    def test_default_roster_excludes_bai0(self):
        # 板行 6671（ops#717 评论 7914051349）：缺省名册恒剔
        # bai0/pool，落行者本人（含 bai0 落行）不回加；显式
        # --roster 点名集合原样冻结（真需 bai0 动作的正路）。
        rows = [mkrow(id=1, owner="bai0"), mkrow(id=2, owner="bai2"),
                mkrow(id=3, owner="pool")]
        stamps = {"bai0": T, "bai1": T, "bai10": T}
        self.assertEqual(
            teamlib.default_broadcast_roster(rows, stamps, "bai9"),
            ["bai1", "bai2", "bai9", "bai10"])
        self.assertEqual(
            teamlib.default_broadcast_roster(rows, stamps, "bai0"),
            ["bai1", "bai2", "bai10"])

    def test_legacy_no_roster_old_path(self):
        row = mkrow(id=3596, owner="pool", title="[全队] 旧行",
                    meta="broadcast=1")
        self.assertEqual(teamlib.broadcast_missing(row), [])
        self.assertIsNone(teamlib.broadcast_claim_block(row, True))
        with self.assertRaises(team.BusinessError) as cm:
            self._share("bai1", [dict(row, id=3831)],
                        evidence="https://example.com/c1")
        self.assertIn("无 roster", str(cm.exception))


class ConfirmReviewClaimTest(unittest.TestCase):
    """板行 3312 首审打回必改 4：确认复核阶段 team claim 两路
    （claim <ref> 与 claim <板行号>）硬拒无测试。作者 bai1、
    首审 bai7、原复核者 bai5；未超时非原复核者两路均被拒
    且原因明示原复核者，原复核者可认领，超时后适格成员
    可认领（作者/首审/bai0 仍拒）。mock begin/commit/义务
    事实，不碰网络。"""

    def obligation(self, expand_at):
        return {"id": "ob-confirm", "kind": "review",
                "subtype": "second-review", "pool": True,
                "target": {"type": "pr", "ref": "pings#158"},
                "excluded": ["bai1", "bai7"], "suspended": False,
                "presentation": "targeted",
                "presented_to": ["bai5", "bai9"],
                "confirm_reviewer": "bai5", "expand_at": expand_at}

    def second_row(self):
        return mkrow(id=9, owner="pool", ref="pings#158",
                     title="[复核] pings#158 池两审复核",
                     kind="review", meta="author=bai1")

    def harness(self, rows, expand_at):
        orig = (team.begin, team.transact_rows, team.print_task_brief,
                team._second_review_obligation,
                team._claim_fresh_block)
        ob = self.obligation(expand_at)

        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = dict(QuotaGateTest.UNDER)
            team.BEGIN_INFO["rows_at_begin"] = rows
            return T

        def fake_transact(fn, message):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        team.begin, team.transact_rows = fake_begin, fake_transact
        team.print_task_brief = lambda *a, **k: None
        team._second_review_obligation = lambda me, ref, t: ob
        # 事实复核硬拦（muse-ops#500）本类只验确认复核判据，
        # 现查面 mock 放行；硬拦本身见 dissolving_test。
        team._claim_fresh_block = lambda *a, **k: None
        return orig, ob

    def restore(self, orig):
        (team.begin, team.transact_rows, team.print_task_brief,
         team._second_review_obligation,
         team._claim_fresh_block) = orig

    def run_board_claim(self, me, expand_at):
        rows = [self.second_row()]
        orig, _ob = self.harness(rows, expand_at)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_claim(me, 9)
        finally:
            self.restore(orig)
        return rc, rows[0]

    def run_ref_claim(self, me, expand_at):
        import doorbell
        rows = []
        orig, ob = self.harness(rows, expand_at)
        orig_world = inbox.world_inbox_full
        inbox.world_inbox_full = (
            lambda root, m, t: {"pool": [ob], "suspended": []})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_claim_ref(me, "pings#158")
        finally:
            inbox.world_inbox_full = orig_world
            self.restore(orig)
        return rc, rows

    def test_board_claim_unexpired_non_confirm_refused(self):
        for me in ("bai9", "bai7"):
            with self.assertRaises(team.BusinessError) as cm:
                self.run_board_claim(me, T + 1800)
            self.assertIn("原复核者 bai5", str(cm.exception), me)

    def test_board_claim_confirm_reviewer_and_expanded(self):
        rc, row = self.run_board_claim("bai5", T + 1800)
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai5", "doing"))
        rc, row = self.run_board_claim("bai9", T - 1)
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai9", "doing"))

    def test_board_claim_expanded_author_first_bai0_refused(self):
        for me in ("bai1", "bai7", "bai0"):
            with self.assertRaises(team.BusinessError, msg=me):
                self.run_board_claim(me, T - 1)

    def test_ref_claim_unexpired_non_confirm_refused(self):
        with self.assertRaises(team.BusinessError) as cm:
            self.run_ref_claim("bai9", T + 1800)
        self.assertIn("原复核者 bai5", str(cm.exception))
        # 首审 bai7 先撞涉事排除，同样被拒
        with self.assertRaises(team.BusinessError):
            self.run_ref_claim("bai7", T + 1800)

    def test_ref_claim_confirm_reviewer_and_expanded(self):
        rc, rows = self.run_ref_claim("bai5", T + 1800)
        self.assertEqual(rc, 0)
        self.assertEqual((rows[0]["owner"], rows[0]["state"]),
                         ("bai5", "doing"))
        rc, rows = self.run_ref_claim("bai9", T - 1)
        self.assertEqual(rc, 0)
        self.assertEqual((rows[0]["owner"], rows[0]["state"]),
                         ("bai9", "doing"))

    def test_ref_claim_expanded_author_first_bai0_refused(self):
        for me in ("bai1", "bai7", "bai0"):
            with self.assertRaises(team.BusinessError, msg=me):
                self.run_ref_claim(me, T - 1)


class ConflictClaimRefTest(unittest.TestCase):
    """板行 3456：conflict 池义务 claim 入口；同 ref 挂起审查
    并存时认领 conflict 不被挡，作者 excluded。"""

    def run_claim(self, me):
        rows = []
        orig = (team.begin, team.transact_rows, team.print_task_brief)
        obs = [
            {"id": "ob-rev", "kind": "review", "pool": True,
             "target": {"type": "pr", "ref": "ops#465"},
             "excluded": ["bai1"], "suspended": True,
             "suspend_reason": "冲突，解冲突后恢复审查建议"},
            {"id": "ob-conf", "kind": "conflict", "pool": True,
             "target": {"type": "pr", "ref": "ops#465"},
             "excluded": ["bai1"], "suspended": False}]
        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = dict(QuotaGateTest.UNDER)
            team.BEGIN_INFO["rows_at_begin"] = rows
            return T
        team.begin = fake_begin
        team.transact_rows = lambda fn, msg: (fn(rows, {}, {})[1], rows, {})
        team.print_task_brief = lambda *a, **k: None
        import doorbell
        orig_world = inbox.world_inbox_full
        inbox.world_inbox_full = (
            lambda root, m, t: {"pool": obs[1:], "suspended": obs[:1]})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_claim_ref(me, "ops#465")
        finally:
            inbox.world_inbox_full = orig_world
            team.begin, team.transact_rows, team.print_task_brief = orig
        return rc, rows

    def test_conflict_claimable_despite_suspended_review(self):
        rc, rows = self.run_claim("bai11")
        self.assertEqual(rc, 0)
        self.assertEqual((rows[0]["owner"], rows[0]["kind"],
                          rows[0]["state"]),
                         ("bai11", "conflict", "doing"))

    def test_conflict_author_excluded(self):
        with self.assertRaises(team.BusinessError):
            self.run_claim("bai1")


class ClaimRefRowExcludedTest(unittest.TestCase):
    """板行 3576：team claim <ref> 认领既有 pool/本人行须核目标行
    meta excluded（teamlib.row_excluded，与板行号 claim 同判据）。
    实证复刻：派生义务 excluded 只含作者 bai9，复核行 meta
    excluded=bai9,bai1,bai11，bai1 经 ref 认领曾被放行误认领。
    涉事者两路均被拒且行状态不变，适格者照常认领；存量单值
    meta exclude 同口径。mock begin/commit/义务事实，不碰网络。"""

    def run_claim(self, me, row):
        rows = [row]
        orig = (team.begin, team.transact_rows, team.print_task_brief,
                team._claim_fresh_block)
        ob = {"id": "ob-3576", "kind": "review",
              "subtype": "second-review", "pool": True,
              "target": {"type": "pr", "ref": "pings#178"},
              "excluded": ["bai9"], "suspended": False,
              "presentation": "expanded", "presented_to": []}

        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = dict(QuotaGateTest.UNDER)
            team.BEGIN_INFO["rows_at_begin"] = rows
            return T

        team.begin = fake_begin
        team.transact_rows = lambda fn, msg: (fn(rows, {}, {})[1], rows, {})
        team.print_task_brief = lambda *a, **k: None
        team._claim_fresh_block = lambda *a, **k: None
        import doorbell
        orig_world = inbox.world_inbox_full
        inbox.world_inbox_full = (
            lambda root, m, t: {"pool": [ob], "suspended": []})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_claim_ref(me, "pings#178")
        finally:
            inbox.world_inbox_full = orig_world
            (team.begin, team.transact_rows, team.print_task_brief,
             team._claim_fresh_block) = orig
        return rc, rows[0]

    def pool_row(self, meta="excluded=bai9,bai1,bai11"):
        return mkrow(id=3574, owner="pool", ref="pings#178",
                     title="[复核] pings#178 池两审复核",
                     kind="review", meta=meta)

    def test_pool_row_excluded_refused_row_unchanged(self):
        row = self.pool_row()
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim("bai1", row)
        self.assertIn("meta excluded 含 bai1", str(cm.exception))
        self.assertIn("bai9、bai1、bai11", str(cm.exception))
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("pool", "ready", 1))

    def test_pool_row_legacy_exclude_refused(self):
        row = self.pool_row(meta="exclude=bai1")
        with self.assertRaises(team.BusinessError):
            self.run_claim("bai1", row)
        self.assertEqual((row["owner"], row["state"]),
                         ("pool", "ready"))

    def test_pool_row_eligible_claims(self):
        rc, row = self.run_claim("bai5", self.pool_row())
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("bai5", "doing", 2))

    def test_own_row_excluded_refused_row_unchanged(self):
        row = mkrow(id=3574, owner="bai1", ref="pings#178",
                    title="[复核] pings#178 池两审复核",
                    kind="review", meta="excluded=bai9,bai1,bai11")
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim("bai1", row)
        self.assertIn("meta excluded 含 bai1", str(cm.exception))
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("bai1", "ready", 1))

    def test_own_row_eligible_claims(self):
        row = mkrow(id=3574, owner="bai5", ref="pings#178",
                    title="[复核] pings#178 池两审复核",
                    kind="review", meta="excluded=bai9,bai1,bai11")
        rc, row = self.run_claim("bai5", row)
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]),
                         ("bai5", "doing"))


class EmptyRefClaimTest(unittest.TestCase):
    """板行 3470 必改 3：空/不可解析 ref 不硬拒。"""

    def test_empty_ref_no_fresh_block(self):
        ob = {"kind": "review"}
        self.assertIsNone(team._claim_fresh_block("bai11", "", ob, []))
        self.assertIsNone(
            team._claim_fresh_block("bai11", "不是ref", ob, []))


class FetchRefStatusTest(unittest.TestCase):
    """fetch_ref_status 异常路径：pulls 端点抛异常时不得崩溃，
    整体返回 None（板行 3832 首审必改 3，pings#201 评论
    7790558909：merged/head 未读到不许用 issues 的 state 拼
    半成品冒充已读，调用方标 unknown），关行豁免照拦
    （状态读不到不豁免，不误放行）。"""

    def test_pulls_exception_returns_none_without_crash_or_exempt(self):
        orig = team.localfacts.api

        def fake_call_api(method, repo, path):
            if path.startswith("issues/"):
                return 200, {"state": "open", "body": "x",
                             "pull_request": {}}
            raise ConnectionError("pulls down")

        team.localfacts.api = fake_call_api
        try:
            st = team.fetch_ref_status("pings#16")
            exempt, why = team.close_row_exempt(
                mkrow(id=1, owner="pool", ref="pings#16"))
        finally:
            team.localfacts.api = orig
        self.assertIsNone(st)
        self.assertFalse(exempt)
        self.assertEqual(why, "")


class CancelRetypeTest(unittest.TestCase):
    """cancel 销 pool 行／retype 转类型（#252 工具缺口）。mock begin/commit。"""

    def run_cmd(self, fn_call, rows):
        import contextlib
        import io
        orig = (team.begin, team.transact_rows)
        out = io.StringIO()
        team.begin = lambda m, write_stamp=False: T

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

    def test_cancel_pool_ready_row(self):
        row = mkrow(id=5, owner="pool", gen=1, meta="src=x")
        rc, out = self.run_cmd(lambda: team.cmd_cancel("bai5", 5), [row])
        self.assertEqual(rc, 0)
        self.assertEqual((row["state"], row["gen"]), ("done", 2))
        meta = teamlib.parse_meta(row["meta"])
        self.assertEqual(meta.get("cancelled_by"), "bai5")
        self.assertEqual(meta.get("src"), "x")  # 原 meta 保留
        self.assertIn("cancelled #5", out)

    def test_cancel_named_row_refused_untouched(self):
        row = mkrow(id=5, owner="bai4", state="doing", gen=2)
        with self.assertRaises(team.BusinessError) as cm:
            self.run_cmd(lambda: team.cmd_cancel("bai5", 5), [row])
        # 板行 9386：拒绝须指向 escape close 出口，不等回收
        self.assertIn("team escape 5 --mode close",
                      str(cm.exception))
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("bai4", "doing", 2))

    def test_done_other_row_refused_escape_hint(self):
        row = mkrow(id=5, owner="bai4", state="doing", gen=2)
        with self.assertRaises(team.BusinessError) as cm:
            self.run_cmd(lambda: team.cmd_done("bai5", 5), [row])
        self.assertIn("team escape 5 --mode close",
                      str(cm.exception))
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("bai4", "doing", 2))

    def test_cancel_done_row_idempotent(self):
        row = mkrow(id=5, owner="pool", state="done", gen=3)
        rc, _ = self.run_cmd(lambda: team.cmd_cancel("bai5", 5), [row])
        self.assertEqual(rc, 0)
        self.assertEqual(row["gen"], 3)

    def test_retype_pool_and_own_rows(self):
        row = mkrow(id=5, owner="pool", kind="work")
        rc, out = self.run_cmd(
            lambda: team.cmd_retype("bai5", 5, "review"), [row])
        self.assertEqual(rc, 0)
        self.assertEqual(row["kind"], "review")
        self.assertIn("work->review", out)
        own = mkrow(id=6, owner="bai5", state="doing", kind="")
        self.run_cmd(lambda: team.cmd_retype("bai5", 6, "ask"), [own])
        self.assertEqual(own["kind"], "ask")
        self.assertEqual((own["owner"], own["state"]), ("bai5", "doing"))

    def test_retype_other_owner_and_done_and_bad_kind_refused(self):
        other = mkrow(id=5, owner="bai4", state="doing", kind="work")
        with self.assertRaises(team.BusinessError):
            self.run_cmd(lambda: team.cmd_retype("bai5", 5, "review"),
                         [other])
        self.assertEqual(other["kind"], "work")
        done = mkrow(id=5, owner="pool", state="done", kind="work")
        with self.assertRaises(team.BusinessError):
            self.run_cmd(lambda: team.cmd_retype("bai5", 5, "review"),
                         [done])
        with self.assertRaises(team.BusinessError):
            team.cmd_retype("bai5", 5, "bogus")


class NoteTest(unittest.TestCase):
    """ops#261 Phase 0 team note：本人行写 branch/next/wo 三列。
    mock begin/commit（同 CancelRetypeTest 口径）。"""

    def run_cmd(self, fn_call, rows):
        import contextlib
        import io
        orig = (team.begin, team.transact_rows)
        out = io.StringIO()
        team.begin = lambda m, write_stamp=False: T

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

    def test_note_own_doing_row_renews_lease(self):
        row = mkrow(id=5, owner="bai6", state="doing", gen=2,
                    lease_until=T + 60, updated=T - 1000)
        rc, out = self.run_cmd(
            lambda: team.cmd_note("bai6", 5, branch="work/bai6/x",
                                  next_step="等复审", wo="ops#261"),
            [row])
        self.assertEqual(rc, 0)
        self.assertEqual((row["branch"], row["next"], row["wo"]),
                         ("work/bai6/x", "等复审", "ops#261"))
        self.assertEqual(row["updated"], T)
        self.assertEqual(row["lease_until"], T + team.LEASE)  # 沿 claim 续租
        self.assertEqual(row["gen"], 2)  # gen 不动（非转球）
        self.assertIn("noted #5", out)

    def test_note_partial_and_clear(self):
        row = mkrow(id=5, owner="bai6", state="ready",
                    branch="work/bai6/x", next="旧下一步", wo="ops#261")
        self.run_cmd(lambda: team.cmd_note("bai6", 5, next_step="新下一步"),
                     [row])
        self.assertEqual((row["branch"], row["next"], row["wo"]),
                         ("work/bai6/x", "新下一步", "ops#261"))
        self.assertEqual(row["lease_until"], 0)  # ready 无租约可续
        self.run_cmd(lambda: team.cmd_note("bai6", 5, branch=""), [row])
        self.assertEqual(row["branch"], "")

    def test_note_refused_cases(self):
        other = mkrow(id=5, owner="bai4", state="doing")
        with self.assertRaises(team.BusinessError):
            self.run_cmd(lambda: team.cmd_note("bai6", 5, branch="x"),
                         [other])
        done = mkrow(id=5, owner="bai6", state="done")
        with self.assertRaises(team.BusinessError):
            self.run_cmd(lambda: team.cmd_note("bai6", 5, branch="x"),
                         [done])
        own = mkrow(id=5, owner="bai6", state="doing")
        with self.assertRaises(team.BusinessError):
            team.cmd_note("bai6", 5)  # 一列都不给
        with self.assertRaises(team.BusinessError):
            team.cmd_note("bai6", 5, wo="随便写写")  # wo 须为工单 ref

    def test_note_wait_only_on_other_ready_row(self):
        # 存量裸等待行：发现者 wait-only 纯新增补登记＋留痕
        row = mkrow(id=5, owner="bai0", state="ready")
        rc, out = self.run_cmd(
            lambda: team.cmd_note(
                "bai7", 5, wait_until=str(T + 86400),
                wait_evidence="https://example/ops916"),
            [row])
        self.assertEqual(rc, 0)
        meta = team.teamlib.parse_meta(row["meta"])
        self.assertEqual(meta["expected_wait_until"], str(T + 86400))
        self.assertEqual(meta["expected_wait_evidence"],
                         "https://example/ops916")
        self.assertEqual(meta["wait_registered_by"], "bai7")
        self.assertEqual(meta["wait_registered_at"], str(T))
        self.assertEqual(row["owner"], "bai0")  # 不夺行
        self.assertEqual(row["state"], "ready")

    def test_note_wait_only_other_row_refused_cases(self):
        # 已有双件：他人改登记拒（改/清只许行主）
        have = mkrow(id=5, owner="bai0", state="ready",
                     meta=team.teamlib.fmt_meta(
                         {"expected_wait_until": str(T + 3600),
                          "expected_wait_evidence":
                              "https://example/old"}))
        with self.assertRaises(team.BusinessError):
            self.run_cmd(
                lambda: team.cmd_note(
                    "bai7", 5, wait_until=str(T + 86400),
                    wait_evidence="https://example/new"), [have])
        # doing 行：他人登记拒
        doing = mkrow(id=5, owner="bai0", state="doing")
        with self.assertRaises(team.BusinessError):
            self.run_cmd(
                lambda: team.cmd_note(
                    "bai7", 5, wait_until=str(T + 86400),
                    wait_evidence="https://example/ops916"), [doing])
        # wait 带交接列：仍拒（交接三列只许本人）
        ready = mkrow(id=5, owner="bai0", state="ready")
        with self.assertRaises(team.BusinessError):
            self.run_cmd(
                lambda: team.cmd_note(
                    "bai7", 5, branch="work/bai7/x",
                    wait_until=str(T + 86400),
                    wait_evidence="https://example/ops916"), [ready])
        # 他人清双件（空串）：拒
        with self.assertRaises(team.BusinessError):
            self.run_cmd(
                lambda: team.cmd_note(
                    "bai7", 5, wait_until="", wait_evidence=""),
                [have])

    def test_fmt_row_shows_note_columns(self):
        row = mkrow(id=5, owner="bai6", state="doing",
                    branch="work/bai6/x", next="等复审", wo="ops#261")
        text = team.fmt_row(row)
        self.assertIn("分支 work/bai6/x", text)
        self.assertIn("下一步：等复审", text)
        self.assertIn("工单 ops#261", text)
        self.assertNotIn("分支", team.fmt_row(mkrow(id=6)))


class WritePathTest(unittest.TestCase):
    """评审第四节：新行号冲突只 id+1 重试（不整笔重读）；读路读盘。"""

    def test_create_conflict_bumps_id_without_reread(self):
        calls = {"read": 0, "put": 0}

        def fake_read_state():
            calls["read"] += 1
            rows = [mkrow(id=10, owner="bai2")]
            return rows, {}, {}, {}

        def fake_cas(path, content, message, expect):
            calls["put"] += 1
            if calls["put"] == 1:
                return False, 422, "already exists"
            return True, 201, ""

        orig_read, orig_store = team.read_state, team.STORE
        team.read_state, team.STORE = fake_read_state, _store_of(fake_cas)
        try:
            def fn(rows, stamps, shas):
                row = mkrow(id=11, owner="pool")
                rows.append(row)
                return [(row, None)], row

            row, _rows, _stamps = team.transact_rows(fn, "test add")
        finally:
            team.read_state, team.STORE = orig_read, orig_store
        self.assertEqual(row["id"], 12)  # 11 撞号 -> 12
        self.assertEqual(calls["read"], 1)  # 没有整笔重读
        self.assertEqual(calls["put"], 2)

    def test_supersedes_create_conflict_rereads_final_id_everywhere(self):
        # 板行 2763（ops#310）：add --supersedes 新行号被并发抢先
        # （2760→2761）时旧实现就地改号，下游 rewiring 与旧行
        # superseded_by 仍写旧号。多行写集撞号必须整笔重读重算，
        # 全部引用用最终行号；单行写集仍走上一条便宜路。
        calls = {"read": 0}
        puts = []  # (path, content, ok)

        def fresh_rows(with_concurrent):
            rows = [mkrow(id=10, owner="bai2", ref="ops#310"),
                    mkrow(id=20, owner="pool", ref="ops#310",
                          blocked_by=[10])]
            if with_concurrent:
                # 并发 add 已抢先落了 21（无关行）
                rows.append(mkrow(id=21, owner="pool", ref="ops#999"))
            return rows

        def fake_read_state():
            calls["read"] += 1
            return fresh_rows(calls["read"] > 1), {}, {}, {}

        def fake_cas(path, content, message, expect):
            if expect is None and path == "board/21.tsv":
                puts.append((path, content, False))
                return False, 422, "already exists"
            puts.append((path, content, True))
            return True, 201 if expect is None else 200, ""

        def fn(rows, stamps, shas):
            # 仿 cmd_add --supersedes：新号取 max+1，同笔终结旧行
            # ＋rewiring 下游，写集为多行
            nid = teamlib.next_row_id(rows, team.ARCHIVED_IDS)
            row = mkrow(id=nid, owner="pool", ref="ops#310")
            olds, rewired = team.apply_supersedes(
                rows, row, [10], "bai1", T)
            rows.append(row)
            writes = [(row, None)] + [
                (r, "sha") for r in olds + [r for r, _hit in rewired]]
            return writes, (row, olds, rewired)

        orig_read, orig_store = team.read_state, team.STORE
        team.read_state, team.STORE = fake_read_state, _store_of(fake_cas)
        try:
            with mock.patch("time.sleep", lambda _s: None):
                (row, olds, rewired), _rows, _stamps = team.transact_rows(
                    fn, "test add --supersedes")
        finally:
            team.read_state, team.STORE = orig_read, orig_store
        self.assertEqual(calls["read"], 2)  # 多行写集撞号整笔重读
        self.assertEqual(row["id"], 22)  # 最终行号（21 已被并发占用）
        self.assertEqual(
            teamlib.parse_meta(olds[0]["meta"])["superseded_by"], "22")
        down = rewired[0][0]
        self.assertEqual(down["blocked_by"], [22])
        self.assertEqual(
            teamlib.parse_meta(down["meta"])["rewired_to"], "22")
        # 落盘内容同口径：成功写里无一处引用被抢走的 21，
        # 且 21 的创建只失败一次、未被本笔写成
        ok_puts = {p: c for p, c, ok in puts if ok}
        self.assertEqual(
            sorted(ok_puts),
            ["board/10.tsv", "board/20.tsv", "board/22.tsv"])
        self.assertIn("superseded_by=22", ok_puts["board/10.tsv"])
        self.assertIn("rewired_to=22", ok_puts["board/20.tsv"])
        self.assertNotIn("21", ok_puts["board/20.tsv"].split("\t")[3])

    def test_read_state_reads_disk_after_reset(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "board"))
        os.makedirs(os.path.join(tmp, "stamps"))
        with open(os.path.join(tmp, "board", "1.tsv"), "w",
                  encoding="utf-8") as f:
            f.write("\t".join(teamlib.BOARD_HDR) + "\n")
            f.write("1\tbai2\tready\t\t0\t1\ttrpg#1\t活行\t100\t\t\t\t\t\n")
        with open(os.path.join(tmp, "stamps", "bai2.txt"), "w",
                  encoding="utf-8") as f:
            f.write("100\nused_pct: 30\n")
        # archived_ids 读 archive 孤儿分支（ops#658 fail-closed）
        def rgit(*args):
            subprocess.run(["git", "-C", tmp] + list(args),
                           check=True, capture_output=True)
        rgit("init", "-q", "-b", "main")
        rgit("config", "user.email", "t@t")
        rgit("config", "user.name", "t")
        rgit("add", "board", "stamps")
        rgit("commit", "-qm", "main")
        # 活板正本在 board 孤儿分支（ops#685 第三步）
        rgit("checkout", "-q", "--orphan", "board")
        rgit("rm", "-q", "-rf", "stamps")
        rgit("add", "board")
        rgit("commit", "-qm", "board")
        rgit("checkout", "-q", "--orphan", "archive")
        rgit("rm", "-q", "-rf", "board")
        os.makedirs(os.path.join(tmp, "board-archive"))
        with open(os.path.join(tmp, "board-archive", "2.tsv"), "w",
                  encoding="utf-8") as f:
            f.write("\t".join(teamlib.BOARD_HDR) + "\n")
            f.write("2\tbai2\tdone\t\t0\t1\ttrpg#1\t归档\t100\t\t\t\t\t\n")
        rgit("add", "board-archive")
        rgit("commit", "-qm", "archive")
        rgit("checkout", "-q", "main")
        rgit("remote", "add", "origin", tmp)
        rgit("fetch", "-q", "origin",
             "+refs/heads/board:refs/remotes/origin/board",
             "+refs/heads/archive:refs/remotes/origin/archive")

        class R:
            def __init__(self, stdout="", rc=0, stderr=""):
                self.stdout, self.returncode = stdout, rc
                self.stderr = stderr

        tree_main = "100644 blob abc\tboard/1.tsv\n"
        tree_stamps = "100644 blob def\tstamps/bai2.txt\n"

        def fake_git(*args, **kw):
            if args[0] == "fetch":
                return R()
            if args[0] == "ls-tree":
                # 戳清单走 stamps 孤儿分支（Q2）；活板走 board
                # 分支真读（boardio 直调 git，不经此 mock）
                return R(stdout=tree_stamps if args[-1] == "origin/stamps"
                         else tree_main)
            if args[0] == "reset":
                return R(rc=0)
            if args[0] == "show":
                # 板读盘不许走 show；戳文件少、许走 show 读 stamps 分支
                self.assertTrue(args[1].startswith("origin/stamps:"),
                                f"板不许走 git show 读路：{args}")
                return R(stdout="100\nused_pct: 30\n")
            raise AssertionError(f"未预期的 git 调用：{args}")

        # read_state 读法在 facts（R2）：mock facts git 通道
        orig_git, orig_clone = schema._git, team.CLONE
        orig_ensure = schema.ensure_clone
        schema._git = lambda clone, *a, **kw: fake_git(*a, **kw)
        team.CLONE = tmp
        schema.ensure_clone = lambda clone: None
        try:
            rows, stamps, _shas, _meta = team.read_state()
        finally:
            schema._git, team.CLONE = orig_git, orig_clone
            schema.ensure_clone = orig_ensure
        self.assertEqual([r["id"] for r in rows], [1])
        self.assertEqual(stamps.get("bai2"), 100)


class StampFreshnessTest(unittest.TestCase):
    """戳三数机械取数：used_pct/reset_at 只直读 subscription-status
    接口，失败写 unknown 暴露问题，不回退读 usage.jsonl（白
    2026-12-10 16:44 亲示）；数字绝不沿用旧戳。"""

    T = 1796883600  # 任意当下时刻

    def test_parse_subscription_status_jst_only(self):
        text = ("The user does not have a subscription.\n"
                "Usage: 40% of free weekly limit.\n"
                "Weekly limit resets Dec 14 at 8:44 PM JST\n"
                "Additional tokens: 0% used (1B tokens left)\n")
        pct, reset_at = teamlib.parse_subscription_status(text, self.T)
        self.assertEqual(pct, "40")
        self.assertEqual(reset_at, "2026-12-14 20:44 JST")
        # 非 JST 后缀宁可失败（原 collect.sh 口径）
        pct, _ = teamlib.parse_subscription_status(
            text.replace("JST", "UTC"), self.T)
        self.assertIsNone(pct)
        pct, _ = teamlib.parse_subscription_status("garbage", self.T)
        self.assertIsNone(pct)

    def test_rate_limit_success_and_failure(self):
        # ops#651 零 REST 读：只复用本进程响应头 remaining，
        # 无头返回 None，绝不打 /rate_limit。
        team.transport._reset_counts_for_test()
        orig = team.transport.call_root
        calls = []
        try:
            team.transport.call_root = lambda m, p: calls.append(p)
            self.assertIsNone(team.rate_limit_remaining())
            self.assertEqual(calls, [])
        finally:
            team.transport.call_root = orig

    def test_llm_stamp_write_path_retired(self):
        # 板行 2705：team 不再写戳/取数写戳，唯一写戳路径是门铃心跳。
        self.assertFalse(hasattr(team, "fresh_stamp_report"))
        self.assertFalse(hasattr(team, "save_stamp"))
        self.assertFalse(hasattr(team, "subscription_status_report"))


class PoolSplitTest(unittest.TestCase):
    """next 池行适格分段＋已等时长排序（PR #15 合并补回：原 agent 只在
    staging 跑过未推送，本类按其回帖口径在合并分支补齐）。"""

    UNDER = (0.30, 0.25, 0.50, "100")   # u <= √t
    OVER = (0.95, 0.25, 0.50, "100")    # u > √t

    def test_sort_by_wait_desc_then_id(self):
        rows = [mkrow(id=3, updated=T - 600),
                mkrow(id=1, updated=T - 3600),
                mkrow(id=2, updated=T - 3600),
                mkrow(id=4, updated=T - 60)]
        ok, no = team.pool_split(rows, "bai5", self.UNDER, T)
        self.assertEqual([r["id"] for r in ok], [1, 2, 3, 4])
        self.assertEqual(no, [])
        self.assertEqual(team.wait_minutes(rows[1], T), 60)
        self.assertEqual(team.wait_minutes(rows[0], T), 10)

    def test_own_review_row_blocked_other_can_take(self):
        r = mkrow(id=9, kind="review", title="[审] PR（分支 bai4/x）",
                  meta="author=bai4", updated=T - 120)
        ok, no = team.pool_split([r], "bai4", self.UNDER, T)
        self.assertEqual(ok, [])
        self.assertEqual(len(no), 1)
        self.assertIn("防自审", no[0][1])
        ok2, no2 = team.pool_split([r], "bai5", self.UNDER, T)
        self.assertEqual([x["id"] for x in ok2], [9])
        self.assertEqual(no2, [])

    def test_row_author_meta_only(self):
        # 板行 3053：只认 meta author 机械键，标题推断四式已删
        self.assertEqual(team.row_author(mkrow(meta="author=bai3")), "bai3")
        self.assertEqual(team.row_author(
            mkrow(meta="author=bai10")), "bai10")
        for title in ("[审] x（分支 bai2/y）", "[bai6] 某 PR",
                      "[审查] x（作者 bai1）", "[审查] x（bai4，分支 work/bai4/y）",
                      "无标记的审查行"):
            self.assertIsNone(team.row_author(mkrow(title=title)), title)
        self.assertIsNone(team.row_author(mkrow(meta="author=pool")))
        self.assertIsNone(team.row_author(
            mkrow(meta="author=bai3"), members={"bai1", "bai2"}))

    def test_review_prefixes_cover_actual_writings(self):
        # ops#71：[审查]/[审合] 是板上实际写法，kind 为空也须认作审查行
        for title in ("[审查] muse-exp PR#7", "[审合] x PR#9"):
            self.assertTrue(teamlib.is_review_row(mkrow(kind="", title=title)))

    def test_self_review_claim_hard_block(self):
        # 防自审硬拦截只认 meta author 机械键（板行 3053 删标题推断）：
        # 作者本人 claim 硬拒绝、next 分段接不了；他人正常。
        r = mkrow(id=639, kind="", owner="pool",
                  title="[审查] muse-exp PR#7 调查报告（作者 bai1）",
                  meta="author=bai1", updated=T - 120)
        self.assertIn("防自审", team.self_review_block(r, "bai1"))
        self.assertIsNone(team.self_review_block(r, "bai6"))
        ok, no = team.pool_split([r], "bai1", self.UNDER, T)
        self.assertEqual(ok, [])
        self.assertIn("防自审", no[0][1])
        ok2, no2 = team.pool_split([r], "bai6", self.UNDER, T)
        self.assertEqual([x["id"] for x in ok2], [639])
        self.assertEqual(no2, [])
        # 非审查行不误拦：作者本人认领自己的普通行正常
        plain = mkrow(id=640, kind="", owner="pool",
                      title="[修] x（作者 bai1）", updated=T - 60)
        self.assertIsNone(team.self_review_block(plain, "bai1"))

    def test_over_soft_line_blocks_all_unknown_passes(self):
        rows = [mkrow(id=1, updated=T - 60), mkrow(id=2, updated=T - 120)]
        ok, no = team.pool_split(rows, "bai5", self.OVER, T)
        self.assertEqual(ok, [])
        self.assertEqual(len(no), 2)
        self.assertTrue(all("超软档" in reason for _, reason in no))
        ok2, no2 = team.pool_split(rows, "bai5", None, T)
        self.assertEqual(len(ok2), 2)
        self.assertEqual(no2, [])

    def test_bai0_never_in_bai0_queue(self):
        rows = [mkrow(id=1, updated=T - 60)]
        ok, no = team.pool_split(rows, "bai0", self.UNDER, T)
        self.assertEqual(ok, [])
        self.assertIn("bai0", no[0][1])


class LeaseExpiredTest(unittest.TestCase):
    def test_expired_doing_returns_ready_owner_kept(self):
        # ops#309/#655：stale（租约过期+无分支推送）由 Actions
        # 回收动作直接送 pool 并留 returned_from，不回 ready 保 owner
        rows = [mkrow(id=5, owner="bai2", state="doing",
                      lease_until=T - 1, holder="bai2/x")]
        changes, changed = reap(rows, {"bai2": T}, T)  # 戳新鲜也回收
        self.assertIn(5, changed)
        self.assertEqual(rows[0]["state"], "ready")
        self.assertEqual(rows[0]["owner"], "pool")
        self.assertIn("returned_from=bai2", rows[0]["meta"])
        self.assertEqual(rows[0]["gen"], 2)
        self.assertEqual(rows[0]["holder"], "")

    def test_lease_one_hour_and_stale_stamp_still_owner_kept(self):
        self.assertEqual(team.LEASE, 3600)
        rows = [mkrow(id=5, owner="bai2", state="doing",
                      lease_until=T - 1, holder="bai2/x")]
        # owner 戳过期：stale 自动送 pool（不改派给特定人，进池认领）
        changes, changed = reap(rows, {"bai2": T - 7200, "bai5": T}, T)
        self.assertIn(5, changed)
        self.assertEqual(rows[0]["state"], "ready")
        self.assertEqual(rows[0]["owner"], "pool")
        self.assertEqual(rows[0]["gen"], 2)



class StampTtlReapTest(unittest.TestCase):
    """板行 3384：非 bai0 戳 TTL 恒 T1=1 小时，超 √t 线不放宽；
    戳龄 90 分钟 ready 行照常改派，bai0 另有 2 小时放宽。"""

    def setUp(self):
        from datetime import datetime, timedelta
        self._saved = dict(team.STAMP_META)
        reset = (datetime.fromtimestamp(T, teamlib.JST)
                 + timedelta(days=3.5)).strftime("%Y-%m-%d %H:%M JST")
        # t=0.5、√t≈0.71：bai2 used 90 超线、bai5 used 50 未超线
        team.STAMP_META.update({
            "bai2": {"used_pct": "90", "reset_at": reset},
            "bai5": {"used_pct": "50", "reset_at": reset}})

    def tearDown(self):
        team.STAMP_META.clear()
        team.STAMP_META.update(self._saved)

    def test_over_line_owner_reassigned_at_90min(self):
        rows = [mkrow(id=21, owner="bai2", gen=1,
                      updated=T - policy.T1_SEC - 1)]
        changes, changed = reap(
            rows, {"bai2": T - 5400, "bai5": T}, T)
        self.assertEqual(rows[0]["owner"], "bai5")
        self.assertIn(21, changed)

    def test_over_line_owner_reassigned_after_2h(self):
        rows = [mkrow(id=22, owner="bai2", gen=1,
                      updated=T - policy.T1_SEC - 1)]
        changes, changed = reap(
            rows, {"bai2": T - 7500, "bai5": T}, T)
        self.assertEqual(rows[0]["owner"], "bai5")
        self.assertIn(22, changed)


class SupersedesTest(unittest.TestCase):
    """M5 行取代（ops#82）：新行声明取代旧行，旧行终结留痕、不再催办。"""

    def test_apply_supersedes_terminates_old_with_trace(self):
        old = mkrow(id=660, owner="bai3", state="ready", gen=2,
                    title="[核] 验收", kind="check",
                    meta="sla_nudged=123")
        new = mkrow(id=700, owner="bai2", title="替代验收")
        rows = [old, new]
        olds, rewired = team.apply_supersedes(rows, new, [660], "bai2", T)
        self.assertEqual(rewired, [])
        self.assertEqual([o["id"] for o in olds], [660])
        self.assertEqual(old["state"], "done")
        self.assertEqual(old["gen"], 3)
        m = teamlib.parse_meta(old["meta"])
        self.assertEqual(m["superseded_by"], "700")
        self.assertEqual(m["superseded_actor"], "bai2")
        self.assertNotIn("sla_nudged", m)
        self.assertEqual(teamlib.supersedes_ids(new), [660])
        self.assertIn("取代 #660", team.fmt_row(new))
        self.assertIn("已被 #700 取代", team.fmt_row(old))

    def test_superseded_dead_row_no_sla_no_pool_no_reassign(self):
        # 已终结的被取代行：超龄＋owner 戳过期，回收零动作
        old = mkrow(id=660, owner="bai3", state="done", gen=3,
                    updated=T - 100000, meta="superseded_by=700")
        changes, changed = reap([old], {"bai3": T - 100000, "bai5": T}, T)
        self.assertEqual((changes, changed), ([], set()))
        self.assertEqual(old["owner"], "bai3")

    def test_reap_terminates_unfinished_superseded_row(self):
        # 残留未终结的 superseded_by 行：回收兜底终结，不退 pool
        old = mkrow(id=661, owner="bai3", state="ready", gen=1,
                    updated=T - 100000, meta="superseded_by=700")
        changes, changed = reap([old], {"bai3": T}, T)
        self.assertEqual(old["state"], "done")
        self.assertEqual(old["owner"], "bai3")
        self.assertIn(661, changed)
        self.assertTrue(any("已被 #700 取代" in c for c in changes))

    def test_supersedes_rejects_missing_done_and_repeat(self):
        new = mkrow(id=700)
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([new], new, [999], "bai2", T)
        done = mkrow(id=5, state="done")
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([done, new], new, [5], "bai2", T)
        sup = mkrow(id=6, state="done", meta="superseded_by=7")
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([sup, new], new, [6], "bai2", T)

    def test_rewiring_multi_downstream_multi_old_dedupe_freetext(self):
        # 裁 A 条 1：多旧行→新行，未 done 下游同动作改写；去重、自由
        # 文本保留、gen 不动、meta 留痕；done 下游历史不重写
        old1 = mkrow(id=10, ref="ops#384")
        old2 = mkrow(id=11, ref="by940528-sudo/muse-ops#384")
        down1 = mkrow(id=20, gen=3, blocked_by=[10, "bai0", 11, 30],
                      updated=T - 999)
        down2 = mkrow(id=21, gen=2, blocked_by=[700, 10])
        done_down = mkrow(id=22, state="done", blocked_by=[10])
        other = mkrow(id=30, blocked_by=[])
        new = mkrow(id=700, ref="muse-ops#384")
        rows = [old1, old2, down1, down2, done_down, other, new]
        olds, rewired = team.apply_supersedes(
            rows, new, [10, 11], "bai5", T)
        self.assertEqual([o["id"] for o in olds], [10, 11])
        self.assertEqual([(r["id"], hit) for r, hit in rewired],
                         [(20, [10, 11]), (21, [10])])
        self.assertEqual(down1["blocked_by"], [700, "bai0", 30])
        self.assertEqual(down2["blocked_by"], [700])
        self.assertEqual(done_down["blocked_by"], [10])
        self.assertEqual((down1["gen"], down2["gen"]), (3, 2))
        self.assertEqual(down1["updated"], T)
        m = teamlib.parse_meta(down1["meta"])
        self.assertEqual(m["rewired_from"], "10,11")
        self.assertEqual(m["rewired_to"], "700")
        self.assertEqual(m["rewired_at"], str(T))
        self.assertEqual(m["rewired_actor"], "bai5")

    def test_ref_mismatch_and_empty_ref_rejected_whole(self):
        # 裁 A 条 2：1944 类误取代当场拒，整单不动；空 ref 不可核同拒
        old = mkrow(id=1944, ref="ops#384")
        down = mkrow(id=20, blocked_by=[1944])
        new = mkrow(id=1960, ref="pings#96")
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([old, down, new], new, [1944],
                                  "bai2", T)
        self.assertEqual(old["state"], "ready")
        self.assertEqual(down["blocked_by"], [1944])
        self.assertEqual(new["meta"], "")
        empty_new = mkrow(id=700, ref="")
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([old, empty_new], empty_new, [1944],
                                  "bai2", T)
        empty_old = mkrow(id=11, ref="")
        same = mkrow(id=701, ref="ops#384")
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([empty_old, same], same, [11],
                                  "bai2", T)
        # 多旧行任一不符全拒（不部分终结）
        ok_old = mkrow(id=12, ref="ops#384")
        bad_old = mkrow(id=13, ref="pings#96")
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([ok_old, bad_old, same], same,
                                  [12, 13], "bai2", T)
        self.assertEqual(ok_old["state"], "ready")

    def test_cross_ref_exemption_with_reason_trace(self):
        old = mkrow(id=10, ref="ops#384")
        down = mkrow(id=20, blocked_by=[10])
        new = mkrow(id=700, ref="ops#400")
        olds, rewired = team.apply_supersedes(
            [old, down, new], new, [10], "bai5", T,
            cross_ref_reason="活转新单 ops#400")
        self.assertEqual([o["id"] for o in olds], [10])
        self.assertEqual(down["blocked_by"], [700])
        for r in (old, new):
            self.assertEqual(
                teamlib.parse_meta(r["meta"])[
                    "supersede_cross_ref_reason"], "活转新单 ops#400")

    def test_self_ref_and_cycle_rejected_whole(self):
        # 裁 A 条 3：新行 blocked_by 含旧行（改写后自指）拒
        old = mkrow(id=10, ref="ops#384")
        new = mkrow(id=700, ref="ops#384", blocked_by=[10])
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([old, new], new, [10], "bai5", T)
        self.assertEqual(old["state"], "ready")
        # 成环：新行等下游 20，20 等旧行 10→改写后 20 等新行
        down = mkrow(id=20, blocked_by=[10])
        new2 = mkrow(id=701, ref="ops#384", blocked_by=[20])
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([old, down, new2], new2, [10],
                                  "bai5", T)
        self.assertEqual((old["state"], down["blocked_by"]),
                         ("ready", [10]))
        # 间接成环：新行→21→20→旧行→新行
        mid = mkrow(id=21, blocked_by=[20])
        new3 = mkrow(id=702, ref="ops#384", blocked_by=[21])
        with self.assertRaises(team.BusinessError):
            team.apply_supersedes([old, down, mid, new3], new3, [10],
                                  "bai5", T)

    def test_chain_supersede_downstream_follows_to_latest(self):
        # 链式取代 A→B→C：下游最终指 C
        a = mkrow(id=10, ref="ops#384")
        down = mkrow(id=20, blocked_by=[10])
        b = mkrow(id=700, ref="ops#384")
        team.apply_supersedes([a, down, b], b, [10], "bai5", T)
        self.assertEqual(down["blocked_by"], [700])
        c = mkrow(id=701, ref="ops#384")
        team.apply_supersedes([a, down, b, c], c, [700], "bai5", T)
        self.assertEqual(down["blocked_by"], [701])
        self.assertEqual(
            teamlib.parse_meta(down["meta"])["rewired_from"], "700")

    def test_residual_downstream_not_unlocked_early(self):
        # 裁 A 条 4 存量残留：下游仍指被取代旧号，successor 未 done
        # 时回收不解除阻塞；successor done 后才解除
        old = mkrow(id=10, state="done", meta="superseded_by=700")
        succ = mkrow(id=700, state="doing")
        down = mkrow(id=20, blocked_by=[10])
        rows = [old, succ, down]
        reap(rows, {"bai2": T}, T)
        self.assertEqual(down["blocked_by"], [10])
        succ["state"] = "done"
        reap(rows, {"bai2": T}, T)
        self.assertEqual(down["blocked_by"], [])


class CheckRowExemptTest(unittest.TestCase):
    """M8 验收行（ops#82）：豁免改派／退 pool，超时升级提醒。"""

    def test_check_row_over_sla_escalates_not_pool(self):
        r = mkrow(id=20, owner="bai4", kind="check",
                  title="[核] #82 关闭条件核查",
                  updated=T - 2 * policy.T1_SEC - 60,
                  meta=f"sla_nudged={T - 2 * policy.T1_SEC}")
        changes, changed = reap([r], {"bai4": T}, T)
        self.assertEqual(r["owner"], "bai4")  # 不退 pool
        self.assertEqual(r["state"], "ready")
        m = teamlib.parse_meta(r["meta"])
        self.assertEqual(m.get("check_escalated"), str(T))
        self.assertNotIn("sla_nudged", m)
        self.assertIn(20, changed)
        self.assertTrue(any("验收行 #20 超时" in c and "升级提醒" in c
                            for c in changes))
        # 升级后 2×T1 内不重复升级
        changes2, changed2 = reap([r], {"bai4": T + 60}, T + 60)
        self.assertEqual((changes2, changed2), ([], set()))

    def test_check_row_stale_owner_not_reassigned_but_escalates(self):
        r = mkrow(id=21, owner="bai4", title="验收 ops#82",
                  updated=T - 2 * policy.T1_SEC - 60)
        changes, _ = reap(
            [r], {"bai4": T - 100000, "bai5": T}, T)
        self.assertEqual(r["owner"], "bai4")  # 不改派
        self.assertTrue(any("升级提醒" in c for c in changes))

    def test_pool_check_row_claimable_except_excluded(self):
        # 去值日 C（ops#325）：池 check 行可自由认领，涉事者除外
        r = mkrow(id=22, owner="pool", kind="check", title="[核] x")
        ok, no = team.pool_split([r], "bai2", None, T)
        self.assertEqual([x["id"] for x in ok], [22])
        r2 = mkrow(id=23, owner="pool", kind="check", title="[核] y",
                   meta="exclude=bai2")
        ok2, no2 = team.pool_split([r2], "bai2", None, T)
        self.assertEqual(ok2, [])
        self.assertIn("涉事排除", no2[0][1])

    def test_pool_row_excluded_list_presentation(self):
        # 板行 3462：meta excluded 名单（add --excluded 落行）
        # 与存量单值 exclude 同判据，next 池呈现归接不了。
        r = mkrow(id=24, owner="pool", kind="review",
                  title="[复核] ops#465", meta="excluded=bai0,bai2,bai1")
        for me in ("bai0", "bai2", "bai1"):
            ok, no = team.pool_split([r], me, None, T)
            self.assertEqual(ok, [], me)
            self.assertTrue(no[0][1], me)  # bai0 先撞不接池行
        ok, no = team.pool_split([r], "bai9", None, T)
        self.assertEqual([x["id"] for x in ok], [24])


class StampsBranchWriteTest(unittest.TestCase):
    """板行 2705：team 无写戳入口（门铃 doorbell.write_heartbeat
    只落 stamps 分支，覆盖在 doorbell_test）。"""

    def test_team_has_no_stamp_write(self):
        self.assertFalse(hasattr(team, "save_stamp"))


class BriefOpsSourceTest(unittest.TestCase):
    """ops#650：BRIEF 正本 muse-ops spec/BRIEF.md 发布时派生进
    world brief.json，成员读 world 本地文件、零 REST；world 无
    brief fail-fast 抛错，不回退旧副本。"""

    BRIEF = ("# 轮次简报（BRIEF）\n\nbrief_ver: 13\n\n## 静态要点\n\n"
             "1. 甲。\n\n## 按场景提示\n\n- 审查时：乙。\n\n"
             "## 变更摘要\n\n- v13：丙改动。\n- v13：丁改动。\n")

    def _patch(self, brief_text):
        import inbox
        orig = (inbox.read_branch_file, team.transport.call_api)
        calls = []
        inbox.read_branch_file = (
            lambda root, branch, path: brief_text
            if (branch, path) == ("world", "brief.json") else None)
        team.transport.call_api = (
            lambda *a, **k: calls.append(a) or (200, {}))
        return inbox, orig, calls

    def test_reads_world_brief_and_changes_zero_rest(self):
        import inbox
        inbox_mod, orig, calls = self._patch(
            inbox.brief_file(self.BRIEF))
        try:
            ver, statics, scenes, changes, cvers = team.brief_info()
        finally:
            (inbox_mod.read_branch_file,
             team.transport.call_api) = orig
        self.assertEqual(calls, [])
        self.assertEqual(ver, "13")
        self.assertTrue(any("甲" in s for s in statics))
        self.assertEqual(changes, ["v13：丙改动。", "v13：丁改动。"])
        self.assertEqual(cvers, [13, 13])

    def test_unreadable_brief_fails_fast(self):
        inbox_mod, orig, calls = self._patch(None)
        try:
            with self.assertRaises(RuntimeError):
                team.brief_info()
        finally:
            (inbox_mod.read_branch_file,
             team.transport.call_api) = orig
        self.assertEqual(calls, [])


class SelfReportGateTest(unittest.TestCase):
    """ops#93 执行级断言：自报 --used-pct 1 不得绕过 claim 额度门；
    cmd_add 非法 owner 当场拒绝且板上无新行；--as 形状非法拒绝。"""

    def test_self_report_does_not_bypass_claim_gate(self):
        orig = (team.read_state, team.brief_info, dict(team.REPORT),
                dict(team.BEGIN_INFO))
        team.read_state = lambda: ([], {"bai2": T}, {},
                                   {"bai2": dict(QuotaGateTest.OVER)})
        team.brief_info = lambda: ("16", [], [], [], [])
        team.REPORT.update({"used_pct": "1", "quota_rem": "9999",
                            "reset_at": "2099-01-01 00:00 JST"})
        try:
            team.begin("bai2")  # 非 next 路径，与 claim 同口径
            # 终态：额度门读到的是上一戳机械值（95），自报 1 被忽略
            self.assertEqual(team.BEGIN_INFO["report"]["used_pct"], "95")
            verdict, gate = team.claim_quota_gate("bai2", T)
            self.assertEqual(verdict, "block")
            self.assertIn("used_pct=95", gate)
        finally:
            team.read_state, team.brief_info = orig[0], orig[1]
            team.REPORT.clear(); team.REPORT.update(orig[2])
            team.BEGIN_INFO.clear(); team.BEGIN_INFO.update(orig[3])

    def test_cmd_add_illegal_owner_rejected_no_row(self):
        orig = (team.begin, team.transact_rows)
        called = []
        team.begin = lambda me, write_stamp=False: T
        team.transact_rows = lambda fn, msg: called.append(fn)
        try:
            with self.assertRaises(team.BusinessError) as cm:
                team.cmd_add("bai1", "mallory", "标题", "ops#93", [])
            self.assertIn("mallory", str(cm.exception))
            self.assertEqual(called, [])  # 未进 commit，板上无新行
            # 合法 owner 正常落行（终态行存在且 owner 正确）
            rows = []
            def fake_transact(fn, msg):
                result = fn(rows, {}, {})
                return result[1], rows, {}
            team.transact_rows = fake_transact
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_add("bai1", "pool", "标题", "ops#93", [])
            self.assertEqual(rc, 0)
            self.assertEqual([(r["owner"], r["state"]) for r in rows],
                             [("pool", "ready")])
        finally:
            team.begin, team.transact_rows = orig

    def test_cmd_add_bai0_reason_gate(self):
        # 板行 9308（ops#961/#878）：点名 bai0 入口门——无类别/
        # 类别非法拒落且提示改 pool decide 或自办；合法类别放行
        # 并存 meta bai0_reason；非 bai0 owner 不受影响（带类别
        # 反而拒）；bai0 自派不带类别不经门、带非法类别落盘前
        # 拒（非法值曾落行存 meta 后 print 查类别表崩 KeyError）。
        # 门逻辑住 boardactivity.add_bai0_reason_guard，team 只接线。
        orig = (team.begin, team.transact_rows)
        rows = []
        team.begin = lambda me, write_stamp=False: T
        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}
        team.transact_rows = fake_transact
        try:
            for kw in ({}, {"bai0_reason": "顺手"},
                       {"bai0_reason": "check"}):
                with self.assertRaises(team.BusinessError) as cm:
                    team.cmd_add("bai12", "bai0", "请收口后续",
                                 "ops#961", [], **kw)
                self.assertIn("非 bai0 不可类别", str(cm.exception))
                self.assertIn("pool decide", str(cm.exception))
                self.assertIn("expected_wait", str(cm.exception))
            self.assertEqual(rows, [])  # 拒落未进板
            import contextlib, io
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = team.cmd_add(
                    "bai12", "bai0", "需用户本人录入凭据",
                    "ops#961", [], bai0_reason="user-action")
            self.assertEqual(rc, 0)
            self.assertEqual(rows[-1]["owner"], "bai0")
            self.assertIn("bai0_reason=user-action",
                          rows[-1]["meta"])
            self.assertIn("bai0-reason: user-action", out.getvalue())
            # 非 bai0 不受影响；带类别拒（审计污染）
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(team.cmd_add(
                    "bai12", "pool", "池行件", "ops#961", []), 0)
                self.assertEqual(team.cmd_add(
                    "bai12", "bai7", "指名件", "ops#961", []), 0)
            with self.assertRaises(team.BusinessError):
                team.cmd_add("bai12", "pool", "池行带类别",
                             "ops#961", [], bai0_reason="relay")
            # bai0 自派不带类别不经门；带非法类别落盘前拒、板上无新行
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(team.cmd_add(
                    "bai0", "bai0", "bai0 自持件", "ops#961", []), 0)
            self.assertEqual(rows[-1]["owner"], "bai0")
            _n = len(rows)
            with self.assertRaises(team.BusinessError) as cm:
                team.cmd_add("bai0", "bai0", "bai0 自派非法类别",
                             "ops#961", [], bai0_reason="bogus")
            self.assertIn("类别非法", str(cm.exception))
            self.assertEqual(len(rows), _n)  # 拒落未进板
            # bai0 自派带合法类别放行并存 meta
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(team.cmd_add(
                    "bai0", "bai0", "bai0 自派合法类别", "ops#961",
                    [], bai0_reason="self-channel"), 0)
            self.assertIn("bai0_reason=self-channel",
                          rows[-1]["meta"])
            # 板行 9386：收口形态行落 bai0 带类别亦拒（9352
            # 实证 self-channel 可绕过提示）；user-direct 放行；
            # 同标题落 pool 放行
            _n = len(rows)
            for kw in ({"bai0_reason": "self-channel"},
                       {"bai0_reason": "relay"}, {}):
                with self.assertRaises(team.BusinessError) as cm:
                    team.cmd_add(
                        "bai1", "bai0",
                        "[收口] tssl#152 已合入 dev，请核关联单可否关",
                        "ops#933", [], kind="check", **kw)
                self.assertIn("不落 bai0", str(cm.exception))
            self.assertEqual(len(rows), _n)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(team.cmd_add(
                    "bai1", "bai0",
                    "[收口] 用户亲裁转交 bai0 核关闭条件（出处 ops#933）",
                    "ops#933", [], kind="check",
                    bai0_reason="user-direct"), 0)
                self.assertEqual(team.cmd_add(
                    "bai1", "pool",
                    "[收口] tssl#152 已合入 dev，请核关联单可否关",
                    "ops#933", [], kind="check"), 0)
                # 验收豁免只认 [收口待验收] 前缀形态（用户实测
                # 转达面，带合法类别落 bai0 不被收口判据拒）；
                # 标题别处含验收字样的普通收口 check 行仍拒，
                # 防任意位置含验收绕入口门。
                self.assertEqual(team.cmd_add(
                    "bai1", "bai0",
                    "[收口待验收] 请用户实测后转达结果",
                    "ops#934", [], kind="check",
                    bai0_reason="relay",
                    wait_until=str(T + 86400),
                    wait_evidence="https://example/ops933"), 0)
            _n = len(rows)
            with self.assertRaises(team.BusinessError) as cm:
                team.cmd_add(
                    "bai1", "bai0",
                    "[收口] 核用户验收结果可否关单",
                    "ops#933", [], kind="check",
                    bai0_reason="self-channel")
            self.assertIn("不落 bai0", str(cm.exception))
            self.assertEqual(len(rows), _n)
        finally:
            team.begin, team.transact_rows = orig

    def test_cmd_add_ref_url_normalized_garbage_rejected(self):
        # 板行 4908 裁定二（ops#286 comment 7866182277）：add 传
        # 完整 URL 落归一值；垃圾 ref 硬拒且板上无新行；空 ref 仍许。
        orig = (team.begin, team.transact_rows)
        rows = []
        team.begin = lambda me, write_stamp=False: T
        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}
        team.transact_rows = fake_transact
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_add(
                    "bai1", "pool", "URL ref 件",
                    "https://github.com/by940528-sudo/muse-ops/issues/677",
                    [])
            self.assertEqual(rc, 0)
            self.assertEqual(rows[-1]["ref"], "ops#677")
            n = len(rows)
            for bad in ("随便写写",
                        "https://github.com/other/muse-ops/issues/677",
                        "https://github.com/by940528-sudo/nope/issues/1",
                        "unknown-repo#1"):
                with self.assertRaises(team.BusinessError) as cm:
                    team.cmd_add("bai1", "pool", "垃圾 ref 件", bad, [])
                self.assertIn("认不出", str(cm.exception))
            self.assertEqual(len(rows), n)  # 硬拒未落行
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_add("bai1", "pool", "无 ref 件", "", [])
            self.assertEqual(rc, 0)
            self.assertEqual(rows[-1]["ref"], "")
        finally:
            team.begin, team.transact_rows = orig

    def test_bai7_is_member_not_locked_out(self):
        # bai7 现役成员：--as bai7 不得被成员门拒绝，quota 表含 bai7，
        # cmd_add --owner bai7 正常落行（PR #44 一审打回项 2）
        orig = (team.read_state, team.begin, team.transact_rows, sys.argv)
        team.read_state = lambda: ([], {"bai7": T}, {},
                                   {"bai7": {"used_pct": "10",
                                             "quota_rem": "100",
                                             "reset_at": "2099-01-01 00:00 JST"}})
        sys.argv = ["team", "--as", "bai7", "quota"]
        try:
            import contextlib, io
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(team.bai0(), 0)
            self.assertIn("bai7", out.getvalue())
            rows = []
            team.begin = lambda me, write_stamp=False: T
            def fake_transact(fn, msg):
                result = fn(rows, {}, {})
                return result[1], rows, {}
            team.transact_rows = fake_transact
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_add("bai1", "bai7", "标题", "ops#93", [])
            self.assertEqual(rc, 0)
            self.assertEqual([(r["owner"], r["state"]) for r in rows],
                             [("bai7", "ready")])
        finally:
            team.read_state, team.begin, team.transact_rows, sys.argv = orig

    def test_newcomer_shape_not_locked_out(self):
        # 新人接入（ops#193 实测 bai8 被静态名单门 doctor/next 均
        # exit 2）：不在任何名单/戳/活板里的新代号 bai9，形状合法
        # 即过身份门，cmd_add --owner bai9 正常落行。
        orig = (team.read_state, team.begin, team.transact_rows, sys.argv)
        team.read_state = lambda: ([], {"bai9": T}, {},
                                   {"bai9": {"used_pct": "10",
                                             "quota_rem": "100",
                                             "reset_at": "2099-01-01 00:00 JST"}})
        sys.argv = ["team", "--as", "bai9", "quota"]
        try:
            import contextlib, io
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(team.bai0(), 0)
            self.assertIn("bai9", out.getvalue())
            rows = []
            team.begin = lambda me, write_stamp=False: T
            def fake_transact(fn, msg):
                result = fn(rows, {}, {})
                return result[1], rows, {}
            team.transact_rows = fake_transact
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_add("bai1", "bai9", "标题", "ops#193", [])
            self.assertEqual(rc, 0)
            self.assertEqual([(r["owner"], r["state"]) for r in rows],
                             [("bai9", "ready")])
        finally:
            team.read_state, team.begin, team.transact_rows, sys.argv = orig

    def test_as_non_member_rejected(self):
        orig_argv = sys.argv
        sys.argv = ["team", "--as", "alice", "quota"]
        try:
            import contextlib, io
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(team.bai0(), 2)
        finally:
            sys.argv = orig_argv

    def test_no_identity_query_not_blocked_by_member_gate(self):
        # 对照（PR #44 二审打回项）：身份可缺省的只读查询无 --as/
        # TEAM_USER 时不被成员门拦；无身份写命令、形状非法查询仍拒。
        orig = (sys.argv, team.cmd_load, os.environ.get("TEAM_USER"))
        os.environ.pop("TEAM_USER", None)
        seen = []
        team.cmd_load = lambda me, who=None, as_json=False: (
            seen.append(me) or 0)
        try:
            import contextlib, io
            sys.argv = ["team", "load"]
            self.assertEqual(team.bai0(), 0)      # 查询无身份放行
            self.assertEqual(seen, [""])
            sys.argv = ["team", "next"]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(team.bai0(), 2)  # 写命令无身份仍拒
            sys.argv = ["team", "--as", "alice", "load"]
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(team.bai0(), 2)  # 形状非法查询仍拒
            self.assertEqual(seen, [""])          # 后两例未进 cmd_load
        finally:
            sys.argv, team.cmd_load = orig[0], orig[1]
            if orig[2] is not None:
                os.environ["TEAM_USER"] = orig[2]


class TransportUnifiedTest(unittest.TestCase):
    """ops#93：transport 三份合一后三路 URL 与错误处理行为不变。"""

    def _run(self, fn):
        import json as _json
        seen = {}
        class Resp:
            status = 200
            def read(self): return _json.dumps({"ok": True}).encode()
            def __enter__(self): return self
            def __exit__(self, *a): return False
        orig = (team.transport._apply_auth,
                team.transport.urllib.request.build_opener)
        team.transport._apply_auth = lambda req, raw=None: seen.setdefault(
            "url", req.full_url)
        team.transport.urllib.request.build_opener = (
            lambda *a: type("O", (), {"open": lambda s, req, timeout=0: Resp()})())
        try:
            status, data = fn()
        finally:
            (team.transport._apply_auth,
             team.transport.urllib.request.build_opener) = orig
        return status, data, seen["url"]

    def test_three_entry_urls(self):
        st, data, url = self._run(lambda: team.transport.call(
            "GET", "o/r", "board/1.tsv", ref="stamps"))
        self.assertEqual((st, data), (200, {"ok": True}))
        self.assertEqual(url, "https://api.github.com/repos/o/r/contents/"
                              "board/1.tsv?ref=stamps")
        _st, _d, url = self._run(lambda: team.transport.call_api(
            "GET", "o/r", "issues/93"))
        self.assertEqual(url, "https://api.github.com/repos/o/r/issues/93")
        _st, _d, url = self._run(lambda: team.transport.call_root(
            "GET", "rate_limit"))
        self.assertEqual(url, "https://api.github.com/rate_limit")


class DispatchTest(unittest.TestCase):
    """ops#121 派单标记：带标记 doing 行租约过期不回收（6 小时上限）、
    待收口段呈现、row_note 续租文案与实现一致（next 不续租）。"""

    def test_marked_row_past_lease_not_reclaimed(self):
        rows = [mkrow(id=11, owner="bai2", state="doing",
                      lease_until=T - 1, holder="bai2/x",
                      meta=f"dispatched={T - 1800}")]
        changes, changed = reap(rows, {"bai2": T}, T)
        self.assertNotIn(11, changed)
        self.assertEqual(rows[0]["state"], "doing")
        self.assertEqual(rows[0]["gen"], 1)
        self.assertEqual(teamlib.dispatched_ts(rows[0]), T - 1800)

    def test_marker_over_cap_still_reclaimed_and_cleared(self):
        rows = [mkrow(id=12, owner="bai2", state="doing",
                      lease_until=T - 1, holder="bai2/x",
                      meta=f"dispatched={T - team.DISPATCH_CAP - 1}")]
        changes, changed = reap(rows, {"bai2": T}, T)
        self.assertIn(12, changed)
        self.assertEqual(rows[0]["state"], "ready")
        self.assertEqual(rows[0]["gen"], 2)
        self.assertNotIn("dispatched",
                         teamlib.parse_meta(rows[0]["meta"]))

    def test_collect_section_lists_own_marked_doing_row(self):
        mine = mkrow(id=13, owner="bai2", state="doing",
                     lease_until=T + 600, meta=f"dispatched={T - 600}")
        other = mkrow(id=14, owner="bai3", state="doing",
                      lease_until=T + 600, meta=f"dispatched={T - 600}")
        unmarked = mkrow(id=15, owner="bai2", state="doing",
                         lease_until=T + 600)
        lines = team.collect_section([mine, other, unmarked], "bai2", T)
        self.assertTrue(any("待收口" in ln for ln in lines))
        self.assertTrue(any("#13" in ln for ln in lines))
        self.assertFalse(any("#14" in ln for ln in lines))
        self.assertFalse(any("#15" in ln for ln in lines))
        self.assertIn("已派子 agent", team.fmt_row(mine))

    def test_row_note_no_longer_claims_next_renews(self):
        r = mkrow(state="doing", lease_until=T - 1)
        note = team.row_note(r)
        self.assertNotIn("再跑一次 next", note)
        self.assertIn("next 不续租", note)
        self.assertIn("claim", note)


class MicrofixOps88Test(unittest.TestCase):
    """ops#88 工具微修包（M6+M16 自扫）：输出口径五项。"""

    def test_fmt_jst_independent_of_local_tz(self):
        # 2026-12-11 09:30 UTC == 18:30 JST
        import calendar
        epoch = calendar.timegm((2026, 12, 11, 9, 30, 0, 0, 0, 0))
        self.assertEqual(team.fmt_jst(epoch), "18:30")
        self.assertEqual(team.fmt_jst(epoch, "%m-%d %H:%M"), "12-11 18:30")

    def test_gen_note_not_assert_handover(self):
        note = team.row_note(mkrow(gen=2))
        self.assertIn("已第 2 代", note)
        self.assertNotIn("转手／返工过", note)
        self.assertIn("认领", note)

    def test_summarize_extracts_message_only(self):
        data = {"message": "board/1.tsv does not match abc",
                "documentation_url": "https://docs.github.com/x",
                "status": "409"}
        out = store.summarize(data)
        self.assertEqual(out, "board/1.tsv does not match abc")
        self.assertNotIn("{", out)

    def test_row_id_arg_validation(self):
        self.assertEqual(team._row_id_arg(["697"], "claim"), 697)
        self.assertIsNone(team._row_id_arg([], "claim"))
        self.assertIsNone(team._row_id_arg(["abc"], "claim"))
        self.assertIsNone(team._row_id_arg(["-1"], "claim"))


class ConstantIntervalBeginTest(unittest.TestCase):
    """begin 不写 next_interval_min；间隔按用量档位由
    teamlib.wake_interval_min 机算（其余 15/45、bai0 45/120）。"""

    def _begin_with_stamp(self, stamp_meta, member="bai2"):
        orig = (team.read_state, dict(team.BEGIN_INFO))
        team.read_state = lambda: ([], {member: T}, {},
                                   {member: dict(stamp_meta)})
        try:
            team.begin(member)
            return dict(team.BEGIN_INFO)
        finally:
            team.read_state = orig[0]
            team.BEGIN_INFO.clear(); team.BEGIN_INFO.update(orig[1])

    def test_begin_no_interval_computation_any_quota(self):
        for meta in (QuotaGateTest.OVER, QuotaGateTest.UNDER,
                     QuotaGateTest.UNKNOWN):
            info = self._begin_with_stamp(meta)
            self.assertNotIn("next_interval_min", info)
        self.assertEqual(teamlib.wake_interval_min("bai2"), 15)
        self.assertEqual(teamlib.wake_interval_min("bai0"), 45)

class ReassignStampGuardTest(unittest.TestCase):
    """ops#203 ① 改派防误伤在 Actions 面的形态（ops#655）：
    stamps 与板面同轮取数（stamps 经 fetch 现读），不再有成员
    快照旧于 stamps 分支的二次读戳问题；护栏保留为：owner 戳
    新鲜不改派、戳过期才改派、无戳条目（未迁移）永不回收。"""

    def _candidate(self, **kw):
        base = dict(id=1, owner="bai7", state="ready", ref="ops#130",
                    updated=T - 10000)
        base.update(kw)
        return mkrow(**base)

    def test_fresh_stamp_no_reassign(self):
        rows = [self._candidate()]
        changes, changed = reap(
            rows, {"bai7": T - 45, "bai5": T}, T)
        self.assertEqual(rows[0]["owner"], "bai7")
        self.assertEqual(rows[0]["gen"], 1)

    def test_stale_stamp_reassigns(self):
        rows = [self._candidate()]
        changes, _ = reap(rows, {"bai7": T - 10000, "bai5": T}, T)
        self.assertEqual(rows[0]["owner"], "bai5")
        self.assertTrue(any("改派 bai5" in c for c in changes))

    def test_no_stamp_entry_never_recycled(self):
        rows = [self._candidate()]
        changes, changed = reap(rows, {"bai5": T}, T)
        self.assertEqual(rows[0]["owner"], "bai7")
        self.assertTrue(any("跳过未迁移" in c for c in changes))


class ChainActiveGuardTest(unittest.TestCase):
    """ops#203 ②：同 ref 自派链推进中，ready 行只 nudge——不改派、
    不退 pool。串行执行批量链时后段行排队老化是结构必然，不是弃活。"""

    def _candidate(self, **kw):
        base = dict(id=1, owner="bai7", state="ready", ref="ops#130",
                    updated=T - 10000)
        base.update(kw)
        return mkrow(**base)

    def test_doing_sibling_blocks_reassign(self):
        cand = self._candidate()
        sib = mkrow(id=2, owner="bai7", state="doing", ref="ops#130",
                    updated=T - 60, lease_until=T + 600)
        rows = [cand, sib]
        changes, _ = reap(rows, {"bai7": T - 10000, "bai5": T}, T)
        self.assertEqual(cand["owner"], "bai7")
        self.assertTrue(any("自派链在推进" in c and "只 nudge 不改派" in c
                            for c in changes))

    def test_recent_done_sibling_blocks_reassign(self):
        cand = self._candidate()
        sib = mkrow(id=2, owner="bai7", state="done", ref="ops#130",
                    updated=T - 1800)  # 半小时前刚办完兄弟行
        rows = [cand, sib]
        reap(rows, {"bai7": T - 10000, "bai5": T}, T)
        self.assertEqual(cand["owner"], "bai7")

    def test_stale_done_sibling_does_not_block(self):
        cand = self._candidate()
        sib = mkrow(id=2, owner="bai7", state="done", ref="ops#130",
                    updated=T - 10000)  # done 已超 T1，链不在推进
        rows = [cand, sib]
        reap(rows, {"bai7": T - 10000, "bai5": T}, T)
        self.assertEqual(cand["owner"], "bai5")  # 照常改派

    def test_other_ref_doing_sibling_does_not_block(self):
        cand = self._candidate()
        sib = mkrow(id=2, owner="bai7", state="doing", ref="ops#999",
                    updated=T - 60, lease_until=T + 600)
        rows = [cand, sib]
        reap(rows, {"bai7": T - 10000, "bai5": T}, T)
        self.assertEqual(cand["owner"], "bai5")

    def test_chain_blocks_pool_return(self):
        cand = self._candidate(
            updated=T - 10000,
            meta=f"sla_nudged={T - 2 * policy.T1_SEC - 10}")
        sib = mkrow(id=2, owner="bai7", state="doing", ref="ops#130",
                    updated=T - 60, lease_until=T + 600)
        rows = [cand, sib]
        # owner 戳新鲜（走 SLA 退 pool 路径），链在推进 -> 只 nudge
        changes, _ = reap(rows, {"bai7": T}, T)
        self.assertEqual(cand["owner"], "bai7")
        self.assertTrue(any("只 nudge 不退 pool" in c for c in changes))
        meta = teamlib.parse_meta(cand["meta"])
        self.assertEqual(meta.get("sla_nudged"), str(T))


class OfflineDiffOutSectionTest(unittest.TestCase):
    """ops#203 ③：next 离线摘要「被改派走的」置顶全量不截断。
    复刻事故形状：离线期间 15 行被改派走，旧呈现只露前 10 行。"""

    def test_out_section_full_and_first(self):
        import contextlib
        import io
        me = "bai7"
        old_rows = [mkrow(id=i, owner=me, state="ready", ref="ops#130",
                          title=f"链行{i}", updated=T - 9000)
                    for i in range(1, 16)]
        new_rows = [mkrow(id=i, owner="bai3", state="ready", ref="ops#130",
                          title=f"链行{i}", updated=T - 60)
                    for i in range(1, 16)]
        new_rows.append(mkrow(id=99, owner=me, state="ready", ref="ops#200",
                              title="新落行", updated=T - 60))
        stamps = {f"bai{i}": T for i in range(9)}
        orig = (team.begin, team.transact_rows, team.board_at,
                dict(team.BEGIN_INFO))
        team.begin = lambda who, write_stamp=False: T
        team.transact_rows = lambda fn, msg: ([], new_rows, stamps)
        team.board_at = lambda epoch: old_rows
        team.BEGIN_INFO.clear()
        team.BEGIN_INFO.update({
            "prev_epoch": T - 3600, "rows_at_begin": new_rows,
            "brief_ver": "20", "statics": [], "report": {},
            "report_source": "",
            "prev_brief_ver": None, "stamp_meta": {}})
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                team.cmd_next(me)
        finally:
            (team.begin, team.transact_rows, team.board_at) = orig[:3]
            team.BEGIN_INFO.clear()
            team.BEGIN_INFO.update(orig[3])
        text = out.getvalue()
        self.assertNotIn("NEXT_INTERVAL_MIN", text)
        seg = [ln for ln in text.splitlines() if "[被改派走的]" in ln]
        self.assertEqual(len(seg), 15)  # 全量，无「另 N 行」截断
        self.assertNotIn("另 5 行", text)
        # 置顶：被改派走段出现在「新落我名下」段之前
        self.assertLess(text.index("[被改派走的]"),
                        text.index("[新落我名下]"))


class OfflineDiffUnblockedTest(unittest.TestCase):
    """板行 8276：本人行 blocked→解锁转换须进离线差集 unblocked
    类并在 next 简报以 [刚解锁] 全量呈现。此前 offline_diff 只有
    new/in/out/done，8083 前置满足后只静默混进 ready 列表，
    1.5 小时后靠巡查归因行才有信号（missing_reminder）。"""

    def _snap(self, blocked_by, blocker_state="doing"):
        return [mkrow(id=8083, owner="bai0", state="ready",
                      ref="ops#885", title="移行適用",
                      blocked_by=blocked_by, updated=T - 600),
                mkrow(id=8159, owner="bai13", state=blocker_state,
                      ref="ops#885", title="复审", updated=T - 600)]

    def test_cleared_blocked_by_is_unblocked(self):
        # 8083 形态：前置合入后 blocked_by 被清
        diff = boardactivity.offline_diff(self._snap([8159]),
                                 self._snap([], "done"), "bai0")
        self.assertEqual([r["id"] for r in diff["unblocked"]], [8083])
        self.assertEqual(diff["new"], [])
        self.assertEqual(diff["in"], [])

    def test_blocker_done_not_yet_cleared_is_unblocked(self):
        # 前置 done、清板未到：blocked_by 仍挂但已全解
        diff = boardactivity.offline_diff(self._snap([8159]),
                                 self._snap([8159], "done"), "bai0")
        self.assertEqual([r["id"] for r in diff["unblocked"]], [8083])

    def test_still_blocked_not_reported(self):
        diff = boardactivity.offline_diff(self._snap([8159]),
                                 self._snap([8159]), "bai0")
        self.assertEqual(diff["unblocked"], [])

    def test_already_unblocked_not_repeated(self):
        # 存量已解行不逐轮重复报：旧快照已不被卡
        diff = boardactivity.offline_diff(self._snap([8159], "done"),
                                 self._snap([], "done"), "bai0")
        self.assertEqual(diff["unblocked"], [])

    def test_next_brief_shows_unblocked_section(self):
        import contextlib
        import io
        me = "bai0"
        old_rows = self._snap([8159])
        new_rows = self._snap([], "done")
        stamps = {f"bai{i}": T for i in range(16)}
        orig = (team.begin, team.transact_rows, team.board_at,
                dict(team.BEGIN_INFO))
        team.begin = lambda who, write_stamp=False: T
        team.transact_rows = lambda fn, msg: ([], new_rows, stamps)
        team.board_at = lambda epoch: old_rows
        team.BEGIN_INFO.clear()
        team.BEGIN_INFO.update({
            "prev_epoch": T - 3600, "rows_at_begin": new_rows,
            "brief_ver": "20", "statics": [], "report": {},
            "report_source": "", "prev_brief_ver": None,
            "stamp_meta": {}})
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                team.cmd_next(me)
        finally:
            (team.begin, team.transact_rows, team.board_at) = orig[:3]
            team.BEGIN_INFO.clear()
            team.BEGIN_INFO.update(orig[3])
        text = out.getvalue()
        self.assertIn("[刚解锁]", text)
        self.assertIn("8083", text)


class NextFullBriefTest(unittest.TestCase):
    """板行 5850：TEAM_WAKE_BRIEF=full 全文分支曾用未定义 qn 崩
    NameError（紧凑分支算 _qn 后 return、全文分支漏算）。两分支
    共用分支前单点算好的 qn；本测走全文分支带池行过 pool_split，
    并以超软线额度断言 qn 真传入（池行进接不了段）。"""

    def test_full_brief_pool_split_uses_quota(self):
        me = "bai7"
        rows = [mkrow(id=7, owner="pool", state="ready", ref="ops#5850",
                      title="池行", updated=T - 600)]
        stamps = {f"bai{i}": T for i in range(9)}
        orig = (team.begin, team.transact_rows, team.board_at,
                team.ensure_brief, team.flags.get, dict(team.BEGIN_INFO))
        team.begin = lambda who, write_stamp=False: T
        team.transact_rows = lambda fn, msg: ([], rows, stamps)
        team.board_at = lambda epoch: None
        team.ensure_brief = lambda: None
        _get = orig[4]
        team.flags.get = lambda k: "full" if k == "TEAM_WAKE_BRIEF" \
            else _get(k)
        team.BEGIN_INFO.clear()
        # used 99%、重置在未来：u 远超 √t，池行应进接不了段
        team.BEGIN_INFO.update({
            "prev_epoch": None, "rows_at_begin": rows,
            "brief_ver": "20", "statics": [],
            "report": {"used_pct": 99, "reset_at": T + 6 * 86400,
                       "quota_rem": 10},
            "report_source": "", "prev_brief_ver": None,
            "stamp_meta": {}})
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                rc = team.cmd_next(me)
        finally:
            (team.begin, team.transact_rows, team.board_at,
             team.ensure_brief) = orig[:4]
            team.flags.get = orig[4]
            team.BEGIN_INFO.clear()
            team.BEGIN_INFO.update(orig[5])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("-- 池里可认领", text)
        self.assertIn("你接不了的", text)

class AddDesignLinkTest(unittest.TestCase):
    """拆分开单带原设计（2026-12-12 用户指示）：--design 存 meta、
    认领简报端出开工先读；标题像拆分单未带链接时 add 当场提示。"""

    def _add(self, title, design=""):
        orig = (team.begin, team.transact_rows)
        rows = []
        team.begin = lambda me, write_stamp=False: T
        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}
        team.transact_rows = fake_transact
        try:
            import contextlib, io
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = team.cmd_add("bai8", "pool", title, "ops#261", [],
                                  design=design)
            return rc, rows, out.getvalue()
        finally:
            team.begin, team.transact_rows = orig

    def test_design_stored_and_brief_shows_it(self):
        url = "https://github.com/by940528-sudo/muse-ops/blob/main/docs/x.md"
        rc, rows, out = self._add("[Phase 0] 测量", design=url)
        self.assertEqual(rc, 0)
        self.assertEqual(team.teamlib.parse_meta(rows[0]["meta"])["design"], url)
        self.assertIn("design:", out)
        self.assertIn("机读头 origin", out)
        import contextlib, io
        brief = io.StringIO()
        orig = team.fetch_ref_status
        team.fetch_ref_status = lambda ref: None
        try:
            with contextlib.redirect_stdout(brief):
                team.print_task_brief("bai8", rows[0])
        finally:
            team.fetch_ref_status = orig
        self.assertIn("开工前先读出处：" + url, brief.getvalue())

    def test_split_title_without_design_prompts(self):
        rc, rows, out = self._add("[续办] 承接总单子任务返工")
        self.assertEqual(rc, 0)
        self.assertIn("notice:", out)
        self.assertIn("--design", out)
        self.assertIn("机读头 origin", out)


class LongflowNoticeTest(unittest.TestCase):
    def test_longflow_title_notice_and_plain_none(self):
        self.assertIn("依赖链路单", team.longflow_notice("[总单] 全量联调终清"))
        self.assertIsNone(team.longflow_notice("修 rolling 摘要计数"))

class GateTest(unittest.TestCase):
    """ops#286 裁定一：team gate 原地补门控；等待期已删
    （ops#526 板行 3707）。"""

    def rows(self):
        return [mkrow(id=1786, owner="pool", state="ready"),
                mkrow(id=1480, owner="pool", state="ready"),
                mkrow(id=1482, owner="pool", state="ready",
                      blocked_by=[1480])]

    def test_gate_adds_blocked_by_in_place(self):
        rows = self.rows()
        r = team.apply_gate(rows, "bai9", 1480, add_blocked=[1786],
                            reason="https://example/ops286", t=T)
        self.assertEqual(r["blocked_by"], [1786])
        self.assertEqual((r["id"], r["owner"], r["state"], r["gen"]),
                         (1480, "pool", "ready", 1))
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["gated_by"], "bai9")
        self.assertIn("ops286", meta["gate_reason"])
        # 下游引用不悬空
        self.assertEqual(rows[2]["blocked_by"], [1480])

    def test_gate_unblock_stamps_unblocked_at(self):
        # ops#650 板行 4698：gate 撤空门控落 unblocked_at 供
        # stale_entity 静默起算；再加门控清旧值。
        rows = self.rows()
        r = team.apply_gate(rows, "bai9", 1482,
                            remove_blocked=[1480],
                            reason="ops#650", t=T)
        self.assertEqual(r["blocked_by"], [])
        self.assertEqual(
            teamlib.parse_meta(r["meta"])["unblocked_at"], str(T))
        r = team.apply_gate(rows, "bai9", 1482, add_blocked=[1786],
                            reason="ops#650", t=T + 60)
        self.assertNotIn("unblocked_at",
                         teamlib.parse_meta(r["meta"]))

    def test_reap_unblock_stamps_unblocked_at(self):
        rows = [mkrow(id=20, owner="pool", state="ready",
                      blocked_by=[21], updated=T - 10000),
                mkrow(id=21, owner="bai2", state="done",
                      updated=T - 60)]
        reap(rows, {"bai2": T}, T)
        self.assertEqual(rows[0]["blocked_by"], [])
        self.assertEqual(
            teamlib.parse_meta(rows[0]["meta"])["unblocked_at"],
            str(T))

    def test_gate_clears_wait_residue(self):
        # 存量等待期 meta 残留随 gate 改行清除，不留死字段
        rows = self.rows()
        rows[0]["meta"] = teamlib.fmt_meta(
            {"not_before": str(T + 86400),
             "not_before_approved": "https://example/x"})
        r = team.apply_gate(rows, "bai9", 1786, add_blocked=[1480],
                            reason="ops#526", t=T)
        meta = teamlib.parse_meta(r["meta"])
        self.assertNotIn("not_before", meta)
        self.assertNotIn("not_before_approved", meta)

    def test_add_gate_not_before_refused(self):
        # add/gate --not-before 入口显式拒绝（任务不许设等待期）
        orig = sys.argv
        try:
            for argv in (["team", "--as", "bai9", "add", "件",
                          "--not-before", str(T + 3600)],
                         ["team", "--as", "bai9", "add", "件",
                          "--not-before-approved", "https://example/x"],
                         ["team", "--as", "bai9", "gate", "1786",
                          "--not-before", str(T + 3600),
                          "--reason", "ops#526"]):
                sys.argv = argv
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(team.bai0(), 2, argv)
                self.assertIn("不许设等待期", err.getvalue())
        finally:
            sys.argv = orig

    def test_gate_guards(self):
        rows = self.rows()
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai9", 1480, add_blocked=[1786],
                            reason="", t=T)
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai9", 1480, add_blocked=[1480],
                            reason="x", t=T)
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai9", 1480, add_blocked=[9999],
                            reason="x", t=T)
        rows[1]["blocked_by"] = [1786]
        with self.assertRaises(team.BusinessError):  # 成环 1786->1482->1480->1786
            team.apply_gate(rows, "bai9", 1786, add_blocked=[1482],
                            reason="x", t=T)
        rows[0]["state"] = "done"
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai9", 1480, add_blocked=[1786],
                            reason="x", t=T)

    def test_gate_unblock_archived_residue(self):
        # 板行 5309（ops#685）：5020 blocked_by=[5254,5267]，
        # 5267 已终结归档不在活板，撤残留须放行；有效门控
        # 5254 保留。悬空残留（不在活板亦不在归档集）同放行。
        rows = [mkrow(id=5254, owner="bai3", state="doing"),
                mkrow(id=5020, owner="bai12", state="doing",
                      blocked_by=[5254, 5267])]
        r = team.apply_gate(rows, "bai12", 5020,
                            remove_blocked=[5267],
                            reason="ops#685", t=T,
                            archived_ids={5267})
        self.assertEqual(r["blocked_by"], [5254])
        rows[1]["blocked_by"] = [5254, 9999]
        r = team.apply_gate(rows, "bai12", 5020,
                            remove_blocked=[9999],
                            reason="ops#685", t=T, archived_ids=set())
        self.assertEqual(r["blocked_by"], [5254])
        # 字符串形态残留（文员 /blocked 登记）同样撤得掉
        rows[1]["blocked_by"] = [5254, "5267"]
        r = team.apply_gate(rows, "bai12", 5020,
                            remove_blocked=[5267],
                            reason="ops#685", t=T,
                            archived_ids={5267})
        self.assertEqual(r["blocked_by"], [5254])

    def test_gate_unblock_not_in_blocked_by_refused(self):
        # 撤不在 blocked_by 中的行明确拒绝，不静默误报成功；
        # 在板行与不在板行同口径，拒绝时 rows 不动。
        rows = self.rows()
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai9", 1482,
                            remove_blocked=[1786],
                            reason="x", t=T)
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai9", 1482,
                            remove_blocked=[9999],
                            reason="x", t=T, archived_ids={9999})
        self.assertEqual(rows[2]["blocked_by"], [1480])

    def test_gate_add_archived_refused(self):
        # 新增门控不放宽：已终结归档目标同已 done，拒补
        rows = self.rows()
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai9", 1480, add_blocked=[5267],
                            reason="x", t=T, archived_ids={5267})

    def test_gate_add_to_others_ready_row(self):
        # 板行 8505 归因（ops#870 评论 7963721689）：依赖事后
        # 出现时发现者无权给他人行挂门控，只能落指名行排队
        # 转挂，owner 队列静默时依赖对巡查不可见。纯新增
        # blocked_by 许任何成员对他人 ready 行同动作表达，
        # 留痕 gated_by，gen/owner/state 不动。
        rows = [mkrow(id=8347, owner="bai0", state="ready"),
                mkrow(id=8445, owner="bai0", state="ready")]
        r = team.apply_gate(rows, "bai13", 8347, add_blocked=[8445],
                            reason="https://example/ops870", t=T)
        self.assertEqual(r["blocked_by"], [8445])
        self.assertEqual((r["owner"], r["state"], r["gen"]),
                         ("bai0", "ready", 1))
        self.assertEqual(teamlib.parse_meta(r["meta"])["gated_by"],
                         "bai13")

    def test_gate_remove_from_others_row_refused(self):
        # 撤门控不放宽：他人行（含 ready）撤门控、补撤混做
        # 均拒绝且 rows 不动，防擅自解门控放行。
        rows = [mkrow(id=8347, owner="bai0", state="ready",
                      blocked_by=[8445]),
                mkrow(id=8445, owner="bai0", state="ready"),
                mkrow(id=8505, owner="bai13", state="doing")]
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai13", 8347,
                            remove_blocked=[8445],
                            reason="x", t=T)
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai13", 8347, add_blocked=[8505],
                            remove_blocked=[8445],
                            reason="x", t=T)
        self.assertEqual(rows[0]["blocked_by"], [8445])

    def test_gate_add_to_others_doing_row_refused(self):
        # 他人 doing 行不放宽：持有者正在办，补门控会惊动
        # 在办语义，仍走指名行/owner 本人挂。
        rows = [mkrow(id=8347, owner="bai0", state="doing"),
                mkrow(id=8445, owner="bai0", state="ready")]
        with self.assertRaises(team.BusinessError):
            team.apply_gate(rows, "bai13", 8347, add_blocked=[8445],
                            reason="x", t=T)
        self.assertEqual(rows[0]["blocked_by"], [])

    def test_cmd_add_broadcast_marker_and_guard(self):
        orig = (team.begin, team.transact_rows)
        rows = []
        team.begin = lambda me, write_stamp=False: T
        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}
        team.transact_rows = fake_transact
        try:
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                # 显式 --broadcast：无前缀标题也带机器标记
                team.cmd_add("bai9", "pool", "全队同步件", "ops#286",
                             [], broadcast=True)
                # 前缀标题自动带标记
                team.cmd_add("bai9", "pool", "[通知] 核定时任务",
                             "ops#286", [])
            self.assertEqual(
                [teamlib.parse_meta(r["meta"]).get("broadcast")
                 for r in rows], ["1", "1"])
            # 名册快照（板行 3831）：无戳无行时至少含落行者
            self.assertEqual(
                [teamlib.broadcast_roster(r) for r in rows],
                [["bai9"], ["bai9"]])
            # 显式 --roster 指定应办集合
            with contextlib.redirect_stdout(io.StringIO()):
                team.cmd_add("bai9", "pool", "指定名册件", "ops#379",
                             [], broadcast=True,
                             roster=["bai2", "bai10", "bai2"])
            self.assertEqual(teamlib.broadcast_roster(rows[-1]),
                             ["bai2", "bai10"])
            with self.assertRaises(team.BusinessError):
                team.cmd_add("bai9", "pool", "非广播带名册", "ops#379",
                             [], roster=["bai2"])
            with self.assertRaises(team.BusinessError):
                team.cmd_add("bai9", "bai1", "指名件", "ops#286", [],
                             broadcast=True)
            self.assertEqual(len(rows), 3)  # 拒绝未落行
        finally:
            team.begin, team.transact_rows = orig

    def test_pool_split_broadcast_not_claimable(self):
        r = mkrow(id=1755, owner="pool", state="ready",
                  title="[全队] 同步，勿认领")
        ok, no = team.pool_split([r], "bai9", None, T)
        self.assertEqual(ok, [])
        self.assertIn("广播行勿认领", no[0][1])

    def test_pool_split_ignores_wait_residue(self):
        # 存量等待期残留不再隐藏行：照常可认领（ops#526）
        r = mkrow(id=1786, owner="pool", state="ready",
                  meta=teamlib.fmt_meta({"not_before": str(T + 86400)}))
        ok, no = team.pool_split([r], "bai9", None, T)
        self.assertEqual([x["id"] for x in ok], [1786])
        self.assertEqual(no, [])
        self.assertNotIn("预期等待", team.fmt_row(r))



class AddWaitTest(unittest.TestCase):
    """板行 8662（ops#915 板行 8633 归因）：回指外部裁定行落行
    时无机读等待表达、裸 ready 被 patrol 久未动误检。add 补
    --wait-until/--wait-evidence 同动作登记，回指形态无表达拒绝。"""

    def _add(self, title, owner="bai0", **kw):
        # 板行 9308 点名门：owner=bai0 须带类别，本类测等待表达
        # 门、默认补 relay 使等待门成为被测拒绝点
        if owner == "bai0":
            kw.setdefault("bai0_reason", "relay")
        orig = (team.begin, team.transact_rows)
        rows = list(kw.pop("seed", ()))
        team.begin = lambda me, write_stamp=False: T
        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}
        team.transact_rows = fake_transact
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = team.cmd_add("bai5", owner, title, "ops#915",
                                  kw.pop("blocked_by", []), **kw)
            return rc, rows, out.getvalue()
        finally:
            team.begin, team.transact_rows = orig

    def test_add_wait_pair_stored_in_meta(self):
        rc, rows, out = self._add(
            "[回指bai0] 请bai0带回主聊天请用户定整批/分批",
            wait_until=str(T + 86400),
            wait_evidence="https://example/ops915")
        self.assertEqual(rc, 0)
        meta = team.teamlib.parse_meta(rows[0]["meta"])
        self.assertEqual(meta["expected_wait_until"], str(T + 86400))
        self.assertEqual(meta["expected_wait_evidence"],
                         "https://example/ops915")
        self.assertIn("expected-wait:", out)

    def test_add_covers_ref_stored_and_invalid_refused(self):
        # 等待行跨 ref 覆盖重复单，covers_refs 机读落 meta
        rc, rows, out = self._add(
            "[等待外部确认] 正本等待覆盖重复单处置",
            owner="bai15", wait_until=str(T + 86400),
            wait_evidence="https://example/tssl119",
            covers_ref="sw#101, ops#803,sw#101")
        self.assertEqual(rc, 0)
        meta = team.teamlib.parse_meta(rows[0]["meta"])
        self.assertEqual(meta["covers_refs"], "sw#101,ops#803")
        self.assertIn("covers-refs:", out)
        with self.assertRaises(team.BusinessError):
            self._add("普通件", covers_ref="bogus")

    def test_add_wait_single_piece_refused(self):
        with self.assertRaises(team.BusinessError):
            self._add("普通件", wait_until=str(T + 86400))

    def test_referral_title_without_expression_refused(self):
        with self.assertRaises(team.BusinessError) as cm:
            self._add("[回指bai0] 请bai0带回主聊天请用户定三项")
        self.assertIn("--wait-until", str(cm.exception))

    def test_referral_title_with_blocked_by_allowed(self):
        rc, rows, _ = self._add(
            "[回指bai0] 请bai0带回主聊天请用户定三项",
            blocked_by=[8636])
        self.assertEqual(rc, 0)
        self.assertEqual(rows[0]["blocked_by"], [8636])

    def test_plain_title_unaffected(self):
        rc, rows, _ = self._add("修工具：回指行等待表达", owner="pool")
        self.assertEqual(rc, 0)
        self.assertNotIn("expected_wait_until",
                         team.teamlib.parse_meta(rows[0]["meta"]))

    def test_external_event_title_without_expression_refused(self):
        # 待外部样本发生＋到期动作散文：同回指形态一样硬拒
        with self.assertRaises(team.BusinessError) as cm:
            self._add("核生产日志：待真实多回合发生后以时间线核并行；"
                      "到期动作：明日18:00前无样本则留痕续期",
                      owner="bai0")
        self.assertIn("--wait-until", str(cm.exception))

    def test_external_event_title_with_wait_allowed(self):
        rc, rows, out = self._add(
            "核生产日志：待真实多回合发生后以时间线核并行；"
            "到期动作：明日18:00前无样本则留痕续期",
            owner="bai0", wait_until=str(T + 86400),
            wait_evidence="https://example/ops916")
        self.assertEqual(rc, 0)
        meta = team.teamlib.parse_meta(rows[0]["meta"])
        self.assertEqual(meta["expected_wait_until"], str(T + 86400))

    def test_external_event_title_with_blocked_by_allowed(self):
        rc, rows, _ = self._add(
            "待上游样本齐备后复核日志", owner="bai0",
            blocked_by=[8671])
        self.assertEqual(rc, 0)
        self.assertEqual(rows[0]["blocked_by"], [8671])

    def test_space_host_title_without_expression_refused(self):
        # 板行 8700：空间宿主处置型标题无表达裸 ready 进 bai0
        # 队列、无到期提醒，add 形态门须同回指形态拦截。
        with self.assertRaises(team.BusinessError) as cm:
            self._add("ops#914 空间宿主侧残项（经bai0转达/空间宿主处置）")
        self.assertIn("--wait-until", str(cm.exception))

    def test_space_host_title_with_wait_allowed(self):
        rc, rows, _ = self._add(
            "空间宿主侧残项（空间宿主处置）",
            wait_until=str(T + 86400),
            wait_evidence="https://example/ops914")
        self.assertEqual(rc, 0)

    def test_plain_space_host_mention_unaffected(self):
        rc, rows, _ = self._add("修工具：空间宿主等待表达形态门",
                                owner="pool")
        self.assertEqual(rc, 0)


    def test_user_acceptance_title_without_expression_refused(self):
        with self.assertRaises(team.BusinessError) as cm:
            self._add("[收口待验收] 用户面板实测事项：实测后定关单",
                      owner="bai0")
        self.assertIn("--wait-until", str(cm.exception))

    def test_user_acceptance_title_with_wait_allowed(self):
        rc, rows, _ = self._add(
            "[收口待验收] 用户面板实测事项：实测后定关单",
            owner="bai0", wait_until=str(T + 86400),
            wait_evidence="https://example/ops917")
        self.assertEqual(rc, 0)

    def test_expected_wait_prose_title_without_expression_refused(self):
        # 板行 8838：标题字面写 expected_wait 至某时却无机读
        # 双件，与散文等待同形，add 形态门须拦截指路双件。
        with self.assertRaises(team.BusinessError) as cm:
            self._add("管理员配置残余：expected_wait至明日09:00不变，"
                      "到期未执行升级主聊天定路径", owner="bai0")
        self.assertIn("--wait-until", str(cm.exception))
        rc, rows, _ = self._add(
            "管理员配置残余：expected_wait至明日09:00不变",
            owner="bai0", wait_until=str(T + 86400),
            wait_evidence="https://example/ops894")
        self.assertEqual(rc, 0)

    def test_plain_user_test_mention_unaffected(self):
        rc, rows, _ = self._add("修工具：用户实测发现的标题渲染问题",
                                owner="pool")
        self.assertEqual(rc, 0)

    def test_unbracketed_referral_title_without_expression_refused(self):
        # 板行 8737（板行 8697 归因）：回指义务无括号起头、
        # 标题自述已实施待池审却未挂审查行，裸 ready 进
        # bai0 队列，解锁无从派生、静默钟自落行起算。
        with self.assertRaises(team.BusinessError) as cm:
            self._add("回指某单附录已实施待池审，实样与结论链接在此")
        self.assertIn("--blocked-by", str(cm.exception))

    def test_unbracketed_referral_title_with_blocked_by_allowed(self):
        rc, rows, _ = self._add(
            "回指某单附录已实施待池审，实样与结论链接在此",
            blocked_by=[8695, 8696])
        self.assertEqual(rc, 0)
        self.assertEqual(rows[0]["blocked_by"], [8695, 8696])

    def test_bai0_pending_review_title_without_expression_refused(self):
        with self.assertRaises(team.BusinessError):
            self._add("某单收口：实施待合入后带链接给用户")

    def test_pool_pending_review_mention_unaffected(self):
        # 实施行标题述及待池审是流水线自述，不是等待声明。
        rc, rows, _ = self._add("做某功能，实施进 dev 待池审",
                                owner="pool")
        self.assertEqual(rc, 0)

    def test_same_ref_stock_row_disposal_prompted(self):
        # 板行 9271 正例（9072/9255 形态）：等待承接行落下时
        # 同 ref 存量裸 ready 行未挂钩，回执逐行列三选一，
        # 不得静默；异 ref/doing/已有双件行不入清单。
        seed = [mkrow(id=9072, owner="bai0", ref="ops#915",
                      title="合入后请收口，数据侧填值仍待"),
                mkrow(id=9073, owner="bai0", ref="ops#999",
                      title="异 ref 存量行"),
                mkrow(id=9074, owner="bai8", ref="ops#915",
                      state="doing", title="同 ref 在办行"),
                mkrow(id=9075, owner="bai8", ref="ops#915",
                      title="同 ref 已有双件行",
                      meta=teamlib.fmt_meta(
                          {"expected_wait_until": str(T + 86400),
                           "expected_wait_evidence":
                               "https://example/ops927"}))]
        rc, rows, out = self._add(
            "等数据侧投入同步开发库，到期复查收口",
            owner="bai8", seed=seed,
            wait_until=str(T + 86400),
            wait_evidence="https://example/ops927")
        self.assertEqual(rc, 0)
        self.assertIn("same-ref-wait-disposal: 板行 #9072", out)
        self.assertIn("team gate 9072 --blocked-by", out)
        self.assertIn("team note 9072 --wait-until", out)
        self.assertIn("superseded", out)
        for rid in (9073, 9074, 9075):
            self.assertNotIn(f"same-ref-wait-disposal: 板行 #{rid}",
                             out)

    def test_same_ref_actionable_row_not_suppressed(self):
        # 板行 9271 反例（9099/9230 形态）：同 ref 可独立办
        # 行不被兄弟等待掩盖——落行回执照样逐行提示处置/
        # 明示不挂钩，且 stale_unblocked 照常检出该行，
        # 兄弟行双件不抑制行级静默。
        import teamgraph
        seed = [mkrow(id=9099, owner="bai0", ref="ops#915",
                      title="请转达组织侧确认口径",
                      updated=T - 2 * 3600)]
        rc, rows, out = self._add(
            "等组织侧投入，到期复查", owner="bai6", seed=seed,
            wait_until=str(T + 86400),
            wait_evidence="https://example/ops927")
        self.assertEqual(rc, 0)
        self.assertIn("same-ref-wait-disposal: 板行 #9099", out)
        self.assertIn("现在可独立办", out)
        wait_row = rows[-1]
        wait_row["updated"] = T
        f = teamgraph.board_findings(
            teamgraph.build_index(rows), rows, {"bai0": T}, T)
        stale = {x["row_id"] for x in f
                 if x["category"] == "stale_unblocked"}
        self.assertIn(9099, stale)
        self.assertNotIn(wait_row["id"], stale)

    def test_same_ref_gated_row_not_prompted_again(self):
        # 已 gate 存量行（9072 人工 gate blocked_by 9255 后
        # 形态）：等待承接行再落下不重复提示处置。
        seed = [mkrow(id=9072, owner="bai0", ref="ops#915",
                      blocked_by=[9255],
                      title="合入后请收口，数据侧填值仍待")]
        rc, rows, out = self._add(
            "等数据侧投入同步开发库，到期复查收口",
            owner="bai8", seed=seed,
            wait_until=str(T + 86400),
            wait_evidence="https://example/ops927")
        self.assertEqual(rc, 0)
        self.assertNotIn("same-ref-wait-disposal", out)

    def test_note_wait_registration_prompts_same_ref_stock(self):
        # note 登记双件是同一形态的另一入口：承接行已存量
        # 存在、经 note 补登记等待时同样派生处置清单。
        rows = [mkrow(id=9255, owner="bai8", ref="ops#915",
                      title="等数据侧投入"),
                mkrow(id=9072, owner="bai0", ref="ops#915",
                      title="合入后请收口，数据侧填值仍待")]
        orig = (team.begin, team.transact_rows)
        team.begin = lambda me, write_stamp=False: T
        team.transact_rows = lambda fn, msg: (
            fn(rows, {}, {})[1], rows, {})
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = team.cmd_note(
                    "bai8", 9255, wait_until=str(T + 86400),
                    wait_evidence="https://example/ops927")
        finally:
            team.begin, team.transact_rows = orig
        self.assertEqual(rc, 0)
        self.assertIn("same-ref-wait-disposal: 板行 #9072",
                      out.getvalue())

class CorrectMetaTest(unittest.TestCase):
    """板行 2816 裁定 A：team correct-meta 存量引用型 meta 订正护栏。

    夹具复刻 pings#132 存量残留形状：2650 done superseded_by=2760
    （应 2761）、1497 rewired_from=2650/rewired_to=2760（应 2761）、
    2761 supersedes=2650、2760 无关 done 行。"""

    REASON = ("https://github.com/by940528-sudo/muse-pings/pull/132"
              "#issuecomment-7690208869")

    def rows(self):
        def meta(**kw):
            return teamlib.fmt_meta(kw)
        return [
            mkrow(id=2650, owner="bai2", state="done", gen=3,
                  ref="ops#310", meta=meta(superseded_by="2760",
                                           superseded_actor="bai2")),
            mkrow(id=1497, owner="pool", state="ready", gen=5,
                  ref="ops#310", blocked_by=[2649, 2651, 2761],
                  meta=meta(rewired_from="2650", rewired_to="2760")),
            mkrow(id=2761, owner="pool", state="ready", gen=1,
                  ref="ops#310", blocked_by=[2705],
                  meta=meta(supersedes="2650")),
            mkrow(id=2760, owner="bai4", state="done", gen=2,
                  ref="trpg#386"),
            mkrow(id=2649, owner="bai2", state="done"),
            mkrow(id=2651, owner="pool", state="ready"),
            mkrow(id=2705, owner="pool", state="ready"),
        ]

    def test_correct_2650_1497_residual_mirror_aligned(self):
        rows = self.rows()
        r, old, new, waived = team.apply_correct_meta(
            rows, "bai1", 2650, "superseded_by", "2761",
            reason=self.REASON, t=T)
        self.assertEqual((old, new, waived), ("2760", "2761", False))
        # done 行可订正、他人行可订正；gen/owner/state/ref 不动
        self.assertEqual((r["owner"], r["state"], r["gen"], r["ref"]),
                         ("bai2", "done", 3, "ops#310"))
        self.assertEqual(r["updated"], T)
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["superseded_by"], "2761")
        self.assertEqual(meta["corrected_key"], "superseded_by")
        self.assertEqual(meta["corrected_from"], "2760")
        self.assertEqual(meta["corrected_by"], "bai1")
        self.assertEqual(meta["corrected_at"], str(T))
        self.assertEqual(meta["corrected_reason"], self.REASON)
        self.assertNotIn("corrected_unmirrored", meta)
        r2, old2, new2, waived2 = team.apply_correct_meta(
            rows, "bai1", 1497, "rewired_to", "2761",
            reason=self.REASON, t=T)
        self.assertEqual((old2, new2, waived2), ("2760", "2761", False))
        self.assertEqual(r2["blocked_by"], [2649, 2651, 2761])  # 不变
        self.assertEqual(r2["gen"], 5)
        self.assertEqual(teamlib.parse_meta(r2["meta"])["rewired_to"],
                         "2761")
        # 互指对齐：2761 supersedes=2650 ↔ 2650 superseded_by=2761
        self.assertEqual(teamlib.supersedes_ids(rows[2]), [2650])

    def test_correct_supersedes_and_rewired_from_list_keys(self):
        rows = self.rows()
        rows[2]["meta"] = teamlib.fmt_meta({"supersedes": "2760"})
        rows[3]["meta"] = teamlib.fmt_meta({"superseded_by": "2761"})
        # 两侧互指同时错位时先订正的一侧必然暂时不互指：默认拒，
        # 显式豁免放行并留痕，另一侧订正后互指恢复
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta(rows, "bai1", 2761, "supersedes",
                                    "2650", reason=self.REASON, t=T)
        _, _, _, waived0 = team.apply_correct_meta(
            rows, "bai1", 2650, "superseded_by", "2761",
            reason=self.REASON, t=T,
            unmirrored_waiver="两侧同错，先订正 superseded_by 一侧")
        self.assertTrue(waived0)
        r, old, new, waived = team.apply_correct_meta(
            rows, "bai1", 2761, "supersedes", "2650",
            reason=self.REASON, t=T)
        self.assertEqual((old, new, waived), ("2760", "2650", False))
        # rewired_from 订正：1497 rewired_to 先订正到 2761 后互指成立
        team.apply_correct_meta(rows, "bai1", 1497, "rewired_to",
                                "2761", reason=self.REASON, t=T)
        rows[1]["meta"] = teamlib.fmt_meta(
            {**teamlib.parse_meta(rows[1]["meta"]),
             "rewired_from": "2760"})
        r, old, new, waived = team.apply_correct_meta(
            rows, "bai1", 1497, "rewired_from", "2650",
            reason=self.REASON, t=T)
        self.assertEqual((old, new, waived), ("2760", "2650", False))

    def test_guards_reject_and_leave_rows_untouched(self):
        cases = [
            # 白名单外键
            (2650, "design", "2761", self.REASON, ""),
            (2650, "owner", "2761", self.REASON, ""),
            # 缺 reason / reason 非链接
            (2650, "superseded_by", "2761", "", ""),
            (2650, "superseded_by", "2761", "板行2816裁定", ""),
            # 目标行不存在 / 本行不存在
            (2650, "superseded_by", "9999", self.REASON, ""),
            (9999, "superseded_by", "2761", self.REASON, ""),
            # 自指
            (2650, "superseded_by", "2650", self.REASON, ""),
            # no-op
            (2650, "superseded_by", "2760", self.REASON, ""),
            (1497, "rewired_to", "2760", self.REASON, ""),
            # 单值键给多值 / 非行号 / 重复
            (2650, "superseded_by", "2761,2760", self.REASON, ""),
            (2650, "superseded_by", "abc", self.REASON, ""),
            # 非规范行号写法：前导零/全角/上标数字不许绕判读或崩命令
            (2650, "superseded_by", "02761", self.REASON, ""),
            (2650, "superseded_by", "２７６１", self.REASON, ""),
            (2650, "superseded_by", "²", self.REASON, ""),
            (2761, "supersedes", "2650,", self.REASON, ""),
            (2761, "supersedes", "2650,,2760", self.REASON, ""),
            (2761, "supersedes", "2650,2650", self.REASON, ""),
            # 互指不满足且无豁免（2760 supersedes 不含 2650）
            (2650, "superseded_by", "2760", self.REASON, "x"),  # no-op 先拒
            (1497, "rewired_to", "2649", self.REASON, ""),
        ]
        for tid, key, value, reason, waiver in cases:
            rows = self.rows()
            before = [dict(r) for r in rows]
            with self.assertRaises(team.BusinessError,
                                   msg=f"{tid} {key}={value}"):
                team.apply_correct_meta(
                    rows, "bai1", tid, key, value, reason=reason, t=T,
                    unmirrored_waiver=waiver)
            self.assertEqual(rows, before, f"{tid} {key} 拒绝后改了行")

    def test_unmirrored_needs_explicit_waiver_recorded(self):
        rows = self.rows()
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta(rows, "bai1", 1497, "rewired_to",
                                    "2649", reason=self.REASON, t=T)
        r, old, new, waived = team.apply_correct_meta(
            rows, "bai1", 1497, "rewired_to", "2649",
            reason=self.REASON, t=T,
            unmirrored_waiver="2649 为裁定口径行，互指缺失已在帖中说明")
        self.assertTrue(waived)
        meta = teamlib.parse_meta(r["meta"])
        self.assertIn("互指缺失", meta["corrected_unmirrored"])
        self.assertEqual(r["blocked_by"], [2649, 2651, 2761])

    def test_cycle_rejected(self):
        rows = self.rows()
        # 2761 superseded_by 指回 2650：2650->2761->2650 成环
        rows[2]["meta"] = teamlib.fmt_meta(
            {"supersedes": "2650", "superseded_by": "2650"})
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta(rows, "bai1", 2650,
                                    "superseded_by", "2761",
                                    reason=self.REASON, t=T)
        # rewired 链成环：2761 rewired_to=1497，1497 改指 2761 成环
        rows = self.rows()
        rows[2]["meta"] = teamlib.fmt_meta(
            {"supersedes": "2650", "rewired_from": "2650",
             "rewired_to": "1497"})
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta(rows, "bai1", 1497, "rewired_to",
                                    "2761", reason=self.REASON, t=T)

    def test_cmd_correct_meta_cas_conflict_rereads(self):
        # CAS 冲突整笔重读重算走真 transact 路径（只 mock 读路/写路
        # 边界）：首轮写 409 后重读新快照重算，不拿旧快照结果覆盖。
        orig = (team.begin, team.read_state, team.STORE)
        team.begin = lambda me, write_stamp=False: T
        try:
            # 场景一：重读时 2650 已被他人订正到 2761，重算命中
            # no-op 硬拒，不覆盖写
            calls = {"read": 0, "put": 0}

            def read_state_1():
                calls["read"] += 1
                rows = self.rows()
                if calls["read"] > 1:
                    rows[0]["meta"] = teamlib.fmt_meta(
                        {"superseded_by": "2761"})
                return rows, {}, {"board/2650.tsv": "sha"}, {}

            def cas_409(path, content, message, expect):
                calls["put"] += 1
                return False, 409, "conflict"

            team.read_state, team.STORE = read_state_1, _store_of(cas_409)
            with mock.patch("time.sleep", lambda _s: None):
                with self.assertRaises(team.BusinessError):
                    team.cmd_correct_meta(
                        "bai1", 2650, "superseded_by", "2761",
                        reason=self.REASON)
            self.assertEqual(calls, {"read": 2, "put": 1})
            # 场景二：重读后仍为旧值但 sha 已变，以新 sha 重写成功
            calls = {"read": 0, "put": []}

            def read_state_2():
                calls["read"] += 1
                sha = "sha-old" if calls["read"] == 1 else "sha-new"
                return self.rows(), {}, {"board/2650.tsv": sha}, {}

            def cas_once_409(path, content, message, expect):
                calls["put"].append((path, expect))
                if len(calls["put"]) == 1:
                    return False, 409, "conflict"
                return True, 200, ""

            team.read_state, team.STORE = read_state_2, _store_of(cas_once_409)
            with mock.patch("time.sleep", lambda _s: None):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = team.cmd_correct_meta(
                        "bai1", 2650, "superseded_by", "2761",
                        reason=self.REASON)
            self.assertEqual(rc, 0)
            self.assertEqual(calls["read"], 2)
            self.assertEqual(calls["put"],
                             [("board/2650.tsv", "sha-old"),
                              ("board/2650.tsv", "sha-new")])
        finally:
            team.begin, team.read_state, team.STORE = orig

    def test_existing_cycle_can_be_broken_and_reorder_noop(self):
        # 存量 2650<->2760 已成环（两侧镜像齐）：订正一侧破环须放行，
        # 无关 rewired 订正不被既有环误挡；列表重排属 no-op 硬拒
        rows = self.rows()
        rows[0]["meta"] = teamlib.fmt_meta(
            {"superseded_by": "2760", "supersedes": "2760"})
        rows[3]["meta"] = teamlib.fmt_meta(
            {"superseded_by": "2650", "supersedes": "2650"})
        r, old, new, waived = team.apply_correct_meta(
            rows, "bai1", 2650, "superseded_by", "2761",
            reason=self.REASON, t=T)
        self.assertEqual((old, new), ("2760", "2761"))
        rows = self.rows()
        rows[0]["meta"] = teamlib.fmt_meta(
            {"superseded_by": "2760", "supersedes": "2760"})
        rows[3]["meta"] = teamlib.fmt_meta(
            {"superseded_by": "2650", "supersedes": "2650"})
        team.apply_correct_meta(rows, "bai1", 1497, "rewired_to",
                                "2761", reason=self.REASON, t=T)
        rows = self.rows()
        rows[2]["meta"] = teamlib.fmt_meta({"supersedes": "2650,2760"})
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta(rows, "bai1", 2761, "supersedes",
                                    "2760,2650", reason=self.REASON, t=T)
        # supersedes 侧造环：2761 supersedes 含 2650 且 2761 已被
        # 2650 取代（2761 superseded_by=2650）时再声明取代 2650 成环
        rows = self.rows()
        rows[2]["meta"] = teamlib.fmt_meta(
            {"supersedes": "2760", "superseded_by": "2650"})
        rows[0]["meta"] = teamlib.fmt_meta({"superseded_by": "2761"})
        with self.assertRaises(team.BusinessError):
            team.apply_correct_meta(rows, "bai1", 2761, "supersedes",
                                    "2650", reason=self.REASON, t=T)

    def test_archived_target_rejected_explicitly(self):
        rows = self.rows()
        with self.assertRaises(team.BusinessError) as cm:
            team.apply_correct_meta(
                rows, "bai1", 2650, "superseded_by", "9999",
                reason=self.REASON, t=T, archived_ids={9999})
        self.assertIn("已归档", str(cm.exception))


class ReviewDedupAdd2299Test(unittest.TestCase):
    """板行 2299：team add 写时拒重——同 ref 已有未 done 一审行
    （含文员自动行、任一 owner、ref 异写法）时手工一审行不新建；
    复审标题、done 旧行、跨仓同号不拦。"""

    def _add(self, rows, title, ref, **kw):
        kw.setdefault("kind", "review")
        orig = (team.begin, team.transact_rows)
        team.begin = lambda me, write_stamp=False: T

        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        team.transact_rows = fake_transact
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return team.cmd_add("bai2", "pool", title, ref, [], **kw)
        finally:
            team.begin, team.transact_rows = orig

    def _retype(self, rows, tid, kind):
        orig = (team.begin, team.transact_rows)
        team.begin = lambda me, write_stamp=False: T

        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        team.transact_rows = fake_transact
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return team.cmd_retype("bai2", tid, kind)
        finally:
            team.begin, team.transact_rows = orig

    def test_manual_review_blocked_by_clerk_auto_row(self):
        rows = [mkrow(id=2294, owner="pool", ref="trpg#372",
                      kind="review", src="xrepo-pr-muse-trpg-372",
                      title="[审] muse-trpg PR #372")]
        with self.assertRaises(team.BusinessError) as cm:
            self._add(rows, "[审] muse-trpg PR #372 M1 开局会"
                      "（带依赖门）", "muse-trpg#372")
        self.assertIn("#2294", str(cm.exception))
        self.assertEqual(len(rows), 1)  # 拒绝未落行

    def test_rereview_done_and_cross_repo_not_blocked(self):
        rows = [mkrow(id=2294, owner="bai6", state="done",
                      ref="trpg#372", kind="review",
                      src="xrepo-pr-muse-trpg-372",
                      title="[审] muse-trpg PR #372"),
                mkrow(id=2301, owner="pool", ref="ops#372",
                      kind="review", src="xrepo-pr-muse-ops-372",
                      title="[审] muse-ops PR #372")]
        # done 旧行不挡新一审；ops#372 跨仓同号不误伤
        self.assertEqual(self._add(
            rows, "[审] muse-trpg PR #372 再审", "trpg#372"), 0)
        # 复审标题与活一审行并存合法
        self.assertEqual(self._add(
            rows, "[复审] muse-trpg PR #372 返工新头",
            "trpg#372"), 0)
        self.assertEqual(len(rows), 4)

    def test_kind_empty_review_title_blocked(self):
        # 板行 2318 返工①：kind 为空的 [审] 手工行同样是一审行，
        # 漏带 --kind 不许绕过写时拒重（bai2 实测复现形态）。
        rows = [mkrow(id=2294, owner="pool", ref="trpg#372",
                      kind="review", src="xrepo-pr-muse-trpg-372",
                      title="[审] muse-trpg PR #372")]
        with self.assertRaises(team.BusinessError) as cm:
            self._add(rows, "[审] muse-trpg PR #372 手工第二张",
                      "trpg#372", kind="")
        self.assertIn("#2294", str(cm.exception))
        self.assertEqual(len(rows), 1)  # 拒绝未落行

    def test_mid_title_non_first_mark_not_escape(self):
        # 板行 2318 返工②：非一审标记只认标题前缀，中段提及
        # [复审]/[返工] 仍按一审去重（候选与存量行两向同判）。
        self.assertTrue(teamlib.is_first_review_row(
            {"kind": "review", "src": "",
             "title": "[审] muse-trpg PR #372 返工后[复审]指回原审查人"}))
        self.assertFalse(teamlib.is_first_review_row(
            {"kind": "review", "src": "",
             "title": "[复审] muse-trpg PR #372 返工新头"}))
        rows = [mkrow(id=2294, owner="pool", ref="trpg#372",
                      kind="review", src="xrepo-pr-muse-trpg-372",
                      title="[审] muse-trpg PR #372")]
        with self.assertRaises(team.BusinessError):
            self._add(rows, "[审] muse-trpg PR #372 返工后[复审]指回",
                      "trpg#372")
        self.assertEqual(len(rows), 1)
        # 存量行标题中段带标记同样挡新建（不从存量侧逃逸）
        rows = [mkrow(id=2295, owner="bai2", ref="trpg#372",
                      kind="review", src="",
                      title="[审] muse-trpg PR #372 带[返工]说明")]
        with self.assertRaises(team.BusinessError) as cm:
            self._add(rows, "[审] muse-trpg PR #372 第二张", "trpg#372")
        self.assertIn("#2295", str(cm.exception))
        self.assertEqual(len(rows), 1)

    def test_add_second_review_mark_warning(self):
        # 板行 3117：add kind=review 标题含第二审语义但首标记未
        # 被识别时当场提示（不拒绝落行）；[复审] 前缀行不提示。
        rows = []
        orig = (team.begin, team.transact_rows)
        team.begin = lambda me, write_stamp=False: T

        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        team.transact_rows = fake_transact
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = team.cmd_add(
                    "bai2", "pool", "[审] muse-pings PR #140 需二审"
                    "不同人合入", "pings#140", [], kind="review")
            self.assertEqual(rc, 0)
            self.assertIn("二审标记未识别", buf.getvalue())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = team.cmd_add(
                    "bai2", "pool", "[复审] muse-pings PR #140 池两审"
                    "第二审", "pings#140", [], kind="review")
            self.assertEqual(rc, 0)
            self.assertNotIn("二审标记未识别", buf.getvalue())
        finally:
            team.begin, team.transact_rows = orig
        self.assertEqual(len(rows), 2)  # 提示不拦截落行

    def test_retype_to_review_guarded(self):
        # 板行 2318 返工③：retype 转 review 是同类写时入口，
        # 同 ref 已有活一审行时拒绝且不改 kind；复审前缀行与
        # 无冲突转 review 照常放行。
        rows = [mkrow(id=2294, owner="pool", ref="trpg#372",
                      kind="review", src="xrepo-pr-muse-trpg-372",
                      title="[审] muse-trpg PR #372"),
                mkrow(id=2310, owner="pool", ref="trpg#372",
                      kind="work", title="[审] muse-trpg PR #372 手工行"),
                mkrow(id=2311, owner="pool", ref="trpg#372",
                      kind="work",
                      title="[复审] muse-trpg PR #372 返工新头"),
                mkrow(id=2312, owner="pool", ref="trpg#999",
                      kind="work", title="[审] muse-trpg PR #999")]
        with self.assertRaises(team.BusinessError) as cm:
            self._retype(rows, 2310, "review")
        self.assertIn("#2294", str(cm.exception))
        self.assertEqual(rows[1]["kind"], "work")  # 拒绝未改行
        self.assertEqual(self._retype(rows, 2311, "review"), 0)
        self.assertEqual(rows[2]["kind"], "review")
        self.assertEqual(self._retype(rows, 2312, "review"), 0)
        self.assertEqual(rows[3]["kind"], "review")

    def test_add_review_ref_title_mismatch_refused(self):
        # 板行 3611：add kind=review ref 与标题 PR 号不一致落行前
        # 硬拒明示两处号码、不落行；一致照常落行；kind 空审查
        # 形态手工行同受守卫；retype 转 review 同口径拒且不改 kind。
        rows = []
        with self.assertRaises(team.BusinessError) as cm:
            self._add(rows, "[复核] by940528-sudo/muse-ops#517 "
                      "规范变更大件复核", "ops#515")
        self.assertIn("ops#515", str(cm.exception))
        self.assertIn("muse-ops#517", str(cm.exception))
        self.assertEqual(len(rows), 0)
        with self.assertRaises(team.BusinessError):
            self._add(rows, "[复核] ops#517 复核", "ops#515", kind="")
        self.assertEqual(len(rows), 0)
        self.assertEqual(self._add(
            rows, "[复核] by940528-sudo/muse-ops#517 复核",
            "ops#517"), 0)
        self.assertEqual(len(rows), 1)
        rows.append(mkrow(id=3612, owner="pool", ref="ops#515",
                          kind="work",
                          title="[复核] muse-ops#517 手工行"))
        with self.assertRaises(team.BusinessError) as cm:
            self._retype(rows, 3612, "review")
        self.assertIn("ops#515", str(cm.exception))
        self.assertEqual(rows[1]["kind"], "work")  # 拒绝未改行


class MergePoolPresentation3156Test(unittest.TestCase):
    def test_board_review_row_not_bypass_targeted(self):
        # 板行 3156：派生义务定向期外本人不可认领（不在 derived_pool），
        # 同 ref 存量审查板行不得单独呈现绕过定向期；去重按派生
        # 全量 ref 判。无派生义务的板行照常呈现。
        board_obs = [
            {"kind": "review", "board_ref": "ops#470",
             "target": {"type": "pr", "ref": "ops#470"},
             "created_at": 1.0, "evidence": "存量审查行"},
            {"kind": "work", "board_ref": "ops#471",
             "target": {"type": "board", "ref": "板行 9"},
             "created_at": 2.0, "evidence": "普通池行"}]
        merged = team.merge_pool_presentation(
            board_obs, [], {"by940528-sudo/muse-ops#470"})
        self.assertEqual([o["evidence"] for o in merged], ["普通池行"])


class AddTeachingNotice536Test(unittest.TestCase):
    """ops#536：team add 无条件打印通用教学提示（教人干而不是拦截，
    不做形态判定）；任意标题照常落行，提示与唤醒简报常驻行同源。"""

    def test_add_always_prints_teaching_line(self):
        import render
        orig = (team.begin, team.transact_rows)
        team.begin = lambda me, write_stamp=False: T
        try:
            for title in ("普通事项：各成员份额",
                          "把本机配置改成指定值并回帖",
                          "Phase 拆分续办"):
                rows = []
                def fake_transact(fn, msg, rows=rows):
                    result = fn(rows, {}, {})
                    return result[1], rows, {}
                team.transact_rows = fake_transact
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = team.cmd_add("bai1", "pool", title, "ops#536", [])
                self.assertEqual(rc, 0)
                self.assertEqual(len(rows), 1)  # 不拦截、照常落行
                self.assertIn(render.TEACHING_LINE, out.getvalue())
        finally:
            team.begin, team.transact_rows = orig


class AddEvidenceAnchor4688Test(unittest.TestCase):
    """ops#667 板行 4688：team add 机械落 meta created_at；
    --evidence-anchor 落 ref_anchor=evidence 并打印证据锚说明；
    work/review 带 ref 未带标记时打印两锚区分教学提示不拦截。"""

    def test_add_created_at_and_evidence_anchor_marker(self):
        orig = (team.begin, team.transact_rows)
        rows = []
        team.begin = lambda me, write_stamp=False: T
        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}
        team.transact_rows = fake_transact
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                team.cmd_add("bai12", "pool", "follow-up 机制修",
                             "pings#257", [], kind="work",
                             evidence_anchor=True)
            meta = teamlib.parse_meta(rows[-1]["meta"])
            self.assertEqual(meta.get("created_at"), str(T))
            self.assertEqual(meta.get("ref_anchor"), "evidence")
            self.assertIn("evidence-anchor", out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                team.cmd_add("bai12", "pool", "普通交付活",
                             "pings#300", [], kind="work")
            meta = teamlib.parse_meta(rows[-1]["meta"])
            self.assertEqual(meta.get("created_at"), str(T))
            self.assertNotIn("ref_anchor", meta)
            self.assertIn("--evidence-anchor", out.getvalue())
            self.assertIn("--evidence-anchor",
                          team.COMMANDS["add"].usage)
            self.assertIn("--evidence-anchor",
                          team.COMMANDS["add"].bool_flags)
        finally:
            team.begin, team.transact_rows = orig


class CliGuard3848Test(unittest.TestCase):
    """板行 3848：全子命令 --help/-h 只打印用法零副作用、未知
    flag/缺值拒收。实证 add --help 曾把 --help 当标题落垃圾行
    3845。值位 --help/--as 是值不触发；-- 分隔后标题照常。"""

    def guard(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc, args, globals_ = team.COMMANDS.cli_guard(argv)
        return rc, args, globals_, out.getvalue(), err.getvalue()

    def test_help_every_command_zero_side_effect(self):
        for cmd in team.COMMANDS.names():
            if cmd.startswith("_"):
                continue
            for flag in ("--help", "-h"):
                rc, args, _g, out, _e = self.guard(
                    [cmd, flag, "--as", "bai10"])
                self.assertEqual(rc, 0, (cmd, flag))
                self.assertIn("usage: team " + cmd, out)
                self.assertEqual(args, [])

    def test_top_level_help(self):
        for argv in (["--help"], ["-h"], ["help"],
                     ["--as", "bai10", "--help"]):
            rc, _a, _g, out, _e = self.guard(argv)
            self.assertEqual(rc, 0, argv)
            self.assertIn("team —", out)
        rc, _a, _g, out, _e = self.guard(["help", "add"])
        self.assertEqual(rc, 0)
        self.assertIn("usage: team add", out)

    def test_unknown_flag_refused_every_command(self):
        for cmd in team.COMMANDS.names():
            rc, _a, _g, _o, err = self.guard(
                [cmd, "--bogus-flag", "--as", "bai10"])
            self.assertEqual(rc, 2, cmd)
            self.assertIn("未知 flag", err)

    def test_missing_value_and_bool_with_value_refused(self):
        rc, _a, _g, _o, err = self.guard(["add", "--owner"])
        self.assertEqual(rc, 2)
        self.assertIn("缺值", err)
        rc, _a, _g, _o, err = self.guard(
            ["claim", "1", "--takeover=yes", "--as", "bai10"])
        self.assertEqual(rc, 2)
        self.assertIn("不带值", err)

    def test_value_position_help_and_as_are_values(self):
        rc, args, globals_, _o, _e = self.guard(
            ["note", "7", "--next", "--help", "--as", "bai10"])
        self.assertIsNone(rc)
        self.assertEqual(args, ["note", "7", "--next", "--help"])
        self.assertEqual(globals_["as"], "bai10")
        rc, args, globals_, _o, _e = self.guard(
            ["add", "--ref", "ops#379", "--design", "--as",
             "标题", "--as", "bai10"])
        self.assertIsNone(rc)
        self.assertIn("--as", args)  # design 的值原样保留
        self.assertEqual(globals_["as"], "bai10")

    def test_equals_form_expanded_and_dashdash_escape(self):
        rc, args, globals_, _o, _e = self.guard(
            ["add", "--owner=bai1", "--", "--help",
             "--as", "bai10"])
        # -- 后全部是位置参数（含 --as 字面），不抽全局
        self.assertIsNone(rc)
        self.assertEqual(args, ["add", "--owner", "bai1",
                                "--help", "--as", "bai10"])
        self.assertEqual(globals_, {})

    def test_normal_forms_unchanged(self):
        rc, args, globals_, _o, _e = self.guard(
            ["claim", "pings#199", "--as", "bai3"])
        self.assertIsNone(rc)
        self.assertEqual(args, ["claim", "pings#199"])
        self.assertEqual(globals_["as"], "bai3")
        rc, args, _g, _o, _e = self.guard(["show", "3848", "--json"])
        self.assertIsNone(rc)
        self.assertEqual(args, ["show", "3848", "--json"])


    # ---- ops#564 板行 4078：解析器与登记表一致性机械检查 ----
    # 背景：add 解析器已支持 --hold（板行 3834），但 _COMMAND_FLAGS
    # 漏登记，_cli_guard 在解析器之前拒收，落行即暂停入口不可用。
    # 本检查用 ast 抽 bai0() 各 `cmd == "X"` 分支里解析器实际接受
    # 的 flag 集合（含值/bool 分类），与 _COMMAND_FLAGS 逐命令逐项
    # 对齐：任一侧新增未同步（解析器加 flag 忘登记、登记表加 flag
    # 解析器不认、值/bool 分类漂移、新子命令只加一侧）即红。
    # 认得的解析形态（新形态出现时检查响亮失败，逼人先更新本
    # 检查器再落码，不许静默漏检）：
    #   rest[i] == "--x" 分支体内 i += 2 -> 值 flag；i += 1 -> bool
    #   a in ("--x", "--y") 元组成员：同上按分支体 i 步进分类；
    #     分支体直接 return 拒收（如 add/gate 的 --not-before 已
    #     删除显式拒绝）-> 值 flag（登记为值 flag 使 guard 吞掉其
    #     值、把拒收明示留给解析器，而不是把值当标题/位置参数）
    #   vals = {"--x": ...} 字典键 -> 值 flag（note/gate/correct-meta）；
    #     vals["--x"] 下标取键是附属形态，须另有字典键的值证据
    #   "--x" in args 成员探针 -> bool；args.index("--x") 取值
    #     -> 值 flag（args.index 取值形态）
    #   值证据优先于 bool 证据：merge 的 --exempt/--basis 缺值
    #     回退分支 i += 1、内层 a == "--exempt" 分派无步进，都是
    #     值 flag 的附属形态，不算分类冲突；但只有附属形态、没有
    #     值证据的 flag 判无法分类。分支内出现任何未被上述形态
    #     消费的 flag 字面量同样判无法分类。

    @staticmethod
    def _registry_flags():
        return {c: (team.COMMANDS[c].value_flags,
                    team.COMMANDS[c].bool_flags)
                for c in team.COMMANDS.names()}

    @staticmethod
    def _parser_flags():
        """返回 ({cmd: (值flag集, boolflag集)}, [无法分类说明])。"""
        flag_re = re.compile(r"^--[a-z][a-z0-9-]*$")

        def is_flag(node):
            return (isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and bool(flag_re.match(node.value)))

        with open(os.path.join(ROOT, "team"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        # 注册表化后解析器住各命令 mutator（_run_*），命令名与
        # mutator 的对应只认注册表声明，不按命名猜。
        funcs = {n.name: n for n in tree.body
                 if isinstance(n, ast.FunctionDef)}
        branches = {}
        for cmd in team.COMMANDS.names():
            mut = team.COMMANDS[cmd].mutator.__name__
            branches[cmd] = funcs[mut].body
        parent = {}
        for body in branches.values():
            for stmt in body:
                for node in ast.walk(stmt):
                    for child in ast.iter_child_nodes(node):
                        parent[child] = node

        def enclosing_if(node):
            cur = node
            while cur in parent:
                cur = parent[cur]
                if isinstance(cur, ast.If) and any(
                        node is x for x in ast.walk(cur.test)):
                    return cur
            return None

        def body_steps(if_node):
            steps = set()
            for stmt in if_node.body:
                for n in ast.walk(stmt):
                    if (isinstance(n, ast.AugAssign)
                            and isinstance(n.op, ast.Add)
                            and isinstance(n.value, ast.Constant)
                            and isinstance(n.value.value, int)):
                        steps.add(n.value.value)
            return steps

        def body_returns(if_node):
            return any(isinstance(n, ast.Return)
                       for stmt in if_node.body for n in ast.walk(stmt))

        result, problems = {}, []
        for cmd, body in branches.items():
            evidence = {}   # flag -> {"value"/"bool"/"aux"}
            consumed = set()  # 已被认得形态消费的 Constant 节点 id

            def note(flag, kind):
                evidence.setdefault(flag, set()).add(kind)

            for stmt in body:
                for node in ast.walk(stmt):
                    if isinstance(node, ast.Dict):
                        for key in node.keys:
                            if is_flag(key):
                                note(key.value, "value")
                                consumed.add(id(key))
                    if (isinstance(node, ast.Subscript)
                            and isinstance(node.value, ast.Name)
                            and node.value.id == "vals"
                            and is_flag(node.slice)):
                        note(node.slice.value, "aux")
                        consumed.add(id(node.slice))
                    if (isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Attribute)
                            and node.func.attr == "index" and node.args
                            and is_flag(node.args[0])):
                        note(node.args[0].value, "value")
                        consumed.add(id(node.args[0]))
                    if (isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Attribute)
                            and node.func.attr == "parse_value_opts"
                            and isinstance(node.func.value, ast.Name)
                            and node.func.value.id == "cli"):
                        # cli.parse_value_opts 严格解析单点：defaults
                        # dict 键为值 flag（上方 Dict 形态已认），
                        # bool_flags 元组为 bool flag。
                        for kw in node.keywords:
                            if kw.arg == "bool_flags" and isinstance(
                                    kw.value, (ast.Tuple, ast.List)):
                                for elt in kw.value.elts:
                                    if is_flag(elt):
                                        note(elt.value, "bool")
                                        consumed.add(id(elt))
                    if not (isinstance(node, ast.Compare)
                            and len(node.ops) == 1):
                        continue
                    op, left, right = (node.ops[0], node.left,
                                       node.comparators[0])
                    if isinstance(op, ast.Eq) and (is_flag(left)
                                                   or is_flag(right)):
                        const = left if is_flag(left) else right
                        consumed.add(id(const))
                        enc = enclosing_if(node)
                        steps = body_steps(enc) if enc else set()
                        if 2 in steps:
                            note(const.value, "value")
                        elif 1 in steps:
                            note(const.value, "bool")
                        else:
                            # 无步进的等值分派（如 merge 内层
                            # a == "--exempt"）：附属形态，须另有
                            # 值/bool 证据才算分类成立。
                            note(const.value, "aux")
                    elif isinstance(op, ast.In) and is_flag(left) \
                            and isinstance(right, ast.Name):
                        consumed.add(id(left))
                        note(left.value, "bool")
                    elif isinstance(op, ast.In) and isinstance(
                            right, (ast.Tuple, ast.List, ast.Set)) and any(
                            is_flag(e) for e in right.elts):
                        enc = enclosing_if(node)
                        steps = body_steps(enc) if enc else set()
                        for elt in right.elts:
                            if not is_flag(elt):
                                problems.append(
                                    f"{cmd}: 元组成员混入非 flag 字面量"
                                    f"（team:{elt.lineno}），检查器不认")
                                continue
                            consumed.add(id(elt))
                            if 2 in steps:
                                note(elt.value, "value")
                            elif enc is not None and body_returns(enc):
                                note(elt.value, "value")  # 显式拒绝形态
                            elif 1 in steps:
                                note(elt.value, "bool")
                            else:
                                note(elt.value, "aux")
            for stmt in body:
                for node in ast.walk(stmt):
                    if is_flag(node) and id(node) not in consumed:
                        problems.append(
                            f"{cmd}: flag 字面量 {node.value} 出现在"
                            f"检查器不认的解析形态（team:{node.lineno}），"
                            "先更新 CliGuard3848Test._parser_flags 再落码")
            values, bools = set(), set()
            for flag, kinds in evidence.items():
                if "value" in kinds:
                    values.add(flag)
                elif "bool" in kinds:
                    bools.add(flag)
                else:
                    problems.append(
                        f"{cmd}: flag {flag} 只有附属形态、无值/bool "
                        "证据，无法分类，先更新检查器")
            result[cmd] = (values, bools)
        return result, problems

    @staticmethod
    def _flag_mismatches(parser, registry):
        """解析器 flag 集与登记表逐项比对，返回不一致说明列表。"""
        out = []
        for cmd in sorted(set(parser) | set(registry)):
            if cmd not in parser:
                out.append(f"{cmd}: 登记表有、无此子命令 mutator")
                continue
            if cmd not in registry:
                out.append(f"{cmd}: 有此子命令 mutator、登记表无")
                continue
            p_val, p_bool = parser[cmd]
            r_val, r_bool = (set(registry[cmd][0]),
                             set(registry[cmd][1]))
            for flag in sorted(p_val - r_val):
                out.append(f"{cmd}: 解析器认值 flag {flag}、登记表未登记"
                           "（guard 会拒收，ops#564 同类）")
            for flag in sorted(r_val - p_val):
                out.append(f"{cmd}: 登记表登记值 flag {flag}、"
                           "解析器不认（guard 放行后被静默吞）")
            for flag in sorted(p_bool - r_bool):
                out.append(f"{cmd}: 解析器认 bool flag {flag}、登记表未登记")
            for flag in sorted(r_bool - p_bool):
                out.append(f"{cmd}: 登记表登记 bool flag {flag}、"
                           "解析器不认")
        return out

    def test_parser_flags_match_registry(self):
        parser, problems = self._parser_flags()
        self.assertEqual(problems, [])
        self.assertEqual(
            self._flag_mismatches(parser, self._registry_flags()), [])
        # usage 覆盖：非内部子命令都要有 usage 行，usage 不许有
        # 登记表外命令（--help 打印面与 guard 拒收面同口径）。
        self.assertEqual(
            set(team.COMMANDS.public_names()),
            {c for c in team.COMMANDS.names()
             if team.COMMANDS[c].usage})

    def test_flag_mismatch_detector_catches_drift(self):
        # 检查器自检：故意删登记一项 / 解析器多一项都必须报出，
        # 防检查器本身写空转（ops#564 验收的删登记变红同口径）。
        parser, problems = self._parser_flags()
        self.assertEqual(problems, [])
        registry = self._registry_flags()
        registry["add"] = (tuple(f for f in registry["add"][0]
                                 if f != "--hold"), registry["add"][1])
        mismatches = self._flag_mismatches(parser, registry)
        self.assertTrue(any("--hold" in m for m in mismatches),
                        mismatches)
        parser2 = dict(parser)
        parser2["add"] = (parser["add"][0] | {"--bogus-new"},
                          parser["add"][1])
        mismatches = self._flag_mismatches(parser2, self._registry_flags())
        self.assertTrue(any("--bogus-new" in m for m in mismatches),
                        mismatches)

    def test_add_hold_guard_and_usage(self):
        # ops#564：add --hold 恢复可用——guard 放行、参数原样保留
        # 给解析器，usage 行带 --hold；缺值仍拒收。
        rc, args, globals_, _o, _e = self.guard(
            ["add", "触发=夜间窗到后复核", "--hold",
             "夜间窗未到，bai1 恢复", "--ref", "ops#564",
             "--as", "bai2"])
        self.assertIsNone(rc)
        self.assertEqual(args, ["add", "触发=夜间窗到后复核", "--hold",
                                "夜间窗未到，bai1 恢复",
                                "--ref", "ops#564"])
        self.assertEqual(globals_["as"], "bai2")
        self.assertIn("--hold", team.COMMANDS["add"].usage)
        rc, _a, _g, _o, err = self.guard(["add", "标题", "--hold"])
        self.assertEqual(rc, 2)
        self.assertIn("缺值", err)

    def test_add_hold_lands_meta_and_suspended(self):
        # ops#564 验收（夹具，不落真板）：cmd_add 带 hold（含恢复
        # 责任人代号）落行成功、meta hold/hold_by 在位、行呈挂起
        # （teamlib.is_held + fmt_row 的 hold 暂停呈现）；hold 不含
        # 代号当场拒、未落行。
        orig = (team.begin, team.transact_rows)
        team.begin = lambda me, write_stamp=False: T
        try:
            rows = []

            def fake_transact(fn, msg):
                result = fn(rows, {}, {})
                return result[1], rows, {}

            team.transact_rows = fake_transact
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_add(
                    "bai2", "pool", "触发=夜间窗到后复核", "ops#564", [],
                    hold="夜间窗未到，bai1 恢复")
            self.assertEqual(rc, 0)
            self.assertEqual(len(rows), 1)
            meta = teamlib.parse_meta(rows[0]["meta"])
            self.assertEqual(meta.get("hold"), "夜间窗未到，bai1 恢复")
            self.assertEqual(meta.get("hold_by"), "bai2")
            # ops#709：add --hold 同写 hold_at=创建时刻（与
            # team command hold 同口径），新建 hold 行不因
            # hold_at 缺失被 held_only 立即触发检查
            self.assertEqual(meta.get("hold_at"), str(T))
            self.assertEqual(meta.get("created_at"), str(T))
            self.assertTrue(teamlib.is_held(rows[0]))
            self.assertIn("hold 暂停", team.fmt_row(rows[0]))
            with self.assertRaises(team.BusinessError):
                team.cmd_add("bai2", "pool", "普通标题", "ops#564", [],
                             hold="等夜间窗")
            self.assertEqual(len(rows), 1)  # 拒收未落行
        finally:
            team.begin, team.transact_rows = orig


class ClaimRefBoardFallback3848Test(unittest.TestCase):
    """板行 3848 呈现/认领同口径：next 呈现新鲜 pool 板行、
    派生义务因 world 快照滞后缺席时，claim <ref> 回退认领
    同 ref 板行（实证 pings#199 二审）；他人在办明示行号。"""

    def run_claim(self, me, rows):
        orig = (team.begin, team.cmd_claim)
        calls = []

        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["rows_at_begin"] = rows
            return T

        team.begin = fake_begin
        team.cmd_claim = lambda m, tid, close_broadcast=False: (
            calls.append((m, tid, close_broadcast)) or 0)
        import doorbell
        orig_world = inbox.world_inbox_full
        inbox.world_inbox_full = (
            lambda root, m, t: {"pool": [], "mine": [],
                                "suspended": []})
        try:
            rc = team.cmd_claim_ref(me, "pings#199")
        finally:
            inbox.world_inbox_full = orig_world
            team.begin, team.cmd_claim = orig
        return rc, calls

    def test_pool_second_review_row_claimable_by_ref(self):
        row = mkrow(id=3846, owner="pool", ref="pings#199",
                    title="[复审] pings#199 二审", kind="review",
                    meta="excluded=bai4,bai1")
        rc, calls = self.run_claim("bai3", [row])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [("bai3", 3846, False)])

    def test_own_row_preferred_and_blocked_deprioritized(self):
        rows = [mkrow(id=10, owner="pool", ref="pings#199"),
                mkrow(id=11, owner="bai3", ref="pings#199",
                      blocked_by=[9]),
                mkrow(id=12, owner="bai3", ref="pings#199")]
        rc, calls = self.run_claim("bai3", rows)
        self.assertEqual(calls, [("bai3", 12, False)])

    def test_other_owner_contention_names_row(self):
        row = mkrow(id=3846, owner="bai5", state="doing",
                    ref="pings#199", kind="review")
        with self.assertRaises(team.ContentionError) as cm:
            self.run_claim("bai3", [row])
        self.assertIn("3846", str(cm.exception))
        self.assertIn("bai5", str(cm.exception))

    def test_no_row_no_obligation_still_refused(self):
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim("bai3", [])
        self.assertIn("无可认领派生义务", str(cm.exception))


class BatchMutex4187Test(unittest.TestCase):
    """by940528-sudo/muse-ops#580 板行 4187：批次互斥领行。
    台账用内存假 transport（CAS 语义同 Contents API：sha 不符
    409、新建撞已有文件 422），begin/commit 同 ClaimGateTest
    夹具；rows_at_begin 与 commit 快照同一批行对象。"""

    def setUp(self):
        self.ledgers = {}  # path -> (content, sha)
        self.ledger_reads = []
        orig = (team.begin, team.transact_rows, team.print_task_brief,
                team.fetch_ref_status, team.read_state,
                team.transport.call, team.transport.put_contents)
        self._orig = orig
        team.print_task_brief = lambda *a, **k: None
        team.fetch_ref_status = lambda ref: None
        team.transport.call = self._fake_call
        team.transport.put_contents = self._fake_put

    def tearDown(self):
        (team.begin, team.transact_rows, team.print_task_brief,
         team.fetch_ref_status, team.read_state,
         team.transport.call, team.transport.put_contents) = self._orig
        team.BEGIN_INFO.pop("rows_at_begin", None)

    def _fake_call(self, method, repo, path, body=None, ref=None,
                   timeout=60):
        import base64
        self.assertEqual((method, ref), ("GET", "stamps"))
        self.ledger_reads.append(path)
        if path not in self.ledgers:
            return 404, {"message": "Not Found"}
        content, sha = self.ledgers[path]
        return 200, {"content": base64.b64encode(
            content.encode()).decode(), "sha": sha}

    def _fake_put(self, repo, path, content, message, sha=None,
                  branch=None):
        self.assertEqual(branch, "stamps")
        cur = self.ledgers.get(path)
        if cur is None and sha:
            return 409, {"message": "conflict"}
        if cur is not None and sha != cur[1]:
            return 409, {"message": "conflict"}
        new_sha = f"sha{len(self.ledgers.get(path, ('', ''))[0])}" \
            f"-{abs(hash(content)) % 10**8}"
        self.ledgers[path] = (content, new_sha)
        return 200, {}

    def run_claim(self, rows, me, tid, report=None):
        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = report or dict(
                QuotaGateTest.UNDER)
            team.BEGIN_INFO["rows_at_begin"] = rows
            return T

        def fake_transact(fn, message):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        team.begin, team.transact_rows = fake_begin, fake_transact
        team.read_state = lambda: (rows, {}, {}, {})
        with contextlib.redirect_stdout(io.StringIO()):
            return team.cmd_claim(me, tid)

    def batch_row(self, rid, batch="audit-20261218", **kw):
        kw.setdefault("owner", "pool")
        kw.setdefault("meta", teamlib.fmt_meta({"batch": batch}))
        return mkrow(id=rid, **kw)

    def ledger_entries(self, batch="audit-20261218"):
        path = teamlib.batch_ledger_path(batch)
        if path not in self.ledgers:
            return []
        entries, bad = teamlib.parse_batch_ledger(
            self.ledgers[path][0])
        self.assertEqual(bad, [])
        return entries

    def test_same_batch_second_claim_refused_even_after_done(self):
        # 验收：A 领第 1 行后领第 2 行被拒；做完第 1 行仍被拒；
        # B 领第 2 行正常
        rows = [self.batch_row(1), self.batch_row(2)]
        self.assertEqual(self.run_claim(rows, "bai2", 1), 0)
        self.assertEqual(self.ledger_entries(), [("bai2", 1, T)])
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim(rows, "bai2", 2)
        self.assertIn("批次互斥", str(cm.exception))
        self.assertIn("已接本批第 1 行", str(cm.exception))
        self.assertEqual((rows[1]["owner"], rows[1]["state"]),
                         ("pool", "ready"))
        rows[0]["state"] = "done"  # 做完不注销台账
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim(rows, "bai2", 2)
        self.assertIn("已接本批第 1 行", str(cm.exception))
        self.assertEqual(self.run_claim(rows, "bai3", 2), 0)
        self.assertEqual((rows[1]["owner"], rows[1]["state"]),
                         ("bai3", "doing"))
        self.assertEqual(self.ledger_entries(),
                         [("bai2", 1, T), ("bai3", 2, T)])

    def test_cross_batch_unaffected(self):
        rows = [self.batch_row(1, batch="batch-a"),
                self.batch_row(2, batch="batch-b")]
        self.assertEqual(self.run_claim(rows, "bai2", 1), 0)
        self.assertEqual(self.run_claim(rows, "bai2", 2), 0)
        self.assertEqual(self.ledger_entries("batch-a"),
                         [("bai2", 1, T)])
        self.assertEqual(self.ledger_entries("batch-b"),
                         [("bai2", 2, T)])

    def test_unmarked_row_never_reads_ledger(self):
        # 无标记行零检查零成本：不读任何批次台账
        rows = [mkrow(id=1, owner="pool")]
        self.assertEqual(self.run_claim(rows, "bai2", 1), 0)
        self.assertEqual(self.ledger_reads, [])
        self.assertEqual(self.ledgers, {})

    def test_failed_claim_releases_reservation(self):
        # 额度门拦下时预留释放，不烧批次名额；额度恢复可再领
        rows = [self.batch_row(1), self.batch_row(2)]
        with self.assertRaises(team.BusinessError):
            self.run_claim(rows, "bai2", 1,
                           report=dict(QuotaGateTest.OVER))
        self.assertEqual(self.ledger_entries(), [])
        self.assertEqual(self.run_claim(rows, "bai2", 2), 0)
        self.assertEqual(self.ledger_entries(), [("bai2", 2, T)])

    def test_resume_own_doing_not_blocked_and_backfills(self):
        # 本人 doing 续办不拦；台账缺条目时补记
        rows = [self.batch_row(1, owner="bai2", state="doing",
                               holder=team.my_holder("bai2"))]
        self.assertEqual(self.run_claim(rows, "bai2", 1), 0)
        self.assertEqual(self.ledger_entries(), [("bai2", 1, T)])
        # 重 claim 幂等：条目已在不重复记
        self.assertEqual(self.run_claim(rows, "bai2", 1), 0)
        self.assertEqual(self.ledger_entries(), [("bai2", 1, T)])

    def test_concurrent_same_member_race_loses_on_cas_reread(self):
        # 同人并发领同批两行：第二路预留 CAS 撞冲突后重读见本人
        # 条目硬拒（模拟：首读台账为空、写时已被另一路记账）
        path = teamlib.batch_ledger_path("audit-20261218")
        real_put = self._fake_put
        raced = []

        def racing_put(repo, p, content, message, sha=None,
                       branch=None):
            if not raced:
                raced.append(True)
                self.ledgers[path] = (
                    teamlib.fmt_batch_ledger(
                        "audit-20261218", [("bai2", 1, T)]),
                    "raced-sha")
            return real_put(repo, p, content, message, sha=sha,
                            branch=branch)

        team.transport.put_contents = racing_put
        rows = [self.batch_row(1), self.batch_row(2)]
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim(rows, "bai2", 2)
        self.assertIn("已接本批第 1 行", str(cm.exception))
        self.assertEqual((rows[1]["owner"], rows[1]["state"]),
                         ("pool", "ready"))

    def test_bad_ledger_fails_closed(self):
        path = teamlib.batch_ledger_path("audit-20261218")
        self.ledgers[path] = ("not-a-ledger-line\n", "sha-x")
        rows = [self.batch_row(1)]
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim(rows, "bai2", 1)
        self.assertIn("无法解析", str(cm.exception))
        self.assertEqual(rows[0]["owner"], "pool")

    def test_invalid_batch_marker_fails_closed(self):
        rows = [self.batch_row(1, batch="../evil")]
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim(rows, "bai2", 1)
        self.assertIn("非法批次号", str(cm.exception))
        self.assertEqual(self.ledgers, {})

    def test_cmd_add_batch_marker_and_guards(self):
        rows = []
        team.begin = lambda me, write_stamp=False: T

        def fake_transact(fn, msg):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        team.transact_rows = fake_transact
        with contextlib.redirect_stdout(io.StringIO()):
            team.cmd_add("bai9", "pool", "独立审计其一", "ops#580",
                         [], batch="audit-20261218")
            team.cmd_add("bai9", "pool", "普通行", "ops#580", [])
        self.assertEqual(teamlib.row_batch(rows[0]), "audit-20261218")
        self.assertEqual(teamlib.row_batch(rows[1]), "")
        with self.assertRaises(team.BusinessError):
            team.cmd_add("bai9", "pool", "坏批次号", "ops#580", [],
                         batch="a/b")
        with self.assertRaises(team.BusinessError):
            team.cmd_add("bai9", "pool", "广播带批次", "ops#580",
                         [], broadcast=True, batch="audit-20261218")
        self.assertEqual(len(rows), 2)  # 拒绝未落行

    def run_claim_ref(self, rows, me, ref="pings#178",
                      report=None):
        # claim <ref> 夹具（首审返工）：派生 review 义务在池，
        # begin/commit 同 run_claim，义务事实 mock 不碰网络
        ob = {"id": "ob-4187", "kind": "review",
              "subtype": "second-review", "pool": True,
              "target": {"type": "pr", "ref": ref},
              "excluded": ["bai9"], "suspended": False,
              "presentation": "expanded", "presented_to": []}

        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = report or dict(
                QuotaGateTest.UNDER)
            team.BEGIN_INFO["rows_at_begin"] = rows
            return T

        def fake_transact(fn, message):
            result = fn(rows, {}, {})
            return result[1], rows, {}

        orig = (team._claim_fresh_block,)
        team.begin, team.transact_rows = fake_begin, fake_transact
        team.read_state = lambda: (rows, {}, {}, {})
        team._claim_fresh_block = lambda *a, **k: None
        import doorbell
        orig_world = inbox.world_inbox_full
        inbox.world_inbox_full = (
            lambda root, m, t: {"pool": [ob], "suspended": []})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return team.cmd_claim_ref(me, ref)
        finally:
            inbox.world_inbox_full = orig_world
            (team._claim_fresh_block,) = orig

    def test_claim_ref_pool_batch_row_records_ledger(self):
        # 必改夹具 1：claim-ref 领带 batch pool 行记账；记账后
        # 按板行号领同批第二行被拒（第一单不记账的绕开堵死）
        rows = [self.batch_row(
            1, ref="pings#178", kind="review",
            title="[复核] pings#178 独立审计"),
            self.batch_row(2)]
        self.assertEqual(self.ledger_reads, [])
        self.assertEqual(self.run_claim_ref(rows, "bai2"), 0)
        self.assertEqual((rows[0]["owner"], rows[0]["state"],
                          rows[0]["gen"]), ("bai2", "doing", 2))
        self.assertEqual(self.ledger_entries(), [("bai2", 1, T)])
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim(rows, "bai2", 2)
        self.assertIn("已接本批第 1 行", str(cm.exception))

    def test_claim_ref_refused_when_batch_other_row_taken(self):
        # 必改夹具 2：已接本批他行经 ref 领被拒且行不变、
        # 台账不新增条目
        rows = [self.batch_row(1, owner="bai2", state="done"),
                self.batch_row(
                    2, ref="pings#178", kind="review",
                    title="[复核] pings#178 独立审计")]
        path = teamlib.batch_ledger_path("audit-20261218")
        self.ledgers[path] = (teamlib.fmt_batch_ledger(
            "audit-20261218", [("bai2", 1, T)]), "sha-seed")
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim_ref(rows, "bai2")
        self.assertIn("已接本批第 1 行", str(cm.exception))
        self.assertEqual((rows[1]["owner"], rows[1]["state"],
                          rows[1]["gen"]), ("pool", "ready", 1))
        self.assertEqual(self.ledger_entries(), [("bai2", 1, T)])

    def test_claim_ref_own_batch_row_same_criteria(self):
        # 必改夹具 3：本人 ready 行经 ref 领同判据记账；
        # 本人 doing 续办不拦；额度门拦下释放预留不烧名额
        rows = [self.batch_row(
            1, owner="bai2", ref="pings#178", kind="review",
            title="[复核] pings#178 独立审计")]
        self.assertEqual(self.run_claim_ref(rows, "bai2"), 0)
        self.assertEqual((rows[0]["owner"], rows[0]["state"]),
                         ("bai2", "doing"))
        self.assertEqual(self.ledger_entries(), [("bai2", 1, T)])
        # 本人 doing 经 ref 再领：续办不拦、条目不重复
        self.assertEqual(self.run_claim_ref(rows, "bai2"), 0)
        self.assertEqual(self.ledger_entries(), [("bai2", 1, T)])
        # 本人 ready 行额度门拦下：预留释放
        rows2 = [self.batch_row(
            3, owner="bai5", ref="pings#178", kind="review",
            title="[复核] pings#178 独立审计")]
        with self.assertRaises(team.BusinessError):
            self.run_claim_ref(rows2, "bai5",
                               report=dict(QuotaGateTest.OVER))
        self.assertEqual(self.ledger_entries(), [("bai2", 1, T)])
        self.assertEqual((rows2[0]["owner"], rows2[0]["state"]),
                         ("bai5", "ready"))

    def test_ledger_path_invisible_to_stamp_consumers(self):
        # 台账 .tsv 形态：戳消费者按 stamps/*.txt 取戳，台账不被
        # 误认成员戳（判据见 teamlib 批次节）
        path = teamlib.batch_ledger_path("audit-20261218")
        self.assertEqual(path, "stamps/batches/audit-20261218.tsv")
        self.assertFalse(path.endswith(".txt"))
        entries, bad = teamlib.parse_batch_ledger(
            teamlib.fmt_batch_ledger("b1", [("bai2", 7, T)]))
        self.assertEqual((entries, bad), ([("bai2", 7, T)], []))
        self.assertIsNone(teamlib.batch_claim_block(
            entries, "bai3", 8, "b1"))
        self.assertIsNone(teamlib.batch_claim_block(
            entries, "bai2", 7, "b1"))  # 本行续办不算冲突

if __name__ == "__main__":
    unittest.main(verbosity=2)


