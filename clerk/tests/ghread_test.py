#!/usr/bin/env python3
"""ghread 单测（查询面第 3 步）：注入假 api——单实体状态、评论
/verdict 判读（与 clerk.parse_verdict 同夹具双跑同口径）、跨仓
快照形状（与 xrepos 同形）。
用法：python3 clerk/tests/ghread_test.py [-v]"""
import importlib.machinery
import importlib.util
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)
import ghread  # noqa: E402


def _load(name, rel):
    loader = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, rel))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


import reconciler as clerk_mod  # noqa: E402
ghsource_mod = _load("ghsource_mod_test", os.path.join("clerk", "ghsource.py"))


def fake_api(routes):
    def api(method, repo, path):
        key = (repo, path.split("?")[0])
        if key in routes:
            return routes[key]
        return 404, {"message": "not found"}
    return api


class RefStatusTest(unittest.TestCase):
    def test_issue_and_pr(self):
        api = fake_api({
            ("by940528-sudo/muse-exp", "issues/16"): (200, {
                "state": "closed", "title": "考试层", "body": "首行\n正文",
                "pull_request": {"url": "x"}}),
            ("by940528-sudo/muse-exp", "pulls/16"): (200, {
                "state": "closed", "merged": True,
                "head": {"sha": "abcdef123456"}}),
            ("by940528-sudo/muse-ops", "issues/116"): (200, {
                "state": "open", "title": "知识库", "body": ""}),
        })
        st = ghread.ref_status(api, "exp#16")
        self.assertTrue(st["is_pr"])
        self.assertTrue(st["merged"])
        self.assertEqual(st["head"], "abcdef12")
        self.assertEqual(st["first_line"], "首行")
        st2 = ghread.ref_status(api, "ops#116")
        self.assertFalse(st2["is_pr"])
        self.assertEqual(st2["state"], "open")

    def test_unknown_returns_none(self):
        self.assertIsNone(ghread.ref_status(fake_api({}), "ops#999"))

    def test_ref_status_detail_error_originals(self):
        # ops#666：失败原因原文可披露（HTTP 状态+message/异常/
        # pulls 第二请求失败），成功 error 为空。
        st, err = ghread.ref_status_detail(fake_api({}), "ops#999")
        self.assertIsNone(st)
        self.assertIn("HTTP 404", err)
        self.assertIn("not found", err)
        def boom(method, repo, path):
            raise TimeoutError("timed out after 15s")
        st, err = ghread.ref_status_detail(boom, "ops#1")
        self.assertIsNone(st)
        self.assertIn("TimeoutError", err)
        api = fake_api({
            ("by940528-sudo/muse-ops", "issues/7"): (200, {
                "state": "open", "title": "t", "body": "",
                "pull_request": {"url": "x"}}),
            ("by940528-sudo/muse-ops", "pulls/7"): (503, {
                "message": "Service Unavailable"})})
        st, err = ghread.ref_status_detail(api, "ops#7")
        self.assertIsNone(st)
        self.assertIn("pulls/7 HTTP 503", err)
        st, err = ghread.ref_status_detail(fake_api({
            ("by940528-sudo/muse-ops", "issues/8"): (200, {
                "state": "open", "title": "t", "body": ""})}), "ops#8")
        self.assertEqual(err, "")
        self.assertEqual(st["state"], "open")
        self.assertIsNone(ghread.ref_status(fake_api({}), "胡言乱语"))

    def test_pr_second_request_timeout_returns_none(self):
        # 板行 3832 首审必改 3：issues 读到、pulls 在途超时，
        # 不许拼半成品（merged=False 冒充已读），整体 unknown。
        def api(method, repo, path):
            if path == "issues/16":
                return 200, {"state": "closed", "title": "t",
                             "body": "", "pull_request": {"url": "x"}}
            raise TimeoutError("stuck 时延预算耗尽")
        self.assertIsNone(ghread.ref_status(api, "exp#16"))
        # pulls 非 200 同口径
        api2 = fake_api({
            ("by940528-sudo/muse-exp", "issues/16"): (200, {
                "state": "open", "title": "t", "body": "",
                "pull_request": {"url": "x"}})})
        self.assertIsNone(ghread.ref_status(api2, "exp#16"))


class VerdictTest(unittest.TestCase):
    BODIES = ["[bai2] /verdict approve@abc1234 ｜ 结构对",
              "普通评论，没有命令",
              "> /verdict changes ｜ 引用里的不算",
              "[bai1] /verdict changes ｜ 分值对不上"]

    def test_same_caliber_as_clerk(self):
        # 同一夹具双跑：ghread 判读与 clerk.parse_verdict 逐条一致
        mine = ghread.verdicts_in_comments(self.BODIES)
        theirs = [v for v in (clerk_mod.parse_verdict(b)
                              for b in self.BODIES) if v]
        self.assertEqual(mine, theirs)
        self.assertEqual(len(mine), 2)
        self.assertEqual(mine[0]["action"], "approve")

    def test_entity_verdicts_via_api(self):
        api = fake_api({
            ("by940528-sudo/muse-exp", "issues/16/comments"): (200, [
                {"body": b} for b in self.BODIES]),
        })
        vs = ghread.entity_verdicts(api, "exp#16")
        self.assertEqual(len(vs), 2)
        self.assertIsNone(ghread.entity_verdicts(fake_api({}), "exp#16"))


class ReworkDoneTest(unittest.TestCase):
    def test_parse_rework_done_same_caliber_as_clerk(self):
        # ops#600：标记集与文员返工交件门共用，引用/代码块/
        # 行内代码里的标记不触发，ASCII 不分大小写。
        cases = [
            ("[bai6] rework 回执：机读行已补齐", True),
            ("[bai6] 返工回执，请复审", True),
            ("[bai6] Rework回执", True),
            ("> [bai6] rework 回执（引用）", False),
            ("```\nrework 回执\n```", False),
            ("`rework 回执` 行内代码", False),
            ("普通评论", False),
        ]
        for body, want in cases:
            with self.subTest(body):
                self.assertIs(ghread.parse_rework_done(body), want)
                self.assertIs(clerk_mod.parse_rework_done(body), want)


class PrReviewFactsTest(unittest.TestCase):
    def test_head_pusher_from_commit_agent_line(self):
        # 板行 3462：头提交 Agent 行署名即推头者机读事实；
        # 作者取 PR 正文 Agent 行，两者不同人。
        api = fake_api({
            ("by940528-sudo/muse-ops", "pulls/465"): (200, {
                "state": "open", "title": "[规范] x",
                "body": "Agent: bai0\n正文",
                "html_url": "https://example.invalid/465",
                "head": {"sha": "9db6775e6d03"}}),
            ("by940528-sudo/muse-ops", "issues/465/comments"):
                (200, [{"body": "[bai0] rework 回执：正文已补",
                        "created_at": "2026-12-15T08:00:00Z",
                        "html_url": "https://example.invalid/c1"},
                       {"body": "> rework 回执（引用不算）",
                        "created_at": "2026-12-15T08:01:00Z",
                        "html_url": "https://example.invalid/c2"}]),
            ("by940528-sudo/muse-ops", "commits/9db6775e6d03"):
                (200, {"commit": {
                    "message": "merge main 解冲突\n\nAgent: bai2\n",
                    "committer": {"date": "2026-12-15T07:18:03Z"}}}),
        })
        pr = ghread.pr_review_facts(api, "ops#465", [])
        self.assertEqual(pr["author"], "bai0")
        self.assertEqual(pr["head_pusher"], "bai2")
        # 返工完成信号事实同构带出（ops#600），引用不算
        self.assertEqual(pr["rework_done"], [{
            "by": "bai0", "at": "2026-12-15T08:00:00Z",
            "url": "https://example.invalid/c1"}])

    def test_identity_from_archived_rows_all_faces(self):
        # 板行 4682：verdict/返工回执/推头者三面同口径——
        # 无署名只写板行号，行已归档时靠并集反查 owner。
        import schema
        head = "525cdc218f68bdc69440b9855e842b7625d3b68f"
        api = fake_api({
            ("by940528-sudo/muse-pings", "pulls/257"): (200, {
                "state": "open", "title": "[bai11] flags",
                "body": "Agent: bai11\n审查者: pool\n",
                "html_url": "https://example.invalid/257",
                "head": {"sha": head, "ref": "work/bai11/x",
                         "repo": {"full_name":
                                  "by940528-sudo/muse-pings"}},
                "base": {"ref": "main"}}),
            ("by940528-sudo/muse-pings", "issues/257/comments"):
                (200, [
                    {"body": "/verdict approve@525cdc21 ｜ "
                             "板行 4664/gen=1，审查者 bai3",
                     "created_at": "2026-12-19T06:57:59Z",
                     "html_url": "https://example.invalid/c1"},
                    {"body": "rework 回执：已补齐（板行 4615）",
                     "created_at": "2026-12-19T05:43:16Z",
                     "html_url": "https://example.invalid/c2"}]),
            ("by940528-sudo/muse-pings", f"commits/{head}"):
                (200, {"commit": {
                    "message": "同步 main 解冲突（板行 4650）",
                    "committer": {"date": "2026-12-19T06:50:24Z"}}}),
            ("by940528-sudo/muse-pings", "pulls/257/files"):
                (200, [{"filename": "flags.py"}]),
        })
        arch = [{"id": 4664, "owner": "bai3"},
                {"id": 4615, "owner": "bai11"},
                {"id": 4650, "owner": "bai11"}]
        pr = ghread.pr_review_facts(
            api, "pings#257", schema.identity_rows([], arch))
        self.assertEqual(pr["verdicts"][0]["by"], "bai3")
        self.assertEqual(pr["rework_done"][0]["by"], "bai11")
        self.assertEqual(pr["head_pusher"], "bai11")
        # 对照：只传活板（空）三面全落空——旧误判形态。
        pr = ghread.pr_review_facts(api, "pings#257", [])
        self.assertEqual(pr["verdicts"][0]["by"], "")
        self.assertEqual(pr["rework_done"][0]["by"], "")
        self.assertEqual(pr["head_pusher"], "")

    def test_identity_citation_row_not_clue(self):
        # 板行 4725：verdict/返工/推头者三面同口径——只引
        # 裁定行 4061（owner bai10）的无署名文本不误认。
        import schema
        head = "85044320d38b17602bed8fdd98551900363e6407"
        api = fake_api({
            ("by940528-sudo/muse-pings", "pulls/209"): (200, {
                "state": "open", "title": "[bai11] wholeskip",
                "body": "Agent: bai11\n审查者: pool\n",
                "html_url": "https://example.invalid/209",
                "head": {"sha": head, "ref": "work/bai11/x",
                         "repo": {"full_name":
                                  "by940528-sudo/muse-pings"}},
                "base": {"ref": "main"}}),
            ("by940528-sudo/muse-pings", "issues/209/comments"):
                (200, [
                    {"body": "/verdict approve@85044320 ｜ 按 "
                             "by940528-sudo/muse-ops#560 "
                             "板行 4061 裁定六条核对通过。",
                     "created_at": "2026-12-18T01:01:49Z",
                     "html_url": "https://example.invalid/c1"}]),
            ("by940528-sudo/muse-pings", f"commits/{head}"):
                (200, {"commit": {
                    "message": "按板行 4061 裁定同步",
                    "committer": {
                        "date": "2026-12-18T01:00:24Z"}}}),
            ("by940528-sudo/muse-pings", "pulls/209/files"):
                (200, [{"filename": "wholeskip.py"}]),
        })
        arch = [{"id": 4061, "owner": "bai10",
                 "kind": "decide", "ref": "ops#560"}]
        pr = ghread.pr_review_facts(
            api, "pings#209", schema.identity_rows([], arch))
        self.assertEqual(pr["verdicts"][0]["by"], "")
        self.assertEqual(pr["head_pusher"], "")

    def test_not_pr_distinguished_from_failure(self):
        pr = ghread.pr_review_facts(fake_api({}), "ops#116", [])
        self.assertTrue(pr["not_pr"])


class XRepoShapeTest(unittest.TestCase):
    def test_snapshot_shape(self):
        def api(method, repo, path):
            if "state=open" in path:
                return 200, [{"number": 7, "title": "t", "body": "",
                              "pull_request": {"merged_at": None}}]
            return 200, []
        snap = ghread.xrepo_snapshot(api, now=1796900000)
        import teamlib
        self.assertEqual(set(snap), set(teamlib.REPO_NAMES))
        for entry in snap.values():
            self.assertEqual(entry["open_prs"][0]["number"], 7)
            self.assertIn("issue_states", entry)

    def test_open_snapshot_light_and_deadline_unknown(self):
        # ops#379 板行 3832：轻快照每仓只发 open 列表 1 请求，
        # 不发 closed/extras；deadline 已过则全仓 budget unknown
        # 且零请求。
        import time
        calls = []

        def api(method, repo, path):
            calls.append((repo, path))
            return 200, [{"number": 7, "title": "t", "body": "",
                          "pull_request": {"merged_at": None}},
                         {"number": 8, "title": "i", "body": ""}]
        snap = ghread.xrepo_open_snapshot(api)
        import teamlib
        self.assertEqual(set(snap), set(teamlib.REPO_NAMES))
        self.assertEqual(len(calls), len(teamlib.REPO_NAMES))
        self.assertTrue(all("state=open" in path
                            for _repo, path in calls))
        for entry in snap.values():
            self.assertEqual(entry["open_prs"][0]["number"], 7)
            self.assertEqual(entry["open_issues"][0]["number"], 8)
        calls.clear()
        snap = ghread.xrepo_open_snapshot(
            api, deadline=time.monotonic() - 1)
        self.assertEqual(calls, [])
        for entry in snap.values():
            self.assertIn("budget-exceeded", entry["error"])

    def test_linked_numbers_passthrough(self):
        body = "Closes #12\n单：#34"
        self.assertEqual(ghread.linked_issue_numbers(body),
                         ghsource_mod.linked_issue_numbers(body))


if __name__ == "__main__":
    unittest.main(verbosity=2)
