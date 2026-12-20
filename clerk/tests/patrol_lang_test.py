#!/usr/bin/env python3
"""巡查语言检出单测（by940528-sudo/muse-ops#714）：REPO_LANG
仓（sw-2.5.1=ja）open 单/PR 标题正文与评论判 non-ja ->
nonja_content finding（判据与 ops#713 连接器门共用
schema.text_lang_verdict 单点）-> patrol 落 pool 点名行，
重复样本去重、日语/短文本/无语言规矩仓不落行；快照层语言
仓评论面补齐（轻量 open 快照与全量 REST）。夹具注入，
不碰网络与真实板。
用法：python3 clerk/tests/patrol_lang_test.py [-v]"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
import patrol  # noqa: E402
import render  # noqa: E402
import teamgraph  # noqa: E402
import teamlib  # noqa: E402
from gh.xrepo import XRepoSource  # noqa: E402

NOW = 1796900000
ZH = ("这是一条足够长的中文评论，用来验证巡查语言检出会不会"
      "把非日语内容落行点名作者。")
JA = "これは日本語のコメントです。言語判定が正しく働くか確認しています。"


def iso(epoch):
    return datetime.fromtimestamp(
        epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def entity(n, title="題", body="", **kw):
    d = {"number": n, "title": title, "body": body,
         "created_at": iso(NOW - 3600),
         "updated_at": iso(NOW - 600),
         "author_login": "by940528-sudo"}
    d.update(kw)
    return d


def comment(cid, body, **kw):
    d = {"id": cid, "body": body,
         "created_at": iso(NOW - 900),
         "updated_at": iso(NOW - 900),
         "html_url": f"https://example.invalid/c/{cid}",
         "author_association": "OWNER",
         "author_login": "by940528-sudo"}
    d.update(kw)
    return d


def stuck(xrepo, rows=()):
    rows = list(rows)
    snap = {"rows": rows, "archived_rows": [], "all_rows": rows,
            "stamps": {}, "stamp_epochs": {}, "stamp_meta": {},
            "archived_ids": set(), "bad_files": [], "members": [],
            "is_review_row": lambda r: False,
            "index": teamgraph.build_index(rows, set())}
    return render.stuck_result(snap, NOW, ages={}, xrepo=xrepo,
                               gh_by_ref={})


def nonja(res):
    return [f for f in res["findings"]
            if f["category"] == "nonja_content"]


def sw_entry(**kw):
    entry = {"open_prs": [], "open_issues": [], "degraded": [],
             "issue_comments": {}, "pr_comments": {}}
    entry.update(kw)
    return {"sw-2.5.1": entry}


class NonjaFindingTest(unittest.TestCase):
    def test_pr_body_and_comment_named_by_signer(self):
        res = stuck(sw_entry(
            open_prs=[entity(7, title="[bai3] 題", body=ZH)],
            pr_comments={"7": [comment(11, "[bai5] " + ZH),
                               comment(12, JA)]}))
        hits = nonja(res)
        self.assertEqual(len(hits), 1)
        f = hits[0]
        self.assertEqual((f["ref"], f["entity_kind"]),
                         ("sw#7", "pr"))
        self.assertEqual(f["authors"], ["bai3", "bai5"])
        self.assertEqual([h["field"] for h in f["hits"]],
                         ["正文", "评论"])

    def test_issue_title_body_and_comment(self):
        res = stuck(sw_entry(
            open_issues=[entity(3, title=ZH, body=JA)],
            issue_comments={"3": [comment(21, ZH)]}))
        hits = nonja(res)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["entity_kind"], "issue")
        self.assertEqual([h["field"] for h in hits[0]["hits"]],
                         ["标题", "评论"])
        # 无署名：login 披露兜底，不冒充成员代号
        self.assertEqual(hits[0]["authors"], ["by940528-sudo"])

    def test_japanese_short_and_other_repo_not_reported(self):
        res = stuck({
            **sw_entry(
                open_prs=[entity(7, title="[bai3] 題", body=JA)],
                open_issues=[entity(3, title="短い", body="中文短")],
                pr_comments={"7": [comment(11, JA),
                                   comment(12, "中文短评")]},
                issue_comments={"3": [comment(21, "短い")]}),
            # muse-ops 单不在范围（无语言规矩）
            "muse-ops": {"open_prs": [],
                         "open_issues": [entity(714, body=ZH)],
                         "issue_comments": {"714": [comment(31, ZH)]},
                         "pr_comments": {}, "degraded": []}})
        self.assertEqual(nonja(res), [])

    def test_error_repo_skipped_not_clean(self):
        res = stuck({"sw-2.5.1": {"error": "boom"}})
        self.assertEqual(nonja(res), [])
        self.assertEqual(
            res["disclosures"]["xrepo_error_repos"], ["sw-2.5.1"])


class NonjaRowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.board = os.path.join(self.tmp.name, "board")
        os.makedirs(self.board)

    def tearDown(self):
        self.tmp.cleanup()

    def _payload(self):
        res = stuck(sw_entry(
            open_prs=[entity(7, title="[bai3] 題", body=ZH)],
            pr_comments={"7": [comment(11, "[bai5] " + ZH)]}))
        return {"count": len(res["findings"]),
                "findings": res["findings"], "disclosures": {}}

    def test_add_once_then_exists_then_close(self):
        payload = self._payload()
        acts = patrol.apply_nonja_rows(self.board, [], payload, NOW)
        self.assertEqual([(a["action"], a["ref"]) for a in acts],
                         [("added", "sw#7")])
        rows = teamlib.load_board_dir(self.board)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["owner"], r["kind"], r["state"], r["ref"]),
                         ("pool", "check", "ready", "sw#7"))
        self.assertEqual(r["src"], "patrol-nonja:sw#7")
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["nonja"], "1")
        self.assertEqual(meta["nonja_authors"], "bai3,bai5")
        self.assertEqual(meta["detected_at"], str(NOW))
        self.assertIn("[非日语内容点名]", r["title"])
        self.assertIn("bai3", r["title"])
        self.assertIn("bai5", r["title"])
        self.assertIn("不自动改", r["title"])
        # 重复样本不重复落行（去重）
        acts = patrol.apply_nonja_rows(
            self.board, [], payload, NOW + 1800)
        self.assertEqual([a["action"] for a in acts], ["exists"])
        self.assertEqual(len(teamlib.load_board_dir(self.board)), 1)
        # 聚合巡查行不重复唤醒；decide 仍非空
        self.assertFalse(patrol.aggregate_wake(payload))
        self.assertTrue(patrol.decide(payload)[0])
        # 内容改判日语（finding 消解）自动收尾未认领行
        empty = {"count": 0, "findings": [], "disclosures": {}}
        acts = patrol.apply_nonja_rows(
            self.board, [], empty, NOW + 3600)
        self.assertEqual([a["action"] for a in acts], ["closed"])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual(r["state"], "done")
        self.assertIn("patrol_closed=nonja_resolved", r["meta"])

    def test_cooldown_after_manual_done_new_hit_reopens(self):
        done = {"id": 900, "owner": "pool", "state": "done",
                "blocked_by": [], "lease_until": 0, "gen": 2,
                "ref": "sw#7", "title": "点名行", "updated": NOW - 600,
                "kind": "check", "src": "patrol-nonja:sw#7",
                "due": 0, "holder": "",
                "meta": teamlib.fmt_meta(
                    {"nonja": "1",
                     "detected_at": str(NOW - 3600)})}
        # 同段命中（时刻早于检出）：冷却内不重报
        res = stuck(sw_entry(
            open_prs=[entity(7, title="[bai3] 題", body=ZH)]),
            rows=[done])
        self.assertEqual(nonja(res), [])
        # done 后新命中评论（时刻晚于检出）：新一段照报
        res = stuck(sw_entry(
            open_prs=[entity(7, title="[bai3] 題", body=JA)],
            pr_comments={"7": [comment(
                11, "[bai5] " + ZH,
                created_at=iso(NOW - 300),
                updated_at=iso(NOW - 300))]}),
            rows=[done])
        self.assertEqual(len(nonja(res)), 1)


class LangSnapshotTest(unittest.TestCase):
    """快照层语言仓评论面：轻量 open 快照与全量 REST 都补
    sw 单/PR 评论，无语言规矩仓不付逐对象请求。"""

    def _api(self, calls):
        def api(method, repo_full, path):
            calls.append((repo_full, path))
            if path.startswith("issues?state=open"):
                return 200, [
                    {"number": 3, "title": "題", "body": JA,
                     "created_at": iso(NOW - 3600),
                     "updated_at": iso(NOW - 600),
                     "user": {"login": "by940528-sudo"}},
                    {"number": 7, "title": "題", "body": JA,
                     "created_at": iso(NOW - 3600),
                     "updated_at": iso(NOW - 600),
                     "pull_request": {},
                     "user": {"login": "by940528-sudo"}}]
            if path.startswith("issues?state=closed"):
                return 200, []
            if "/comments" in path:
                return 200, [{"id": 11, "body": ZH,
                              "created_at": iso(NOW - 900),
                              "updated_at": iso(NOW - 900),
                              "html_url": "https://example.invalid/c/11",
                              "author_association": "OWNER",
                              "user": {"login": "by940528-sudo"}}]
            return 404, {}
        return api

    def test_open_snapshot_lang_comments_only(self):
        calls = []
        snap = XRepoSource(api=self._api(calls),
                           graphql=None).build_open_snapshot(
                               repos=("sw-2.5.1", "muse-ops"))
        sw = snap["sw-2.5.1"]
        self.assertEqual(
            [c["body"] for c in sw["issue_comments"]["3"]], [ZH])
        self.assertEqual(
            [c["body"] for c in sw["pr_comments"]["7"]], [ZH])
        self.assertEqual(sw["open_prs"][0]["author_login"],
                         "by940528-sudo")
        self.assertNotIn("issue_comments", snap["muse-ops"])
        comment_calls = [c for c in calls if "/comments" in c[1]]
        self.assertTrue(all("sw-2.5.1" in repo
                            for repo, _ in comment_calls))

    def test_full_snapshot_rest_lang_issue_comments(self):
        calls = []
        snap = XRepoSource(api=self._api(calls),
                           graphql=None).build_snapshot(
                               repos=("sw-2.5.1",), now=NOW)
        sw = snap["sw-2.5.1"]
        self.assertEqual(
            [c["body"] for c in sw["issue_comments"]["3"]], [ZH])
        self.assertEqual(
            [c["body"] for c in sw["pr_comments"]["7"]], [ZH])


if __name__ == "__main__":
    unittest.main()
