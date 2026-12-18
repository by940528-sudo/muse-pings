#!/usr/bin/env python3
"""派生义务 kind→呈现路径登记表夹具（by940528-sudo/muse-ops#519
裁定 A，板行 3627）。

验收判据逐条钉行为（EXP-0011）：
- 登记表枚举覆盖 derive 全部 kind，未登记 kind 使测试失败；
- work-issue/degraded-issue 进 next 池呈现带 claim 提示，
  work-board 不双份，suspended 只进挂起段，bai0/excluded 不可见；
- team claim <ref> 认领 work 落 doing 租约行、degraded 落
  check 行，下一轮 derive 两者均撤池（真实 claim 落行喂
  derive，板行 3640 必改 1/2）；竞态同 ref 板行优先/
  他人 doing contention 不双接；
- 同 ref pool 板行呈现不双份（板行优先），review/decide 排
  work 之前；
- close/stale-lease 不进呈现、不计 doorbell 可认领计数与
  空轮判定（仅 close 时计数 0、空轮真）。
用法：python3 clerk/tests/obligation_routes_test.py [-v]
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import derive as D  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import doorbell  # noqa: E402
import teamlib  # noqa: E402
import wakebrief  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

T = 1796837700
UNDER = {"used_pct": "10", "quota_rem": "4000",
         "reset_at": "2026-12-16 20:06 JST"}
OVER = {"used_pct": "95", "quota_rem": "100",
        "reset_at": "2026-12-16 20:06 JST"}


def ob(kind, ttype, ref, **kw):
    o = {"id": f"ob-{kind}-{ref}", "kind": kind, "pool": True,
         "target": {"type": ttype, "ref": ref}, "excluded": [],
         "suspended": False, "created_at": float(T - 3600),
         "evidence": f"{kind} 证据", "origin": "ops#519 裁定"}
    o.update(kw)
    return o


def mkrow(**kw):
    r = {"id": 1, "owner": "pool", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "ops#486", "title": "x",
         "updated": T, "kind": "work", "src": "", "due": "",
         "holder": "", "meta": "", "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


class RegistryEnumerationTest(unittest.TestCase):
    def test_registry_covers_all_derive_kinds(self):
        # derive 全部 kind 两处枚举：URGENCY 键＋_ob 字面量；
        # 新增 kind 未登记即此处失败（裁定细则 5 防再发守卫）
        with open(os.path.join(ROOT, "derive.py"),
                  encoding="utf-8") as f:
            src = f.read()
        literal = set(re.findall(r'_ob\("([a-z-]+)"', src))
        literal |= set(re.findall(r'kind = "([a-z-]+)" if', src))
        self.assertEqual(set(D.URGENCY), set(teamlib.OBLIGATION_ROUTES))
        self.assertLessEqual(literal, set(teamlib.OBLIGATION_ROUTES))
        for kind, route in teamlib.OBLIGATION_ROUTES.items():
            self.assertTrue(
                route["pool_targets"] or route["inbox"]
                or route["board_carrier"] or route["machine"],
                f"{kind} 无登记呈现路径")

    def test_unregistered_kind_fail_closed(self):
        fake = ob("bogus-new-kind", "issue", "ops#1")
        self.assertIsNone(teamlib.obligation_route(fake))
        self.assertFalse(teamlib.obligation_in_next_pool(fake))
        self.assertFalse(teamlib.obligation_in_inbox(fake))
        self.assertFalse(teamlib.obligation_member_counted(fake))
        self.assertFalse(teamlib.obligation_claim_ref(fake))
        # claimable_by 是认领资格唯一判据，未登记 kind 直接
        # False（板行 3640 建议 1 纵深 fail-closed）
        self.assertFalse(D.claimable_by(fake, "bai8", T))
        self.assertEqual(teamlib.claimable_pool([fake], "bai8", T), [])


class PresentationTest(unittest.TestCase):
    def inbox(self, me, pool, suspended=(), mine=()):
        orig_git = team.git
        orig_world = inbox.world_inbox_full
        team.git = lambda *a, **k: None
        inbox.world_inbox_full = lambda root, m, t: {
            "mine": list(mine), "pool": list(pool),
            "suspended": list(suspended), "source": "world",
            "degraded": []}
        try:
            return team.derived_review_inbox(me, T)
        finally:
            team.git = orig_git
            inbox.world_inbox_full = orig_world

    def test_work_degraded_issue_in_pool_board_and_machine_out(self):
        pool = [ob("work", "issue", "by940528-sudo/muse-ops#486"),
                ob("work", "board", "3627"),
                ob("degraded", "issue", "by940528-sudo/muse-ops#493"),
                ob("degraded", "member", "bai6"),
                ob("close", "issue", "by940528-sudo/muse-ops#514"),
                ob("stale-lease", "board", "99"),
                ob("review", "pr", "by940528-sudo/muse-pings#180")]
        r = self.inbox("bai8", pool)
        got = [(o["kind"], o["target"]["type"]) for o in r["pool"]]
        self.assertIn(("work", "issue"), got)
        self.assertIn(("degraded", "issue"), got)
        self.assertIn(("degraded", "member"), got)
        self.assertIn(("review", "pr"), got)
        self.assertNotIn(("work", "board"), got)      # 板行呈现不双份
        self.assertNotIn(("close", "issue"), got)     # 机器动作
        self.assertNotIn(("stale-lease", "board"), got)

    def test_suspended_work_only_suspended_segment(self):
        susp = [ob("work", "issue", "by940528-sudo/muse-ops#486",
                   suspended=True, suspend_reason="hold 暂停：x"),
                ob("close", "issue", "by940528-sudo/muse-ops#514",
                   suspended=True, suspend_reason="hold")]
        r = self.inbox("bai8", [], suspended=susp)
        self.assertEqual([o["kind"] for o in r["suspended"]], ["work"])
        self.assertEqual(r["pool"], [])

    def test_bai0_and_excluded_invisible_work_not_in_mine(self):
        pool = [ob("work", "issue", "by940528-sudo/muse-ops#486"),
                ob("degraded", "issue", "by940528-sudo/muse-ops#493",
                   excluded=["bai8"])]
        self.assertEqual(self.inbox("bai0", pool)["pool"], [])
        got = self.inbox("bai8", pool)["pool"]
        self.assertEqual([o["kind"] for o in got], ["work"])
        mine = [ob("work", "issue", "by940528-sudo/muse-ops#486"),
                ob("unblock", "board", "7")]
        r = self.inbox("bai8", [], mine=mine)
        self.assertEqual([o["kind"] for o in r["mine"]], ["unblock"])

    def test_wakebrief_claim_hint_for_work_and_degraded(self):
        for kind in ("work", "degraded"):
            o = ob(kind, "issue", "by940528-sudo/muse-ops#486")
            lines = wakebrief.render_wake_brief(
                "bai8", rows=[], inbox=[], pool=[o], now=T)
            text = "\n".join(lines)
            self.assertIn(
                "认领：team claim by940528-sudo/muse-ops#486", text,
                kind)


class MergePresentationTest(unittest.TestCase):
    def board_ob(self, ref="ops#486", kind="work", created=T - 100):
        return {"kind": kind, "board_ref": ref, "board_id": 42,
                "target": {"type": "board", "ref": "板行 42"},
                "created_at": float(created), "evidence": "板行标题",
                "pool": True}

    def test_same_ref_board_row_wins_no_double(self):
        derived = [ob("work", "issue", "by940528-sudo/muse-ops#486")]
        merged = team.merge_pool_presentation([self.board_ob()], derived)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["evidence"], "板行标题")

    def test_pool_all_refs_does_not_swallow_board_work(self):
        merged = team.merge_pool_presentation(
            [self.board_ob()], [],
            {"by940528-sudo/muse-ops#486"})
        self.assertEqual(len(merged), 1)

    def test_review_and_decide_before_work(self):
        derived = [
            ob("work", "issue", "by940528-sudo/muse-ops#486",
               created_at=float(T - 86400)),   # 最早也不抢占
            ob("decide", "issue", "by940528-sudo/muse-ops#519",
               created_at=float(T - 100)),
            ob("review", "pr", "by940528-sudo/muse-pings#180",
               created_at=float(T - 50)),
            ob("degraded", "issue", "by940528-sudo/muse-ops#493",
               created_at=float(T - 90000))]
        merged = team.merge_pool_presentation([], derived)
        self.assertEqual([o["kind"] for o in merged],
                         ["review", "decide", "work", "degraded"])


class DoorbellCountTest(unittest.TestCase):
    def test_close_stale_not_counted_empty_round(self):
        pool = [ob("close", "issue", "by940528-sudo/muse-ops#514"),
                ob("stale-lease", "board", "99")]
        ok = teamlib.claimable_pool(pool, "bai8", T)
        self.assertEqual(ok, [])
        self.assertIs(doorbell.judge_empty([], ok, []), True)
        self.assertIs(doorbell.judge_empty(pool[:1], [], []), True)

    def test_work_degraded_counted(self):
        pool = [ob("work", "issue", "by940528-sudo/muse-ops#486"),
                ob("degraded", "issue", "by940528-sudo/muse-ops#493"),
                ob("work", "board", "3627")]
        self.assertEqual(
            len(teamlib.claimable_pool(pool, "bai8", T)), 3)
        self.assertEqual(teamlib.claimable_pool(pool, "bai0", T), [])


class ClaimRefWorkDegradedTest(unittest.TestCase):
    def run_claim(self, me, obligation, rows=None, ref="ops#486",
                  report=None, open_prs=None):
        rows = rows if rows is not None else []
        orig = (team.begin, team.commit, team.print_task_brief)
        orig_world = inbox.world_inbox_full
        # work claim 现查关联 open PR（板行 4386）：缺省全仓
        # 无 open PR；open_prs 给 {仓全名: [PR dict]} 或
        # "error" 模拟现查失败。
        orig_call = team.transport.call_api
        team._WORK_LINKED_CACHE.clear()

        def fake_call_api(method, repo, path, body=None,
                          timeout=60):
            if open_prs == "error":
                return 500, {"message": "boom"}
            name = repo.split("/")[-1]
            return 200, list((open_prs or {}).get(name) or [])
        team.transport.call_api = fake_call_api

        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = dict(report or UNDER)
            team.BEGIN_INFO["rows_at_begin"] = rows
            return T

        team.begin = fake_begin
        team.commit = lambda fn, msg: (fn(rows, {}, {})[1], rows, {})
        team.print_task_brief = lambda *a, **k: None
        inbox.world_inbox_full = lambda root, m, t: {
            "pool": [obligation], "mine": [], "suspended": []}
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = team.cmd_claim_ref(me, ref)
            return rc, rows
        finally:
            inbox.world_inbox_full = orig_world
            team.begin, team.commit, team.print_task_brief = orig
            team.transport.call_api = orig_call
            team._WORK_LINKED_CACHE.clear()

    def test_claim_work_issue_lands_lease_row(self):
        o = ob("work", "issue", "by940528-sudo/muse-ops#486",
               origin="https://example.invalid/design")
        rc, rows = self.run_claim("bai8", o)
        self.assertEqual(rc, 0)
        r = rows[0]
        self.assertEqual((r["owner"], r["state"], r["kind"]),
                         ("bai8", "doing", "work"))
        self.assertTrue(r["src"].startswith("derive-work-"))
        self.assertGreater(r["lease_until"], T)
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["obligation"], o["id"])
        self.assertEqual(meta["claimed_at"], str(T))
        self.assertEqual(meta["design"], "https://example.invalid/design")


    def test_claim_work_linked_open_pr_refused(self):
        # 板行 4386 裁 B 第 4 条：快照仍呈现 work、现查见
        # 显式关联 open PR 时拒绝落行并回明 PR 号。
        o = ob("work", "issue", "by940528-sudo/muse-ops#486")
        linked = {"muse-pings": [{
            "number": 237, "state": "open", "merged_at": None,
            "title": "修法", "body": "关联：by940528-sudo/"
                                    "muse-ops#486"}]}
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim("bai8", o, rows=[], open_prs=linked)
        self.assertIn("pings#237", str(cm.exception))
        # 仅提及不挡、现查失败 fail-closed。
        mention = {"muse-pings": [{
            "number": 237, "state": "open", "merged_at": None,
            "title": "修法", "body": "背景见 by940528-sudo/"
                                    "muse-ops#486"}]}
        rc, rows = self.run_claim("bai8", o, rows=[],
                                  open_prs=mention)
        self.assertEqual((rc, rows[0]["kind"]), (0, "work"))
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim("bai8", o, rows=[], open_prs="error")
        self.assertIn("事实现查失败", str(cm.exception))

    def test_claim_degraded_issue_lands_check_row_author_excluded(self):
        o = ob("degraded", "issue", "by940528-sudo/muse-ops#486",
               excluded=["bai3"])
        rc, rows = self.run_claim("bai8", o)
        self.assertEqual(rc, 0)
        self.assertEqual(rows[0]["kind"], "check")
        self.assertTrue(rows[0]["src"].startswith("derive-degraded-"))
        with self.assertRaises(team.BusinessError):
            self.run_claim("bai3", o, rows=[])
        with self.assertRaises(team.BusinessError):
            self.run_claim("bai0", o, rows=[])

    def test_claim_suspended_and_over_quota_refused(self):
        o = ob("work", "issue", "by940528-sudo/muse-ops#486",
               suspended=True, suspend_reason="hold 暂停：x")
        with self.assertRaises(team.BusinessError):
            self.run_claim("bai8", o, rows=[])
        o2 = ob("work", "issue", "by940528-sudo/muse-ops#486")
        with self.assertRaises(team.BusinessError):
            self.run_claim("bai8", o2, rows=[], report=OVER)

    def test_claim_existing_pool_row_and_contention(self):
        o = ob("work", "issue", "by940528-sudo/muse-ops#486",
               origin="https://example.invalid/design")
        pool_row = mkrow(id=42, owner="pool")
        rc, rows = self.run_claim("bai8", o, rows=[pool_row])
        self.assertEqual(rc, 0)
        self.assertEqual(len(rows), 1)          # 不另落新行
        self.assertEqual((pool_row["owner"], pool_row["gen"]),
                         ("bai8", 2))
        self.assertEqual(
            teamlib.parse_meta(pool_row["meta"])["design"],
            "https://example.invalid/design")
        other = mkrow(id=43, owner="bai9", state="doing")
        with self.assertRaises(team.ContentionError):
            self.run_claim("bai8", o, rows=[other])
        review_row = mkrow(id=44, owner="pool", kind="review",
                           title="[审] ops#486")
        with self.assertRaises(team.ContentionError):
            self.run_claim("bai8", o, rows=[review_row])

    def _contract_facts(self, needs):
        facts = {"issues": [{"repo": "by940528-sudo/muse-ops",
                             "number": 486, "state": "open",
                             "created_at": T - 7200, "author": "bai0"}]}
        contracts = [{"repo": "by940528-sudo/muse-ops", "number": 486,
                      "needs": needs, "origin": "ops#519"}]
        return facts, contracts

    def test_derive_work_withdraws_after_claim_row(self):
        # 真实路径（板行 3640 必改 1）：derive 派生 -> team claim
        # 落行（ref 为短称、非合同全称）-> 再 derive 撤池；手工
        # 全称 ref 板行会掩盖 ref 形态对不齐，不再那样构造。
        facts, contracts = self._contract_facts([])
        r1 = D.derive(facts, [], contracts, {}, T)
        work = [o for o in r1["pool"] if o["kind"] == "work"
                and o["target"]["type"] == "issue"]
        self.assertEqual(len(work), 1)
        rc, rows = self.run_claim("bai8", work[0], rows=[])
        self.assertEqual(rc, 0)
        self.assertNotEqual(rows[0]["ref"],
                            "by940528-sudo/muse-ops#486")
        r2 = D.derive(facts, rows, contracts, {}, T)
        self.assertNotIn(
            "work",
            [o["kind"] for o in r2["pool"]
             if o["target"]["type"] == "issue"])
        # 同 ref 短名 pool 板行覆盖时不双派 work-issue（计数与
        # 呈现项数一致，覆盖判据两侧 normalize_ref 归一）
        for ref in ("ops#486", "muse-ops#486"):
            board = [mkrow(id=42, owner="pool", ref=ref)]
            r3 = D.derive(facts, board, contracts, {}, T)
            self.assertNotIn(
                "work",
                [o["kind"] for o in r3["pool"]
                 if o["target"]["type"] == "issue"], ref)

    def test_derive_degraded_withdraws_after_claim_row(self):
        # 真实路径（板行 3640 必改 2）：unknown 谓词派生
        # degraded-issue -> team claim 落 check 行 -> 再 derive
        # 撤池，不继续占池呈现与可认领计数。
        facts, contracts = self._contract_facts(
            ["pr_merged(by940528-sudo/muse-pings#404)"])
        r1 = D.derive(facts, [], contracts, {}, T)
        degraded = [o for o in r1["pool"] if o["kind"] == "degraded"]
        self.assertEqual(len(degraded), 1)
        rc, rows = self.run_claim("bai8", degraded[0], rows=[])
        self.assertEqual(rc, 0)
        self.assertEqual(rows[0]["kind"], "check")
        r2 = D.derive(facts, rows, contracts, {}, T)
        self.assertNotIn("degraded",
                         [o["kind"] for o in r2["pool"]])
        self.assertEqual(
            teamlib.claimable_pool(r2["pool"], "bai9", T), [])
        # 短名/全称 check 行与 derive-degraded src 行均覆盖；
        # done check 行不覆盖（办结后事实仍 unknown 应再派生）
        for row in (mkrow(id=43, owner="bai8", state="doing",
                          kind="check", ref="muse-ops#486"),
                    mkrow(id=44, owner="pool", kind="",
                          src="derive-degraded-ops-486",
                          ref="ops#486")):
            r3 = D.derive(facts, [row], contracts, {}, T)
            self.assertNotIn("degraded",
                             [o["kind"] for o in r3["pool"]], row)
        done = mkrow(id=45, owner="bai8", state="done", kind="check",
                     src="derive-degraded-ops-486", ref="ops#486")
        r4 = D.derive(facts, [done], contracts, {}, T)
        self.assertIn("degraded", [o["kind"] for o in r4["pool"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
