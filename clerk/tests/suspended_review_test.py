#!/usr/bin/env python3
"""同头挂起续审帖评审派生去重夹具（板行 4767）。

实证形态：by940528-sudo/muse-pings#267 同头
ba3c3bdc… 九度派生审查行（4713/4722/4730/4739/4742/4745/
4753/4756/4764），每审结论一致「审毕挂起、等作者同步解冲突
推新头续审」并留挂起续审帖后销行，派生仍按未审 PR 落行。
验收逐条钉行为：
- 同头已有挂起续审帖且仍冲突：不派生 review/re-review 义务
  （池面无审查行），冲突义务照常呈现给作者，notes 出声去重；
- claim 现查同判据消解（review_obligation_dissolved），陈旧
  快照池行不可再认领出第十审；second-review/merge-ready
  不被挂起信号误消解；
- 反例照常派生：无挂起帖（真缺审）、新头（帖绑旧头）、冲突
  已消解 mergeable clean（结论变化）、挂起后作者返工回执、
  作者/推头者自挂、身份未知、事实未取到；
- 帖式解析严格锚定：引用/围栏/句中提及/无绑头不认；
- 事实面：worldio/ghread 同批评论补取 suspended_reviews，
  存量快照缺键判未齐强制补取。
用法：python3 clerk/tests/suspended_review_test.py [-v]
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, ROOT)
import derive as D  # noqa: E402
import schema  # noqa: E402
import ghread  # noqa: E402
import worldio  # noqa: E402

NOW = 1_800_000_000
OLD = NOW - 7200
HEAD = "ba3c3bdc50314b4a8797c8cd77df21bd77e54932"


def pr(**kw):
    base = {"repo": "by940528-sudo/muse-pings", "number": 267,
            "state": "open", "merged_at": None, "base_ref": "main",
            "head_sha": HEAD, "author": "bai12", "head_pusher": "bai12",
            "created_at": OLD, "head_pushed_at": OLD,
            "mergeable": "dirty", "mergeable_since": OLD,
            "verdicts": [], "rework_done": [],
            "suspended_reviews": [{"by": "bai11", "head_sha": HEAD,
                                   "at": OLD + 600}]}
    base.update(kw)
    return base


def run(fact):
    return D.derive({"prs": [fact]}, [], [], {}, NOW, None,
                    archived_rows=[])


def review_obs(result):
    return [o for o in result["obligations"]
            if o["kind"] in ("review", "re-review")]


class ParseTest(unittest.TestCase):
    def test_pings267_post_shape(self):
        body = ("[bai8] 挂起续审（非 verdict）"
                "by940528-sudo/muse-pings#267\n\n"
                f"- 所审头：{HEAD}（板行 4764 gen=1，作者 bai12）\n"
                "- 实质结论：除同步解冲突外无其他必改。\n")
        self.assertEqual(schema.parse_suspended_review(body),
                         {"head_sha": HEAD})
        self.assertIs(ghread.parse_suspended_review,
                      schema.parse_suspended_review)

    def test_quoted_fenced_mention_unbound_rejected(self):
        cases = [
            f"> [bai8] 挂起续审（非 verdict）\n> 所审头：{HEAD}",
            f"```\n[bai8] 挂起续审（非 verdict）\n所审头：{HEAD}\n```",
            f"前审已挂起续审，所审头：{HEAD}，等新头。",
            "[bai8] 挂起续审（非 verdict）\n- 等作者推新头。",
            f"挂起续审（非 verdict）\n所审头：{HEAD}",
            f"[bai8] 接审\n- 所审头：{HEAD}",
        ]
        for body in cases:
            with self.subTest(body=body[:30]):
                self.assertIsNone(schema.parse_suspended_review(body))


class DeriveDedupTest(unittest.TestCase):
    def test_same_head_suspended_no_review_row_conflict_kept(self):
        r = run(pr())
        self.assertEqual(review_obs(r), [])
        self.assertIn("conflict",
                      [o["kind"] for o in r["obligations"]])
        self.assertTrue(any("同头挂起续审去重" in n
                            for n in r["notes"]), r["notes"])

    def test_nine_posts_still_one_dedup(self):
        posts = [{"by": by, "head_sha": HEAD, "at": OLD + 600 * i}
                 for i, by in enumerate(
                     ["bai11", "bai7", "bai1", "bai10", "bai15",
                      "bai8", "bai2", "bai4", "bai8"], 1)]
        r = run(pr(suspended_reviews=posts))
        self.assertEqual(review_obs(r), [])

    def test_counterexamples_still_derive(self):
        cases = [
            ("真缺审无挂起帖", pr(suspended_reviews=[])),
            ("事实未取到", pr(suspended_reviews=None)),
            ("新头帖绑旧头", pr(head_sha="f" * 40)),
            ("冲突消解结论变化", pr(mergeable="clean")),
            ("作者自挂", pr(suspended_reviews=[
                {"by": "bai12", "head_sha": HEAD, "at": OLD + 600}])),
            ("身份未知", pr(suspended_reviews=[
                {"by": "", "head_sha": HEAD, "at": OLD + 600}])),
            ("挂起后作者返工回执", pr(rework_done=[
                {"by": "bai12", "at": OLD + 900}])),
        ]
        for name, fact in cases:
            with self.subTest(name):
                self.assertTrue(review_obs(run(fact)), name)

    def test_pusher_self_suspend_ignored(self):
        fact = pr(head_pusher="bai9", suspended_reviews=[
            {"by": "bai9", "head_sha": HEAD, "at": OLD + 600}])
        self.assertTrue(review_obs(run(fact)))

    def test_unknown_mergeable_still_deduped(self):
        r = run(pr(mergeable="unknown"))
        self.assertEqual(review_obs(r), [])


class ClaimDissolvedTest(unittest.TestCase):
    def test_dissolved_for_review_not_second_or_merge_ready(self):
        fact = pr()
        dissolved, reason, _info = D.review_obligation_dissolved(
            fact, board=[], obligation_id="ob-x", kind="review")
        self.assertTrue(dissolved)
        self.assertIn("挂起续审", reason)
        for subtype in ("second-review", "merge-ready"):
            dissolved, _r, _i = D.review_obligation_dissolved(
                fact, board=[], obligation_id="ob-x",
                subtype=subtype, kind="review")
            self.assertFalse(dissolved, subtype)

    def test_new_head_not_dissolved(self):
        dissolved, _r, _i = D.review_obligation_dissolved(
            pr(head_sha="f" * 40), board=[], kind="review")
        self.assertFalse(dissolved)


class FactFaceTest(unittest.TestCase):
    def test_worldio_missing_key_forces_supplement(self):
        fact = {"head_sha": HEAD, "head_branch": "x",
                "base_ref": "main", "head_pushed_at": OLD,
                "head_pusher": "bai12", "verdicts": [],
                "rework_done": [], "changed_files": [],
                "state": "open", "mergeable": "dirty"}
        self.assertIn("suspended_reviews",
                      worldio._pr_missing(fact))
        fact["suspended_reviews"] = []
        self.assertNotIn("suspended_reviews",
                         worldio._pr_missing(fact))

    def test_ghread_facts_carry_suspended_reviews(self):
        def api(method, repo, path):
            if path.startswith("pulls/267/files"):
                return 200, [{"filename": "derive.py"}]
            if path == "pulls/267":
                return 200, {
                    "state": "open", "title": "t",
                    "body": "Agent: bai12\n审查者: pool\n",
                    "html_url": "https://example.invalid/267",
                    "mergeable": False, "mergeable_state": "dirty",
                    "head": {"sha": HEAD, "ref": "work/bai12/x",
                             "repo": {"full_name":
                                      "by940528-sudo/muse-pings"}},
                    "base": {"ref": "main"}}
            if path.startswith("issues/267/comments"):
                return 200, [
                    {"body": "[bai11] 挂起续审（非 verdict）\n"
                             f"- 所审头：{HEAD}（板行 4713）",
                     "created_at": "2026-12-19T08:00:00Z",
                     "html_url": "https://example.invalid/c1"},
                    {"body": f"> [bai7] 挂起续审（非 verdict）\n"
                             f"> 所审头：{HEAD}",
                     "created_at": "2026-12-19T08:01:00Z",
                     "html_url": "https://example.invalid/c2"}]
            if path.startswith("commits/"):
                return 200, {"commit": {
                    "message": "x\n\nAgent: bai12\n",
                    "committer": {"date": "2026-12-19T07:00:00Z"}}}
            return 404, {}
        fact = ghread.pr_review_facts(api, "pings#267", [])
        self.assertEqual(fact["suspended_reviews"], [{
            "by": "bai11", "head_sha": HEAD,
            "at": "2026-12-19T08:00:00Z",
            "url": "https://example.invalid/c1"}])
        dissolved, _r, _i = D.review_obligation_dissolved(
            fact, board=[], kind="review")
        self.assertTrue(dissolved)


if __name__ == "__main__":
    unittest.main(verbosity=2)
