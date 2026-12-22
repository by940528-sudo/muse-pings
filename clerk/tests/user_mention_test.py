#!/usr/bin/env python3
"""用户评论 @ 点名自动落行夹具（设计 §2.4 第 5 点，ops#462）。

验收四项：无署名 @baiN 落点名行、@pool 落广播行（除 bai0
外全体成员名册、各自 team share，ops#892）、带 Agent 署名
不派生、重复扫描不叠行；另覆盖多目标/同目标去重、@bai0 派生
与不存在代号不派生（分开断言，ops#469）、引用/代码块、T0 前
存量不回填、编辑补派生、done/
归档不复活、/done human:<评论id>:<目标> 销行、呈现置顶判据。
"""
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import reconciler as clerk_mod  # noqa: E402
import teamlib  # noqa: E402
import render  # noqa: E402

NOW = clerk_mod.USER_MENTION_T0 + 3600
STAMPS = {m: {} for m in
          ("bai0", "bai1", "bai2", "bai3", "bai8", "bai11")}


def iso(epoch):
    return datetime.fromtimestamp(
        epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def comment(body, cid=1001, ago=600, updated_ago=None, **kw):
    c = {"id": cid, "body": body,
         "created_at": iso(NOW - ago),
         "html_url": f"https://github.com/by940528-sudo/muse-ops"
                     f"/issues/462#issuecomment-{cid}",
         "author_association": "OWNER",
         "author_login": "by940528-sudo"}
    if updated_ago is not None:
        c["updated_at"] = iso(NOW - updated_ago)
    c.update(kw)
    return c


def scan_ev(comments, repo="muse-ops", num=462, surface="issue",
            archived_srcs=()):
    entry = {"open_issues": [], "open_prs": [],
             "issue_comments": {}, "pr_comments": {}}
    entry[f"{surface}_comments"][str(num)] = comments
    return {"type": "schedule", "repo": "muse-pings", "number": None,
            "key": "schedule", "archived_ids": [],
            "archived_srcs": list(archived_srcs),
            "xrepo": {repo: entry}}


def row(rid=1, owner="bai2", state="done", src="", ref="ops#462",
        title="行", meta=""):
    return {"id": rid, "owner": owner, "state": state,
            "blocked_by": [], "ref": ref, "kind": "work",
            "src": src, "title": title, "meta": meta, "gen": 1}


class UserMentionScanTest(unittest.TestCase):
    def scan(self, comments, rows=None, **kw):
        return clerk_mod.reconcile_user_mention_scan(
            scan_ev(comments, **kw), rows or [row()], NOW, STAMPS)

    def test_bai_named_row(self):  # 验收 1
        acts = self.scan([comment("@bai3 看一下这件事")])
        self.assertEqual(len(acts), 1)
        r = acts[0]["row"]
        self.assertEqual((r["owner"], r["kind"], r["ref"]),
                         ("bai3", "work", "ops#462"))
        self.assertEqual(r["src"], "user-mention:ops#462:1001:bai3")
        self.assertIn("无署名判据", r["title"])
        self.assertIn("issuecomment-1001", r["title"])
        self.assertTrue(teamlib.is_user_mention_row(r))

    def test_pool_row(self):  # 验收 2（ops#892 广播语义）
        acts = self.scan([comment("@pool 谁有空接一下")])
        self.assertEqual(len(acts), 1)
        r = acts[0]["row"]
        self.assertEqual((r["owner"], r["kind"], r["ref"]),
                         ("pool", "work", "ops#462"))
        # 幂等 src 不变
        self.assertEqual(r["src"], "user-mention:ops#462:1001:pool")
        # 广播行：meta broadcast=1，名册＝现算成员减 bai0
        self.assertTrue(teamlib.is_broadcast(r))
        self.assertEqual(teamlib.broadcast_roster(r),
                         ["bai1", "bai2", "bai3", "bai8", "bai11"])
        self.assertNotIn("bai0", teamlib.broadcast_roster(r))
        self.assertTrue(teamlib.is_user_mention_row(r))
        self.assertIn("team share", r["title"])
        # 重复扫描不叠行（src 幂等）
        landed = row(9, owner="pool", state="ready", src=r["src"],
                     meta=r["meta"], title=r["title"])
        self.assertEqual(
            self.scan([comment("@pool 谁有空接一下")],
                      rows=[landed]), [])

    def test_signed_member_no_derive(self):  # 验收 3
        for body in ("Agent: bai3\n@bai8 请看",
                     "进展如下 @bai8\n\nAgent: bai3",
                     "[bai3] 进展 @bai8 请看"):
            self.assertEqual(self.scan([comment(body)]), [], body)

    def test_repeat_scan_no_dup(self):  # 验收 4
        c = comment("@bai3 看一下")
        acts = self.scan([c])
        self.assertEqual(len(acts), 1)
        landed = row(9, owner="bai3", state="ready",
                     src=acts[0]["row"]["src"])
        self.assertEqual(self.scan([c], rows=[landed]), [])
        # done 后不复活、归档后不复活
        landed["state"] = "done"
        self.assertEqual(self.scan([c], rows=[landed]), [])
        self.assertEqual(
            self.scan([c], archived_srcs=[acts[0]["row"]["src"]]), [])

    def test_multi_target_and_dedup(self):
        acts = self.scan([comment("@bai8 @bai11 @pool @bai8 一起看")])
        self.assertEqual([a["row"]["owner"] for a in acts],
                         ["bai8", "bai11", "pool"])
        # @pool 一行广播、名册含已单独点名者（广播义务独立登记）
        self.assertTrue(teamlib.is_broadcast(acts[2]["row"]))
        self.assertIn("bai8", teamlib.broadcast_roster(acts[2]["row"]))

    def test_bai0_derives_named_row(self):  # ops#469
        acts = self.scan([comment("@bai0 看一下这件事")])
        self.assertEqual(len(acts), 1)
        r = acts[0]["row"]
        self.assertEqual((r["owner"], r["kind"], r["ref"]),
                         ("bai0", "work", "ops#462"))
        self.assertEqual(r["src"], "user-mention:ops#462:1001:bai0")
        self.assertTrue(teamlib.is_user_mention_row(r))
        # 与其他成员同规则：多目标逐人一行、重复扫描不叠行
        acts = self.scan([comment("@bai0 @bai8 @bai0 一起看")])
        self.assertEqual([a["row"]["owner"] for a in acts],
                         ["bai0", "bai8"])
        landed = row(9, owner="bai0", state="ready",
                     src="user-mention:ops#462:1001:bai0")
        self.assertEqual(
            self.scan([comment("@bai0 看一下")], rows=[landed]), [])
        # bai0 一时不在现算集合（无戳无行）时 @bai0 仍派生
        self.assertEqual(
            clerk_mod.user_mention_targets("@bai0 看", ["bai3"]),
            ["bai0"])

    def test_unknown_code_no_derive(self):
        # 不存在代号仍不派生，与 @bai0 分开断言（ops#469）
        self.assertEqual(self.scan([comment("@bai99 看一下")]), [])
        acts = self.scan([comment("@bai0 @bai99 看一下")])
        self.assertEqual([a["row"]["owner"] for a in acts], ["bai0"])

    def test_code_quote_no_derive(self):
        for body in ("> @bai3 引用示例\n正文无点名",
                     "```\n@bai3 代码示例\n```",
                     "行内 `@bai3` 示例",
                     "邮箱 foo@bai3.example 不是点名",
                     "> @bai0 引用示例\n正文无点名",
                     "行内 `@bai0` 示例"):
            self.assertEqual(self.scan([comment(body)]), [], body)

    def test_pre_t0_no_backfill_edit_after_t0_derives(self):
        old = comment("@bai3 旧评论", ago=7200)
        self.assertEqual(self.scan([old]), [])
        edited = comment("@bai3 编辑新增", ago=7200, updated_ago=60)
        self.assertEqual(len(self.scan([edited])), 1)

    def test_machine_and_unauthorized_no_derive(self):
        self.assertEqual(self.scan([comment(
            "<!-- wo-contract-lint -->\n@bai3 机器帖")]), [])
        self.assertEqual(self.scan([comment(
            "@bai3 外部账号", author_association="NONE",
            author_login="external-user")]), [])
        self.assertEqual(self.scan([comment(
            "@bai3 机器人", author_login="github-actions[bot]")]), [])

    def test_cjk_glued_mention_pr_and_issue(self):
        # by940528-sudo/muse-ops#565：代号紧贴中文（无空格）须认，
        # PR 评论与 issue 评论两面同判据；重复扫描不叠行。
        body = "@bai3未决点2修一下，修完并到这个pr"
        acts = self.scan([comment(body)], repo="muse-trpg", num=417,
                         surface="pr")
        self.assertEqual([a["row"]["owner"] for a in acts], ["bai3"])
        self.assertEqual(acts[0]["row"]["ref"], "trpg#417")
        landed = row(9, owner="bai3", state="ready",
                     src=acts[0]["row"]["src"])
        self.assertEqual(self.scan(
            [comment(body)], rows=[landed], repo="muse-trpg",
            num=417, surface="pr"), [])
        acts = self.scan([comment("@pool看一下这件")])
        self.assertEqual([a["row"]["owner"] for a in acts], ["pool"])
        self.assertTrue(teamlib.is_broadcast(acts[0]["row"]))
        # ASCII 续写不误认：不存在代号/词形延伸
        for bad in ("@bai33 看", "@bai3a 看", "@pools 看"):
            self.assertEqual(self.scan([comment(bad)]), [], bad)

    def test_pr_surface_and_other_repo_issue_not_scanned(self):
        acts = self.scan([comment("@bai3 PR 里看")],
                         repo="muse-trpg", num=7, surface="pr")
        self.assertEqual(acts[0]["row"]["ref"], "trpg#7")
        # 其余仓 Issue 评论不在快照面（零新增读取），不扩面
        self.assertEqual(self.scan(
            [comment("@bai3 单里看")], repo="muse-trpg", num=7), [])


class UserMentionEventTest(unittest.TestCase):
    def test_event_path_and_auth_gate(self):
        ev = {"type": "comment", "repo": "muse-pings", "number": 50,
              "body": "@bai3 看一下", "comment_id": 2002,
              "key": "comment-2002", "author_association": "OWNER",
              "author_login": "by940528-sudo"}
        acts = clerk_mod.reconcile_user_mention_event(ev, [row()], STAMPS)
        self.assertEqual([a["row"]["owner"] for a in acts], ["bai3"])
        # 事件一路与扫描一路同判据：@bai0 同样派生（ops#469）
        ev["body"] = "@bai0 看一下"
        acts = clerk_mod.reconcile_user_mention_event(ev, [row()], STAMPS)
        self.assertEqual([a["row"]["owner"] for a in acts], ["bai0"])
        # 事件一路 @pool 同广播语义（ops#892）
        ev["body"] = "@pool 看一下"
        acts = clerk_mod.reconcile_user_mention_event(ev, [row()], STAMPS)
        self.assertEqual([a["row"]["owner"] for a in acts], ["pool"])
        self.assertTrue(teamlib.is_broadcast(acts[0]["row"]))
        self.assertEqual(teamlib.broadcast_roster(acts[0]["row"]),
                         ["bai1", "bai2", "bai3", "bai8", "bai11"])
        ev["body"] = "@bai3 看一下"
        ev["author_association"] = "NONE"
        ev["author_login"] = "external-user"
        acts = clerk_mod.reconcile_user_mention_event(ev, [row()], STAMPS)
        self.assertEqual([a["kind"] for a in acts], ["noop"])

    def test_done_human_closes_mention_row(self):
        mention = row(9, owner="bai3", state="ready",
                      src="user-mention:ops#462:1001:bai3")
        ev = {"type": "comment", "repo": "muse-ops", "number": 462,
              "body": "Agent: bai3\n已办完，证据如上。\n"
                      "/done human:1001:bai3",
              "comment_id": 3003, "key": "comment-3003",
              "author_association": "OWNER",
              "author_login": "by940528-sudo"}
        acts = clerk_mod.reconcile_done_human(ev, [mention], NOW, STAMPS)
        self.assertEqual([(a["kind"], a["done"]) for a in acts],
                         [("row-done", 9)])
        # 他人不能销点名行
        ev["body"] = "Agent: bai8\n/done human:1001:bai3"
        acts = clerk_mod.reconcile_done_human(ev, [mention], NOW, STAMPS)
        self.assertNotIn("row-done", [a["kind"] for a in acts])
        # bai0 点名行同规则：bai0 署名 /done human:<id>:bai0 销行，
        # 他人不能销（ops#469）
        mention0 = row(10, owner="bai0", state="ready",
                       src="user-mention:ops#462:1002:bai0")
        ev["body"] = ("Agent: bai0\n已办完。\n"
                      "/done human:1002:bai0")
        acts = clerk_mod.reconcile_done_human(ev, [mention0], NOW, STAMPS)
        self.assertEqual([(a["kind"], a["done"]) for a in acts],
                         [("row-done", 10)])
        ev["body"] = "Agent: bai8\n/done human:1002:bai0"
        acts = clerk_mod.reconcile_done_human(ev, [mention0], NOW, STAMPS)
        self.assertNotIn("row-done", [a["kind"] for a in acts])
        # @pool 广播行（ops#892）：份额未齐，任一成员 /done
        # human:<id>:pool 不得单人销行；份额齐后可销。
        bmeta = teamlib.fmt_meta(
            {"user_mention": "1", "broadcast": "1",
             "roster": "bai3,bai8"})
        bcast = row(11, owner="pool", state="ready",
                    src="user-mention:ops#462:1003:pool",
                    title="[广播][用户点名] @pool 看", meta=bmeta)
        ev["body"] = "Agent: bai3\n已看。\n/done human:1003:pool"
        acts = clerk_mod.reconcile_done_human(ev, [bcast], NOW, STAMPS)
        self.assertNotIn("row-done", [a["kind"] for a in acts])
        bcast["meta"] = teamlib.fmt_meta(
            {"user_mention": "1", "broadcast": "1",
             "roster": "bai3,bai8", "shares_done": "bai3,bai8"})
        acts = clerk_mod.reconcile_done_human(ev, [bcast], NOW, STAMPS)
        self.assertEqual([(a["kind"], a["done"]) for a in acts],
                         [("row-done", 11)])


class UserMentionPresentationTest(unittest.TestCase):
    def test_render_brief_mention_first(self):
        doing = row(1, owner="bai3", state="doing", title="在办")
        mention = row(2, owner="bai3", state="ready",
                      src="user-mention:ops#462:1001:bai3",
                      title="[用户点名] @bai3 看")
        lines = render.render_wake_brief(
            "bai3", rows=[doing, mention], now=NOW)
        text = "\n".join(lines)
        self.assertLess(text.index("[用户点名]"), text.index("在办"))


if __name__ == "__main__":
    unittest.main()
