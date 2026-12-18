#!/usr/bin/env python3
"""租约推送续期 / stale-lease 送回池 / degraded 上线夹具
（by940528-sudo/muse-ops#309，设计 §2.3/§4.1/§5/§9 Phase 4 任务 3）。

覆盖：teamlib 单一判据（有效租约、双条件 stale、unknown 不误判、
派单标记保行、影子一周门、bai0 心跳 ≥2 小时）；derive 义务面
（推送续期不派 stale、stale 进池涉事排除、degraded 进池涉事
排除、bai0 90 分钟不 degraded）；clerk 执行面（影子回 ready
留痕、自动送回池、unknown 不送回、bai0 静默阈值、degraded
升级行进池涉事排除演练）；ghread 分支头事实；world 影子留档。
用法：python3 clerk/tests/lease_degraded_test.py [-v]
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(HERE, ".."))

import clerk as clerk_mod  # noqa: E402
import derive as D  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import ghread  # noqa: E402
import teamlib  # noqa: E402
import worldbuild  # noqa: E402

import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
_loader = importlib.machinery.SourceFileLoader(
    "team_mod_lease", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_lease", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

NOW = 1_800_000_000


def row(**kw):
    base = {"id": 9, "owner": "bai4", "state": "doing", "blocked_by": [],
            "lease_until": NOW - 600, "gen": 2, "ref": "ops#309",
            "title": "在办", "updated": NOW - 7200, "kind": "work",
            "src": "", "due": "", "holder": "bai4/s1", "meta": "",
            "branch": "", "next": "", "wo": "ops#309"}
    base.update(kw)
    return base


class LeaseVerdictTest(unittest.TestCase):
    def test_push_renews_effective_lease(self):
        # 板行租约已过期 10 分钟，但 20 分钟前推过分支：有效租约
        # = 推送+1 小时，仍在租期内，不判 stale（推送续期）
        v = teamlib.lease_verdict(
            row(branch="work/bai4/x"), NOW,
            branch_pushed_at=NOW - 1200, branch_fact_known=True)
        self.assertFalse(v["stale"])
        self.assertEqual(v["effective_until"], NOW - 1200 + 3600)

    def test_old_push_before_claim_does_not_renew(self):
        # 推送早于认领：推送+1 小时早于 lease_until，max 不误续
        v = teamlib.lease_verdict(
            row(branch="work/bai4/x"), NOW,
            branch_pushed_at=NOW - 7200, branch_fact_known=True)
        self.assertTrue(v["stale"])

    def test_branch_fact_missing_is_unknown_not_stale(self):
        v = teamlib.lease_verdict(row(branch="work/bai4/x"), NOW)
        self.assertFalse(v["stale"])
        self.assertTrue(v["unknown"])

    def test_no_branch_declared_stale_on_lease_alone(self):
        v = teamlib.lease_verdict(row(), NOW)
        self.assertTrue(v["stale"])

    def test_dispatched_row_protected_six_hours(self):
        r = row(meta=f"dispatched={NOW - 3600}")
        self.assertFalse(teamlib.lease_verdict(r, NOW)["stale"])
        r = row(meta=f"dispatched={NOW - 7 * 3600}")
        self.assertTrue(teamlib.lease_verdict(r, NOW)["stale"])

    def test_bai0_doing_lease_still_stale(self):
        # bai0 ready 点名行豁免回收，但 doing 租约照常（ops#309）
        self.assertTrue(teamlib.lease_verdict(
            row(owner="bai0"), NOW)["stale"])

    def test_shadow_week_gate(self):
        self.assertFalse(teamlib.stale_lease_auto(NOW - 6 * 86400, NOW))
        self.assertTrue(teamlib.stale_lease_auto(NOW - 7 * 86400, NOW))
        self.assertTrue(teamlib.stale_lease_auto(None, NOW, override=True))
        self.assertFalse(teamlib.stale_lease_auto(
            NOW - 30 * 86400, NOW, override=False))


class DegradedVerdictTest(unittest.TestCase):
    def test_bai0_90min_not_degraded_over_2h_is(self):
        self.assertFalse(teamlib.degraded_verdict(
            "bai0", {"at": NOW - 90 * 60}, NOW)["degraded"])
        self.assertTrue(teamlib.degraded_verdict(
            "bai0", {"at": NOW - 121 * 60}, NOW)["degraded"])

    def test_member_heartbeat_and_capability(self):
        self.assertTrue(teamlib.degraded_verdict(
            "bai4", {"at": NOW - 7200}, NOW)["degraded"])
        self.assertTrue(teamlib.degraded_verdict(
            "bai4", {"at": NOW, "degraded": True,
                     "reason": "shell blocked"}, NOW)["degraded"])
        self.assertFalse(teamlib.degraded_verdict(
            "bai4", {}, NOW)["degraded"])  # 事实缺失不误判


class DeriveLeaseDegradedTest(unittest.TestCase):
    def run_derive(self, facts=None, board=None, heartbeats=None,
                   prev=None):
        return D.derive(facts or {}, board or [], [],
                        heartbeats or {}, NOW, prev)

    def test_push_renewal_no_stale_obligation(self):
        facts = {"branches": [{
            "repo": "by940528-sudo/muse-pings", "branch": "work/bai4/x",
            "head_pushed_at": NOW - 1200}]}
        r = self.run_derive(facts, board=[row(branch="work/bai4/x")])
        self.assertNotIn("stale-lease",
                         [o["kind"] for o in r["obligations"]])
        self.assertIn("work", [o["kind"] for o in r["inbox"]["bai4"]])

    def test_stale_lease_pool_excluded_and_action(self):
        r1 = self.run_derive(board=[row()])
        stale = [o for o in r1["pool"] if o["kind"] == "stale-lease"]
        self.assertEqual(len(stale), 1)
        self.assertFalse(D.claimable_by(stale[0], "bai4"))  # 原 owner 除外
        # ops#519 裁定细则 4：stale-lease 消费者是机器动作
        # （return-to-pool），成员不可认领、不进 doorbell 计数
        self.assertFalse(D.claimable_by(stale[0], "bai5"))
        r2 = self.run_derive(board=[row()], prev=r1["state"])
        acts = [a for a in r2["actions"] if a["kind"] == "return-to-pool"]
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["from_owner"], "bai4")
        self.assertEqual(acts[0]["expected_gen"], 2)

    def test_dispatched_row_no_stale_obligation(self):
        r = self.run_derive(board=[row(meta=f"dispatched={NOW - 3600}")])
        self.assertNotIn("stale-lease",
                         [o["kind"] for o in r["obligations"]])

    def test_branch_unknown_notes_not_stale(self):
        r = self.run_derive(board=[row(branch="work/bai4/x")])
        self.assertNotIn("stale-lease",
                         [o["kind"] for o in r["obligations"]])
        self.assertTrue(any("unknown" in n for n in r["notes"]))

    def test_degraded_drill_pool_subject_excluded(self):
        # degraded 检出演练：心跳过期进池、涉事不可认领、他人可认领
        r = self.run_derive(heartbeats={
            "bai6": {"at": NOW - 7200}, "bai5": {"at": NOW},
            "bai0": {"at": NOW - 90 * 60}})  # bai0 90 分钟不误派
        degraded = [o for o in r["pool"] if o["kind"] == "degraded"]
        self.assertEqual([o["target"]["ref"] for o in degraded], ["bai6"])
        self.assertFalse(D.claimable_by(degraded[0], "bai6"))
        self.assertTrue(D.claimable_by(degraded[0], "bai5"))


class ClerkLeaseDegradedTest(unittest.TestCase):
    def test_shadow_returns_ready_with_trace(self):
        acts = clerk_mod.plan_lease_expired([row()], NOW, stale_auto=False)  # 影子期显式注入（仓内开关现=1，缺省已自动）
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["kind"], "lease-expired")
        s = acts[0]["update"]["set"]
        self.assertNotIn("owner", s)  # 影子期 owner 不变
        self.assertEqual(s["state"], "ready")
        meta = teamlib.parse_meta(s["meta"])
        self.assertEqual(meta["stale_shadow_from"], "bai4")

    def test_auto_returns_to_pool_with_trace(self):
        acts = clerk_mod.plan_lease_expired([row()], NOW, stale_auto=True)
        self.assertEqual(acts[0]["kind"], "stale-lease-return")
        s = acts[0]["update"]["set"]
        self.assertEqual(s["owner"], "pool")
        self.assertEqual(s["state"], "ready")
        meta = teamlib.parse_meta(s["meta"])
        self.assertEqual(meta["returned_from"], "bai4")
        self.assertEqual(meta["stale_lease"], "returned")

    def test_push_renewal_and_unknown_not_returned(self):
        r = row(branch="work/bai4/x")
        acts = clerk_mod.plan_lease_expired(
            [r], NOW, branch_pushed={"work/bai4/x": NOW - 1200},
            stale_auto=True)
        self.assertEqual(acts, [])  # 推送续期中不回收
        acts = clerk_mod.plan_lease_expired([r], NOW, stale_auto=True)
        self.assertEqual(acts[0]["kind"], "lease-expired")  # unknown 不送池
        self.assertNotIn("owner", acts[0]["update"]["set"])

    def test_bai0_silence_threshold_two_hours(self):
        stamps = {"bai0": {"epoch": NOW - 90 * 60,
                           "next_interval_min": 45}}
        self.assertEqual(clerk_mod.plan_silence([], NOW, stamps), [])
        stamps["bai0"]["epoch"] = NOW - 121 * 60
        acts = clerk_mod.plan_silence([], NOW, stamps)
        self.assertEqual([a["kind"] for a in acts], ["silence-ask"])
        self.assertIn("≥2 小时", acts[0]["text"])

    def test_degraded_escalation_pool_excluded_drill(self):
        # degraded 全量上线演练：问行满两轮无应答 -> 升级行进池、
        # 涉事排除（meta exclude）、不路由特定人
        ask = row(id=10, owner="bai6", state="ready", lease_until=0,
                  kind="silence", ref="ops#198", updated=NOW - 3700,
                  title="[问] 静默确认：bai6 请回岗落戳",
                  meta="member=bai6")
        stamps = {"bai6": {"epoch": NOW - 7200, "next_interval_min": 15}}
        acts = clerk_mod.plan_silence([ask], NOW, stamps)
        self.assertEqual([a["kind"] for a in acts], ["silence-escalate"])
        self.assertEqual(acts[0]["row"]["owner"], "pool")
        meta = teamlib.parse_meta(acts[0]["row"]["meta"])
        self.assertEqual(meta["exclude"], "bai6")


class TeamReapLeaseTest(unittest.TestCase):
    def test_push_renewal_keeps_doing(self):
        r = row(branch="work/bai4/x")
        changes, changed = team.reap(
            [r], {"bai4": NOW}, NOW,
            branch_fact=lambda row_: (NOW - 1200, True))
        self.assertEqual(r["state"], "doing")
        self.assertEqual(changed, set())
        self.assertTrue(any("推送续期" in c for c in changes))

    def test_shadow_then_auto_return_to_pool(self):
        r = row()
        team.reap([r], {"bai4": NOW}, NOW, stale_auto=False)  # 影子期显式注入
        self.assertEqual((r["owner"], r["state"]), ("bai4", "ready"))
        self.assertEqual(
            teamlib.parse_meta(r["meta"])["stale_shadow_from"], "bai4")
        r = row()
        team.reap([r], {"bai4": NOW}, NOW, stale_auto=True)
        self.assertEqual((r["owner"], r["state"]), ("pool", "ready"))
        self.assertEqual(
            teamlib.parse_meta(r["meta"])["returned_from"], "bai4")

    def test_bai0_ready_named_row_exempt_doing_recycled(self):
        # bai0 ready 点名行戳过期不改派/不退池（等价保留，ops#309）；
        # bai0 doing 租约过期照常回收
        ready = row(id=11, owner="bai0", state="ready", lease_until=0,
                    updated=NOW - 100000)
        changes, changed = team.reap(
            [ready], {"bai0": NOW - 100000, "bai5": NOW}, NOW)
        self.assertEqual(ready["owner"], "bai0")
        doing = row(id=12, owner="bai0")
        team.reap([doing], {"bai0": NOW}, NOW, stale_auto=True)
        self.assertEqual(doing["owner"], "pool")


class GhreadBranchTest(unittest.TestCase):
    def test_branch_pushed_at_hit_and_404_and_error(self):
        def api_ok(method, repo, path):
            if "muse-pings" in repo:
                return 200, {"commit": {"commit": {
                    "committer": {"date": "2026-12-13T00:00:00Z"}}}}
            return 404, {}
        ts, known = ghread.branch_pushed_at(
            api_ok, "work/bai4/x", ref="ops#309")
        self.assertTrue(known)
        self.assertEqual(ts, 1797120000)
        ts, known = ghread.branch_pushed_at(
            lambda m, r, p: (404, {}), "work/bai4/x", ref="ops#309")
        self.assertEqual((ts, known), (None, True))   # 分支不存在
        ts, known = ghread.branch_pushed_at(
            lambda m, r, p: (500, {}), "work/bai4/x", ref="ops#309")
        self.assertEqual((ts, known), (None, False))  # unknown


class WorldShadowArchiveTest(unittest.TestCase):
    def test_shadow_archive_and_heartbeat_passthrough(self):
        snap = {
            "version": 1, "generated_at": NOW, "content_hash": "abc",
            "watermarks": {}, "degraded": [], "rest": {},
            "facts": {"prs": [], "issues": [], "branches": []},
            "board": [row()],
            # worldio 戳面形状为 at（非 epoch）：透传不得丢心跳
            "heartbeats": {"bai6": {"at": NOW - 7200,
                                    "next_interval_min": 15}},
        }
        files, result, _digest = inbox.build_shadow(
            snap, NOW, shadow_since=NOW - 86400,
            environ={}, root="/nonexistent-2356")
        self.assertIn("metrics/stale-lease-shadow.json", files)
        doc = json.loads(files["metrics/stale-lease-shadow.json"])
        self.assertEqual(doc["shadow_since"], NOW - 86400)
        self.assertFalse(doc["auto_enabled"])  # 无 override/仓内文件、影子未满一周
        self.assertEqual(doc["auto_source"], "shadow")
        self.assertEqual(len(doc["stale_lease"]), 1)
        self.assertEqual(len(doc["degraded"]), 1)
        world = json.loads(files["world.json"])
        self.assertEqual(world["shadow"]["stale_lease_shadow_since"],
                         NOW - 86400)


class StaleLeaseAutoSourceTest(unittest.TestCase):
    """板行 2356：开关唯一正本仓内文件，三面同口径。"""

    def _root_with(self, value):
        import tempfile
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "clerk"))
        if value is not None:
            with open(os.path.join(d, "clerk", "stale-lease-auto"),
                      "w", encoding="utf-8") as f:
                f.write(value + "\n")
        return d

    def test_repo_file_is_member_default(self):
        # 成员面未置 TEAM_STALE_LEASE_AUTO 也读仓内文件=1
        root = self._root_with("1")
        self.assertTrue(teamlib.stale_lease_auto_from_env(
            "TEAM", NOW, environ={}, root=root))
        self.assertEqual(
            teamlib.stale_lease_auto_resolve(
                NOW, prefixes=("CLERK", "TEAM"), environ={}, root=root),
            (True, "repo-file:clerk/stale-lease-auto"))

    def test_env_override_beats_file_both_ways(self):
        root = self._root_with("1")
        self.assertEqual(
            teamlib.stale_lease_auto_resolve(
                NOW, prefixes=("CLERK",),
                environ={"CLERK_STALE_LEASE_AUTO": "0"}, root=root),
            (False, "env:CLERK_STALE_LEASE_AUTO"))
        root0 = self._root_with("0")
        self.assertTrue(teamlib.stale_lease_auto_from_env(
            "TEAM", NOW, environ={"TEAM_STALE_LEASE_AUTO": "1"},
            root=root0))

    def test_missing_or_bad_file_falls_back_to_shadow_gate(self):
        for value in (None, "x"):
            root = self._root_with(value)
            self.assertEqual(
                teamlib.stale_lease_auto_resolve(
                    NOW, shadow_since=NOW - 86400, environ={},
                    root=root),
                (False, "shadow"))
            self.assertEqual(
                teamlib.stale_lease_auto_resolve(
                    NOW, shadow_since=NOW - 8 * 86400, environ={},
                    root=root),
                (True, "shadow-week"))

    def test_world_metrics_reflect_clerk_override(self):
        # 回归：clerk 自动已开（override=1）而影子未满一周，
        # metrics auto_enabled 不得再报 false
        snap = {"version": 1, "generated_at": NOW,
                "content_hash": "abc", "watermarks": {},
                "degraded": [], "rest": {},
                "facts": {"prs": [], "issues": [], "branches": []},
                "board": [], "heartbeats": {}}
        files, _r, _d = inbox.build_shadow(
            snap, NOW, shadow_since=NOW - 86400,
            environ={"CLERK_STALE_LEASE_AUTO": "1"},
            root="/nonexistent-2356")
        doc = json.loads(files["metrics/stale-lease-shadow.json"])
        self.assertTrue(doc["auto_enabled"])
        self.assertEqual(doc["auto_source"],
                         "env:CLERK_STALE_LEASE_AUTO")
        world = json.loads(files["world.json"])
        self.assertTrue(world["shadow"]["stale_lease_auto_enabled"])
        self.assertEqual(world["shadow"]["stale_lease_auto_source"],
                         "env:CLERK_STALE_LEASE_AUTO")

    def test_world_metrics_reflect_repo_file(self):
        snap = {"version": 1, "generated_at": NOW,
                "content_hash": "abc", "watermarks": {},
                "degraded": [], "rest": {},
                "facts": {"prs": [], "issues": [], "branches": []},
                "board": [], "heartbeats": {}}
        files, _r, _d = inbox.build_shadow(
            snap, NOW, shadow_since=NOW - 86400, environ={},
            root=self._root_with("1"))
        doc = json.loads(files["metrics/stale-lease-shadow.json"])
        self.assertTrue(doc["auto_enabled"])
        self.assertEqual(doc["auto_source"],
                         "repo-file:clerk/stale-lease-auto")

    def test_member_reap_default_pools_via_repo_file(self):
        # 成员面 reap 缺省判读（不注入 stale_auto、不置 env）：
        # 本仓文件=1 时 stale 行直接送池，不先回 ready 清租约
        self.assertEqual(
            teamlib.stale_lease_auto_file_value(
                os.path.abspath(ROOT)), True)
        r = row()
        team.reap([r], {"bai4": NOW}, NOW)
        self.assertEqual((r["owner"], r["state"]), ("pool", "ready"))
        self.assertIn("returned_from=bai4", r["meta"])


if __name__ == "__main__":
    unittest.main()
