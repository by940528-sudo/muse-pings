#!/usr/bin/env python3
"""close_when A 级自动关单＋旧单 B 级提议回路夹具
（by940528-sudo/muse-ops#303，设计 §5/§9 Phase 3 任务 3）。

用法：python3 clerk/tests/close_when_test.py [-v]
覆盖：A 级证据全真当轮关单＋逐项回执（无稳定期观察，
by940528-sudo/muse-ops#526 板行 3780）、误关防护
（unknown/false/活行）、开关降 B、
B 级提议（显式关联已合入 PR、无合同、无活行、幂等）、反馈回路
驳回率统计与超阈值自动降 C、derive 层回执/提议纯函数；
ops#438 提议同步落 pool 行（同单去重一单一活行）、存量 pending
回填、反馈扫描自收口（/close、/hold、单已关、规则降 C）。
"""
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import reconciler as clerk_mod  # noqa: E402,F401
import reconciler  # noqa: E402
import schema  # noqa: E402 仓注册表单一正本
import derive as D  # noqa: E402
from rules.close import close_rule  # noqa: E402

NOW = 1797000000


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


WO = ("```yaml wo\nwo: 1\n"
      "close_when: [pr_merged(by940528-sudo/muse-trpg#332)]\n"
      "origin: by940528-sudo/muse-ops#264 §9\n```\n正文。")


def ev(issues, comments=None, merged=None, open_prs=None):
    repos = {}
    # 仓清单注册表派生（ops#711：硬编码漏新仓致完整性门误判）
    for repo in schema.REPO_NAMES:
        repos[repo] = {"open_prs": [], "open_issues": [],
                       "merged_prs": [], "closed_prs": [],
                       "closed_issues": [], "issue_bodies": {},
                       "issue_states": {}, "issue_comments": {}}
    for repo, prs in (merged or {}).items():
        repos[repo]["merged_prs"] = prs
    for repo, prs in (open_prs or {}).items():
        repos[repo]["open_prs"] = prs
    repos["muse-ops"]["open_issues"] = issues
    repos["muse-ops"]["issue_comments"] = comments or {}
    return {"type": "schedule", "xrepo": repos}


def issue(n, body=WO):
    return {"number": n, "title": f"单 {n}", "body": body,
            "created_at": iso(NOW - 86400)}


def merged_pr(n=332, base_ref="dev", title="施工", body="",
              created_ago=10800):
    # created_at 默认晚于单子（NOW-86400），过时间门（ops#467）。
    return {"number": n, "title": title, "body": body,
            "created_at": iso(NOW - created_ago),
            "merged_at": iso(NOW - 7200), "base_ref": base_ref}


def comment(body):
    return {"body": body, "created_at": iso(NOW - 3600),
            "html_url": "https://example/c"}


def kinds(actions):
    return [a["kind"] for a in actions]


class ALevelTest(unittest.TestCase):
    def plan(self, e, rows=()):
        # 关单单函数 close_when 段隔离：board_done_ok=False
        # 只关直关段（ops#639）。
        inputs = reconciler._close_scan_inputs(e, NOW)
        inputs["scan"]["board_done_ok"] = False
        return close_rule(board=list(rows), **inputs)["actions"]

    def test_first_true_closes_immediately_with_receipt(self):
        # 判据：证据全真当轮关闭、无观察评论（稳定期已删）
        e = ev([issue(700)], comments={"700": []},
               merged={"muse-trpg": [merged_pr()]})
        a1 = self.plan(e)
        self.assertEqual(kinds(a1), ["close-issue"])
        self.assertEqual(a1[0]["close_issue"],
                         {"repo": "muse-ops", "number": 700})
        body = a1[0]["comment"]["body"]
        self.assertIn("pr_merged(by940528-sudo/muse-trpg#332)` = true",
                      body)
        self.assertIn("已合入 dev", body)  # base_ref 落地判据
        self.assertIn("合同版本", body)
        self.assertIn("逐项回执", body)
        self.assertIn("当轮关单", body)
        self.assertNotIn("观察", body)
        self.assertIn("https://github.com/by940528-sudo/muse-trpg/pull/332",
                      body)
        self.assertTrue(a1[0]["comment"]["key"].startswith(
            "close-when-receipt:"))

    def test_pr_created_before_issue_never_closes(self):
        # ops#467：close_when 点名的 PR 建于单子之前 -> 时间门
        # 不采信，不关（旧 PR 不是本单交件）。
        e = ev([issue(708)], comments={"708": []},
               merged={"muse-trpg": [merged_pr(
                   created_ago=86400 + 3600)]})
        self.assertEqual(self.plan(e), [])

    def test_unknown_predicate_never_closes(self):
        # PR 事实不在快照面 -> unknown，不关（误关防护）
        e = ev([issue(701)], comments={"701": []})
        self.assertEqual(self.plan(e), [])

    def test_false_predicate_never_closes(self):
        e = ev([issue(702)], comments={"702": []},
               open_prs={"muse-trpg": [
                   {"number": 332, "title": "施工", "body": ""}]})
        self.assertEqual(self.plan(e), [])

    def test_live_row_blocks_auto_close(self):
        rows = [{"id": 1, "owner": "bai1", "state": "doing",
                 "ref": "ops#703", "blocked_by": []}]
        e = ev([issue(703)], comments={"703": []},
               merged={"muse-trpg": [merged_pr()]})
        self.assertEqual(self.plan(e, rows), [])

    def test_ready_norow_check_row_does_not_block_close(self):
        # PR #195 审查 F1：文员自建 norow 检出行未认领（ready）
        # 不是有人在办，证据全真照样当轮关单（否则首扫落行后
        # 互锁）；已认领（doing）有人接手判读，照常挡关单。
        e = ev([issue(707)], comments={"707": []},
               merged={"muse-trpg": [merged_pr()]})
        ready = [{"id": 900, "owner": "pool", "state": "ready",
                  "ref": "ops#707", "kind": "check",
                  "src": "ops-issue-norow-707", "blocked_by": []}]
        self.assertEqual(kinds(self.plan(e, ready)), ["close-issue"])
        doing = [dict(ready[0], state="doing", owner="bai1")]
        self.assertEqual(self.plan(e, doing), [])

    def test_comments_unreadable_still_closes(self):
        # 评论面读不到不挡 A 级当轮关单（观察标记已删）
        e = ev([issue(704)], comments={"704": None},
               merged={"muse-trpg": [merged_pr()]})
        self.assertEqual(kinds(self.plan(e)), ["close-issue"])

    def test_contract_change_still_closes_immediately(self):
        # 无稳定期：合同变更不重置任何等待，证据全真仍当轮关
        changed = WO.replace("origin: by940528-sudo/muse-ops#264 §9",
                             "origin: by940528-sudo/muse-ops#264 §9 改")
        e = ev([issue(705, body=changed)], comments={"705": []},
               merged={"muse-trpg": [merged_pr()]})
        self.assertEqual(kinds(self.plan(e)), ["close-issue"])



class BLevelTest(unittest.TestCase):
    def plan(self, e, rows=()):
        # 关单单函数 close_when 段隔离：board_done_ok=False
        # 只关直关段（ops#639）。
        inputs = reconciler._close_scan_inputs(e, NOW)
        inputs["scan"]["board_done_ok"] = False
        return close_rule(board=list(rows), **inputs)["actions"]

    def test_old_issue_linked_merged_pr_proposed(self):
        e = ev([issue(710, body="旧单无合同。")], comments={"710": []},
               merged={"muse-pings": [merged_pr(
                   n=50, base_ref="main", body="Closes by940528-sudo/muse-ops#710")]})
        a = self.plan(e)
        self.assertEqual(kinds(a), ["b-proposal"])  # ops#592 双写：评论＋落行同动作
        body = a[0]["comment"]["body"]
        self.assertIn("linked-merged-pr", body)
        self.assertIn("/hold", body)

    def test_text_mention_no_proposal(self):
        # ops#305/#48 型：标题/正文顺带提 ops#N 不是显式关联，
        # 不生 B 级提议（文本关联已删）。
        e = ev([issue(714, body="旧单。")], comments={"714": []},
               merged={"muse-pings": [merged_pr(
                   n=53, base_ref="main",
                   title="施工涉及 ops#714",
                   body="背景见 by940528-sudo/muse-ops#714")]})
        self.assertEqual(self.plan(e), [])

    def test_pr_created_before_issue_no_proposal(self):
        # ops#467：关联 PR 建于单子之前（背景引用形态）不生
        # B 级提议、不落提议行。
        e = ev([issue(713, body="旧单。")], comments={"713": []},
               merged={"muse-pings": [merged_pr(
                   n=52, base_ref="main", body="Closes by940528-sudo/muse-ops#713",
                   created_ago=86400 + 3600)]})
        a = self.plan(e)
        self.assertNotIn("b-proposal", kinds(a))
        self.assertNotIn("b-proposal-row", kinds(a))

    def test_proposal_idempotent(self):
        e = ev([issue(711, body="旧单。")], comments={"711": []},
               merged={"muse-pings": [merged_pr(
                   n=51, base_ref="main", body="Closes by940528-sudo/muse-ops#711")]})
        body = self.plan(e)[0]["comment"]["body"]
        e2 = ev([issue(711, body="旧单。")],
                comments={"711": [comment(body)]},
                merged={"muse-pings": [merged_pr(
                    n=51, base_ref="main", body="Closes by940528-sudo/muse-ops#711")]})
        a2 = self.plan(e2)
        self.assertNotIn("b-proposal", kinds(a2))
        # 统计 noop 出数：提议 1 待反馈 1
        self.assertTrue(any("驳回率" in a["text"] for a in a2))

    def test_no_proposal_with_live_row_or_contract(self):
        rows = [{"id": 2, "owner": "bai2", "state": "ready",
                 "ref": "ops#712", "blocked_by": []}]
        e = ev([issue(712, body="旧单。")], comments={"712": []},
               merged={"muse-pings": [merged_pr(
                   n=52, base_ref="main", body="Closes by940528-sudo/muse-ops#712")]})
        self.assertEqual(self.plan(e, rows), [])
        # 有 close_when 合同的单不走 B 级（A 级当轮关而非提议）
        e2 = ev([issue(713)], comments={"713": []},
                merged={"muse-trpg": [merged_pr()]})
        self.assertEqual(kinds(self.plan(e2)), ["close-issue"])

    def test_ready_norow_check_row_does_not_block_proposal(self):
        # PR #195 审查 F1 B 级同口径：ready norow 检出行不挡
        # B 级提议生成（derive.b_level_proposals 活行集同排除），
        # doing norow 照常挡（有人接手判读）。
        e = ev([issue(715, body="旧单。")], comments={"715": []},
               merged={"muse-pings": [merged_pr(
                   n=54, base_ref="main",
                   body="Closes by940528-sudo/muse-ops#715")]})
        ready = [{"id": 901, "owner": "pool", "state": "ready",
                  "ref": "ops#715", "kind": "check",
                  "src": "ops-issue-norow-715", "blocked_by": []}]
        self.assertEqual(kinds(self.plan(e, ready)),
                         ["b-proposal"])  # ops#592 双写：评论＋落行同动作
        doing = [dict(ready[0], state="doing", owner="bai1")]
        self.assertEqual(self.plan(e, doing), [])

    def test_feedback_reject_rate_and_demotion(self):
        # 10 条已决反馈：4 驳回 6 采纳 -> 驳回率 40% > 30% 降 C
        comments, issues = {}, []
        for i in range(10):
            n = 720 + i
            issues.append(issue(n, body="旧单。"))
            marker = f"<!-- clerk:b-proposal:linked-merged-pr:{i:012x} -->"
            verdict = "/hold 还没做完" if i < 4 else "/close"
            comments[str(n)] = [comment(f"[文员] B 级提议\n{marker}"),
                                comment(f"[bai1] {verdict}")]
        issues.append(issue(799, body="旧单待提议。"))
        comments["799"] = []
        e = ev(issues, comments=comments,
               merged={"muse-pings": [merged_pr(
                   n=60, base_ref="main", body="Closes by940528-sudo/muse-ops#799")]})
        a = self.plan(e)
        self.assertNotIn("b-proposal", kinds(a))  # 已降 C 不再提议
        stat = [x["text"] for x in a if "驳回率" in x["text"]]
        self.assertTrue(any("40%" in t and "降 C" in t for t in stat),
                        stat)

    def _accepted_event(self, n, verdict):
        marker = "<!-- clerk:b-proposal:linked-merged-pr:abcdef012345 -->"
        return ev([issue(n, body="旧单。")],
                  comments={str(n): [
                      comment(f"[文员] B 级提议关单\n{marker}"),
                      comment(verdict)]})

    def test_signed_close_acceptance_closes_proposed_issue(self):
        # B 级单无活行，ops302 /close 无行可销；采纳由此路径关单
        a = self.plan(self._accepted_event(760, "[bai2] /close"))
        closes = [x for x in a if x["kind"] == "close-issue"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["close_issue"],
                         {"repo": "muse-ops", "number": 760})
        self.assertIn("bai2", closes[0]["comment"]["body"])

    def test_unsigned_close_counts_feedback_but_never_closes(self):
        a = self.plan(self._accepted_event(761, "/close"))
        self.assertNotIn("close-issue", kinds(a))

    def test_signed_close_with_live_row_defers_to_row_owner(self):
        rows = [{"id": 3, "owner": "bai2", "state": "doing",
                 "ref": "ops#762", "blocked_by": []}]
        a = self.plan(self._accepted_event(762, "[bai2] /close"), rows)
        self.assertNotIn("close-issue", kinds(a))

    def test_feedback_below_threshold_still_proposes(self):
        comments, issues = {}, []
        for i in range(10):
            n = 740 + i
            issues.append(issue(n, body="旧单。"))
            marker = f"<!-- clerk:b-proposal:linked-merged-pr:{i:012x} -->"
            verdict = "/hold x" if i < 2 else "/close"
            comments[str(n)] = [comment(f"[文员] B 级提议\n{marker}"),
                                comment(f"[bai1] {verdict}")]
        issues.append(issue(798, body="旧单待提议。"))
        comments["798"] = []
        e = ev(issues, comments=comments,
               merged={"muse-pings": [merged_pr(
                   n=61, base_ref="main", body="Closes by940528-sudo/muse-ops#798")]})
        self.assertIn("b-proposal", kinds(self.plan(e)))



def prop_row(n, rid=90, state="ready", owner="pool"):
    return {"id": rid, "owner": owner, "state": state,
            "ref": f"ops#{n}", "kind": "check",
            "src": f"b-proposal-{n}", "blocked_by": [],
            "title": f"[文员B级提议] ops#{n}", "meta": ""}


class ProposalRowSyncTest(unittest.TestCase):
    """ops#438：提议同步落行/去重/回填/自收口。"""

    def plan(self, e, rows=()):
        # 关单单函数 close_when 段隔离：board_done_ok=False
        # 只关直关段（ops#639）。
        inputs = reconciler._close_scan_inputs(e, NOW)
        inputs["scan"]["board_done_ok"] = False
        return close_rule(board=list(rows), **inputs)["actions"]

    def _proposed(self, n, verdict=None):
        marker = "<!-- clerk:b-proposal:linked-merged-pr:abcdef012345 -->"
        cs = [{"body": f"[文员] B 级提议关单\n{marker}",
               "created_at": iso(NOW - 3600),
               "html_url": f"https://example/proposal-{n}"}]
        if verdict:
            cs.append({"body": verdict,
                       "created_at": iso(NOW - 1800),
                       "html_url": f"https://example/verdict-{n}"})
        return ev([issue(n, body="旧单。")], comments={str(n): cs})

    def test_new_proposal_syncs_pool_row(self):
        e = ev([issue(710, body="旧单无合同。")], comments={"710": []},
               merged={"muse-pings": [merged_pr(
                   n=50, base_ref="main", body="Closes by940528-sudo/muse-ops#710")]})
        a = self.plan(e)
        # ops#592 双写：提议评论与 pool 行同动作同生
        self.assertEqual(kinds(a), ["b-proposal"])
        self.assertIn("comment", a[0])
        row = a[0]["row"]
        self.assertEqual(row["owner"], "pool")
        self.assertEqual(row["src"], "b-proposal-710")
        self.assertEqual(row["ref"], "ops#710")
        self.assertIn("[文员B级提议]", row["title"])
        self.assertIn("linked-merged-pr", row["title"])

    def test_second_proposal_no_stacked_row_notes_existing(self):
        # 提议行已在板 + 新 PR 合入触发第二条提议：评论照发、行不叠、
        # 原行留痕补依据（提议行不算活行覆盖，不挡新提议生成）。
        marker = "<!-- clerk:b-proposal:linked-merged-pr:0123456789ab -->"
        e = ev([issue(711, body="旧单。")],
               comments={"711": [comment(f"[文员] B 级提议\n{marker}")]},
               merged={"muse-pings": [merged_pr(
                   n=51, base_ref="main", body="Closes by940528-sudo/muse-ops#711")]})
        a = self.plan(e, rows=[prop_row(711)])
        self.assertIn("b-proposal", kinds(a))
        self.assertNotIn("b-proposal-row", kinds(a))
        notes = [x for x in a if x["kind"] == "b-proposal-row-note"]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["update"]["id"], 90)
        self.assertIn("muse-pings#51", notes[0]["draft"])

    def test_stock_pending_backfilled_one_row_per_issue(self):
        # 存量两条 pending 提议（如 ops#415）无行 -> 回填恰一行
        m1 = "<!-- clerk:b-proposal:linked-merged-pr:aaaaaaaaaaaa -->"
        m2 = "<!-- clerk:b-proposal:linked-merged-pr:bbbbbbbbbbbb -->"
        e = ev([issue(415, body="旧单。")],
               comments={"415": [comment(f"[文员] 提议一\n{m1}"),
                                 comment(f"[文员] 提议二\n{m2}")]})
        a = self.plan(e)
        rows = [x for x in a if x["kind"] == "b-proposal-row"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["row"]["src"], "b-proposal-415")
        # 行已在板时不重复回填
        a2 = self.plan(e, rows=[prop_row(415)])
        self.assertNotIn("b-proposal-row", kinds(a2))

    def test_hold_self_closes_row_with_evidence(self):
        a = self.plan(self._proposed(763, "[bai3] /hold 还没做完"),
                      rows=[prop_row(763)])
        done = [x for x in a if x["kind"] == "row-done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["done"], 90)
        self.assertIn("https://example/verdict-763", done[0]["draft"])
        self.assertNotIn("close-issue", kinds(a))

    def test_close_self_closes_row_and_issue_despite_row(self):
        # 认领者/他人 /close：提议行不挡采纳关单，同轮行自收口
        a = self.plan(self._proposed(764, "[bai2] /close"),
                      rows=[prop_row(764, owner="bai2", state="doing")])
        self.assertIn("close-issue", kinds(a))
        done = [x for x in a if x["kind"] == "row-done"]
        self.assertEqual([d["done"] for d in done], [90])
        self.assertIn("https://example/verdict-764", done[0]["draft"])

    def test_closed_issue_self_closes_row(self):
        e = ev([], comments={})
        e["xrepo"]["muse-ops"]["closed_issues"] = [
            {"number": 765, "title": "旧单", "body": "",
             "closed_at": iso(NOW - 600)}]
        a = self.plan(e, rows=[prop_row(765)])
        done = [x for x in a if x["kind"] == "row-done"]
        self.assertEqual([d["done"] for d in done], [90])
        self.assertIn("issues/765", done[0]["draft"])

    def test_demoted_rule_self_closes_and_no_backfill(self):
        comments, issues = {}, []
        for i in range(10):
            n = 720 + i
            issues.append(issue(n, body="旧单。"))
            marker = f"<!-- clerk:b-proposal:linked-merged-pr:{i:012x} -->"
            verdict = "/hold 还没做完" if i < 4 else "/close"
            comments[str(n)] = [comment(f"[文员] B 级提议\n{marker}"),
                                comment(f"[bai1] {verdict}")]
        issues.append(issue(766, body="旧单。"))
        marker = "<!-- clerk:b-proposal:linked-merged-pr:cccccccccccc -->"
        comments["766"] = [comment(f"[文员] B 级提议\n{marker}")]
        a = self.plan(ev(issues, comments=comments),
                      rows=[prop_row(766)])
        done = [x for x in a if x["kind"] == "row-done"
                and x["done"] == 90]
        self.assertEqual(len(done), 1)
        self.assertIn("降 C", done[0]["draft"])
        self.assertNotIn("b-proposal-row", kinds(a))

    def test_hold_rearms_exactly_one_reproposal_same_evidence(self):
        # by940528-sudo/muse-ops#798 关单复盘（板行 6328）：同证据
        # 提议被 /hold 后，障碍（活板行）消除、条件再成立时须恰
        # 重提议一次并回填提议行；pending 不重复；再次 /hold 再
        # 武装一次。无驳回记录时 key 与存量口径（证据哈希）一致。
        import hashlib
        import re as _re

        def key_of(body):
            m = _re.search(r"<!-- clerk:(b-proposal:[^ ]+) -->", body)
            self.assertIsNotNone(m, body)
            return m.group(1)

        def event(comments):
            return ev([issue(780, body="旧单。")],
                      comments={"780": comments},
                      merged={"muse-pings": [merged_pr(
                          n=50, base_ref="main",
                          body="Closes by940528-sudo/muse-ops#780")]})

        def cmt(cid, body):
            return {"id": cid, "body": body,
                    "created_at": iso(NOW - 3600),
                    "html_url": f"https://example/c{cid}"}

        a1 = self.plan(event([]))
        self.assertEqual(kinds(a1), ["b-proposal"])
        body1 = a1[0]["comment"]["body"]
        evidence = (f"显式关联 PR by940528-sudo/muse-pings#50 "
                    f"已合入 main（{iso(NOW - 7200)}），"
                    "本单无 close_when 合同")
        stock_key = ("b-proposal:linked-merged-pr:"
                     + hashlib.sha256(evidence.encode())
                     .hexdigest()[:12])
        self.assertEqual(key_of(body1), stock_key)

        hold1 = cmt(102, "[bai3] /hold 名下尚有未终结板行")
        comments = [cmt(101, body1), hold1]
        # 障碍未消除（实质活行在板）：不提前催，提议行自收口。
        obstacle = {"id": 91, "owner": "bai3", "state": "doing",
                    "ref": "ops#780", "blocked_by": []}
        a_blocked = self.plan(event(comments),
                              rows=[prop_row(780), obstacle])
        self.assertNotIn("b-proposal", kinds(a_blocked))
        self.assertEqual([x["done"] for x in a_blocked
                          if x["kind"] == "row-done"], [90])

        # 障碍消除、条件再成立：恰重提议一次＋回填 pool 提议行。
        a2 = self.plan(event(comments), rows=[])
        props2 = [x for x in a2 if x["kind"] == "b-proposal"]
        self.assertEqual(len(props2), 1, kinds(a2))
        body2 = props2[0]["comment"]["body"]
        self.assertNotEqual(key_of(body2), key_of(body1))
        self.assertEqual(props2[0]["row"]["src"], "b-proposal-780")
        self.assertEqual(props2[0]["row"]["owner"], "pool")

        # 重提议 pending：同决断下不二次提议、行不自收口。
        comments2 = comments + [cmt(103, body2)]
        a3 = self.plan(event(comments2),
                       rows=[prop_row(780, rid=92)])
        self.assertNotIn("b-proposal", kinds(a3))
        self.assertNotIn("row-done", kinds(a3))

        # 再次 /hold：再武装恰一次，新 key 与前两代均不同，
        # 旧提议行自收口、新提议行同动作回填。
        comments3 = comments2 + [cmt(104, "[bai3] /hold 仍有障碍")]
        a4 = self.plan(event(comments3),
                       rows=[prop_row(780, rid=92)])
        props4 = [x for x in a4 if x["kind"] == "b-proposal"]
        self.assertEqual(len(props4), 1, kinds(a4))
        body4 = props4[0]["comment"]["body"]
        self.assertNotIn(key_of(body4),
                         (key_of(body1), key_of(body2)))
        self.assertEqual(props4[0]["row"]["src"], "b-proposal-780")
        self.assertEqual([x["done"] for x in a4
                          if x["kind"] == "row-done"], [92])

        # 第三代 pending 同样不重复；统计口径不变（每提议一条
        # record：2 驳回＋1 待反馈）。
        comments4 = comments3 + [cmt(105, body4)]
        inputs = reconciler._close_scan_inputs(event(comments4), NOW)
        inputs["scan"]["board_done_ok"] = False
        out = close_rule(board=[prop_row(780, rid=93)], **inputs)
        self.assertNotIn("b-proposal", kinds(out["actions"]))
        st = out["proposal_stats"]["linked-merged-pr"]
        self.assertEqual((st["proposed"], st["rejected"],
                          st["pending"]), (3, 2, 1))

    def test_pending_row_kept_and_unreadable_comments_untouched(self):
        a = self.plan(self._proposed(767), rows=[prop_row(767)])
        self.assertNotIn("row-done", kinds(a))
        e = ev([issue(768, body="旧单。")], comments={"768": None})
        a2 = self.plan(e, rows=[prop_row(768)])
        self.assertNotIn("row-done", kinds(a2))
        self.assertNotIn("b-proposal-row", kinds(a2))

class DerivePureTest(unittest.TestCase):
    def test_receipt_and_close_action(self):
        contract = {"repo": "by940528-sudo/muse-ops", "number": 10,
                    "close_when": ["pr_merged(by940528-sudo/muse-trpg#332)"]}
        facts = {"issues": [{"repo": "by940528-sudo/muse-ops",
                             "number": 10, "state": "open",
                             "created_at": NOW - 7200}],
                 "prs": [{"repo": "by940528-sudo/muse-trpg", "number": 332,
                          "state": "closed", "merged_at": iso(NOW - 3600),
                          "base_ref": "dev", "created_at": NOW - 5400}]}
        r1 = D.derive(facts, [], [contract], {}, NOW)
        self.assertEqual(r1["actions"], [])  # derive 义务去抖未满（照旧不删）
        r2 = D.derive(facts, [], [contract], {}, NOW, prev=r1["state"])
        self.assertEqual([a["kind"] for a in r2["actions"]], ["close-issue"])
        receipt = r2["actions"][0]["receipt"]
        self.assertEqual(receipt["predicates"][0]["value"], True)
        self.assertIn("dev", receipt["predicates"][0]["reason"])

    def test_time_gate_helper_and_needs_exempt(self):
        # ops#467 时间门判据本体＋needs 豁免：旧 PR 作前置依赖
        # （needs）照常成立，作 close_when 证据被门拦。
        self.assertTrue(D.pr_evidence_admissible(NOW - 10, NOW - 20))
        self.assertFalse(D.pr_evidence_admissible(NOW - 20, NOW - 10))
        self.assertFalse(D.pr_evidence_admissible(NOW - 10, NOW - 10))
        self.assertFalse(D.pr_evidence_admissible("", NOW - 10))
        self.assertFalse(D.pr_evidence_admissible(NOW - 10, None))
        facts = {"issues": [{"repo": "by940528-sudo/muse-ops",
                             "number": 11, "state": "open",
                             "created_at": NOW - 7200}],
                 "prs": [{"repo": "by940528-sudo/muse-trpg", "number": 300,
                          "state": "closed",
                          "created_at": NOW - 86400,
                          "merged_at": iso(NOW - 3600),
                          "base_ref": "dev"}]}
        pred = ["pr_merged(by940528-sudo/muse-trpg#300)"]
        ok, _u, _d = D.eval_all(
            pred, facts, NOW, ctx="by940528-sudo/muse-ops#11")
        self.assertTrue(ok)  # needs 口径：不传门旗
        ok2, _u2, detail = D.eval_all(
            pred, facts, NOW, ctx="by940528-sudo/muse-ops#11",
            gate_pr_evidence=True)
        self.assertFalse(ok2)
        self.assertIn("时间门", detail[0]["reason"])

    def test_proposal_stats_thresholds(self):
        rec = ([{"rule": "r", "outcome": "reject"}] * 3
               + [{"rule": "r", "outcome": "accept"}] * 7)
        st = close_rule(proposal_records=rec)["proposal_stats"]["r"]
        self.assertEqual(st["reject_rate"], 0.3)
        self.assertFalse(st["demoted"])  # 超 30% 才降，等于不降
        rec2 = [{"rule": "r", "outcome": "reject"}] * 9
        self.assertFalse(
            close_rule(proposal_records=rec2)["proposal_stats"]["r"]
            ["demoted"])  # 样本<10


if __name__ == "__main__":
    unittest.main()
