#!/usr/bin/env python3
"""Phase 3 子单 3D 夹具（by940528-sudo/muse-ops#304，设计 §9 Phase 3
任务 4 + §2.4/§9 行为回归）：unblock/conflict/decide 全量上线。

用法：python3 clerk/tests/decide_full_test.py [-v]
覆盖：
- 谓词补齐 pr_open/pr_closed/issue_opened/wo_done/row_done（真/假/
  unknown、wo_done 成环与深度上限）——与合同 lint 谓词库对齐；
- 拆链路：后件 needs 未满足不进 work、前件关单后呈现；拆分单
  close_when=[issue_opened(子单…)] 未开齐不关、开齐后关单动作；
- unblock 聚合：多等待者（板行＋合同 needs）一义务、池阻塞行不派
  unblock、等待全挂起时义务挂起、阻塞链注明；
- conflict：转池后作者收件箱仍在位、touches 重叠派生后到者义务；
- 板行 decide：进池当事人排除、认领撤池定向（双认领只一裁的
  派生面）、前置未满足挂起、到期默认呈现文案；
- 合同 decide：机读头 decide_* 解析、板行决断行接管/已裁抑制
  （含归档已裁行抑制重派、superseded/cancelled 不算已裁、
  裁定后新争议行照常呈现，板行 10060）、
  decide_defaulted 抑制、到期默认动作与记录体、bai0 专属不走默认；
- 文员 reconcile_decide_default：到期执行留痕、标记幂等、板行接管不
  执行、专属 decider 不执行；
- team claim <ref> 认领合同 decide：落决断行、当事人拒、双认领拒；
- /ask 到期默认后 bai0 24 小时否决窗载体（reconcile_aging veto-row）；
- 依赖图：needs/blocked_by 边与满足态、汇总计数。
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "clerk"))
import derive as D  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import teamlib  # noqa: E402
import worldbuild  # noqa: E402

NOW = 1_800_000_000
OLD = NOW - 7200


def pr(num=1, repo="by940528-sudo/muse-pings", **kw):
    base = {"repo": repo, "number": num, "state": "open",
            "merged_at": None, "base_ref": "main",
            "head_sha": "abc1234def", "author": "bai1",
            "created_at": OLD, "head_pushed_at": OLD,
            "mergeable": "clean", "verdicts": []}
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


def decide_row(**kw):
    r = {"id": 50, "owner": "pool", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "ops#348", "title": "裁 X",
         "updated": OLD, "kind": "decide", "src": "bai1",
         "due": NOW + 3600, "holder": "",
         "meta": teamlib.fmt_meta({"parties": "bai2,bai3",
                                   "default": "按方案甲"}),
         "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


class NewPredicateTest(unittest.TestCase):
    def ev(self, pred, facts, **kw):
        return D.eval_predicate(pred, facts, NOW, **kw)["value"]

    def test_pr_open_closed(self):
        f = {"prs": [pr(1), pr(2, state="closed")]}
        self.assertIs(self.ev("pr_open(by940528-sudo/muse-pings#1)", f),
                      True)
        self.assertIs(self.ev("pr_open(by940528-sudo/muse-pings#2)", f),
                      False)
        self.assertIs(self.ev("pr_closed(by940528-sudo/muse-pings#2)", f),
                      True)
        self.assertIs(self.ev("pr_open(by940528-sudo/muse-pings#9)", f),
                      None)

    def test_issue_opened_absent_false_never_closes_early(self):
        f = {"issues": [issue(5)]}
        self.assertIs(
            self.ev("issue_opened(by940528-sudo/muse-ops#5)", f), True)
        # 未开出（事实面无此单）= False：拆分单不误关、不报 unknown 噪音
        self.assertIs(
            self.ev("issue_opened(by940528-sudo/muse-ops#6)", f), False)

    def test_row_done(self):
        board = [{"id": 7, "state": "done"}, {"id": 8, "state": "ready"}]
        self.assertIs(self.ev("row_done(板行7)", {}, board=board), True)
        self.assertIs(self.ev("row_done(8)", {}, board=board), False)
        self.assertIs(self.ev("row_done(9)", {}, board=board), None)
        self.assertIs(self.ev("row_done(7)", {}), None)

    def test_wo_done_recursive_cycle_depth(self):
        contracts = [
            {"repo": "by940528-sudo/muse-ops", "number": 10,
             "close_when": ["wo_done(by940528-sudo/muse-ops#11)"]},
            {"repo": "by940528-sudo/muse-ops", "number": 11,
             "close_when": ["issue_closed(by940528-sudo/muse-ops#12)"]},
        ]
        f = {"issues": [issue(10), issue(11), issue(12, state="closed")]}
        self.assertIs(self.ev("wo_done(by940528-sudo/muse-ops#10)", f,
                              contracts=contracts), True)
        f2 = {"issues": [issue(10), issue(11), issue(12)]}
        self.assertIs(self.ev("wo_done(by940528-sudo/muse-ops#10)", f2,
                              contracts=contracts), False)
        # 已关单 wo_done 恒真（无合同亦然）
        self.assertIs(self.ev("wo_done(by940528-sudo/muse-ops#12)", f,
                              contracts=[]), True)
        # 成环 -> unknown，不误判
        cyc = [{"repo": "by940528-sudo/muse-ops", "number": 10,
                "close_when": ["wo_done(by940528-sudo/muse-ops#11)"]},
               {"repo": "by940528-sudo/muse-ops", "number": 11,
                "close_when": ["wo_done(by940528-sudo/muse-ops#10)"]}]
        self.assertIs(self.ev("wo_done(by940528-sudo/muse-ops#10)", f2,
                              contracts=cyc), None)
        # 事实未取到 -> unknown
        self.assertIs(self.ev("wo_done(by940528-sudo/muse-ops#99)", f,
                              contracts=contracts), None)


class SplitChainTest(unittest.TestCase):
    """拆链路夹具（§9 行为回归）：needs 链排依赖、拆分单自动关。"""

    def chain(self, closed=()):
        issues = [issue(n, state="closed" if n in closed else "open")
                  for n in (20, 21, 22)]
        contracts = [
            {"repo": "by940528-sudo/muse-ops", "number": 20,
             "needs": [], "origin": "by940528-sudo/muse-ops#264 §9"},
            {"repo": "by940528-sudo/muse-ops", "number": 21,
             "needs": ["issue_closed(by940528-sudo/muse-ops#20)"],
             "origin": "by940528-sudo/muse-ops#264 §9"},
            {"repo": "by940528-sudo/muse-ops", "number": 22,
             "needs": ["issue_closed(by940528-sudo/muse-ops#21)"],
             "origin": "by940528-sudo/muse-ops#264 §9"},
        ]
        return {"issues": issues}, contracts

    def test_needs_unmet_no_work_then_presents(self):
        facts, contracts = self.chain()
        r = run(facts, contracts=contracts)
        work = [o["target"]["ref"] for o in r["pool"]
                if o["kind"] == "work"]
        self.assertEqual(work, ["by940528-sudo/muse-ops#20"])
        facts2, contracts2 = self.chain(closed=(20,))
        r2 = run(facts2, contracts=contracts2)
        work2 = [o["target"]["ref"] for o in r2["pool"]
                 if o["kind"] == "work"]
        self.assertEqual(work2, ["by940528-sudo/muse-ops#21"])

    def test_split_order_closes_only_when_children_opened(self):
        split = [{"repo": "by940528-sudo/muse-ops", "number": 30,
                  "close_when": [
                      "issue_opened(by940528-sudo/muse-ops#31)",
                      "issue_opened(by940528-sudo/muse-ops#32)"]}]
        # 子单未开齐：不关、不出关单动作
        r1 = run({"issues": [issue(30), issue(31)]}, contracts=split)
        self.assertNotIn("close", kinds(r1["pool"]))
        self.assertEqual(r1["actions"], [])
        # 开齐：close 义务出现，去抖满出关单动作（无稳定期）
        facts = {"issues": [issue(30), issue(31), issue(32)]}
        r2 = run(facts, contracts=split)
        self.assertIn("close", kinds(r2["pool"]))
        r3 = run(facts, contracts=split, prev=r2["state"])
        self.assertEqual([a["kind"] for a in r3["actions"]],
                         ["close-issue"])


class UnblockAggregateTest(unittest.TestCase):
    def board(self):
        return [
            {"id": 1, "owner": "bai1", "state": "doing", "title": "阻塞行",
             "updated": OLD, "lease_until": NOW + 3600,
             "ref": "ops#40"},
            {"id": 2, "owner": "bai3", "state": "ready", "title": "等待甲",
             "updated": NOW - 5000, "blocked_by": [1]},
            {"id": 3, "owner": "pool", "state": "ready", "title": "等待乙",
             "updated": NOW - 9000, "blocked_by": [1]},
        ]

    def test_one_unblock_aggregates_board_and_needs_waiters(self):
        contracts = [{"repo": "by940528-sudo/muse-ops", "number": 41,
                      "needs": ["issue_closed(by940528-sudo/muse-ops#40)"]}]
        facts = {"issues": [issue(40), issue(41, created_at=NOW - 3000)]}
        r = run(facts, board=self.board(), contracts=contracts)
        unb = [o for o in r["inbox"]["bai1"] if o["kind"] == "unblock"]
        self.assertEqual(len(unb), 1)          # 一阻塞行一义务
        self.assertEqual(unb[0]["created_at"], NOW - 9000)  # 最老等待
        self.assertIn("卡住 3 件", unb[0]["evidence"])
        self.assertIn("by940528-sudo/muse-ops#41", unb[0]["evidence"])

    def test_pool_blocker_no_unblock(self):
        board = [{"id": 1, "owner": "pool", "state": "ready",
                  "title": "池阻塞", "updated": OLD},
                 {"id": 2, "owner": "bai3", "state": "ready",
                  "title": "等待", "updated": OLD, "blocked_by": [1]}]
        r = run(board=board)
        self.assertNotIn("unblock", kinds(r["obligations"]))
        self.assertIn("work", kinds(r["pool"]))  # 池 work 覆盖

    def test_all_waiters_held_suspends_unblock(self):
        board = self.board()
        board[1]["meta"] = teamlib.fmt_meta({"hold": "等外部"})
        board[2]["meta"] = teamlib.fmt_meta({"hold": "等外部"})
        r = run(board=board)
        unb = [o for o in r["obligations"] if o["kind"] == "unblock"]
        self.assertEqual(len(unb), 1)
        self.assertTrue(unb[0]["suspended"])
        self.assertNotIn("unblock", kinds(r["inbox"].get("bai1", [])))

    def test_chain_note_when_blocker_itself_blocked(self):
        board = self.board() + [
            {"id": 9, "owner": "bai5", "state": "doing", "title": "链根",
             "updated": OLD, "lease_until": NOW + 3600}]
        board[0]["blocked_by"] = [9]
        r = run(board=board)
        unb = [o for o in r["inbox"]["bai1"] if o["kind"] == "unblock"]
        self.assertIn("自身被 #9 卡住", unb[0]["evidence"])


class ConflictFullTest(unittest.TestCase):
    def test_pool_transfer_keeps_author_inbox(self):
        facts = {"prs": [pr(mergeable="dirty", mergeable_since=OLD)]}
        r = run(facts, heartbeats={"bai1": {"at": NOW - 7200}})
        pool_c = [o for o in r["pool"] if o["kind"] == "conflict"]
        self.assertEqual(len(pool_c), 1)
        # 转池不夺作者收件箱：作者仍见义务、池内他人可认领接手
        self.assertIn("conflict", kinds(r["inbox"]["bai1"]))
        self.assertTrue(D.claimable_by(pool_c[0], "bai5"))
        self.assertFalse(D.claimable_by(pool_c[0], "bai1"))

    def test_touches_overlap_later_author(self):
        contracts = [
            {"repo": "by940528-sudo/muse-ops", "number": 60,
             "author": "bai2", "touches": ["spec/参考层/**"]},
            {"repo": "by940528-sudo/muse-ops", "number": 61,
             "author": "bai3", "touches": ["spec/参考层/协作规范.md"]},
            {"repo": "by940528-sudo/muse-ops", "number": 62,
             "author": "bai4", "touches": ["docs/**"]},
        ]
        facts = {"issues": [issue(60, created_at=OLD),
                            issue(61, created_at=OLD + 100),
                            issue(62, created_at=OLD + 200)]}
        r = run(facts, contracts=contracts)
        conf = [o for o in r["obligations"]
                if o["kind"] == "conflict"
                and o["subtype"] == "touches-overlap"]
        self.assertEqual(len(conf), 1)
        self.assertEqual(conf[0]["target"]["ref"],
                         "by940528-sudo/muse-ops#61")
        self.assertIn("conflict", kinds(r["inbox"]["bai3"]))
        self.assertIn("by940528-sudo/muse-ops#60", conf[0]["evidence"])


class BoardDecideTest(unittest.TestCase):
    def test_pool_decide_parties_excluded(self):
        r = run(board=[decide_row()])
        dec = [o for o in r["pool"] if o["kind"] == "decide"]
        self.assertEqual(len(dec), 1)
        self.assertFalse(D.claimable_by(dec[0], "bai2"))   # 当事人
        self.assertFalse(D.claimable_by(dec[0], "bai1"))   # 发起人
        self.assertTrue(D.claimable_by(dec[0], "bai4"))
        self.assertEqual(dec[0]["default"], "按方案甲")
        self.assertEqual(dec[0]["due"], NOW + 3600)

    def test_claimed_decide_directed_double_claim(self):
        # 派生面双认领只一裁：已认领决断行撤池定向认领者，
        # 第二人无池义务可认领（落盘 CAS 见 decide_idem 夹具）
        r = run(board=[decide_row(owner="bai4", state="doing",
                                  lease_until=NOW + 3600)])
        self.assertNotIn("decide", kinds(r["pool"]))
        dec = [o for o in r["inbox"]["bai4"] if o["kind"] == "decide"]
        self.assertEqual(len(dec), 1)
        self.assertEqual(dec[0]["claimed_row"], 50)
        self.assertNotIn("bai5", r["inbox"])

    def test_blocked_decide_suspended(self):
        board = [decide_row(blocked_by=[1]),
                 {"id": 1, "owner": "bai5", "state": "doing",
                  "title": "前置", "updated": OLD,
                  "lease_until": NOW + 3600}]
        r = run(board=board)
        dec = [o for o in r["obligations"] if o["kind"] == "decide"]
        self.assertTrue(dec[0]["suspended"])
        self.assertIn("前置未满足", dec[0]["suspend_reason"])
        self.assertNotIn("decide", kinds(r["pool"]))

    def test_overdue_default_evidence_no_derive_action(self):
        # 板行默认由 team reap 机械执行留痕，derive 只呈现不重复执行
        r = run(board=[decide_row(due=NOW - 10)])
        dec = [o for o in r["pool"] if o["kind"] == "decide"]
        self.assertIn("默认裁定将由工具机械生效", dec[0]["evidence"])
        self.assertNotIn("decide-default",
                         [a["kind"] for a in r["actions"]])


class ContractDecideTest(unittest.TestCase):
    WO = ("```yaml wo\nwo: 1\ndecider: pool\n"
          "involved: [bai4]\n"
          "decide_question: 选 A 还是 B\n"
          "decide_due: 2027-01-01T00:00:00+09:00\n"
          "decide_default: A\n"
          "touches: [spec/**]\n```\n正文。")

    def test_parse_contract_decide_fields(self):
        c = inbox.parse_contract(
            {"repo": "by940528-sudo/muse-ops", "number": 70,
             "state": "open", "body": self.WO, "author": "bai2"})
        self.assertEqual(c["decide"]["question"], "选 A 还是 B")
        self.assertEqual(c["decide"]["default"], "A")
        self.assertEqual(c["involved"], ["bai4"])
        self.assertEqual(c["touches"], ["spec/**"])

    def contract(self, **kw):
        c = {"repo": "by940528-sudo/muse-ops", "number": 70,
             "decider": "pool", "author": "bai2", "involved": ["bai4"],
             "decide": {"question": "选 A 还是 B", "due": NOW - 10,
                        "default": "A"}}
        c.update(kw)
        return [c]

    def test_default_action_with_record_key(self):
        r = run({"issues": [issue(70)]}, contracts=self.contract())
        acts = [a for a in r["actions"] if a["kind"] == "decide-default"]
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["default"], "A")
        self.assertTrue(acts[0]["record_key"].startswith(
            "decide-default:"))
        body, key = D.decide_default_body(self.contract()[0], NOW)
        self.assertEqual(key, acts[0]["record_key"])
        self.assertIn("默认裁定生效", body)
        self.assertIn(f"<!-- clerk:{key} -->", body)

    def test_board_decide_row_takes_over(self):
        row = decide_row(id=71, ref="ops#70")
        r = run({"issues": [issue(70)]}, board=[row],
                contracts=self.contract())
        dec = [o for o in r["pool"] if o["kind"] == "decide"]
        self.assertEqual(len(dec), 1)              # 只剩板行载体一份
        self.assertEqual(dec[0]["target"]["type"], "board")
        self.assertNotIn("decide-default",
                         [a["kind"] for a in r["actions"]])

    def test_done_board_decide_row_resolves(self):
        row = decide_row(id=71, ref="ops#70", state="done",
                         owner="bai5")
        r = run({"issues": [issue(70)]}, board=[row],
                contracts=self.contract())
        self.assertNotIn("decide", kinds(r["obligations"]))
        self.assertEqual(r["actions"], [])

    def test_archived_done_decide_row_resolves(self):
        # 板行 10060（ops#1086）：done 即归档，活板面无裁定行；
        # 实施未完单据仍 open 时归档已裁行须抑制合同 decide
        # 重派与到期默认，不再派生同义 decide 行。
        row = decide_row(id=71, ref="ops#70", state="done",
                         owner="bai5")
        r = run({"issues": [issue(70)]}, board=[],
                contracts=self.contract(), archived_rows=[row])
        self.assertNotIn("decide", kinds(r["obligations"]))
        self.assertEqual(r["actions"], [])
        self.assertTrue(any("已由板行 71 裁决" in n
                            for n in r["notes"]))

    def test_superseded_or_cancelled_done_row_not_ruled(self):
        # 路由变更 supersede / cancel 的 done 行不是裁定结论：
        # 不得误读成已裁，真裁定照常派生（ops#1086 的
        # 9943/9946/9948 形态）。
        for meta in ({"superseded_by": "72"},
                     {"cancelled_by": "bai1"},
                     {"escape_superseded_by": "72"}):
            row = decide_row(
                id=71, ref="ops#70", state="done", owner="pool",
                meta=teamlib.fmt_meta(meta))
            r = run({"issues": [issue(70)]}, board=[],
                    contracts=self.contract(), archived_rows=[row])
            dec = [o for o in r["pool"] if o["kind"] == "decide"]
            self.assertEqual(len(dec), 1, meta)
            self.assertEqual(dec[0]["target"]["type"], "issue")

    def test_new_dispute_row_not_killed_by_archived_ruling(self):
        # 裁定后新争议走既有机制另落 decide 行：板行段照常
        # 呈现，不被合同面已裁抑制误杀；合同 decide 本身
        # 仍只呈现新行一份、不双派。
        ruled = decide_row(id=71, ref="ops#70", state="done",
                           owner="bai5")
        fresh = decide_row(id=99, ref="ops#70",
                           title="裁新争议")
        r = run({"issues": [issue(70)]}, board=[fresh],
                contracts=self.contract(), archived_rows=[ruled])
        dec = [o for o in r["pool"] if o["kind"] == "decide"]
        self.assertEqual(len(dec), 1)
        self.assertEqual(dec[0]["target"]["type"], "board")
        self.assertEqual(dec[0]["target"]["ref"], "99")

    def test_defaulted_fact_suppresses(self):
        r = run({"issues": [issue(70, decide_defaulted=True)]},
                contracts=self.contract())
        self.assertNotIn("decide", kinds(r["obligations"]))
        self.assertEqual(r["actions"], [])


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


class ClerkDecideDefaultTest(unittest.TestCase):
    WO = ("```yaml wo\nwo: 1\ndecider: pool\n"
          "decide_question: 选 A 还是 B\n"
          f"decide_due: {iso(NOW - 3600)}\n"
          "decide_default: A\n```\n正文。")

    def setUp(self):
        import reconciler
        self.clerk = reconciler

    def ev(self, comments=None, body=None):
        repos = {}
        # 仓清单注册表派生（ops#711：硬编码漏新仓致完整性门误判）
        for repo in teamlib.REPO_NAMES:
            repos[repo] = {"open_prs": [], "open_issues": [],
                           "merged_prs": [], "closed_prs": [],
                           "closed_issues": [], "issue_bodies": {},
                           "issue_states": {}, "issue_comments": {}}
        repos["muse-ops"]["open_issues"] = [
            {"number": 70, "title": "决断单", "body": body or self.WO,
             "created_at": iso(NOW - 86400)}]
        repos["muse-ops"]["issue_comments"] = comments or {"70": []}
        return {"type": "schedule", "xrepo": repos}

    def test_overdue_posts_record_once(self):
        acts = self.clerk.reconcile_decide_default(self.ev(), [], NOW)
        self.assertEqual([a["kind"] for a in acts], ["decide-default"])
        body = acts[0]["comment"]["body"]
        self.assertIn("默认裁定生效", body)
        e2 = self.ev(comments={"70": [{"body": body,
                                       "created_at": iso(NOW)}]})
        self.assertEqual(
            self.clerk.reconcile_decide_default(e2, [], NOW), [])

    def test_board_row_takeover_and_bai0_skip(self):
        row = decide_row(id=71, ref="ops#70")
        self.assertEqual(
            self.clerk.reconcile_decide_default(self.ev(), [row], NOW), [])
        bai0_wo = self.WO.replace("decider: pool", "decider: bai0")
        self.assertEqual(
            self.clerk.reconcile_decide_default(
                self.ev(body=bai0_wo), [], NOW), [])

    def test_archived_done_row_no_default_replay(self):
        # 板行 10060：已裁行归档后文员到期默认不得重演；
        # superseded 的 done 行不算已裁，默认照常执行。
        row = decide_row(id=71, ref="ops#70", state="done",
                         owner="bai5")
        ev = self.ev()
        ev["archived_rows"] = [row]
        self.assertEqual(
            self.clerk.reconcile_decide_default(ev, [], NOW), [])
        sup = decide_row(
            id=71, ref="ops#70", state="done", owner="pool",
            meta=teamlib.fmt_meta({"superseded_by": "72"}))
        ev2 = self.ev()
        ev2["archived_rows"] = [sup]
        self.assertEqual(
            [a["kind"] for a in
             self.clerk.reconcile_decide_default(ev2, [], NOW)],
            ["decide-default"])

    def test_not_due_no_action(self):
        wo = self.WO.replace(iso(NOW - 3600), iso(NOW + 3600))
        self.assertEqual(
            self.clerk.reconcile_decide_default(self.ev(body=wo), [], NOW),
            [])


class ClaimRefDecideTest(unittest.TestCase):
    T = NOW
    UNDER = {"used_pct": "10", "quota_rem": "4000",
             "reset_at": "2027-01-01 20:06 JST"}

    def setUp(self):
        _l = importlib.machinery.SourceFileLoader(
            "team_mod3d", os.path.join(ROOT, "team"))
        _s = importlib.util.spec_from_loader("team_mod3d", _l)
        self.team = importlib.util.module_from_spec(_s)
        _l.exec_module(self.team)
        self.inbox = inbox
        self.ob = {
            "id": "decideob0001", "kind": "decide", "subtype": "",
            "target": {"type": "issue",
                       "ref": "by940528-sudo/muse-ops#70"},
            "created_at": OLD, "assignee": None, "pool": True,
            "excluded": ["bai2", "bai4"], "evidence": "选 A 还是 B",
            "command": "认领即唯一裁决者", "origin": "",
            "suspended": False, "suspend_reason": "",
            "due": NOW + 3600, "default": "A", "decider": "pool",
            "question": "选 A 还是 B"}

    def run_claim_ref(self, rows, me):
        team = self.team
        orig = (team.begin, team.transact_rows, team.print_task_brief,
                self.inbox.world_inbox_full)
        out = io.StringIO()

        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = dict(self.UNDER)
            return self.T

        def fake_transact(f, message):
            result = f(rows, {}, {})
            return result[1], rows, {}

        team.begin, team.transact_rows = fake_begin, fake_transact
        team.print_task_brief = lambda *a, **k: None
        self.inbox.world_inbox_full = lambda *a, **k: {
            "pool": [self.ob], "suspended": [], "mine": [],
            "source": "test", "degraded": []}
        try:
            with contextlib.redirect_stdout(out):
                rc = team.cmd_claim_ref(me, "ops#70")
        finally:
            (team.begin, team.transact_rows, team.print_task_brief,
             self.inbox.world_inbox_full) = orig
        return rc, out.getvalue()

    def test_claim_lands_decide_row_party_and_double_rejected(self):
        rows = []
        with self.assertRaises(self.team.BusinessError):
            self.run_claim_ref(rows, "bai4")       # 当事人拒
        self.assertEqual(rows, [])
        rc, _ = self.run_claim_ref(rows, "bai5")
        self.assertEqual(rc, 0)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["kind"], r["owner"], r["state"]),
                         ("decide", "bai5", "doing"))
        self.assertEqual(r["due"], NOW + 3600)
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["default"], "A")
        self.assertIn("bai4", meta["parties"])
        with self.assertRaises(Exception):
            self.run_claim_ref(rows, "bai6")       # 双认领只一裁
        self.assertEqual(rows[0]["owner"], "bai5")


class AskVetoCarrierTest(unittest.TestCase):
    def test_ask_default_flip_lands_bai0_veto_row(self):
        import reconciler as clerk
        row = decide_row(kind="ask", due=NOW - 1, owner="bai3",
                         src="bai1")
        acts = clerk.reconcile_aging([row], NOW)
        veto = [a for a in acts if a["kind"] == "veto-row"]
        self.assertEqual(len(veto), 1)
        self.assertEqual(veto[0]["row"]["owner"], "bai0")
        self.assertEqual(veto[0]["row"]["kind"], "veto")
        self.assertGreater(int(veto[0]["row"]["due"]), NOW)


class DependencyGraphTest(unittest.TestCase):
    def test_graph_edges_and_summary(self):
        contracts = [{"repo": "by940528-sudo/muse-ops", "number": 21,
                      "needs": ["issue_closed(by940528-sudo/muse-ops#20)",
                                "pr_merged(by940528-sudo/muse-pings#404)"]}]
        board = [{"id": 2, "owner": "bai3", "state": "ready",
                  "title": "等待", "updated": OLD, "blocked_by": [1]},
                 {"id": 1, "owner": "bai1", "state": "done",
                  "title": "前置", "updated": OLD}]
        facts = {"issues": [issue(20, state="closed"), issue(21)]}
        r = run(facts, board=board, contracts=contracts)
        g = r["dependency_graph"]
        needs = {(e["to"], e["satisfied"]) for e in g["edges"]
                 if e["kind"] == "needs"}
        self.assertIn(("by940528-sudo/muse-ops#20", True), needs)
        self.assertIn(("by940528-sudo/muse-pings#404", None), needs)
        bb = [e for e in g["edges"] if e["kind"] == "blocked_by"]
        self.assertEqual(bb[0]["satisfied"], True)
        self.assertEqual(g["summary"]["unknown"], 1)
        self.assertEqual(r["metrics"]["graph_edges"], len(g["edges"]))


if __name__ == "__main__":
    unittest.main()
