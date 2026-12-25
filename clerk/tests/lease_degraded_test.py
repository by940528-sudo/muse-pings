#!/usr/bin/env python3
"""租约推送续期 / stale-lease 送回池 / degraded 上线夹具
（by940528-sudo/muse-ops#309，设计 §2.3/§4.1/§5/§9 Phase 4 任务 3）。

覆盖：rules.lease 单一判据（有效租约、双条件 stale、unknown 不误判、
派单标记保行、影子一周门、bai0 心跳 ≥2 小时）；derive 义务面
（推送续期不派 stale、stale 进池涉事排除、degraded 进池涉事
排除、bai0 90 分钟不 degraded）；reconciler 执行面（自动送回池、unknown 不送回、bai0 静默阈值、
degraded 升级行进池涉事排除演练）；gh.entity 分支头事实；world 留档。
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

import reconciler as clerk_mod  # noqa: E402
import derive as D  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import gh  # noqa: E402
import teamlib  # noqa: E402
from rules.lease import lease_verdict  # noqa: E402
sys.path.insert(0, HERE)
from reap_helper import reap  # noqa: E402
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
        v = lease_verdict(
            row(branch="work/bai4/x"), NOW,
            branch_pushed_at=NOW - 1200, branch_fact_known=True)
        self.assertFalse(v["stale"])
        self.assertEqual(v["effective_until"], NOW - 1200 + 3600)

    def test_old_push_before_claim_does_not_renew(self):
        # 推送早于认领：推送+1 小时早于 lease_until，max 不误续
        v = lease_verdict(
            row(branch="work/bai4/x"), NOW,
            branch_pushed_at=NOW - 7200, branch_fact_known=True)
        self.assertTrue(v["stale"])

    def test_branch_fact_missing_is_unknown_not_stale(self):
        v = lease_verdict(row(branch="work/bai4/x"), NOW)
        self.assertFalse(v["stale"])
        self.assertTrue(v["unknown"])

    def test_no_branch_declared_stale_on_lease_alone(self):
        v = lease_verdict(row(), NOW)
        self.assertTrue(v["stale"])

    def test_dispatched_row_protected_six_hours(self):
        r = row(meta=f"dispatched={NOW - 3600}")
        self.assertFalse(lease_verdict(r, NOW)["stale"])
        r = row(meta=f"dispatched={NOW - 7 * 3600}")
        self.assertTrue(lease_verdict(r, NOW)["stale"])

    def test_dispatch_protection_lapses_when_dead(self):
        # 板行 10346（ops#1077）：派单保护不再无条件保满 6h。
        # 租约已过期且最后活动（派单/进度取大）静默超 T1，
        # 保护失效判 stale，takeover/回收出口打开。
        r = row(lease_until=NOW - 3600,
                meta=f"dispatched={NOW - 7200};"
                     f"progress_at={NOW - 7200 + 120}")
        v = lease_verdict(r, NOW)
        self.assertTrue(v["stale"])
        self.assertIn("派单保护失效", v["reason"])
        # 进度新鲜（续报中）：租约过期也不失效，保护照旧。
        r = row(lease_until=NOW - 600,
                meta=f"dispatched={NOW - 7200};"
                     f"progress_at={NOW - 600}")
        self.assertFalse(lease_verdict(r, NOW)["stale"])
        # 租约未过期：活动再旧不失效。
        r = row(lease_until=NOW + 600,
                meta=f"dispatched={NOW - 7200};"
                     f"progress_at={NOW - 7200}")
        self.assertFalse(lease_verdict(r, NOW)["stale"])
        # 刚派单未满 T1、无进度：不失效（合法施工窗）。
        r = row(lease_until=NOW - 60,
                meta=f"dispatched={NOW - 1800}")
        self.assertFalse(lease_verdict(r, NOW)["stale"])
        # activity_finding 同口径：已死形态报 lease_expired，
        # 进度新鲜形态仍被保护抑制。
        import boardactivity
        dead = row(lease_until=NOW - 3600,
                   meta=f"dispatched={NOW - 7200};"
                        f"progress_at={NOW - 7080}")
        self.assertEqual(
            boardactivity.activity_finding(
                dead, NOW, {9: dead}, (), 6 * 3600)[0],
            "lease_expired")
        alive = row(lease_until=NOW - 600,
                    meta=f"dispatched={NOW - 7200};"
                         f"progress_at={NOW - 600}")
        self.assertIsNone(boardactivity.activity_finding(
            alive, NOW, {9: alive}, (), 6 * 3600))

    def test_gated_waiting_lease_paused_then_grace(self):
        # 门控等待裁定：blocked_by 未解期间租约
        # 不判 stale 不回收；解锁后 T1 宽限续租/续办，
        # 满宽限照判 stale，真停滞不被门控掩盖。
        blocker = row(id=10, owner="pool", state="ready",
                      lease_until=0, updated=NOW - 7200)
        gated = row(blocked_by=[10], lease_until=NOW - 7200)
        by_id = {9: gated, 10: blocker}
        v = lease_verdict(gated, NOW, by_id=by_id)
        self.assertFalse(v["stale"])
        blocker["state"] = "done"
        blocker["updated"] = NOW - 600
        v = lease_verdict(gated, NOW, by_id=by_id)
        self.assertFalse(v["stale"])
        self.assertEqual(v["effective_until"], NOW - 600 + 3600)
        blocker["updated"] = NOW - 7200
        self.assertTrue(
            lease_verdict(gated, NOW, by_id=by_id)["stale"])

    def test_bai0_doing_lease_still_stale(self):
        # bai0 ready 点名行豁免回收，但 doing 租约照常（ops#309）
        self.assertTrue(lease_verdict(
            row(owner="bai0"), NOW)["stale"])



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
    def test_no_shadow_trace(self):
        # 自动送池定版默认开、无开关面（ops#638/#645/#655）：
        # stale 直接送池，不写 stale_shadow 影子留痕
        acts = clerk_mod.reconcile_reap(
            [row()], NOW, stamps={"bai4": NOW})
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["kind"], "stale-lease-return")
        meta = teamlib.parse_meta(acts[0]["update"]["set"]["meta"])
        self.assertNotIn("stale_shadow_from", meta)

    def test_auto_returns_to_pool_with_trace(self):
        acts = clerk_mod.reconcile_reap([row()], NOW, stamps={"bai4": NOW})
        self.assertEqual(acts[0]["kind"], "stale-lease-return")
        s = acts[0]["update"]["set"]
        self.assertEqual(s["owner"], "pool")
        self.assertEqual(s["state"], "ready")
        meta = teamlib.parse_meta(s["meta"])
        self.assertEqual(meta["returned_from"], "bai4")
        self.assertEqual(meta["stale_lease"], "returned")

    def test_push_renewal_and_unknown_not_returned(self):
        r = row(branch="work/bai4/x")
        acts = clerk_mod.reconcile_reap(
            [r], NOW, stamps={"bai4": NOW},
            branch_pushed={"work/bai4/x": NOW - 1200})
        self.assertEqual(acts, [])  # 推送续期中不回收
        acts = clerk_mod.reconcile_reap([r], NOW, stamps={"bai4": NOW})
        self.assertEqual(acts[0]["kind"], "lease-expired")  # unknown 不送池
        self.assertNotIn("owner", acts[0]["update"]["set"])

    def test_bai0_silence_threshold_two_hours(self):
        stamps = {"bai0": {"epoch": NOW - 90 * 60}}
        self.assertEqual(clerk_mod.reconcile_silence([], NOW, stamps), [])
        stamps["bai0"]["epoch"] = NOW - 121 * 60
        acts = clerk_mod.reconcile_silence([], NOW, stamps)
        self.assertEqual([a["kind"] for a in acts], ["silence-ask"])
        self.assertIn("阈值 120 分钟＝bai0 45 分钟档放宽",
                      acts[0]["text"])

    def test_degraded_escalation_pool_excluded_drill(self):
        # degraded 全量上线演练：问行满两轮无应答 -> 升级行进池、
        # 涉事排除（meta exclude）、不路由特定人
        ask = row(id=10, owner="bai6", state="ready", lease_until=0,
                  kind="silence", ref="ops#198", updated=NOW - 3700,
                  title="[问] 静默确认：bai6 请回岗落戳",
                  meta="member=bai6")
        stamps = {"bai6": {"epoch": NOW - 7200}}
        acts = clerk_mod.reconcile_silence([ask], NOW, stamps)
        self.assertEqual([a["kind"] for a in acts], ["silence-escalate"])
        self.assertEqual(acts[0]["row"]["owner"], "pool")
        meta = teamlib.parse_meta(acts[0]["row"]["meta"])
        self.assertEqual(meta["exclude"], "bai6")


class ReapLeaseTest(unittest.TestCase):
    def test_push_renewal_keeps_doing(self):
        r = row(branch="work/bai4/x")
        changes, changed = reap(
            [r], {"bai4": NOW}, NOW,
            branch_fact=lambda row_: (NOW - 1200, True))
        self.assertEqual(r["state"], "doing")
        self.assertEqual(changed, set())
        self.assertEqual(changes, [])  # 推送续期零写保行、无动作

    def test_auto_return_to_pool(self):
        r = row()
        reap([r], {"bai4": NOW}, NOW)
        self.assertEqual((r["owner"], r["state"]), ("pool", "ready"))
        self.assertEqual(
            teamlib.parse_meta(r["meta"])["returned_from"], "bai4")

    def test_bai0_ready_named_row_exempt_doing_recycled(self):
        # bai0 ready 点名行戳过期不改派/不退池（等价保留，ops#309）；
        # bai0 doing 租约过期照常回收
        ready = row(id=11, owner="bai0", state="ready", lease_until=0,
                    updated=NOW - 100000)
        changes, changed = reap(
            [ready], {"bai0": NOW - 100000, "bai5": NOW}, NOW)
        self.assertEqual(ready["owner"], "bai0")
        doing = row(id=12, owner="bai0")
        reap([doing], {"bai0": NOW}, NOW)
        self.assertEqual(doing["owner"], "pool")


class GhreadBranchTest(unittest.TestCase):
    def test_branch_pushed_at_hit_and_404_and_error(self):
        def api_ok(method, repo, path):
            if "muse-pings" in repo:
                return 200, {"commit": {"commit": {
                    "committer": {"date": "2026-12-13T00:00:00Z"}}}}
            return 404, {}
        ts, known = gh.branch_pushed_at(
            api_ok, "work/bai4/x", ref="ops#309")
        self.assertTrue(known)
        self.assertEqual(ts, 1797120000)
        ts, known = gh.branch_pushed_at(
            lambda m, r, p: (404, {}), "work/bai4/x", ref="ops#309")
        self.assertEqual((ts, known), (None, True))   # 分支不存在
        ts, known = gh.branch_pushed_at(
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
            "heartbeats": {"bai6": {"at": NOW - 7200}},
        }
        files, result, _digest = inbox.build_world(snap, NOW)
        self.assertIn("metrics/stale-lease.json", files)
        doc = json.loads(files["metrics/stale-lease.json"])
        self.assertNotIn("shadow_since", doc)
        self.assertNotIn("auto_enabled", doc)  # 开关面已删（ops#655）
        self.assertEqual(len(doc["stale_lease"]), 1)
        self.assertEqual(len(doc["degraded"]), 1)
        world = json.loads(files["world.json"])
        self.assertNotIn("stale_lease_shadow_since", world["derive"])


class StaleLeaseDefaultOnTest(unittest.TestCase):
    """ops#638/#645/#655：自动送池定版默认开，开关/env 面全删，
    回收只在 Actions reconcile_reap 一个动作。"""

    def test_world_metrics_no_auto_switch_fields(self):
        snap = {"version": 1, "generated_at": NOW,
                "content_hash": "abc", "watermarks": {},
                "degraded": [], "rest": {},
                "facts": {"prs": [], "issues": [], "branches": []},
                "board": [], "heartbeats": {}}
        files, _r, _d = inbox.build_world(snap, NOW)
        doc = json.loads(files["metrics/stale-lease.json"])
        self.assertNotIn("auto_enabled", doc)
        world = json.loads(files["world.json"])
        self.assertNotIn("stale_lease_auto_enabled", world["derive"])

    def test_reap_default_pools(self):
        r = row()
        reap([r], {"bai4": NOW}, NOW)
        self.assertEqual((r["owner"], r["state"]), ("pool", "ready"))
        self.assertIn("returned_from=bai4", r["meta"])


if __name__ == "__main__":
    unittest.main()
