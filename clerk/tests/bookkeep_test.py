#!/usr/bin/env python3
"""文员机械记账测试（ops#83 [T2]：M10 轮次机械计数＋M11 状态块免手工）。

覆盖：
  A. bookkeep 纯函数：状态块插入/指针更新/叙事保留/轮次栏/幂等/
     旧式写法归一；轮次账首行格式与解析往返、预警/耗尽标记。
  B. plan 层：/verdict 派生单轨只收口认领行（计轮归对账 ⑦
     reconcile_xrepo_rounds，见 four_ledgers_test）、已计轮 verdict
     重放补账＋第 3 轮耗尽落池行；/round 异议往返计数、打回不走
     /round 防双计；
     schedule 状态块对账（缺块补、已正确跳过、无行跳过、单轮上限）。
  C. iolive 执行层：patch-body 重读正文再拼（不覆盖人工同期改帖）、
     已正确跳过、读失败出声不盲写；轮次账评论幂等标记防重复。

用法：python3 clerk/tests/bookkeep_test.py [-v]
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import bookkeep  # noqa: E402
import gh  # noqa: E402
import reconciler as clerk_mod  # noqa: E402
from reconciler import apply as iolive  # noqa: E402
import store  # noqa: E402
import teamlib  # noqa: E402

NOW = 1796982500


def row(id, owner="pool", state="ready", ref="ops#83", kind="review",
        meta="", title="[审] PR", gen=1):
    return {"id": id, "owner": owner, "state": state, "blocked_by": [],
            "lease_until": 0, "gen": gen, "ref": ref, "title": title,
            "updated": NOW, "kind": kind, "src": "", "due": 0,
            "holder": "", "meta": meta}


class BookkeepPureTest(unittest.TestCase):
    def test_insert_missing_block(self):
        out = bookkeep.splice_status_block("正文第一行\n", [692])
        self.assertTrue(out.startswith("> 现状见活板 ｜ 板行 692\n\n正文第一行"))

    def test_preserve_narrative_update_pointer(self):
        body = "> 交件待审，合入后续长尾 ｜ 板行 100\n\n代次：2\n"
        out = bookkeep.splice_status_block(body, [692, 693])
        self.assertIn("> 交件待审，合入后续长尾 ｜ 板行 692、693", out)
        self.assertIn("代次：2", out)

    def test_idempotent(self):
        body = "> 在办 ｜ 板行 692 ｜ 轮次：1/3\n\n正文\n"
        self.assertIsNone(bookkeep.splice_status_block(body, [692], 1))
        # used=None（单据线程不掌握轮次）保留已有轮次栏，不抹不改
        self.assertIsNone(bookkeep.splice_status_block(body, [692], None))

    def test_rounds_column_update_and_legacy_normalize(self):
        body = "> 在办 ｜ 活板行：#100\n\n正文\n"
        out = bookkeep.splice_status_block(body, [692], 2)
        self.assertIn("> 在办 ｜ 板行 692 ｜ 轮次：2/3", out)

    def test_no_block_deep_in_body_not_recognized(self):
        body = "首行正文\n\n> 引用 ｜ 板行 100\n"
        out = bookkeep.splice_status_block(body, [692])
        self.assertTrue(out.startswith("> 现状见活板 ｜ 板行 692"))
        self.assertIn("> 引用 ｜ 板行 100", out)

    def test_ledger_format_roundtrip_and_escalation(self):
        b1 = bookkeep.ledger_body(1, "打回", "bai1", "muse-pings", 39)
        self.assertEqual(b1.splitlines()[0],
                         "轮次：1/3｜事件：打回｜经手：bai1")
        self.assertIn("by940528-sudo/muse-pings#39", b1)
        self.assertEqual(bookkeep.parse_ledger(b1),
                         {"used": 1, "limit": 3, "event": "打回",
                          "signer": "bai1"})
        self.assertIn("轮次预警",
                      bookkeep.ledger_body(2, "异议往返", "bai2",
                                           "muse-ops", 83))
        self.assertIn("轮次预算耗尽",
                      bookkeep.ledger_body(3, "改派重开", "bai3",
                                           "muse-ops", 83))
        self.assertIsNone(bookkeep.parse_ledger("普通评论"))


def verdict_ev(body, thread_body="> 交件待审 ｜ 板行 700\n\n代次：2｜执行人：bai6｜审查者：bai1\n\n单：by940528-sudo/muse-ops#83\n"):
    return {"type": "comment", "repo": "muse-pings", "number": 39,
            "comment_id": 555, "author": "by940528-sudo",
            "author_login": "by940528-sudo",
            "author_association": "OWNER", "signer": "bai1",
            "body": body, "is_pr": True, "thread_body": thread_body,
            "pr_head": "", "key": "comment-555"}


class PlanRoundsTest(unittest.TestCase):
    def test_verdict_changes_closes_row_no_count(self):
        # 派生单轨：verdict 只收口认领行 done，不转行、不在本路
        # 计轮（计轮归对账 ⑦ 按评论全集扫描，four_ledgers_test）
        rows = [row(700, owner="bai1", ref="pings#39",
                    meta=teamlib.fmt_meta({"chain": "1", "rounds": "1"}))]
        ev = verdict_ev("[bai1] /verdict changes ｜ 证据不足")
        actions = clerk_mod.reconcile(ev, rows, NOW, set())
        self.assertEqual([a["kind"] for a in actions], ["row-done"])
        meta = teamlib.parse_meta(actions[0]["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "1")
        self.assertEqual(meta["verdict"], "changes")
        self.assertEqual(meta["verdict_by"], "bai1")

    def test_third_round_exhausted_pool_row(self):
        # 已计满 3 轮的 verdict 重放补账：耗尽 decide/池行照落
        rows = [row(700, owner="bai6", ref="pings#39",
                    meta=teamlib.fmt_meta(
                        {"rounds": "3", "rounds_src": "c555=3"}))]
        actions = clerk_mod.reconcile(
            verdict_ev("[bai1] /verdict changes ｜ 仍不行"), rows, NOW, set())
        pool = next(a for a in actions
                    if a["kind"] == "rounds-exhausted-row")
        self.assertEqual(pool["row"]["owner"], "pool")
        self.assertEqual(pool["row"]["src"], "rounds-exhausted-pings#39")

    def test_round_command_and_no_double_count(self):
        rows = [row(700, owner="bai6", ref="pings#39",
                    meta=teamlib.fmt_meta({"rounds": "1"}))]
        ev = verdict_ev("[bai6] /round 异议往返 ｜ 异议成立重审")
        ev["signer"] = "bai6"
        actions = clerk_mod.reconcile(ev, rows, NOW, set())
        cnt = next(a for a in actions if a["kind"] == "rounds-count")
        self.assertEqual(
            teamlib.parse_meta(cnt["update"]["set"]["meta"])["rounds"], "2")
        ledger = next(a for a in actions if a["kind"] == "rounds-ledger")
        self.assertTrue(ledger["comment"]["body"].startswith(
            "轮次：2/3｜事件：异议往返｜经手：bai6"))
        # 打回不走 /round（防与 /verdict 双计）
        ev2 = verdict_ev("[bai1] /round 打回")
        out = clerk_mod.reconcile(ev2, rows, NOW, set())
        self.assertEqual(out[0]["kind"], "noop")


class PlanStatusBlockScanTest(unittest.TestCase):
    def test_scan_patches_stale_skips_ok_and_rowless(self):
        rows = [row(692, owner="bai6", ref="ops#83", kind="work"),
                row(693, owner="bai1", ref="ops#84", kind="work")]
        ev = {"type": "schedule", "repo": "muse-pings", "number": None,
              "key": "schedule",
              "xrepo": {"muse-ops": {
                  "open_issues": [
                      {"number": 83, "title": "t", "body": "顺位：…\n"},
                      {"number": 84, "title": "t",
                       "body": "> 在办〔板况：bai1 ready〕 ｜ 板行 693\n\n正文\n"},
                      {"number": 85, "title": "t", "body": "无行单\n"}],
                  "open_prs": []}}}
        actions = clerk_mod.reconcile_bookkeep_scan(ev, rows, NOW)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["patch_body"]["number"], 83)
        self.assertEqual(actions[0]["patch_body"]["row_ids"], [692])


class FakeTransport:
    def __init__(self, bodies):
        self.bodies = dict(bodies)
        self.comments = []
        self.fail_get = False

    def get_issue(self, repo, number):
        if self.fail_get:
            return 500, {}
        return 200, {"body": self.bodies.get((repo, number), "")}

    def patch_issue(self, repo, number, body):
        if body.get("body") is not None:
            self.bodies[(repo, number)] = body["body"]
        return 200, {}

    def list_comments(self, repo, number):
        return 200, [{"body": b} for b in self.comments]

    def post_comment(self, repo, number, body):
        self.comments.append(body)
        return 201, {}

    def put_contents(self, repo, path, content, message, sha=None, branch=None):
        return 200, {}


class IolivePatchBodyTest(unittest.TestCase):
    def _action(self):
        return {"kind": "status-block", "text": "x", "writes": 1,
                "draft": None,
                "patch_body": {"repo": "muse-ops", "number": 83,
                               "row_ids": [692], "used": None}}

    def test_reread_preserves_human_edit(self):
        # 快照后人工改了叙事句：重读再拼只更新指针，不覆盖人话
        t = FakeTransport({("by940528-sudo/muse-ops", 83):
                           "> 人工新叙事 ｜ 板行 100\n\n正文\n"})
        w = iolive.ActionApplier(store.Store(t), board_branch="main")
        res = w.apply([self._action()], [], {}, NOW)
        self.assertEqual(res["patched"], [83])
        self.assertIn("> 人工新叙事 ｜ 板行 692",
                      t.bodies[("by940528-sudo/muse-ops", 83)])

    def test_already_correct_skips_and_get_failure_speaks(self):
        t = FakeTransport({("by940528-sudo/muse-ops", 83):
                           "> 在办 ｜ 板行 692\n"})
        w = iolive.ActionApplier(store.Store(t), board_branch="main")
        res = w.apply([self._action()], [], {}, NOW)
        self.assertEqual(res["patch_skipped"], [83])
        t.fail_get = True
        res = w.apply([self._action()], [], {}, NOW)
        self.assertEqual(res["failed"], [83])

    def test_ledger_comment_idempotent(self):
        t = FakeTransport({})
        w = iolive.ActionApplier(store.Store(t), board_branch="main")
        act = {"kind": "rounds-ledger", "text": "x", "writes": 1,
               "draft": None,
               "comment": {"repo": "muse-ops", "number": 83,
                           "key": "rounds-muse-pings-39-555",
                           "body": "轮次：1/3｜事件：打回｜经手：bai1"}}
        w.apply([act], [], {}, NOW)
        res = w.apply([act], [], {}, NOW)
        self.assertEqual(len(t.comments), 1)
        self.assertEqual(res["comment_skipped"],
                         ["rounds-muse-pings-39-555"])


class ReworkB1StatusBlockTest(unittest.TestCase):
    """PR #43 返工 B1：状态块识别放宽形态 + 认不准出声不盲插。"""

    def test_machine_line_first_block_second(self):
        # 本 PR 正文形态：机读行首行 + 状态块第二行，不得插双块
        body = ("代次：2｜执行人：bai6｜审查者：pool｜验收人：值日\n"
                "> 交件待审 ｜ 板行 692\n\n单：by940528-sudo/muse-ops#83\n")
        out = bookkeep.splice_status_block(body, [736], 1)
        self.assertEqual(out.count("板行"), 1)
        self.assertIn("> 交件待审 ｜ 板行 736 ｜ 轮次：1/3", out)
        self.assertTrue(out.startswith("代次：2"))
        # 机读行解析与关联单口径同认此形态（判据统一）
        self.assertEqual(clerk_mod.parse_machine_line(body)["author"], "bai6")
        self.assertEqual(gh.linked_issue_numbers(body), [])

    def test_block_variants_recognized(self):
        for body, ids in [
                ("> 在办 | 板行 692 | 轮次：1/3\n正文\n", [692]),      # 半角竖线
                ("> 在办 ｜ 板行 无\n正文\n", []),                     # render 自产
                ("> 在办 ｜ 板行 692 693\n正文\n", [692, 693]),        # 空格分隔
                ("> 在办 ｜ 板行 692、693 ｜ 备注：等合入\n正文\n",
                 [692, 693])]:                                          # 尾随字段
            cur = bookkeep.parse_status_block(body)
            self.assertIsNotNone(cur, body)
            self.assertEqual(cur["ids"], ids, body)
        # 尾随字段保留、轮次栏在尾随字段后不产生双栏
        out = bookkeep.splice_status_block(
            "> 在办 ｜ 板行 692 ｜ 备注：等合入 ｜ 轮次：1/3\n", [692], 2)
        self.assertEqual(out.count("轮次"), 1)
        self.assertIn("备注：等合入", out)
        self.assertIn("轮次：2/3", out)
        # 「板行 无」往返：render 后认得回、已一致幂等
        rendered = bookkeep.render_status_block("在办", []) + "\n正文\n"
        self.assertIsNone(bookkeep.splice_status_block(rendered, []))

    def test_ambiguous_block_speaks_not_blind_insert(self):
        body = "> 在办 ｜ 板行 待定\n\n正文\n"
        with self.assertRaises(bookkeep.AmbiguousStatusBlock):
            bookkeep.splice_status_block(body, [692])
        act = clerk_mod.status_block_action("muse-ops", 83, body,
                                            [row(692, ref="ops#83",
                                                 kind="work")])
        self.assertEqual(act["kind"], "noop")
        self.assertIn("跳过", act["text"])
        # iolive 重读后认不准 -> failed 出声（带仓名），不 PATCH
        t = FakeTransport({("by940528-sudo/muse-ops", 83): body})
        res = iolive.ActionApplier(store.Store(t), board_branch="main").apply(
            [{"kind": "status-block", "text": "x", "writes": 1,
              "draft": None,
              "patch_body": {"repo": "muse-ops", "number": 83,
                             "row_ids": [692], "used": None}}], [], {}, NOW)
        self.assertEqual(res["failed"], [83])
        self.assertIn(("by940528-sudo/muse-ops#83",
                       "ambiguous-status-block"), res["failed_detail"])
        self.assertEqual(t.bodies[("by940528-sudo/muse-ops", 83)], body)


class ReworkB2IdempotentTest(unittest.TestCase):
    """B2：轮次计数幂等、动作组整组执行（熔断已删）、部分失败可补账。"""

    def _apply_meta(self, rows, actions):
        for a in actions:
            if a.get("update"):
                r = next(x for x in rows if x["id"] == a["update"]["id"])
                r.update(a["update"]["set"])
        return rows

    def test_round_replay_no_double_count_but_reledgers(self):
        rows = [row(700, owner="bai1", ref="pings#39",
                    meta=teamlib.fmt_meta({"rounds": "1"}))]
        ev = verdict_ev("[bai6] /round 异议往返 ｜ 异议")
        first = clerk_mod.reconcile(ev, rows, NOW, set())
        self.assertIn("rounds-count", [a["kind"] for a in first])
        rows = self._apply_meta(rows, first)
        # 同一评论事件重放：不再 +1，只重产账组供补缺失
        again = clerk_mod.reconcile(ev, rows, NOW, set())
        kinds = [a["kind"] for a in again]
        self.assertNotIn("rounds-count", kinds)
        ledger = next(a for a in again if a["kind"] == "rounds-ledger")
        self.assertTrue(ledger["comment"]["body"].startswith("轮次：2/3"))
        self.assertEqual(
            teamlib.parse_meta(rows[0]["meta"])["rounds"], "2")

    def test_verdict_replay_after_counted_reledgers(self):
        # 对账 ⑦ 已计轮（meta.rounds_src 在册）后同一 verdict
        # 重放：不重复计数、不收口，补缺失账/耗尽池行
        rows = [row(700, owner="bai6", ref="pings#39",
                    meta=teamlib.fmt_meta(
                        {"rounds": "3", "rounds_src": "c555=3"}))]
        ev = verdict_ev("[bai1] /verdict changes ｜ 不行")
        again = clerk_mod.reconcile(ev, rows, NOW, set())
        kinds = [a["kind"] for a in again]
        self.assertIn("rounds-ledger", kinds)
        self.assertIn("rounds-exhausted-row", kinds)
        self.assertNotIn("verdict-return", kinds)
        self.assertNotIn("row-done", kinds)
        ledger = next(a for a in again if a["kind"] == "rounds-ledger")
        self.assertTrue(ledger["comment"]["body"].startswith("轮次：3/3"))
        self.assertEqual(ledger["comment"]["number"], 83)  # 落关联单
        self.assertEqual(ledger["comment"]["repo"], "muse-ops")
        self.assertEqual(ledger["comment"]["key"],
                         "rounds-muse-pings-39-555")

    def test_group_kept_whole_no_circuit_breaker(self):
        # 熔断已删（2026-12-11，main，用户亲示）：B2「动作组不拆散」
        # 由不设写入上限满足——emit 全数保留、apply 整组执行，
        # 不再有 circuit-dropped/dropped 静默丢弃路径。
        rows = [row(700, owner="bai6", ref="pings#39",
                    meta=teamlib.fmt_meta(
                        {"rounds": "3", "rounds_src": "c555=3"}))]
        actions = clerk_mod.reconcile(
            verdict_ev("[bai1] /verdict changes ｜ 不行"), rows, NOW, set())
        self.assertTrue(all(a.get("group") for a in actions
                            if a["writes"]))
        kept = clerk_mod.emit(actions, return_kept=True)
        self.assertEqual([a["kind"] for a in kept],
                         [a["kind"] for a in actions])
        t = FakeTransport({})
        res = iolive.ActionApplier(store.Store(t), board_branch="main").apply(kept, rows, {}, NOW)
        self.assertNotIn("dropped", res)
        self.assertEqual(res["failed"], [])
        # 整组都落了：账评论＋耗尽池行
        self.assertTrue(res["written"])
        self.assertTrue(res["commented"] or res["patched"]
                        or res["patch_skipped"])


class ReworkB3RoundGuardTest(unittest.TestCase):
    """B3：/round 当事人与阶段校验。"""

    def test_outsider_and_merge_stage_rejected(self):
        rows = [row(700, owner="bai1", ref="pings#39",
                    meta=teamlib.fmt_meta({"rounds": "1"}))]
        out = clerk_mod.reconcile(
            verdict_ev("[bai4] /round 异议往返 ｜ 无关人灌轮次"),
            rows, NOW, set())
        self.assertEqual(out[0]["kind"], "noop")
        self.assertIn("非当事人", out[0]["text"])
        # 审查者本人可以、作者可以（当事人）
        for signer in ("bai1", "bai6"):
            acts = clerk_mod.reconcile(
                verdict_ev(f"[{signer}] /round 改派重开 ｜ 重开"),
                [dict(rows[0])], NOW, set())
            self.assertIn("rounds-count", [a["kind"] for a in acts], signer)
        # stage=merge 终审已通过：当事人也不受理
        merged = [row(700, owner="bai1", ref="pings#39",
                      meta=teamlib.fmt_meta({"rounds": "1",
                                             "stage": "merge"}))]
        out = clerk_mod.reconcile(
            verdict_ev("[bai1] /round 异议往返 ｜ 已通过还灌"),
            merged, NOW, set())
        self.assertEqual(out[0]["kind"], "noop")
        self.assertIn("终审通过", out[0]["text"])


class ReworkB4LedgerTargetTest(unittest.TestCase):
    """B4：轮次账落点只认首部锚定声明，正文提及不劫持。"""

    def _ledger_target(self, thread_body):
        rows = [row(700, owner="bai1", ref="pings#39", meta="")]
        ev = verdict_ev("[bai1] /verdict changes ｜ 不行",
                        thread_body=thread_body)
        acts = clerk_mod.rounds_actions(ev, rows[0], 1, "打回", "bai1")
        led = next(a for a in acts if a["kind"] == "rounds-ledger")
        return led["comment"]["repo"], led["comment"]["number"]

    def test_body_mention_and_qingdan_not_hijack(self):
        head = "代次：2｜执行人：bai6｜审查者：bai1\n"
        # 正文深处示例提及 + 「清单：」子串：都不认，落 PR 线程
        body = head + "\n示例：单：by940528-sudo/muse-ops#999\n清单：#888\n"
        self.assertEqual(self._ledger_target(body), ("muse-pings", 39))
        # 首部锚定声明认：跨仓与同仓
        self.assertEqual(self._ledger_target(
            head + "单：by940528-sudo/muse-ops#83（T2）\n正文 单：#999\n"),
            ("muse-ops", 83))
        self.assertEqual(self._ledger_target(
            "代次：2｜执行人：bai6｜审查者：bai1｜单：#83\n"),
            ("muse-pings", 83))
        # 机读行「清单：」不误取为关联单
        self.assertIsNone(clerk_mod.parse_machine_line(
            "代次：2｜执行人：bai6｜审查者：bai1｜清单：#888")["issue_no"])


class ReworkB5ScanTest(unittest.TestCase):
    """B5+S3：轮次只取 live 审查行、本仓 error/truncated 出声、
    上限 capped 分支与轮转。"""

    def _ev(self, snap):
        return {"type": "schedule", "repo": "muse-pings", "number": None,
                "key": "schedule", "xrepo": snap}

    def test_live_review_rounds_only(self):
        rows = [row(600, owner="bai1", ref="pings#39", state="done",
                    meta=teamlib.fmt_meta({"rounds": "3"})),
                row(700, owner="bai2", ref="pings#39",
                    meta=teamlib.fmt_meta({"rounds": "1"}))]
        snap = {"muse-pings": {"open_issues": [], "open_prs": [
            {"number": 39, "title": "t",
             "body": "> 在办〔板况：bai2 ready〕 ｜ 板行 700 ｜ 轮次：1/3\n"}]}}
        # done 旧链 rounds=3 在前：正确块不被改成 3/3（无动作）
        self.assertEqual(
            clerk_mod.reconcile_bookkeep_scan(self._ev(snap), rows, NOW), [])

    def test_home_error_and_truncated_speak(self):
        # main 2026-12-11 起 muse-pings 本仓亦入对账：本仓 error 由
        # 对账段出声（B5 不静默），状态块段不重复报；truncated 仍
        # 由状态块段出声。两段合看不断声。
        snap = {"muse-pings": {"error": "RuntimeError: GET -> 500"},
                "muse-ops": {"open_issues": [], "open_prs": [],
                             "truncated": True}}
        ev = self._ev(snap)
        acts = (clerk_mod.reconcile_xrepo(ev, [], NOW)
                + clerk_mod.reconcile_bookkeep_scan(ev, [], NOW))
        texts = "；".join(a["text"] for a in acts)
        self.assertIn("muse-pings 快照读取失败", texts)
        self.assertEqual(texts.count("muse-pings 快照读取失败"), 1)
        self.assertIn("muse-ops 列表命中上限被截断", texts)

    def test_capped_branch_and_rotation(self):
        rows = [row(1000 + i, owner="bai6", ref=f"ops#{100 + i}",
                    kind="work") for i in range(12)]
        snap = {"muse-ops": {"open_prs": [], "open_issues": [
            {"number": 100 + i, "title": "t", "body": "正文\n"}
            for i in range(12)]}}
        acts = clerk_mod.reconcile_bookkeep_scan(self._ev(snap), rows, NOW)
        patches = [a for a in acts if a["kind"] == "status-block"]
        self.assertEqual(len(patches), clerk_mod.BOOKKEEP_PER_RUN)
        self.assertTrue(any("上限" in a["text"] for a in acts))
        # 轮转：换一个轮次时刻，首项不同（后排能轮到）
        acts2 = clerk_mod.reconcile_bookkeep_scan(
            self._ev(snap), rows, NOW + 1800 * 5)
        first2 = next(a for a in acts2 if a["kind"] == "status-block")
        self.assertNotEqual(patches[0]["patch_body"]["number"],
                            first2["patch_body"]["number"])


    def test_stale_issue_patched_before_rotation_queue(self):
        # ops#799 复盘（板行 6134）：超 stale 阈值的单状态块优先补，
        # 不被轮转+上限排到队尾。12 候选、队尾一张最旧，须入选。
        import datetime
        rows = [row(1000 + i, owner="bai6", ref=f"ops#{100 + i}",
                    kind="work") for i in range(12)]
        def iso(epoch):
            return datetime.datetime.fromtimestamp(
                epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        issues = [{"number": 100 + i, "title": "t", "body": "正文\n",
                   "updated_at": iso(NOW - 60)} for i in range(12)]
        issues[-1]["updated_at"] = iso(NOW - 3 * 3600)
        snap = {"muse-ops": {"open_prs": [], "open_issues": issues}}
        acts = clerk_mod.reconcile_bookkeep_scan(self._ev(snap), rows, NOW)
        patches = [a for a in acts if a["kind"] == "status-block"]
        self.assertEqual(len(patches), clerk_mod.BOOKKEEP_PER_RUN)
        self.assertEqual(patches[0]["patch_body"]["number"], 111)


class ReworkSuggestionsTest(unittest.TestCase):
    """S1 影子按仓分文件；S2 PR 开出不预估行号指针。"""

    def test_fake_backend_shadow_per_repo(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            t = store.FakeBackend(d)
            t.post_comment("by940528-sudo/muse-ops", 83, "ops 账")
            t.post_comment("by940528-sudo/muse-pings", 83, "pings 账")
            self.assertEqual(
                t.list_comments("by940528-sudo/muse-ops", 83)[1][0]["body"],
                "ops 账")
            self.assertEqual(
                t.list_comments("by940528-sudo/muse-pings", 83)[1][0]["body"],
                "pings 账")

    def test_pr_opened_no_guessed_pointer(self):
        ev = {"type": "pr-opened", "repo": "muse-pings", "number": 43,
              "action": "opened", "title": "t", "head": "abc1234",
              "key": "pr-43:opened",
              "body": "代次：2｜执行人：bai6｜审查者：pool\n正文\n"}
        acts = clerk_mod.reconcile(ev, [], NOW, set())
        kinds = [a["kind"] for a in acts]
        # 派生单轨：不预落待审行，无已有行不预估 id 写状态块
        self.assertNotIn("review-row", kinds)
        self.assertNotIn("status-block", kinds)
        self.assertTrue(any("派生驱动" in a["text"] for a in acts))


if __name__ == "__main__":
    unittest.main()
