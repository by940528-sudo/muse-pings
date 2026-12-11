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


clerk_mod = _load("clerk_mod_test", os.path.join("clerk", "clerk.py"))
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
        self.assertIsNone(ghread.ref_status(fake_api({}), "胡言乱语"))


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


class XRepoShapeTest(unittest.TestCase):
    def test_snapshot_shape(self):
        def api(method, repo, path):
            if "state=open" in path:
                return 200, [{"number": 7, "title": "t", "body": "",
                              "pull_request": {"merged_at": None}}]
            return 200, []
        snap = ghread.xrepo_snapshot(api, now=1796900000)
        self.assertEqual(set(snap), {"muse-ops", "TRPG-muse", "muse-btc",
                                     "muse-exp", "muse-pings"})
        for entry in snap.values():
            self.assertEqual(entry["open_prs"][0]["number"], 7)
            self.assertIn("issue_states", entry)

    def test_linked_numbers_passthrough(self):
        body = "Closes #12\n单：#34"
        self.assertEqual(ghread.linked_issue_numbers(body),
                         ghsource_mod.linked_issue_numbers(body))


class PrFactsTest(unittest.TestCase):
    """ops#131：带时刻判读＋头时刻＋作者前缀（ops#114 时间线夹具）。"""

    SHA = "7de63784" + "0" * 32

    @staticmethod
    def _epoch(s):
        from datetime import datetime, timezone
        return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=timezone.utc).timestamp())

    def api(self):
        return fake_api({
            ("by940528-sudo/muse-ops", "issues/114/comments"): (200, [
                {"body": "[bai1] /verdict changes@97fc67f ｜ 少了 GET",
                 "created_at": "2026-12-11T11:27:36Z"},
                {"body": "[bai6] 返工交件（评论不承载判读）",
                 "created_at": "2026-12-11T11:57:52Z"}]),
            ("by940528-sudo/muse-ops", "pulls/114"): (200, {
                "state": "open", "head": {"sha": self.SHA}}),
            ("by940528-sudo/muse-ops", "commits/" + self.SHA): (200, {
                "commit": {
                    "committer": {"date": "2026-12-11T11:57:00Z"},
                    "author": {"date": "2026-12-11T11:56:00Z"}}}),
        })

    def test_verdicts_dated(self):
        vs = ghread.verdicts_dated(self.api(), "ops#114")
        self.assertEqual(len(vs), 1)
        self.assertEqual(vs[0]["action"], "changes")
        self.assertEqual(vs[0]["sha"], "97fc67f")
        self.assertEqual(vs[0]["ts"], self._epoch("2026-12-11T11:27:36Z"))
        self.assertIsNone(ghread.verdicts_dated(fake_api({}), "ops#114"))

    def test_pr_head_and_facts(self):
        head = ghread.pr_head(self.api(), "ops#114")
        self.assertEqual(head["sha"], self.SHA)
        self.assertEqual(head["ts"], self._epoch("2026-12-11T11:57:00Z"))
        facts = ghread.pr_facts(self.api(), "ops#114",
                                "[bai6] ops#103 采集名单改 presence 推导")
        self.assertEqual(facts["author"], "bai6")
        self.assertEqual(facts["head_ts"],
                         self._epoch("2026-12-11T11:57:00Z"))
        self.assertGreater(facts["head_ts"], facts["verdicts"][0]["ts"])

    def test_facts_unknown_fields_none(self):
        facts = ghread.pr_facts(fake_api({}), "ops#114", "无前缀标题")
        self.assertIsNone(facts["verdicts"])
        self.assertIsNone(facts["head_ts"])
        self.assertIsNone(facts["author"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
