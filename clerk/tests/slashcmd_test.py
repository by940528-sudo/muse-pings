#!/usr/bin/env python3
"""Phase 3 斜杠命令夹具（by940528-sudo/muse-ops#302，设计 §5/§9）。

覆盖五命令与义务变更对应关系：/hold 暂停（meta hold＋derive
suspended＋team reap 跳过）、/ready 恢复、/close 销行关单（他人行
在办只销自己、最后一手关单、关单失败重扫只重发关单、PR 不受理）、
/handoff 回池与 @对象 交接保留、/done human: 落痕与 derive
human(谁:事项) 谓词真/假/unknown；署名 [baiN]/Agent: 机读行；
来源评论标记幂等（3 小时窗重扫不重复执行）；扫描面 muse-ops
开放单评论与全仓 PR 评论零新增 REST。

用法：python3 clerk/tests/slashcmd_test.py [-v]
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(HERE, ".."))
import reconciler as clerk_mod  # noqa: E402
import derive as D  # noqa: E402,F401
import teamlib  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_slash", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_slash", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

NOW = 1_800_000_000
OLD = NOW - 7200


def row(**kw):
    r = {"id": 10, "owner": "bai7", "state": "doing", "blocked_by": [],
         "lease_until": NOW + 3600, "gen": 2, "ref": "ops#302",
         "title": "施工", "updated": OLD, "kind": "work", "src": "",
         "due": "", "holder": "bai7/abc", "meta": ""}
    r.update(kw)
    return r


def ev(body, cid=501, repo="muse-ops", number=302, is_pr=False):
    return {"repo": repo, "number": number, "body": body,
            "comment_id": cid, "is_pr": is_pr,
            "author_association": "OWNER",
            "author_login": "by940528-sudo"}


def apply_update(rows, acts):
    """把 update 动作投影回行副本（模拟 iolive 落盘后重扫）。"""
    out = [dict(r) for r in rows]
    for a in acts:
        upd = a.get("update") or {}
        for r in out:
            if r["id"] == upd.get("id"):
                r.update(upd.get("set") or {})
        if a.get("row"):
            out.append({"id": 99, "blocked_by": [], "gen": 1,
                        "lease_until": 0, "holder": "", "due": "",
                        "src": "", "kind": "", "title": "", "ref": "",
                        "owner": "", "state": "ready", "meta": "",
                        **a["row"]})
    return out


class HoldReadyTest(unittest.TestCase):
    def test_hold_sets_meta_and_rescan_idempotent(self):
        acts = clerk_mod.reconcile_hold(ev("[bai7] /hold 等上游接口"), [row()], NOW)
        self.assertEqual([a["kind"] for a in acts], ["hold-row"])
        meta = teamlib.parse_meta(acts[0]["update"]["set"]["meta"])
        self.assertEqual(meta["hold"], "等上游接口")
        self.assertEqual(meta["hold_by"], "bai7")
        self.assertEqual(meta["hold_src"], "c501")
        applied = apply_update([row()], acts)
        again = clerk_mod.reconcile_hold(ev("[bai7] /hold 等上游接口"),
                                    applied, NOW + 60)
        self.assertEqual([a["kind"] for a in again], ["noop"])

    def test_hold_agent_signer_and_no_reason_needs_human(self):
        acts = clerk_mod.reconcile_hold(
            ev("Agent: bai7\n/hold 暂停原因"), [row()], NOW)
        self.assertEqual(acts[0]["kind"], "hold-row")
        acts = clerk_mod.reconcile_hold(ev("[bai7] /hold"), [row()], NOW)
        self.assertEqual(acts[0]["kind"], "needs-human")
        self.assertEqual(acts[0]["row"]["owner"], "bai7")
        acts = clerk_mod.reconcile_hold(ev("/hold 无署名"), [row()], NOW)
        self.assertEqual(acts[0]["kind"], "noop")

    def test_hold_no_row_noop_and_ready_clears(self):
        acts = clerk_mod.reconcile_hold(ev("[bai5] /hold 原因"), [row()], NOW)
        self.assertEqual(acts[0]["kind"], "noop")
        held = row(meta=teamlib.fmt_meta(
            {"hold": "等接口", "hold_by": "bai7", "hold_src": "c400"}))
        acts = clerk_mod.reconcile_ready(ev("[bai7] /ready", cid=502),
                                    [held], NOW)
        self.assertEqual(acts[0]["kind"], "ready-row")
        meta = teamlib.parse_meta(acts[0]["update"]["set"]["meta"])
        self.assertNotIn("hold", meta)
        self.assertEqual(meta["ready_src"], "c502")
        applied = apply_update([held], acts)
        again = clerk_mod.reconcile_ready(ev("[bai7] /ready", cid=502),
                                     applied, NOW + 60)
        self.assertEqual(again[0]["kind"], "noop")
        none = clerk_mod.reconcile_ready(ev("[bai7] /ready", cid=503),
                                    [row()], NOW)
        self.assertEqual(none[0]["kind"], "noop")

    def test_held_row_derive_suspended_and_reap_skips(self):
        held = row(state="doing", lease_until=OLD,
                   meta=teamlib.fmt_meta({"hold": "等接口"}))
        board = [{"id": 10, "owner": "bai7", "state": "doing",
                   "ref": "ops#302", "title": "施工", "updated": OLD,
                   "lease_until": OLD, "blocked_by": [],
                   "meta": held["meta"]}]
        out = D.derive({}, board, [], {}, NOW)
        obs = [o for o in out["obligations"] if o["target"]["ref"] == "10"]
        self.assertTrue(obs)
        self.assertTrue(all(o["suspended"] for o in obs))
        self.assertNotIn("bai7", out["inbox"])
        self.assertEqual(out["pool"], [])
        # team reap：held doing 租约过期不回收、held ready 戳过期不改派
        rows = [row(state="doing", lease_until=OLD, updated=OLD,
                    meta=held["meta"]),
                row(id=11, state="ready", lease_until=0, updated=OLD,
                    meta=held["meta"])]
        changes, changed = team.reap(
            rows, {"bai7": OLD - 100000, "bai5": NOW}, NOW)
        self.assertEqual(changed, set(), changes)
        # clerk 租约回收同样跳过
        self.assertEqual(clerk_mod.reconcile_lease_expired(rows, NOW), [])


    def test_held_ref_suspends_pr_and_contract_obligations(self):
        meta = teamlib.fmt_meta(
            {"hold": "等接口",
             "hold_ref": "by940528-sudo/muse-ops#302"})
        board = [{"id": 10, "owner": "bai7", "state": "doing",
                  "ref": "ops#302", "title": "施工", "updated": OLD,
                  "lease_until": NOW + 3600, "blocked_by": [],
                  "meta": meta}]
        facts = {"prs": [{"repo": "by940528-sudo/muse-ops", "number": 302,
                          "state": "open", "merged_at": None,
                          "base_ref": "main", "head_sha": "abc1234",
                          "author": "bai1", "created_at": OLD,
                          "head_pushed_at": OLD, "mergeable": "clean",
                          "verdicts": []}],
                 "issues": [{"repo": "by940528-sudo/muse-ops",
                             "number": 302, "state": "open",
                             "created_at": OLD, "author": "bai0"},
                            {"repo": "by940528-sudo/muse-ops",
                             "number": 303, "state": "closed",
                             "created_at": OLD, "author": "bai0"}]}
        contracts = [{"repo": "by940528-sudo/muse-ops", "number": 302,
                      "needs": [], "close_when": ["issue_closed(by940528-sudo/muse-ops#303)"],
                      "decider": "pool", "origin": ""}]
        out = D.derive(facts, board, contracts, {}, NOW)
        kinds = {(o["kind"], o["suspended"])
                 for o in out["obligations"]}
        self.assertIn(("review", True), kinds)
        self.assertIn(("close", True), kinds)
        self.assertEqual(out["pool"], [])
        self.assertEqual(out["actions"], [])


class HandoffPoolTest(unittest.TestCase):
    def test_handoff_bare_returns_to_pool(self):
        held = row(meta=teamlib.fmt_meta({"hold": "等接口"}))
        acts = clerk_mod.reconcile_handoff(
            ev("[bai7] /handoff 断点在第 3 段"), [held], NOW,
            {"bai7": {}})
        self.assertEqual(acts[0]["kind"], "handoff-row")
        upd = acts[0]["update"]["set"]
        self.assertEqual(upd["owner"], "pool")
        self.assertEqual(upd["state"], "ready")
        self.assertEqual(upd["gen"], 3)
        self.assertEqual(upd["lease_until"], 0)
        self.assertEqual(upd["holder"], "")
        meta = teamlib.parse_meta(upd["meta"])
        self.assertNotIn("hold", meta)
        self.assertEqual(meta["handoff_note"], "断点在第 3 段")
        applied = apply_update([held], acts)
        again = clerk_mod.reconcile_handoff(
            ev("[bai7] /handoff 断点在第 3 段"), applied, NOW + 60,
            {"bai7": {}})
        self.assertEqual(again[0]["kind"], "noop")

    def test_handoff_at_person_kept(self):
        acts = clerk_mod.reconcile_handoff(
            ev("[bai7] /handoff @bai3 断点在测算表"), [row()], NOW,
            {"bai3": {}, "bai7": {}})
        upd = acts[0]["update"]["set"]
        self.assertEqual(upd["owner"], "bai3")
        self.assertEqual(upd["state"], "ready")
        self.assertEqual(upd["holder"], "")
        no_note = clerk_mod.reconcile_handoff(
            ev("[bai7] /handoff @bai3"), [row()], NOW,
            {"bai3": {}, "bai7": {}})
        self.assertEqual(no_note[0]["kind"], "needs-human")


def close_cmd(e, rows, now):
    # /close 走关单单函数 command 面（ops#639）
    return clerk_mod._close_command_actions(e, rows, now)


class CloseCmdTest(unittest.TestCase):
    def test_close_own_row_closes_issue(self):
        acts = close_cmd(
            ev("[bai7] /close 证据齐"), [row()], NOW)
        self.assertEqual([a["kind"] for a in acts],
                         ["close-row", "close-issue"])
        self.assertEqual(acts[0]["update"]["set"]["state"], "done")
        self.assertEqual(acts[1]["close_issue"],
                         {"repo": "muse-ops", "number": 302})
        self.assertIn("slash-close-muse-ops-302-c501",
                      acts[1]["comment"]["key"])

    def test_close_others_live_only_own_then_last_closes(self):
        rows = [row(), row(id=11, owner="bai3", state="ready")]
        acts = close_cmd(ev("[bai7] /close"), rows, NOW)
        self.assertEqual([a["kind"] for a in acts], ["close-row", "noop"])
        applied = apply_update(rows, acts)
        acts2 = close_cmd(
            ev("[bai3] /close", cid=502), applied, NOW + 60)
        self.assertEqual([a["kind"] for a in acts2],
                         ["close-row", "close-issue"])

    def test_close_rescan_after_row_done_reemits_close_only(self):
        # 关单 PATCH 失败后重扫：行已 done、close_src 在痕，
        # 只重发关单动作不重复销行（回执评论幂等标记防重复发）
        done = row(state="done", meta=teamlib.fmt_meta(
            {"close_src": "c501", "close_by": "bai7"}))
        acts = close_cmd(ev("[bai7] /close"), [done], NOW)
        self.assertEqual([a["kind"] for a in acts], ["close-issue"])

    def test_close_guards(self):
        pr = close_cmd(
            ev("[bai7] /close", is_pr=True), [row()], NOW)
        self.assertEqual(pr[0]["kind"], "noop")
        norow = close_cmd(ev("[bai5] /close"), [row()], NOW)
        self.assertEqual(norow[0]["kind"], "noop")
        unsigned = close_cmd(ev("/close"), [row()], NOW)
        self.assertEqual(unsigned[0]["kind"], "noop")


class DoneHumanTest(unittest.TestCase):
    def test_done_human_records_and_predicate(self):
        acts = clerk_mod.reconcile_done_human(
            ev("[bai7] /done human:亲读"), [row()], NOW)
        self.assertEqual(acts[0]["kind"], "done-human-row")
        meta = teamlib.parse_meta(acts[0]["update"]["set"]["meta"])
        entries = json.loads(meta["human_done"])
        self.assertEqual(entries[0]["who"], "bai7")
        self.assertEqual(entries[0]["item"], "亲读")
        self.assertEqual(entries[0]["ref"],
                         "by940528-sudo/muse-ops#302")
        applied = apply_update([row()], acts)
        again = clerk_mod.reconcile_done_human(
            ev("[bai7] /done human:亲读"), applied, NOW + 60)
        self.assertEqual(again[0]["kind"], "noop")
        # derive 谓词：同 ref 真、异 ref 假、无事实面 unknown
        board = [{"id": 10, "owner": "bai7", "state": "doing",
                   "ref": "ops#302", "meta": applied[0]["meta"]}]
        self.assertIs(D.eval_predicate(
            "human(bai7:亲读)", {}, NOW,
            ctx="by940528-sudo/muse-ops#302", board=board)["value"],
            True)
        self.assertIs(D.eval_predicate(
            "human(bai7:亲读)", {}, NOW,
            ctx="by940528-sudo/muse-ops#999", board=board)["value"],
            False)
        self.assertIs(D.eval_predicate(
            "human(bai7:亲读)", {}, NOW)["value"], None)
        self.assertIs(D.eval_predicate(
            "human(bai7:未做)", {}, NOW, board=board)["value"], False)

    def test_done_human_user_relay_and_forgery_guard(self):
        acts = clerk_mod.reconcile_done_human(
            ev("[bai0] /done human:user:亲读"), [], NOW)
        self.assertEqual(acts[0]["kind"], "done-human-row")
        self.assertEqual(acts[0]["row"]["state"], "done")
        self.assertEqual(acts[0]["row"]["owner"], "bai0")
        forged = clerk_mod.reconcile_done_human(
            ev("[bai7] /done human:user:亲读"), [row()], NOW)
        self.assertEqual(forged[0]["kind"], "noop")
        forged2 = clerk_mod.reconcile_done_human(
            ev("[bai7] /done human:bai3:亲读"), [row()], NOW)
        self.assertEqual(forged2[0]["kind"], "noop")
        bad = clerk_mod.reconcile_done_human(ev("[bai7] /done 亲读"),
                                        [row()], NOW)
        self.assertEqual(bad[0]["kind"], "noop")

    def test_close_when_human_contract(self):
        meta = teamlib.fmt_meta({"human_done": json.dumps(
            [{"who": "user", "item": "亲读", "by": "bai0",
              "src": "c501", "at": OLD,
              "ref": "by940528-sudo/muse-ops#302"}],
            ensure_ascii=False)})
        facts = {"issues": [{"repo": "by940528-sudo/muse-ops",
                             "number": 302, "state": "open",
                             "created_at": OLD, "author": "bai0"}]}
        board = [{"id": 10, "owner": "bai0", "state": "done",
                  "ref": "ops#302", "meta": meta, "updated": OLD,
                  "blocked_by": []}]
        contracts = [{"repo": "by940528-sudo/muse-ops", "number": 302,
                      "needs": [], "close_when": ["human(user:亲读)"],
                      "decider": "pool", "origin": ""}]
        out = D.derive(facts, board, contracts, {}, NOW)
        self.assertIn("close", [o["kind"] for o in out["obligations"]])


class SlashScanSurfaceTest(unittest.TestCase):
    def _comment(self, cid, body):
        ts = datetime.fromtimestamp(
            NOW - 600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"id": cid, "body": body, "created_at": ts,
                "author_association": "OWNER",
                "author_login": "by940528-sudo"}

    def test_ops_issue_and_xrepo_pr_surfaces(self):
        ev_scan = {"key": "schedule", "type": "schedule",
                   "repo": "muse-pings", "number": None,
                   "xrepo": {
                       "muse-ops": {
                           "open_prs": [], "open_issues": [],
                           "issue_comments": {"302": [
                               self._comment(601, "[bai7] /hold 等接口")]},
                           "pr_comments": {}},
                       "muse-trpg": {
                           "open_prs": [{"number": 77, "body": ""}],
                           "open_issues": [], "issue_comments": {},
                           "pr_comments": {"77": [
                               self._comment(602,
                                             "[bai3] /handoff 回池说明")]}},
                       "muse-pings": {
                           "open_prs": [], "open_issues": [],
                           "issue_comments": {}, "pr_comments": {}}}}
        rows = [row(), row(id=11, owner="bai3", ref="trpg#77")]
        acts = clerk_mod.reconcile_slash_scan(ev_scan, rows, NOW,
                                         {"bai3": {}, "bai7": {}})
        self.assertEqual([a["kind"] for a in acts],
                         ["hold-row", "handoff-row"])
        self.assertEqual(acts[1]["update"]["set"]["owner"], "pool")

    def test_legacy_commands_not_expanded_to_ops(self):
        ev_scan = {"key": "schedule", "type": "schedule",
                   "repo": "muse-pings", "number": None,
                   "xrepo": {"muse-ops": {
                       "open_prs": [], "open_issues": [],
                       "issue_comments": {"302": [
                           self._comment(603,
                                         "[bai7] /blocked #9 ｜ 等回帖")]},
                       "pr_comments": {}}}}
        acts = clerk_mod.reconcile_slash_scan(ev_scan, [row()], NOW,
                                         {"bai7": {}})
        self.assertEqual(acts, [])


if __name__ == "__main__":
    unittest.main()
