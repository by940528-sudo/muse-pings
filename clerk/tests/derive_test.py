#!/usr/bin/env python3
"""derive 纯函数核心 + 谓词库第一批夹具（ops#292，设计 §2/§9 Phase 1）。

用法：python3 clerk/tests/derive_test.py [-v]
覆盖：六谓词真/假/unknown + 参数解析；陈旧义务两轮回收；池接活两段
排序（含 stale-lease 板行并入后段）；PR 冲突义务全链；去值日路由
（decide/degraded 进池涉事排除、无 duty、bai0/user 进 relay）。
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import derive as D  # noqa: E402
from rules.close import close_rule  # noqa: E402

NOW = 1_800_000_000
OLD = NOW - 7200          # 足够老，越过 5 分钟防抖


def pr(num=1, repo="by940528-sudo/muse-pings", **kw):
    base = {"repo": repo, "number": num, "state": "open", "merged_at": None,
            "base_ref": "main", "head_sha": "abc1234def", "author": "bai1",
            "created_at": OLD, "head_pushed_at": OLD, "mergeable": "clean",
            "verdicts": []}
    base.update(kw)
    return base


def issue(num=10, repo="by940528-sudo/muse-ops", **kw):
    base = {"repo": repo, "number": num, "state": "open",
            "created_at": OLD, "author": "bai0"}
    base.update(kw)
    return base


def run(facts=None, board=None, contracts=None, heartbeats=None,
        now=NOW, prev=None, archived_rows=None):
    return D.derive(facts or {}, board or [], contracts or [],
                    heartbeats or {}, now, prev,
                    archived_rows=archived_rows or [])


def kinds(obs):
    return [o["kind"] for o in obs]


class BroadcastObligationTest(unittest.TestCase):
    """板行 3597：广播板行派生义务带 broadcast 标记且
    claimable_by 恒拒（门铃同判据排除），普通池行不受影响。"""

    def test_broadcast_row_obligation_marked_not_claimable(self):
        board = [
            {"id": 3596, "owner": "pool", "state": "ready",
             "ref": "ops#310", "title": "全队同步件",
             "meta": "broadcast=1", "updated": OLD},
            {"id": 3597, "owner": "pool", "state": "ready",
             "ref": "ops#310", "title": "普通池行", "updated": OLD}]
        r = run(board=board)
        by_ref = {(o["target"]["ref"]): o for o in r["pool"]
                  if o["kind"] == "work"}
        self.assertTrue(by_ref["3596"].get("broadcast"))
        self.assertFalse(D.claimable_by(by_ref["3596"], "bai8", NOW))
        self.assertNotIn("broadcast", by_ref["3597"])
        self.assertTrue(D.claimable_by(by_ref["3597"], "bai8", NOW))


    def test_roster_share_obligations_per_member(self):
        """板行 3831：名册广播行按缺席逐人派份额义务进本人
        收件箱，登记后消解；全齐只派关行义务不派份额。"""
        import doorbell
        import teamlib
        board = [{"id": 3831, "owner": "pool", "state": "ready",
                  "ref": "ops#379", "title": "[全队] 同步",
                  "meta": "broadcast=1;roster=bai1,bai2,bai10;"
                          "shares_done=bai1",
                  "updated": OLD}]
        r = run(board=board)
        share = [o for o in r["obligations"]
                 if str(o.get("subtype") or "").startswith(
                     "broadcast-share:")]
        self.assertEqual(sorted(o["assignee"] for o in share),
                         ["bai10", "bai2"])
        self.assertTrue(all(o["broadcast"] and not o["pool"]
                            for o in share))
        self.assertEqual(
            sorted(m for m, obs in r["inbox"].items()
                   if any(o in share for o in obs)),
            ["bai10", "bai2"])
        self.assertTrue(all(teamlib.obligation_in_inbox(o)
                            for o in share))
        self.assertFalse(any(D.claimable_by(o, o["assignee"], NOW)
                             for o in share))
        board[0]["meta"] = ("broadcast=1;roster=bai1,bai2;"
                            "shares_done=bai1;shares_waived=bai2")
        r2 = run(board=board)
        self.assertFalse([o for o in r2["obligations"]
                          if str(o.get("subtype") or "").startswith(
                              "broadcast-share:")])
        close = [o for o in r2["pool"]
                 if o.get("subtype") == "broadcast-close"]
        self.assertEqual(len(close), 1)
        self.assertEqual(close[0]["missing"], [])


class PredicateTest(unittest.TestCase):
    def ev(self, pred, facts):
        return D.eval_predicate(pred, facts, NOW)["value"]

    def test_pr_merged_base_ref(self):
        dev = {"prs": [pr(332, repo="by940528-sudo/muse-trpg",
                          state="closed", merged_at=OLD, base_ref="dev")]}
        # 合入 base_ref(dev) 即落地，不硬编码 main（§9 目标分支关单）
        self.assertIs(self.ev("pr_merged(by940528-sudo/muse-trpg#332)",
                              dev), True)
        self.assertIs(self.ev(
            "pr_merged(by940528-sudo/muse-trpg#332, into=dev)", dev), True)
        self.assertIs(self.ev(
            "pr_merged(by940528-sudo/muse-trpg#332, into=main)", dev), False)
        self.assertIs(self.ev("pr_merged(by940528-sudo/muse-trpg#999)",
                              dev), None)                    # unknown
        self.assertIs(self.ev("pr_merged(by940528-sudo/muse-trpg#332)",
                              {"prs": [pr(332, repo="by940528-sudo/muse-trpg")]}),
                      False)                                 # 未合

    def test_issue_closed(self):
        f = {"issues": [issue(5, state="closed"), issue(6)]}
        self.assertIs(self.ev("issue_closed(by940528-sudo/muse-ops#5)", f),
                      True)
        self.assertIs(self.ev("issue_closed(by940528-sudo/muse-ops#6)", f),
                      False)
        self.assertIs(self.ev("issue_closed(by940528-sudo/muse-ops#7)", f),
                      None)

    def test_verdict_head_bound(self):
        ok = {"prs": [pr(verdicts=[{"value": "approve", "by": "bai3",
                                    "head_sha": "abc1234", "at": OLD}])]}
        self.assertIs(self.ev("verdict(by940528-sudo/muse-pings#1, approve)",
                              ok), True)
        self.assertIs(self.ev("verdict(by940528-sudo/muse-pings#1, changes)",
                              ok), False)
        stale = {"prs": [pr(verdicts=[{"value": "approve", "by": "bai3",
                                       "head_sha": "old9999", "at": OLD}])]}
        self.assertIs(self.ev("verdict(by940528-sudo/muse-pings#1, approve)",
                              stale), False)     # 旧头 verdict 不算当前头
        self.assertIs(self.ev("verdict(by940528-sudo/muse-pings#1, approve)",
                              {"prs": [pr(verdicts=None)]}), None)
        self.assertIs(self.ev("verdict(by940528-sudo/muse-pings#1, approve)",
                              {"prs": [pr()]}), False)

    def test_time_predicate_banned(self):
        # 板行 3725（ops#526、ops#493 板行 3723 裁 C）：time()
        # 纯日历谓词废止——过去/未来时刻一律 unknown（派
        # degraded 待改），不因到期变真、不因未到期静默等待。
        for pred in (f"time({NOW - 1})", f"time({NOW + 60})",
                     "time(2026-12-13T01:30+09:00)", "time(不是时刻)"):
            r = D.eval_predicate(pred, {}, NOW)
            self.assertIs(r["value"], None, pred)
            self.assertIn("已废止", r["reason"], pred)
        self.assertNotIn("time", D.PREDICATES)
        self.assertIsNone(D.parse_predicate(f"time({NOW - 1})"))

    def test_branch_pushed(self):
        f = {"branches": [{"repo": "by940528-sudo/muse-pings",
                           "branch": "work/bai2/x",
                           "head_pushed_at": NOW - 600}]}
        ref = "branch_pushed(by940528-sudo/muse-pings:work/bai2/x"
        self.assertIs(self.ev(ref + ", within=45m)", f), True)
        self.assertIs(self.ev(ref + ", within=5m)", f), False)
        self.assertIs(self.ev(ref + ")", f), True)   # 默认 45m
        self.assertIs(self.ev(
            "branch_pushed(by940528-sudo/muse-pings:work/bai9/y)", f), None)

    def test_pr_mergeable(self):
        for state, want in (("clean", True), ("dirty", False),
                            ("conflicting", False), ("unknown", None),
                            (None, None)):
            self.assertIs(self.ev(
                "pr_mergeable(by940528-sudo/muse-pings#1)",
                {"prs": [pr(mergeable=state)]}), want, state)
        self.assertIs(self.ev(
            "pr_mergeable(by940528-sudo/muse-pings#1, dirty)",
            {"prs": [pr(mergeable="dirty")]}), True)

    def test_parse(self):
        self.assertIsNone(D.parse_predicate("nope(x)"))
        self.assertIsNone(D.parse_predicate("pr_merged"))
        p = D.parse_predicate(
            {"name": "issue_closed",
             "args": ["by940528-sudo/muse-ops#5"], "kwargs": {}})
        self.assertEqual(p["name"], "issue_closed")
        self.assertIs(self.ev(p, {"issues": [issue(5, state="closed")]}),
                      True)
        # dict 形态 time 同样被拦（不绕字符串解析）
        self.assertIsNone(D.parse_predicate(
            {"name": "time", "args": [str(NOW - 1)], "kwargs": {}}))
        self.assertIs(self.ev(
            {"name": "time", "args": [str(NOW - 1)], "kwargs": {}}, {}),
            None)


class StaleRecycleTest(unittest.TestCase):
    """陈旧义务：对应单已关/已有行时两轮 derive 内消失（§9）。"""

    def contract(self):
        return [{"repo": "by940528-sudo/muse-ops", "number": 10,
                 "needs": [], "origin": "ops#262 §9"}]

    def test_issue_closed_recycles_within_two_rounds(self):
        r1 = run({"issues": [issue()]}, contracts=self.contract())
        self.assertIn("work", kinds(r1["pool"]))
        r2 = run({"issues": [issue(state="closed")]},
                 contracts=self.contract(), prev=r1["state"])
        self.assertTrue(all(o["dissolving"] for o in r2["pool"]))
        r3 = run({"issues": [issue(state="closed")]},
                 contracts=self.contract(), prev=r2["state"])
        self.assertEqual(r3["pool"], [])

    def test_existing_row_covers_issue_work(self):
        board = [{"id": 7, "owner": "bai3", "state": "doing",
                  "ref": "by940528-sudo/muse-ops#10", "title": "在办",
                  "updated": OLD, "lease_until": NOW + 3600}]
        r = run({"issues": [issue()]}, board=board,
                contracts=self.contract())
        self.assertNotIn("work", kinds(r["pool"]))
        self.assertIn("work", kinds(r["inbox"]["bai3"]))

    def test_close_when_all_true_close_obligation_and_action(self):
        contracts = [{"repo": "by940528-sudo/muse-ops", "number": 10,
                      "close_when": [
                          "pr_merged(by940528-sudo/muse-trpg#332)"]}]
        # 单早于 PR 创建（时间门 ops#467：PR 须晚于单子才作证据）
        facts = {"issues": [issue(created_at=OLD - 7200)],
                 "prs": [pr(332, repo="by940528-sudo/muse-trpg",
                            state="closed", merged_at=OLD, base_ref="dev")]}
        r1 = run(facts, contracts=contracts)
        self.assertIn("close", kinds(r1["pool"]))
        self.assertEqual(r1["actions"], [])      # A 级须稳定 ≥2 次
        r2 = run(facts, contracts=contracts, prev=r1["state"])
        self.assertEqual([a["kind"] for a in r2["actions"]], ["close-issue"])


class CalendarWaitBanTest(unittest.TestCase):
    """板行 3725 合同层：time() needs/close_when 被拦、事件
    needs 假不派真派、已撤行不抑制重派、单关后不重派。"""

    def contract(self, **kw):
        c = {"repo": "by940528-sudo/muse-ops", "number": 493,
             "needs": [], "origin": "by940528-sudo/muse-ops#493"}
        c.update(kw)
        return [c]

    def test_time_needs_degraded_not_work_even_when_due(self):
        for when in (NOW - 86400, NOW + 86400):
            r = run({"issues": [issue(493)]},
                    contracts=self.contract(needs=[f"time({when})"]))
            self.assertNotIn("work", kinds(r["pool"]), when)
            deg = [o for o in r["pool"] if o["kind"] == "degraded"]
            self.assertEqual(len(deg), 1, when)
            self.assertIn("已废止", deg[0]["evidence"])

    def test_time_close_when_never_closes(self):
        r = run({"issues": [issue(493)]},
                contracts=self.contract(
                    close_when=[f"time({NOW - 86400})"]))
        self.assertNotIn("close", kinds(r["pool"]))
        self.assertNotIn("work", kinds(r["pool"]))
        self.assertIn("degraded", kinds(r["pool"]))
        self.assertEqual(r["actions"], [])

    def test_event_needs_false_no_work_true_work(self):
        needs = ["issue_closed(by940528-sudo/muse-ops#20)"]
        r = run({"issues": [issue(493), issue(20)]},
                contracts=self.contract(needs=needs))
        self.assertNotIn("work", kinds(r["pool"]))
        r = run({"issues": [issue(493), issue(20, state="closed")]},
                contracts=self.contract(needs=needs))
        self.assertIn("work", kinds(r["pool"]))

    def test_cancelled_row_does_not_suppress_rederive(self):
        # 裁 C 不采 B：已撤行本身不作抑制键。板行 4456
        # （4454 裁定）后判读分两形态：cancelled 实质行是
        # 唯一实质行时待关成立（dependency_terminal 含
        # cancelled，文员直关同口径），不派 work、notes
        # 有待关缺环；cancelled 行非实质行（巡查机制行）
        # 时待关不成立，needs 全真照常派 work——抑制来自
        # 待关判据，不是 cancelled 标记本身。
        board = [{"id": 3293, "owner": "pool", "state": "done",
                  "ref": "ops#493", "title": "已撤观测核对行",
                  "updated": OLD, "meta": "cancelled_by=bai8"}]
        r = run({"issues": [issue(493)]}, board=board,
                contracts=self.contract())
        self.assertNotIn("work", kinds(r["pool"]))
        self.assertTrue(any("待关成立" in n for n in r["notes"]),
                        r["notes"])
        board[0]["src"] = "patrol-stale-row:3293"
        r = run({"issues": [issue(493)]}, board=board,
                contracts=self.contract())
        self.assertIn("work", kinds(r["pool"]))

    def test_closed_issue_not_rederived(self):
        # ops#493 关单后：合同仍在册也不再派生任何义务。
        r = run({"issues": [issue(493, state="closed")]},
                contracts=self.contract())
        self.assertEqual(
            [o for o in r["pool"]
             if "493" in str(o["target"].get("ref"))], [])


class PoolOrderTest(unittest.TestCase):
    """池接活两段排序：PR 段产生升序，再工单/板行段（§2.4 第 3 点）。"""

    def test_two_segment_order_with_stale_lease_board(self):
        facts = {"prs": [pr(2, created_at=NOW - 1000),
                         pr(1, created_at=NOW - 3000)],
                 "issues": [issue(10, created_at=NOW - 5000)]}
        board = [{"id": 9, "owner": "bai4", "state": "doing", "title": "旧租约",
                  "updated": OLD, "lease_until": NOW - 6000}]  # 最早产生
        contracts = [{"repo": "by940528-sudo/muse-ops", "number": 10,
                      "needs": []}]
        r = run(facts, board=board, contracts=contracts)
        got = [(o["kind"], o["target"]["ref"]) for o in r["pool"]]
        self.assertEqual(got, [
            ("review", "by940528-sudo/muse-pings#1"),
            ("review", "by940528-sudo/muse-pings#2"),
            ("stale-lease", "9"),        # 板行并入后段，不因最早抢 PR 段
            ("work", "by940528-sudo/muse-ops#10")])

    def test_same_moment_tiebreak_by_id_deterministic(self):
        facts = {"prs": [pr(3, created_at=OLD), pr(4, created_at=OLD)]}
        a = [o["id"] for o in run(facts)["pool"]]
        b = [o["id"] for o in run(facts)["pool"]]
        self.assertEqual(a, b)


class ConflictTest(unittest.TestCase):
    """PR 冲突义务全链（§2.4 第 4 点 / §9 行为回归）。"""

    def dirty(self, **kw):
        return {"prs": [pr(mergeable="dirty", mergeable_since=NOW, **kw)]}

    def test_dirty_two_rounds_derives_and_suspends_review(self):
        r1 = run(self.dirty())
        self.assertNotIn("conflict", kinds(r1["obligations"]))  # 防抖首轮
        r2 = run(self.dirty(), prev=r1["state"])
        self.assertIn("conflict", kinds(r2["inbox"]["bai1"]))   # 作者收件箱
        self.assertNotIn("review", kinds(r2["pool"]))           # 审查挂起
        self.assertEqual(len(r2["suspended"]), 1)
        self.assertIn("解冲突后恢复审查建议",
                      r2["suspended"][0]["suspend_reason"])

    def test_conflict_tight_after_unblock_in_author_inbox(self):
        board = [{"id": 1, "owner": "bai1", "state": "doing", "title": "阻塞行",
                  "updated": OLD, "lease_until": NOW + 3600},
                 {"id": 2, "owner": "bai3", "state": "ready", "title": "等待行",
                  "updated": OLD, "blocked_by": [1]}]
        facts = {"prs": [pr(mergeable="dirty",
                            mergeable_since=NOW - 1000)]}
        facts["prs"][0]["verdicts"] = [
            {"value": "changes", "by": "bai3", "head_sha": "abc1234",
             "at": OLD}]
        r = run(facts, board=board)
        self.assertEqual(kinds(r["inbox"]["bai1"])[:3],
                         ["unblock", "conflict", "rework"])

    def test_clean_recovers_review_original_created(self):
        r1 = run(self.dirty())
        r2 = run(self.dirty(), prev=r1["state"])
        clean = {"prs": [pr(mergeable="clean")]}
        r3 = run(clean, prev=r2["state"])
        review = [o for o in r3["pool"] if o["kind"] == "review"]
        self.assertEqual(len(review), 1)                 # clean 恢复呈现
        self.assertEqual(review[0]["created_at"], OLD)   # 不重置排队位置
        r4 = run(clean, prev=r3["state"])
        self.assertNotIn("conflict", kinds(r4["obligations"]))

    def test_unknown_mergeable_no_false_conflict(self):
        r = run({"prs": [pr(mergeable="unknown")]})
        self.assertNotIn("conflict", kinds(r["obligations"]))
        self.assertIn("review", kinds(r["pool"]))        # 审查不挂起

    def test_author_absent_conflict_to_pool(self):
        facts = {"prs": [pr(mergeable="dirty", mergeable_since=OLD)]}
        r = run(facts, heartbeats={"bai1": {"at": NOW - 7200}})
        conflict = [o for o in r["pool"] if o["kind"] == "conflict"]
        self.assertEqual(len(conflict), 1)
        self.assertFalse(D.claimable_by(conflict[0], "bai1"))

    def test_claimed_conflict_withdraws_from_pool(self):
        facts = {"prs": [pr(mergeable="dirty", mergeable_since=OLD)]}
        board = [{"id": 7, "owner": "bai11", "state": "doing",
                  "title": "[冲突] 认领", "kind": "conflict",
                  "ref": "by940528-sudo/muse-pings#1",
                  "src": "derive-conflict-pings-1",
                  "updated": NOW, "lease_until": NOW + 3600}]
        r = run(facts, board=board,
                heartbeats={"bai1": {"at": NOW - 7200}})
        self.assertNotIn("conflict", kinds(r["pool"]))
        self.assertIn("conflict", kinds(r["inbox"]["bai11"]))


class ReviewChainTest(unittest.TestCase):
    def test_changes_rework_then_new_head_rereview(self):
        v = [{"value": "changes", "by": "bai3", "head_sha": "abc1234",
              "at": OLD}]
        r = run({"prs": [pr(verdicts=v)]})
        self.assertIn("rework", kinds(r["inbox"]["bai1"]))
        new_head = pr(verdicts=v, head_sha="fff9999eee",
                      head_pushed_at=NOW - 1000)
        r2 = run({"prs": [new_head]})
        self.assertIn("re-review", kinds(r2["pool"]))
        self.assertFalse(D.claimable_by(r2["pool"][0], "bai1"))  # 作者除外

    def test_body_rework_signal_rereview_same_head(self):
        # ops#600 同形态（trpg#422）：changes 绑当前头＋作者
        # rework 回执＋头未变 -> re-review 进池、作者 excluded
        # 且不可认领、无 rework、无 merge-ready；同事实重跑
        # 义务 id 不变只一条（幂等）。
        v = [{"value": "changes", "by": "bai3", "head_sha": "abc1234",
              "at": OLD}]
        fact = pr(verdicts=v,
                  rework_done=[{"by": "bai1", "at": OLD + 600}])
        r = run({"prs": [fact]})
        pool = [o for o in r["pool"] if o["kind"] == "re-review"]
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0]["subtype"], "rework-done")
        self.assertIn("bai1", pool[0]["excluded"])
        self.assertFalse(D.claimable_by(pool[0], "bai1", NOW))
        self.assertTrue(D.claimable_by(pool[0], "bai3", NOW))
        self.assertNotIn("rework", kinds(r["obligations"]))
        self.assertFalse(any(o["subtype"] == "merge-ready"
                             for o in r["obligations"]))
        r2 = run({"prs": [fact]})
        pool2 = [o for o in r2["pool"] if o["kind"] == "re-review"]
        self.assertEqual([o["id"] for o in pool2], [pool[0]["id"]])

    def test_body_rework_no_signal_stays_rework(self):
        # 无回执/回执早于 verdict/非作者回执/作者身份未知/
        # 事实未取到：只出 rework 给作者，不派 re-review。
        v = [{"value": "changes", "by": "bai3", "head_sha": "abc1234",
              "at": OLD}]
        cases = [
            ("无回执", pr(verdicts=v, rework_done=[])),
            ("事实未取到", pr(verdicts=v, rework_done=None)),
            ("缺键", pr(verdicts=v)),
            ("早于 verdict", pr(verdicts=v, rework_done=[
                {"by": "bai1", "at": OLD - 60}])),
            ("同刻不算晚于", pr(verdicts=v, rework_done=[
                {"by": "bai1", "at": OLD}])),
            ("非作者", pr(verdicts=v, rework_done=[
                {"by": "bai3", "at": OLD + 600}])),
            ("回执身份未知", pr(verdicts=v, rework_done=[
                {"by": "", "at": OLD + 600}])),
            ("作者身份未知", pr(verdicts=v, author="",
                                rework_done=[
                                    {"by": "bai1",
                                     "at": OLD + 600}])),
        ]
        for name, fact in cases:
            with self.subTest(name):
                r = run({"prs": [fact]})
                self.assertIn("rework", kinds(r["obligations"]))
                self.assertNotIn("re-review", kinds(r["pool"]))

    def test_body_rework_second_cycle_not_blocked_by_done_row(self):
        # 同头多轮：首轮 re-review 已认领 done 后再被 changes
        # 打回、作者再回执——新周期义务 id 不同、照常进池，
        # 上一轮 done 行不挡（防 PR 再次静默）；本周期 done
        # 行则挡本周期重派（幂等）。
        v1 = [{"value": "changes", "by": "bai3",
               "head_sha": "abc1234", "at": OLD}]
        fact1 = pr(verdicts=v1,
                   rework_done=[{"by": "bai1", "at": OLD + 600}])
        first = [o for o in run({"prs": [fact1]})["pool"]
                 if o["kind"] == "re-review"][0]
        done_row = {"id": 9001, "owner": "bai3", "state": "done",
                    "ref": "pings#1", "kind": "review",
                    "src": "derive-review-pings-1",
                    "title": "[复审] pings#1",
                    "meta": f"obligation={first['id']};"
                            "obligation_head=abc1234def;"
                            f"claimed_at={OLD + 900}",
                    "updated": OLD + 1200}
        r_same = run({"prs": [fact1]}, board=[done_row])
        self.assertNotIn("re-review", kinds(r_same["pool"]))
        v2 = v1 + [{"value": "changes", "by": "bai3",
                    "head_sha": "abc1234", "at": OLD + 1800}]
        fact2 = pr(verdicts=v2,
                   rework_done=[{"by": "bai1", "at": OLD + 600},
                                {"by": "bai1", "at": OLD + 2400}])
        r2 = run({"prs": [fact2]}, board=[done_row])
        pool = [o for o in r2["pool"] if o["kind"] == "re-review"]
        self.assertEqual(len(pool), 1)
        self.assertNotEqual(pool[0]["id"], first["id"])

    def test_approve_merge_ready_to_reviewer(self):
        # 单审 approve 仍 merge-ready（正例），且义务带 origin=PR 链接
        v = [{"value": "approve", "by": "bai3", "head_sha": "abc1234",
              "at": OLD}]
        r = run({"prs": [pr(verdicts=v)]})
        self.assertEqual(kinds(r["inbox"]["bai3"]), ["review"])
        ob = r["inbox"]["bai3"][0]
        self.assertEqual(ob["subtype"], "merge-ready")
        self.assertEqual(
            ob["origin"],
            "https://github.com/by940528-sudo/muse-pings/pull/1")

    def maintainer_pr(self, approvers=("bai8",)):
        return pr(90, repo="by940528-sudo/sword-world-2-5",
                  author="bai3", head_sha="d75f51ec123",
                  base_ref="sw25-convert-v1",
                  changed_files=["sw25/foundation/x.md"],
                  verdicts=[{"value": "approve", "by": by,
                             "head_sha": "d75f51ec",
                             "at": OLD + i * 60}
                            for i, by in enumerate(approvers)])

    def maintainer_row(self, **kw):
        base = {"id": 7570, "owner": "bai2", "state": "ready",
                "ref": "sw#90", "kind": "work", "updated": OLD,
                "title": "[维护人合入] sword-world-2-5#90 "
                         "approve@d75f51ec team merge合入"}
        base.update(kw)
        return base

    def test_maintainer_live_row_suppresses_approver_merge(self):
        # 板行 7580（by940528-sudo/sword-world-2-5#90 实证）：维护人型 PR 单审 approve
        # by bai8、维护人合入行 7570 已 ready 归 bai2——
        # approver 收件箱不得再得 team merge 必拒的合入
        # 义务，维护人义务由既有行承接不丢失。
        r = run({"prs": [self.maintainer_pr()]},
                board=[self.maintainer_row()])
        self.assertFalse(any(o["subtype"] == "merge-ready"
                             for o in r["obligations"]))
        self.assertNotIn("bai8", r["inbox"])
        self.assertTrue(any("7570" in n and "维护人" in n
                            for n in r["notes"]), r["notes"])

    def test_maintainer_done_row_merge_ready_to_maintainer(self):
        # 无未结维护人行时改派维护人（done 行 owner 兜底
        # 维护人集合，同合入正门判据）：双 approve 含维护
        # 人时合入义务归维护人、不归第二审者；仅他人单审
        # 时维护人义务保留（先落本人 approve 再合入）。
        row = self.maintainer_row(state="done")
        r = run({"prs": [self.maintainer_pr(("bai8", "bai2"))]},
                board=[row])
        obs = [o for o in r["obligations"]
               if o["subtype"] == "merge-ready"]
        self.assertEqual([o["assignee"] for o in obs], ["bai2"])
        r = run({"prs": [self.maintainer_pr()]}, board=[row])
        obs = [o for o in r["obligations"]
               if o["subtype"] == "merge-ready"]
        self.assertEqual([o["assignee"] for o in obs], ["bai2"])
        self.assertIn("维护人", obs[0]["evidence"])
        self.assertNotIn("bai8", r["inbox"])

    def test_maintainer_unknown_pool_not_approver_inbox(self):
        # foundation 面但派生面无维护人行可认维护人：
        # 合入义务进池待登记维护人，不进 approver 收件箱，
        # approver 亦不可认领（正门必拒）。
        r = run({"prs": [self.maintainer_pr()]})
        self.assertNotIn("bai8", r["inbox"])
        pool = [o for o in r["pool"]
                if o["subtype"] == "merge-ready"]
        self.assertEqual(len(pool), 1)
        self.assertIn("登记维护人", pool[0]["evidence"])
        self.assertFalse(D.claimable_by(pool[0], "bai8", NOW))
        self.assertFalse(D.claimable_by(pool[0], "bai3", NOW))

    def test_maintainer_sole_approver_needs_other_review(self):
        # 维护人自审不替代提案审查：仅维护人 approve 时
        # 不派 merge-ready，改派第二审进池（排除作者/
        # 维护人）。
        r = run({"prs": [self.maintainer_pr(("bai2",))]},
                board=[self.maintainer_row(state="done")])
        self.assertFalse(any(o["subtype"] == "merge-ready"
                             for o in r["obligations"]))
        pool = [o for o in r["pool"]
                if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertFalse(D.claimable_by(pool[0], "bai2", NOW))
        self.assertTrue(D.claimable_by(pool[0], "bai8", NOW))

    def second_row(self, **kw):
        base = {"id": 2968, "owner": "pool", "state": "ready",
                "ref": "pings#1", "kind": "review", "updated": OLD,
                "title": "[复核] PR #1 池两审第二审（须不同人）"}
        base.update(kw)
        return base

    def first_approve(self):
        return [{"value": "approve", "by": "bai7",
                 "head_sha": "abc1234", "at": OLD}]

    def test_first_approve_with_pool_second_row_not_merge_ready(self):
        # 板行 2976 实证形态：作者 bai1、首审 bai7 approve、复核行
        # 2968 在池——不回派首审 merge，改派池第二审且排除作者/首审
        r = run({"prs": [pr(verdicts=self.first_approve())]},
                board=[self.second_row()])
        self.assertNotIn("bai7", r["inbox"])
        self.assertFalse(any(o["subtype"] == "merge-ready"
                             for o in r["obligations"]))
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertIn("待第二审不同人", pool[0]["evidence"])
        self.assertEqual(
            pool[0]["origin"],
            "https://github.com/by940528-sudo/muse-pings/pull/1")
        self.assertFalse(D.claimable_by(pool[0], "bai1"))   # 作者
        self.assertFalse(D.claimable_by(pool[0], "bai7"))   # 首审
        self.assertTrue(D.claimable_by(pool[0], "bai5"))    # 不同人

    def test_second_row_ref_related_issue_title_pr_no_duplicate(self):
        # 板行 7016（ops#819 实证）：手工复核行 ref 挂关联单
        # ops#816、标题写 PR 号 ops#819 且已被 bai4 认领——
        # 派生须认其为覆盖行，义务定向认领者 bai4，不再派
        # 池二审（多余二审行 6968 形态）；claim 消解面
        # second_pending 同判据认标题引用。
        row = self.second_row(
            id=6944, owner="bai4", state="doing", ref="ops#816",
            title="[复核] ops#819 大件第二审（关联单 ops#816）")
        fact = pr(819, repo="by940528-sudo/muse-ops",
                  verdicts=self.first_approve(),
                  changed_files=["spec/BRIEF.md"])
        r = run({"prs": [fact]}, board=[row])
        self.assertFalse(any(
            o["subtype"] == "second-review" for o in r["pool"]))
        obs = [o for o in r["inbox"].get("bai4", [])
               if o["subtype"] == "second-review"]
        self.assertEqual(len(obs), 1)
        self.assertEqual(obs[0].get("claimed_row"), 6944)
        _d, _why, info = D.review_obligation_dissolved(
            fact, board=[row], subtype="second-review")
        self.assertTrue(info["second_pending"])

    def test_head_pusher_excluded_second_and_first_review(self):
        # 板行 3462 实证形态：作者 bai1、推头者 bai2（解冲突
        # 推当前头）、首审 bai7——第二审 excluded 含三人，推头
        # 者不可认领且不进定向呈现，适格者可认领；作者/首审
        # 排除不变。首审阶段同口径（推头者不审自己推的头）。
        r = run({"prs": [pr(verdicts=self.first_approve(),
                            head_pusher="bai2")]},
                board=[self.second_row()],
                heartbeats={m: {"at": NOW} for m in
                            ("bai2", "bai5", "bai9")})
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertEqual(sorted(pool[0]["excluded"]),
                         ["bai1", "bai2", "bai7"])
        self.assertNotIn("bai2", pool[0].get("presented_to") or [])
        self.assertFalse(D.claimable_by(pool[0], "bai2", NOW))
        self.assertFalse(D.claimable_by(pool[0], "bai1", NOW))
        self.assertFalse(D.claimable_by(pool[0], "bai7", NOW))
        self.assertTrue(D.claimable_by(pool[0], "bai5", NOW))
        r = run({"prs": [pr(head_pusher="bai2")]},
                heartbeats={m: {"at": NOW} for m in
                            ("bai2", "bai5", "bai9")})
        pool = [o for o in r["pool"] if o["kind"] == "review"]
        self.assertEqual(len(pool), 1)
        self.assertEqual(sorted(pool[0]["excluded"]), ["bai1", "bai2"])
        self.assertNotIn("bai2", pool[0].get("presented_to") or [])
        self.assertFalse(D.claimable_by(pool[0], "bai2", NOW))
        self.assertTrue(D.claimable_by(pool[0], "bai5", NOW))

    def test_prior_verdict_authors_excluded_second_review(self):
        # 板行 3577 实证形态（pings#178）：作者 bai1、首审 bai3
        # 对旧头 changes、返工新头后 bai7 approve 当前头——
        # 第二审 excluded 含历任 verdict 作者 bai3，不得再充
        # 第二审；适格者照常认领。旧头 approver 同口径。
        v = [{"value": "changes", "by": "bai3",
              "head_sha": "old1111", "at": OLD},
             {"value": "approve", "by": "bai7",
              "head_sha": "abc1234", "at": OLD + 600}]
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()],
                heartbeats={m: {"at": NOW} for m in
                            ("bai3", "bai5", "bai9")})
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertEqual(sorted(pool[0]["excluded"]),
                         ["bai1", "bai3", "bai7"])
        self.assertNotIn("bai3", pool[0].get("presented_to") or [])
        self.assertFalse(D.claimable_by(pool[0], "bai3", NOW))
        self.assertTrue(D.claimable_by(pool[0], "bai5", NOW))
        # claim 现查面同判据：dissolved info.excluded 含 bai3
        _d, _why, info = D.review_obligation_dissolved(
            pr(verdicts=v), board=[self.second_row()],
            subtype="second-review")
        self.assertIn("bai3", info["excluded"])
        # 旧头 approver（bai3 先 approve 旧头、bai7 approve
        # 当前头）同样不得充第二审
        v2 = [{"value": "approve", "by": "bai3",
               "head_sha": "old1111", "at": OLD},
              {"value": "approve", "by": "bai7",
               "head_sha": "abc1234", "at": OLD + 600}]
        r = run({"prs": [pr(verdicts=v2)]}, board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertIn("bai3", pool[0]["excluded"])
        self.assertFalse(D.claimable_by(pool[0], "bai3", NOW))

    def test_prior_reviewer_rereview_and_confirm_not_excluded(self):
        # 对齐两条既有路径：①re-review 阶段打回者复审新头
        # 不排除；②确认复核原复核者不排除（须本人确认），
        # 其余历任（首审 bai7）仍排除。
        v = [{"value": "changes", "by": "bai3",
              "head_sha": "old1111", "at": OLD}]
        r = run({"prs": [pr(verdicts=v, head_sha="fff9999eee",
                            head_pushed_at=NOW - 1000)]})
        pool = [o for o in r["pool"] if o["kind"] == "re-review"]
        self.assertEqual(len(pool), 1)
        self.assertNotIn("bai3", pool[0]["excluded"])
        self.assertTrue(D.claimable_by(pool[0], "bai3", NOW))
        r = run({"prs": [pr(verdicts=self.confirm_verdicts(NOW - 600))]},
                board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0]["confirm_reviewer"], "bai5")
        self.assertNotIn("bai5", pool[0]["excluded"])
        self.assertIn("bai7", pool[0]["excluded"])
        self.assertTrue(D.claimable_by(pool[0], "bai5", NOW))

    def test_head_pusher_misclaimed_row_stays_pool(self):
        # 推头者已误认领复核/首审行：义务不定向误认领者，
        # 留池供适格者（在途纠正，与确认复核误认领同口径）。
        r = run({"prs": [pr(verdicts=self.first_approve(),
                            head_pusher="bai2")]},
                board=[self.second_row(owner="bai2", state="doing",
                                       lease_until=NOW + 3600)])
        self.assertNotIn("bai2", r["inbox"])
        self.assertIn("second-review",
                      [o["subtype"] for o in r["pool"]])
        row = {"id": 2970, "owner": "bai2", "state": "doing",
               "ref": "pings#1", "kind": "review", "updated": OLD,
               "lease_until": NOW + 3600, "title": "[审] PR #1"}
        r = run({"prs": [pr(head_pusher="bai2")]}, board=[row])
        self.assertNotIn("bai2", r["inbox"])
        self.assertIn("review", kinds(r["pool"]))

    def test_first_approve_claimed_second_row_directed(self):
        r = run({"prs": [pr(verdicts=self.first_approve())]},
                board=[self.second_row(owner="bai5", state="doing",
                                       lease_until=NOW + 3600)])
        self.assertNotIn("bai7", r["inbox"])
        obs = r["inbox"]["bai5"]
        self.assertEqual([o["subtype"] for o in obs], ["second-review"])
        self.assertEqual(obs[0]["claimed_row"], 2968)

    def test_second_approve_merge_ready_to_second_reviewer(self):
        v = self.first_approve() + [
            {"value": "approve", "by": "bai5", "head_sha": "abc1234",
             "at": OLD + 60}]
        # 复核行尚在池（残留）也不挡第二审已过的 merge-ready
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()])
        obs = r["inbox"]["bai5"]
        self.assertEqual([o["subtype"] for o in obs], ["merge-ready"])
        self.assertNotIn("bai7", r["inbox"])

    def test_approve_final_and_done_second_row_merge_ready(self):
        v = [{"value": "approve-final", "by": "bai7",
              "head_sha": "abc1234", "at": OLD}]
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()])
        self.assertEqual(r["inbox"]["bai7"][0]["subtype"], "merge-ready")
        r = run({"prs": [pr(verdicts=self.first_approve())]},
                board=[self.second_row(state="done")])
        self.assertEqual(r["inbox"]["bai7"][0]["subtype"], "merge-ready")

    def test_legacy_second_row_without_kind_recognized(self):
        # 存量复核行 kind 为空：[复核] 不在审查标题前缀表内，
        # is_second_review_row 须独立认出，不误派首审 merge
        r = run({"prs": [pr(verdicts=self.first_approve())]},
                board=[self.second_row(kind="")])
        self.assertNotIn("bai7", r["inbox"])
        self.assertIn("second-review",
                      [o["subtype"] for o in r["pool"]])

    def test_fushen_title_second_row_not_merge_ready(self):
        # 板行 3117 实证形态（板行 3100/pings#140）：二审行标题以
        # [复审] 开头、首审已 approve——derive 须派第二审义务进池
        # （排除作者/首审），不向首审派 merge-ready；[复核/二审]
        # 变体同判。
        for title in ("[复审] PR #1 池两审复核（须不同人）",
                      "[复核/二审] PR #1 池两审第二审"):
            r = run({"prs": [pr(verdicts=self.first_approve())]},
                    board=[self.second_row(title=title)])
            self.assertNotIn("bai7", r["inbox"], title)
            self.assertFalse(any(o["subtype"] == "merge-ready"
                                 for o in r["obligations"]), title)
            pool = [o for o in r["pool"]
                    if o["subtype"] == "second-review"]
            self.assertEqual(len(pool), 1, title)
            self.assertFalse(D.claimable_by(pool[0], "bai1"), title)
            self.assertFalse(D.claimable_by(pool[0], "bai7"), title)
            self.assertTrue(D.claimable_by(pool[0], "bai5"), title)

    def test_stale_head_second_approve_not_counted(self):
        v = self.first_approve() + [
            {"value": "approve", "by": "bai5", "head_sha": "old9999",
             "at": OLD + 60}]
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()])
        self.assertFalse(any(o["subtype"] == "merge-ready"
                             for o in r["obligations"]))
        self.assertIn("second-review",
                      [o["subtype"] for o in r["pool"]])

    def confirm_verdicts(self, approve_at):
        # 板行 3312/3308 实证形态：作者 bai1、首审 bai7 approve
        # 旧头、原复核者 bai5 同头 changes 打回、返工新头后
        # bai7 首审复审 approve 当前头——第二审是确认复核，
        # 不是普通池两审。
        return [
            {"value": "approve", "by": "bai7", "head_sha": "old1111",
             "at": OLD},
            {"value": "changes", "by": "bai5", "head_sha": "old1111",
             "at": OLD + 60},
            {"value": "approve", "by": "bai7", "head_sha": "abc1234",
             "at": approve_at}]

    def test_confirm_review_targeted_to_original_reviewer(self):
        # 样本一＋二：未超时只定向呈现原复核者且其可认领；
        # 他人（bai9）不可认领且硬拒原因明示原复核者。
        r = run({"prs": [pr(verdicts=self.confirm_verdicts(NOW - 600))]},
                board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        ob = pool[0]
        self.assertEqual(ob["confirm_reviewer"], "bai5")
        self.assertEqual(ob["presentation"], "targeted")
        self.assertEqual(ob["presented_to"], ["bai5"])
        self.assertIn("确认复核阶段", ob["evidence"])
        self.assertTrue(D.claimable_by(ob, "bai5", NOW))
        self.assertFalse(D.claimable_by(ob, "bai9", NOW))
        self.assertFalse(D.claimable_by(ob, "bai7", NOW))   # 首审
        self.assertFalse(D.claimable_by(ob, "bai1", NOW))   # 作者
        block = D.teamlib.confirm_review_block(ob, "bai9", NOW)
        self.assertIn("原复核者 bai5", block)
        self.assertIsNone(D.teamlib.confirm_review_block(ob, "bai5", NOW))

    def test_confirm_reviewer_in_row_meta_excluded_not_targeted(self):
        # 板行 4746 实证形态：手工复核行 meta excluded 列全
        # 历任含原复核者 bai5（另含 meta 独有 bai9），claim
        # 硬门拒 bai5——呈现不得再定向 bai5 确认复核，
        # claimable 与 claim 同判据，落普通第二审池供适格者。
        r = run({"prs": [pr(verdicts=self.confirm_verdicts(NOW - 600))]},
                board=[self.second_row(meta="excluded=bai5,bai9")])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        ob = pool[0]
        self.assertNotIn("confirm_reviewer", ob)
        self.assertIn("bai5", ob["excluded"])
        self.assertIn("bai9", ob["excluded"])  # meta 独有名字并入
        self.assertNotIn("bai5", ob["presented_to"])
        self.assertNotIn("bai9", ob["presented_to"])
        self.assertNotIn("待原复核者 bai5 确认", ob["evidence"])
        self.assertIn("meta excluded", ob["evidence"])
        self.assertFalse(D.claimable_by(ob, "bai5", NOW))
        self.assertFalse(D.claimable_by(ob, "bai9", NOW))
        self.assertFalse(D.claimable_by(ob, "bai7", NOW))   # 首审
        self.assertFalse(D.claimable_by(ob, "bai1", NOW))   # 作者
        self.assertTrue(D.claimable_by(ob, "bai8", NOW))    # 适格者
        import teamlib
        self.assertEqual(teamlib.claimable_pool([ob], "bai5", NOW), [])
        self.assertEqual(
            [o["id"] for o in teamlib.claimable_pool([ob], "bai8", NOW)],
            [ob["id"]])

    def test_first_review_row_meta_excluded_merged(self):
        # 整类：首审池行 meta 独有名字同并入派生 excluded，
        # 不呈现为可认领（claim 硬门同名单）；认领者本人在
        # 名单内按误认领留池、不定向其收件箱。
        row = {"id": 4747, "owner": "pool", "state": "ready",
               "ref": "pings#1", "kind": "review", "updated": OLD,
               "title": "[审] PR #1", "meta": "excluded=bai9"}
        r = run({"prs": [pr()]}, board=[row])
        pool = [o for o in r["pool"] if o["kind"] == "review"]
        self.assertEqual(len(pool), 1)
        self.assertIn("bai9", pool[0]["excluded"])
        self.assertFalse(D.claimable_by(pool[0], "bai9", NOW))
        self.assertTrue(D.claimable_by(pool[0], "bai8", NOW))
        row2 = dict(row, owner="bai9", state="doing",
                    lease_until=NOW + 3600)
        r2 = run({"prs": [pr()]}, board=[row2])
        self.assertNotIn("bai9", r2["inbox"])
        self.assertIn("review", kinds(r2["pool"]))

    def test_confirm_review_misclaimed_row_not_directed(self):
        # 存量复核行已被非原复核者误认领：义务不定向误认领者，
        # 仍回池定向原复核者（板行 3308 形态的在途纠正）。
        r = run({"prs": [pr(verdicts=self.confirm_verdicts(NOW - 600))]},
                board=[self.second_row(owner="bai9", state="doing",
                                       lease_until=NOW + 3600)])
        self.assertNotIn("bai9", r["inbox"])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0]["presented_to"], ["bai5"])

    def test_confirm_review_expands_after_timeout(self):
        # 样本三：首审复审 approve 已超 30 分钟扩呈现时点，
        # 全体适格成员可认领（作者/首审恒排除不变）。
        r = run({"prs": [pr(verdicts=self.confirm_verdicts(OLD + 120))]},
                board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        ob = pool[0]
        self.assertEqual(ob["confirm_reviewer"], "bai5")
        self.assertEqual(ob["presentation"], "expanded")
        self.assertTrue(D.claimable_by(ob, "bai9", NOW))
        self.assertTrue(D.claimable_by(ob, "bai5", NOW))
        self.assertFalse(D.claimable_by(ob, "bai7", NOW))
        self.assertFalse(D.claimable_by(ob, "bai1", NOW))
        self.assertIsNone(D.teamlib.confirm_review_block(ob, "bai9", NOW))

    def test_confirm_review_unbound_changes_by_sequence(self):
        # 板行 3312 首审打回必改 3：changes 无绑头 sha 时以
        # 时序＋身份判确认阶段（先行 approve→无绑头 changes→
        # 首审复审 approve 当前头），不进普通池。
        v = [{"value": "approve", "by": "bai7", "head_sha": "old1111",
              "at": OLD},
             {"value": "changes", "by": "bai5", "at": OLD + 60},
             {"value": "approve", "by": "bai7", "head_sha": "abc1234",
              "at": NOW - 600}]
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0]["confirm_reviewer"], "bai5")
        self.assertEqual(pool[0]["presented_to"], ["bai5"])
        self.assertTrue(D.claimable_by(pool[0], "bai5", NOW))
        self.assertFalse(D.claimable_by(pool[0], "bai9", NOW))

    def test_confirm_review_mixed_bound_by_sequence(self):
        # 板行 3312 复审打回必改 2：混合绑头——先行 approve
        # 无绑头、changes 绑旧头，与 changes 无绑头同类，
        # 时序＋身份判确认阶段定向原复核者。
        v = [{"value": "approve", "by": "bai7", "at": OLD},
             {"value": "changes", "by": "bai5", "head_sha": "old1111",
              "at": OLD + 60},
             {"value": "approve", "by": "bai7", "head_sha": "abc1234",
              "at": NOW - 600}]
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0]["confirm_reviewer"], "bai5")
        self.assertEqual(pool[0]["presented_to"], ["bai5"])
        self.assertTrue(D.claimable_by(pool[0], "bai5", NOW))
        self.assertFalse(D.claimable_by(pool[0], "bai9", NOW))
        block = D.teamlib.confirm_review_block(pool[0], "bai9", NOW)
        self.assertIn("原复核者 bai5", block)

    def test_mixed_first_review_changes_not_confirm_stage(self):
        # 反例：混合形态下首审打回——绑头 changes 前无他人
        # approve（无绑头者亦无），时序判据不误判确认阶段。
        v = [{"value": "changes", "by": "bai5", "head_sha": "old1111",
              "at": OLD},
             {"value": "approve", "by": "bai7", "head_sha": "abc1234",
              "at": NOW - 600}]
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertNotIn("confirm_reviewer", pool[0])
        self.assertTrue(D.claimable_by(pool[0], "bai9", NOW))

    def test_both_bound_different_heads_not_confirm_stage(self):
        # 反例：先行 approve 与 changes 两侧均绑头且不同头，
        # 有明确不同头证据，不落时序判、不判确认阶段。
        v = [{"value": "approve", "by": "bai7", "head_sha": "old2222",
              "at": OLD},
             {"value": "changes", "by": "bai5", "head_sha": "old1111",
              "at": OLD + 60},
             {"value": "approve", "by": "bai7", "head_sha": "abc1234",
              "at": NOW - 600}]
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertNotIn("confirm_reviewer", pool[0])
        self.assertTrue(D.claimable_by(pool[0], "bai9", NOW))

    def test_unbound_first_review_changes_not_confirm_stage(self):
        # 反例：无绑头 changes 前无他人 approve（首审打回），
        # 时序判据不误判确认阶段。
        v = [{"value": "changes", "by": "bai5", "at": OLD},
             {"value": "approve", "by": "bai7", "head_sha": "abc1234",
              "at": NOW - 600}]
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertNotIn("confirm_reviewer", pool[0])
        self.assertTrue(D.claimable_by(pool[0], "bai9", NOW))

    def test_first_review_changes_not_confirm_stage(self):
        # 反例：旧头 changes 前无同头 approve（首审打回形态），
        # 不判确认阶段，普通第二审进池不同人可认领。
        v = [{"value": "changes", "by": "bai5", "head_sha": "old1111",
              "at": OLD},
             {"value": "approve", "by": "bai7", "head_sha": "abc1234",
              "at": NOW - 600}]
        r = run({"prs": [pr(verdicts=v)]}, board=[self.second_row()])
        pool = [o for o in r["pool"] if o["subtype"] == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertNotIn("confirm_reviewer", pool[0])
        self.assertTrue(D.claimable_by(pool[0], "bai9", NOW))


class DecentralizedRouteTest(unittest.TestCase):
    """去值日口径（ops#323/#324）：decide/degraded 进池、无 duty。"""

    def test_decide_pool_involved_excluded_default_action(self):
        contracts = [{"repo": "by940528-sudo/muse-ops", "number": 10,
                      "decider": "pool", "author": "bai2",
                      "involved": ["bai4"],
                      "decide": {"question": "选 A 还是 B",
                                 "due": NOW - 10, "default": "A"}}]
        r = run({"issues": [issue()]}, contracts=contracts)
        decide = [o for o in r["pool"] if o["kind"] == "decide"]
        self.assertEqual(len(decide), 1)
        self.assertFalse(D.claimable_by(decide[0], "bai4"))
        self.assertFalse(D.claimable_by(decide[0], "bai2"))
        self.assertTrue(D.claimable_by(decide[0], "bai5"))
        self.assertIn("decide-default", [a["kind"] for a in r["actions"]])
        self.assertNotIn("duty", r["inbox"])

    def test_bai0_user_decider_goes_relay_not_pool(self):
        for decider in ("bai0", "user"):
            contracts = [{"repo": "by940528-sudo/muse-ops", "number": 10,
                          "decider": decider,
                          "decide": {"question": "请裁", "due": NOW - 10,
                                     "default": "A"}}]
            r = run({"issues": [issue()]}, contracts=contracts)
            self.assertNotIn("decide", kinds(r["pool"]))
            self.assertEqual(r["relay"][0]["decider"], decider)
            self.assertEqual(r["actions"], [])   # 专属清单不走默认

    def test_unknown_predicate_degraded_pool(self):
        contracts = [{"repo": "by940528-sudo/muse-ops", "number": 10,
                      "needs": ["pr_merged(by940528-sudo/muse-pings#404)"]}]
        r = run({"issues": [issue()]}, contracts=contracts)
        degraded = [o for o in r["pool"] if o["kind"] == "degraded"]
        self.assertEqual(len(degraded), 1)
        self.assertIn("未取到", degraded[0]["evidence"])
        self.assertNotIn("work", kinds(r["pool"]))   # unknown 不误派 work

    def test_bai0_heartbeat_90min_not_degraded(self):
        # bai0 恒 45 心跳 90 分钟不误判 degraded；其余恒 15，
        # 90 分钟照常判过期（旧戳 45 字段不放宽，板行 3384）
        r = run(heartbeats={"bai0": {"at": NOW - 90 * 60},
                            "bai6": {"at": NOW - 90 * 60},
                            "bai5": {"at": NOW - 90 * 60}})
        degraded = [o for o in r["pool"] if o["kind"] == "degraded"]
        self.assertEqual(sorted(o["target"]["ref"] for o in degraded),
                         ["bai5", "bai6"])

    def test_bai0_claimable_pool_like_members(self):
        r = run(board=[{"id": 7, "owner": "pool", "state": "ready",
                        "updated": OLD, "title": "池行"}])
        pool = [o for o in r["pool"] if o["kind"] == "work"]
        self.assertEqual(len(pool), 1)
        self.assertTrue(D.claimable_by(pool[0], "bai0"))
        self.assertTrue(D.claimable_by(pool[0], "bai6"))

    def test_heartbeat_degraded_pool_subject_excluded(self):
        r = run(heartbeats={"bai6": {"at": NOW - 7200},
                            "bai5": {"at": NOW}})
        degraded = [o for o in r["pool"] if o["kind"] == "degraded"]
        self.assertEqual(len(degraded), 1)
        self.assertFalse(D.claimable_by(degraded[0], "bai6"))
        self.assertTrue(D.claimable_by(degraded[0], "bai5"))


class ReviewAudienceIntHeartbeatTest(unittest.TestCase):
    """板行 2597 回归：生产心跳 reset_at/used_pct 为解析后 int
    （worldio.read_stamps_git 透传 parse_stamp），评审适格判读
    不得因 strptime TypeError 全失败。NOW 处 t=0.5、√t≈0.71。"""

    RESET = NOW + 3 * 86400 + 43200  # reset 前 3.5 天

    def hb(self, used):
        return {"at": NOW, "used_pct": used, "reset_at": self.RESET}

    def test_int_heartbeats_audience(self):
        r = run({"prs": [pr(7)]},
                heartbeats={"bai6": self.hb(90),   # 超 √t 线，不适格
                            "bai7": self.hb(50),
                            "bai8": self.hb(0)})   # 0% 不得误判缺失
        review = [o for o in r["pool"] if o["kind"] == "review"]
        self.assertEqual(len(review), 1)
        self.assertEqual(review[0]["presented_to"], ["bai7", "bai8"])
        self.assertTrue(D.claimable_by(review[0], "bai7"))


class BlockedPoolWorkTest(unittest.TestCase):
    """by940528-sudo/muse-ops#518 板行 3622：pool work 被卡/
    hold 挂起不进池，已解照常可认领；doing 与 stale-lease
    同判据；等待期残留不挂起（ops#526 板行 3707）。"""

    def _work(self, r, ref):
        obs = [o for o in r["obligations"]
               if o["kind"] in ("work", "stale-lease")
               and o["target"]["ref"] == str(ref)]
        self.assertEqual(len(obs), 1)
        return obs[0]

    def test_blocked_pool_work_suspended(self):
        board = [{"id": 10, "owner": "pool", "state": "ready",
                  "title": "下游", "blocked_by": [11],
                  "updated": OLD},
                 {"id": 11, "owner": "bai2", "state": "doing",
                  "title": "前置", "updated": OLD,
                  "lease_until": NOW + 3600}]
        r = run(board=board)
        ob = self._work(r, 10)
        self.assertTrue(ob["suspended"])
        self.assertIn("#11", ob["suspend_reason"])
        self.assertNotIn(ob["id"], [o["id"] for o in r["pool"]])
        self.assertFalse(D.claimable_by(ob, "bai8", NOW))

    def test_wait_residue_not_suspended_hold_suspended(self):
        board = [{"id": 12, "owner": "pool", "state": "ready",
                  "title": "残留行", "updated": OLD,
                  "meta": f"not_before={NOW + 3600}"},
                 {"id": 13, "owner": "pool", "state": "ready",
                  "title": "暂停", "updated": OLD,
                  "meta": "hold=等用户"}]
        r = run(board=board)
        self.assertFalse(self._work(r, 12)["suspended"])
        self.assertTrue(self._work(r, 13)["suspended"])
        self.assertEqual([o["target"]["ref"] for o in r["pool"]],
                         ["12"])

    def test_resolved_blocked_pool_work_claimable(self):
        for state in ("done", "archived"):
            board = [{"id": 20, "owner": "pool", "state": "ready",
                      "title": "下游", "blocked_by": [21],
                      "updated": OLD},
                     {"id": 21, "owner": "bai2", "state": state,
                      "title": "前置", "updated": OLD}]
            ob = self._work(run(board=board), 20)
            self.assertFalse(ob["suspended"], state)
            self.assertTrue(D.claimable_by(ob, "bai8", NOW))
        # 取代链：successor done 已解，未 done 仍挂起
        base = [{"id": 20, "owner": "pool", "state": "ready",
                 "title": "下游", "blocked_by": [21],
                 "updated": OLD},
                {"id": 21, "owner": "bai2", "state": "done",
                 "title": "旧前置", "updated": OLD,
                 "meta": "superseded_by=22"}]
        succ_done = {"id": 22, "owner": "bai2", "state": "done",
                     "title": "新前置", "updated": OLD}
        self.assertFalse(
            self._work(run(board=base + [succ_done]), 20)
            ["suspended"])
        succ_doing = {"id": 22, "owner": "bai2", "state": "doing",
                      "title": "新前置", "updated": OLD,
                      "lease_until": NOW + 3600}
        self.assertTrue(
            self._work(run(board=base + [succ_doing]), 20)
            ["suspended"])

    def test_cancelled_predecessor_downstream_claimable(self):
        # ops#534 板行 3807：cancel 前置→下游可认领呈现（与 done
        # 同等）；含残留形态 cancelled_by 但 state 非 done、取代
        # 链 successor 被 cancel；混未终结前置仍挂起不误解。
        def board(blocked, extra):
            return [{"id": 20, "owner": "pool", "state": "ready",
                     "title": "下游", "blocked_by": blocked,
                     "updated": OLD}] + extra
        for state in ("done", "ready"):
            r = run(board=board([21], [
                {"id": 21, "owner": "pool", "state": state,
                 "title": "已作废前置", "updated": OLD,
                 "meta": "cancelled_by=bai0"}]))
            ob = self._work(r, 20)
            self.assertFalse(ob["suspended"], state)
            self.assertIn(ob["id"], [o["id"] for o in r["pool"]])
            self.assertTrue(D.claimable_by(ob, "bai8", NOW))
        r = run(board=board([21], [
            {"id": 21, "owner": "bai2", "state": "done",
             "title": "旧前置", "updated": OLD,
             "meta": "superseded_by=22"},
            {"id": 22, "owner": "pool", "state": "ready",
             "title": "successor 已作废", "updated": OLD,
             "meta": "cancelled_by=bai1"}]))
        self.assertFalse(self._work(r, 20)["suspended"])
        r = run(board=board([21, 22], [
            {"id": 21, "owner": "pool", "state": "ready",
             "title": "已作废前置", "updated": OLD,
             "meta": "cancelled_by=bai0"},
            {"id": 22, "owner": "bai2", "state": "doing",
             "title": "未终结前置", "updated": OLD,
             "lease_until": NOW + 3600}]))
        self.assertTrue(self._work(r, 20)["suspended"])

    def test_doing_and_stale_lease_blocked_suspended(self):
        board = [{"id": 30, "owner": "bai3", "state": "doing",
                  "title": "在办被卡", "blocked_by": [31],
                  "updated": OLD, "lease_until": NOW + 3600},
                 {"id": 31, "owner": "bai2", "state": "doing",
                  "title": "前置", "updated": OLD,
                  "lease_until": NOW + 3600},
                 {"id": 32, "owner": "bai4", "state": "doing",
                  "title": "过期被卡", "blocked_by": [31],
                  "updated": OLD, "lease_until": NOW - 3600}]
        r = run(board=board)
        self.assertTrue(self._work(r, 30)["suspended"])
        # 门控等待期间活动钟暂停：租约虽过期也不判 stale-lease
        # 不回收，仍是在办 work 义务挂起呈现、不进池；解锁满
        # 宽限后才转 stale-lease 进池供认领。
        gated = self._work(r, 32)
        self.assertEqual(gated["kind"], "work")
        self.assertTrue(gated["suspended"])
        self.assertNotIn(gated["id"],
                         [o["id"] for o in r["pool"]])
        board[1] = {"id": 31, "owner": "bai2", "state": "done",
                    "title": "前置", "updated": OLD}
        r = run(board=board)
        stale = self._work(r, 32)
        self.assertEqual(stale["kind"], "stale-lease")
        self.assertFalse(stale["suspended"])
        self.assertIn(stale["id"],
                      [o["id"] for o in r["pool"]])

    def test_only_blocked_pool_rows_empty_round(self):
        import doorbell
        import teamlib
        board = [{"id": 40, "owner": "pool", "state": "ready",
                  "title": "下游", "blocked_by": [41],
                  "updated": OLD},
                 {"id": 41, "owner": "bai2", "state": "doing",
                  "title": "前置", "updated": OLD,
                  "lease_until": NOW + 3600},
                 {"id": 42, "owner": "pool", "state": "ready",
                  "title": "残留行", "updated": OLD,
                  "meta": f"not_before={NOW + 3600}"}]
        r = run(board=board)
        pool_ok = teamlib.claimable_pool(r["pool"], "bai8", NOW)
        # 等待期残留行可认领：不再空轮（ops#526）
        self.assertEqual([o["target"]["ref"] for o in pool_ok],
                         ["42"])
        self.assertIs(doorbell.judge_empty([], pool_ok, []), False)


class CoveredRefTest(unittest.TestCase):
    """by940528-sudo/muse-ops#520 板行 3629：工单 work 义务覆盖
    判读 ref 归一化。板行 ref 解析后为短称（ops#10）、合同 ref
    为全称，两边同走 teamlib.normalize_ref；旧判读拿全称与裸号
    比原文，短称覆盖行永不对上、已覆盖工单照常进池。"""

    CONTRACT = [{"repo": "by940528-sudo/muse-ops", "number": 10,
                 "needs": []}]

    def _issue_work(self, board):
        r = run({"issues": [issue()]}, board=board,
                contracts=self.CONTRACT)
        return [o for o in r["pool"] if o["kind"] == "work"
                and o["target"].get("type") == "issue"]

    def _row(self, **kw):
        base = {"id": 7, "owner": "bai3", "state": "doing",
                "title": "覆盖行", "updated": OLD,
                "lease_until": NOW + 3600}
        base.update(kw)
        return base

    def test_short_ref_row_covers(self):
        self.assertEqual(
            self._issue_work([self._row(ref="ops#10")]), [])

    def test_full_ref_row_covers(self):
        self.assertEqual(self._issue_work(
            [self._row(ref="by940528-sudo/muse-ops#10")]), [])

    def test_wo_column_covers(self):
        for wo in ("ops#10", "by940528-sudo/muse-ops#10"):
            self.assertEqual(self._issue_work(
                [self._row(ref="ops#99", wo=wo)]), [], wo)

    def test_done_or_archived_row_does_not_cover(self):
        # done/archived 行不进 covered 集（覆盖语义不变）；
        # 板行 4456 后普通单名下实质行全终结即待关成立，
        # work 由待关判据抑制（非覆盖）；常设锚点单待关
        # 豁免，done 行不覆盖、照常派生，覆盖语义在此钉。
        for state in ("done", "archived"):
            got = self._issue_work(
                [self._row(ref="ops#10", state=state)])
            self.assertEqual(got, [], state)
            r = run({"issues": [issue(
                         body="<!-- standing-anchor -->")]},
                    board=[self._row(ref="ops#10", state=state)],
                    contracts=self.CONTRACT)
            got = [o for o in r["pool"] if o["kind"] == "work"
                   and o["target"].get("type") == "issue"]
            self.assertEqual(len(got), 1, state)

    def test_no_covering_row_derives_work(self):
        self.assertEqual(len(self._issue_work([])), 1)
        # 裸号 wo 无仓维度不算覆盖（跨仓同号防误覆盖，ops#520）
        self.assertEqual(len(self._issue_work(
            [self._row(ref="ops#99", wo="10")])), 1)

    def test_only_covered_issue_empty_round(self):
        import doorbell
        import teamlib
        r = run({"issues": [issue()]},
                board=[self._row(ref="ops#10")],
                contracts=self.CONTRACT)
        pool_ok = teamlib.claimable_pool(r["pool"], "bai8", NOW)
        self.assertEqual(pool_ok, [])
        self.assertIs(doorbell.judge_empty([], pool_ok, []), True)

    def test_b_level_short_ref_row_covers(self):
        """审计同类：B 级提议活行覆盖旧手写展开只认 ops 短称，
        trpg#10 展开成不存在仓名永不对上；归一后覆盖。"""
        facts = {"issues": [issue(
                     10, repo="by940528-sudo/muse-trpg",
                     created_at=OLD - 7200)],
                 "prs": [pr(5, repo="by940528-sudo/muse-trpg",
                            state="closed", merged_at=OLD,
                            base_ref="dev",
                            body="Closes by940528-sudo/muse-trpg#10")]}
        board = [self._row(ref="trpg#10")]
        proposals = close_rule(facts, board)["proposals"]
        self.assertEqual(proposals, [])
        proposals = close_rule(facts, [])["proposals"]
        self.assertEqual(len(proposals), 1)



class WorkLinkedOpenPrTest(unittest.TestCase):
    """板行 4386（4384 裁 B，by940528-sudo/muse-ops#609）：
    needs 全真＋显式关联 open PR 不派 work、notes 有缺环；
    关联 PR merged/closed 照常派；仅提及未显式关联照常派。"""

    def contract(self):
        return [{"repo": "by940528-sudo/muse-ops", "number": 609,
                 "needs": [],
                 "origin": "by940528-sudo/muse-ops#609"}]

    def work_pool(self, r):
        return [o for o in r["pool"] if o["kind"] == "work"
                and "609" in str(o["target"].get("ref"))]

    def test_open_linked_pr_suppresses_work_with_note(self):
        facts = {"issues": [issue(609)],
                 "prs": [pr(237, body="关联：by940528-sudo/"
                                     "muse-ops#609")]}
        r = run(facts, contracts=self.contract())
        self.assertEqual(self.work_pool(r), [])
        self.assertTrue(any("pings#237" in n and "不派 work" in n
                            for n in r["notes"]), r["notes"])

    def test_merged_or_closed_linked_pr_work_derives(self):
        for kw in ({"state": "closed", "merged_at": OLD},
                   {"state": "closed"}):
            facts = {"issues": [issue(609)],
                     "prs": [pr(237, body="Closes by940528-sudo/"
                                         "muse-ops#609", **kw)]}
            r = run(facts, contracts=self.contract())
            self.assertEqual(len(self.work_pool(r)), 1, kw)

    def test_mention_only_work_derives(self):
        facts = {"issues": [issue(609)],
                 "prs": [pr(237, body="顺带提及 by940528-sudo/"
                                     "muse-ops#609 的背景")]}
        r = run(facts, contracts=self.contract())
        self.assertEqual(len(self.work_pool(r)), 1)

    def test_done_row_plus_open_pr_no_rederive(self):
        # 实证形态：实施行 done、审查行 ref 为 PR 号，工单
        # 不在 covered 集——open PR 挡住重复派生。
        board = [{"id": 4346, "owner": "bai4", "state": "done",
                  "ref": "ops#609", "title": "实施行",
                  "updated": OLD},
                 {"id": 4381, "owner": "bai8", "state": "doing",
                  "ref": "pings#237", "kind": "review",
                  "title": "审查行", "updated": OLD,
                  "lease_until": NOW + 3600}]
        facts = {"issues": [issue(609)],
                 "prs": [pr(237, body="单：by940528-sudo/"
                                     "muse-ops#609")]}
        r = run(facts, board=board, contracts=self.contract())
        self.assertEqual(self.work_pool(r), [])


class WorkPendingCloseTest(unittest.TestCase):
    """板行 4456（4454 裁定第 1 条，实证
    by940528-sudo/muse-ops#611 行 4451）：待关成立不派
    work、notes 有待关缺环；无实质终结行/常设锚点照常
    派；关联 open PR 既有不派行为不变。"""

    def contract(self):
        return [{"repo": "by940528-sudo/muse-ops", "number": 611,
                 "needs": [],
                 "origin": "by940528-sudo/muse-ops#611"}]

    def work_pool(self, r):
        return [o for o in r["pool"] if o["kind"] == "work"
                and "611" in str(o["target"].get("ref"))]

    def done_row(self, **kw):
        r = {"id": 4348, "owner": "bai8", "state": "done",
             "ref": "ops#611", "kind": "work", "title": "实施行",
             "updated": OLD}
        r.update(kw)
        return r

    def test_pending_close_suppresses_work_with_note(self):
        # 活板 done 行形态（归档前窗口）与归档行形态
        # （done 即归档后，board_archived 子集注入）同判。
        facts = {"issues": [issue(611)],
                 "prs": [pr(240, state="closed", merged_at=OLD,
                            body="Closes by940528-sudo/"
                                 "muse-ops#611")]}
        for kw in ({"board": [self.done_row()]},
                   {"archived_rows": [self.done_row()]}):
            r = run(facts, contracts=self.contract(), **kw)
            self.assertEqual(self.work_pool(r), [], kw)
            self.assertTrue(
                any("待关成立" in n and "4348" in n
                    and "不派 work" in n for n in r["notes"]),
                (kw, r["notes"]))
            self.assertTrue(r["pending_close"][
                "by940528-sudo/muse-ops#611"]["pending_close"])

    def test_merged_pr_without_terminal_row_work_derives(self):
        # PR 已合入但无实质终结行＝剩余实施面，照常派生
        # （4384 裁 B 第 3 条修订后保留形态）。
        facts = {"issues": [issue(611)],
                 "prs": [pr(240, state="closed", merged_at=OLD,
                            body="Closes by940528-sudo/"
                                 "muse-ops#611")]}
        r = run(facts, contracts=self.contract())
        self.assertEqual(len(self.work_pool(r)), 1)

    def test_standing_anchor_not_suppressed(self):
        facts = {"issues": [issue(
                     611, body="常设锚点\n"
                               "<!-- standing-anchor -->")],
                 "prs": []}
        r = run(facts, board=[self.done_row()],
                contracts=self.contract())
        self.assertEqual(len(self.work_pool(r)), 1)

    def test_open_linked_pr_still_suppresses(self):
        # 待关被未合关联 PR 挡住时走既有 open PR 缺环，
        # 不派 work 行为不变。
        facts = {"issues": [issue(611)],
                 "prs": [pr(240, body="关联：by940528-sudo/"
                                     "muse-ops#611")]}
        r = run(facts, board=[self.done_row()],
                contracts=self.contract())
        self.assertEqual(self.work_pool(r), [])
        self.assertTrue(any("关联 PR 未终结" in n
                            for n in r["notes"]), r["notes"])

    def test_close_work_block_closed_and_open(self):
        # claim 面单点：已关回 closed＋终结行证据；open
        # 非待关回 None（照常落行形态）。
        closed = {"issues": [issue(611, state="closed")],
                  "prs": []}
        block = close_rule(
            closed, [], archived_rows=[self.done_row()],
            ref="by940528-sudo/muse-ops#611")["work_block"]
        self.assertEqual((block["kind"], block["row_ids"]),
                         ("closed", [4348]))
        open_facts = {"issues": [issue(611)], "prs": []}
        self.assertIsNone(close_rule(
            open_facts, [],
            ref="by940528-sudo/muse-ops#611")["work_block"])


if __name__ == "__main__":
    unittest.main()

