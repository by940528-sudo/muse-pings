#!/usr/bin/env python3
"""组织仓 ref 状态读路夹具（板行 8487 裁定 B＋A 发布面，
8492 实施；证据 by940528-sudo/muse-ops#286）。

覆盖裁定验收③整类（ORG_REPO_REGISTRY，不只 tssl 四号）：
组织仓 open/closed-merged 可核不再 unknown 且
board_gh_conflict/closed_issue_open_rows 照报；真 404/
事实过期/发布面缺失仍 unknown 不豁免；团队仓零 REST
不变（ref_api 直回 local 入口）；成员机现读优先、无凭据
面（现读抛错/status=0）回退发布面、现读已答 HTTP 状态
不回退；生产者节流与瞬时失败保留上一轮条目。
用法：python3 clerk/tests/org_facts_test.py [-v]"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "..")
sys.path.insert(0, ROOT)
import gh  # noqa: E402
import mergegate  # noqa: E402
import orgfacts  # noqa: E402
import render  # noqa: E402
import teamgraph  # noqa: E402
import teamlib  # noqa: E402
from gh import transport  # noqa: E402

NOW = 1797960000
ORG = "TSSL-ISI/sword-world-2-5-1"
HEAD = "c240bf0199d917166b5a2c5ee003324cc3b917c0"


def entry(num, state="open", merged=False, fetched=NOW - 60,
          is_pr=True, closed_at=""):
    return {"repo": ORG, "number": num, "state": state,
            "title": f"件{num}", "body": "首行", "is_pr": is_pr,
            "merged": merged,
            "merged_at": closed_at if merged else "",
            "closed_at": closed_at, "created_at": "",
            "updated_at": "", "head_sha": HEAD,
            "head_branch": "work/x", "base_ref": "dev",
            "draft": False, "author": "by940528-sudo",
            "url": f"https://example.invalid/{num}",
            "fetched_at": fetched}


def doc_of(*entries, generated=NOW - 60):
    return {"version": 1, "generated_at": generated,
            "refs": {f"tssl#{e['number']}": e for e in entries}}


def mkrow(rid, ref, kind="work", created=NOW - 7200):
    return {"id": rid, "owner": "bai1", "state": "doing",
            "blocked_by": [], "lease_until": NOW + 3600,
            "gen": 1, "ref": ref, "title": f"行{rid}",
            "updated": NOW - 100, "kind": kind, "src": "",
            "due": 0, "holder": "",
            "meta": teamlib.fmt_meta(
                {"created_at": str(created)})}


def snap_of(rows):
    return {"rows": rows, "archived_rows": [],
            "all_rows": rows, "stamps": {},
            "stamp_epochs": {"bai1": NOW}, "stamp_meta": {},
            "archived_ids": set(), "bad_files": [],
            "members": [],
            "is_review_row": lambda r: r.get("kind") == "review",
            "index": teamgraph.build_index(rows, set())}


def stuck(rows, gh_by_ref, gh_errors=None):
    xrepo = {name: {"open_prs": [], "open_issues": [],
                    "closed_issues": [], "merged_prs": [],
                    "issue_bodies": {}, "issue_states": {}}
             for name in ("muse-ops", "muse-pings")}
    return render.stuck_result(
        snap_of(rows), NOW, ages={}, xrepo=xrepo,
        gh_by_ref=gh_by_ref, gh_errors=gh_errors or {})


def detail_via_published(ref, doc):
    """Actions patrol 形态：现读凭据通道缺失抛错，回退发布面。"""
    def boom(method, repo, path, body=None):
        raise RuntimeError("平台替身凭据模块不可用")
    with mock.patch.object(mergegate.transport, "call_api",
                           side_effect=boom), \
            mock.patch.object(orgfacts, "load_doc",
                              return_value=doc), \
            mock.patch.object(orgfacts.time, "time",
                              return_value=NOW):
        api = mergegate.ref_api(
            ref, lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("组织仓不走 localfacts")))
        return gh.Client(api).entity_detail(ref)


class PublishedFactsTest(unittest.TestCase):
    def test_open_org_pr_readable_not_unknown(self):
        st, err = detail_via_published(
            "tssl#96", doc_of(entry(96)))
        self.assertEqual(err, "")
        self.assertEqual(st["state"], "open")
        self.assertTrue(st["is_pr"])
        self.assertFalse(st["merged"])

    def test_merged_org_pr_conflict_still_reported(self):
        # 89 形态：已合入、名下未结行照报 board_gh_conflict，
        # 不报 gh_unknown（裁定验收：打架类不算 unknown）
        closed = "2026-12-22T18:02:15Z"
        st, err = detail_via_published(
            "tssl#89",
            doc_of(entry(89, state="closed", merged=True,
                         closed_at=closed)))
        self.assertEqual(err, "")
        self.assertTrue(st["merged"])
        res = stuck([mkrow(1, "tssl#89")], {"tssl#89": st})
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("board_gh_conflict", cats)
        self.assertEqual(
            res["disclosures"].get("gh_unknown_refs", 0), 0)

    def test_closed_org_issue_rows_still_reported(self):
        # 93 形态：已关闭未合入、未结行照报
        # closed_issue_open_rows，不报 gh_unknown
        st, err = detail_via_published(
            "tssl#93",
            doc_of(entry(93, state="closed",
                         closed_at="2026-12-22T17:00:00Z")))
        self.assertEqual(err, "")
        # 已关闭 PR 名下 work 行报 board_gh_conflict（打架类）
        res = stuck([mkrow(2, "tssl#93")], {"tssl#93": st})
        cats = [f["category"] for f in res["findings"]]
        self.assertIn("board_gh_conflict", cats)
        # 已关闭组织仓 issue 名下未结行报 closed_issue_open_rows
        st2, err2 = detail_via_published(
            "tssl#93",
            doc_of(entry(93, state="closed", is_pr=False,
                         closed_at="2026-12-22T17:00:00Z")))
        self.assertEqual(err2, "")
        res2 = stuck([mkrow(2, "tssl#93")], {"tssl#93": st2})
        cats2 = [f["category"] for f in res2["findings"]]
        self.assertIn("closed_issue_open_rows", cats2)
        self.assertEqual(
            res["disclosures"].get("gh_unknown_refs", 0), 0)

    def test_true_404_still_unknown(self):
        err_entry = {"repo": ORG, "number": 999,
                     "error": "issues/999 HTTP 404: Not Found",
                     "fetched_at": NOW - 60}
        st, err = detail_via_published(
            "tssl#999", doc_of(err_entry))
        self.assertIsNone(st)
        self.assertIn("HTTP 404", err)
        res = stuck([mkrow(3, "tssl#999")], {"tssl#999": None},
                    {"tssl#999": err})
        self.assertEqual(
            res["disclosures"]["gh_unknown_refs"], 1)

    def test_stale_facts_still_unknown(self):
        stale = entry(96, fetched=NOW - orgfacts.FRESH_SEC - 1)
        st, err = detail_via_published("tssl#96", doc_of(stale))
        self.assertIsNone(st)
        self.assertIn("过期", err)

    def test_future_fetched_at_still_unknown(self):
        # 时钟快生产者的未来条目不得绕 45 分钟新鲜线
        future = entry(96, fetched=NOW + 86400)
        st, err = detail_via_published("tssl#96", doc_of(future))
        self.assertIsNone(st)
        self.assertIn("未来", err)
        # 容差内小偏差按正常时钟差接受
        ok = entry(96, fetched=NOW + orgfacts.FUTURE_SKEW_SEC)
        st, err = detail_via_published("tssl#96", doc_of(ok))
        self.assertEqual(err, "")
        self.assertEqual(st["state"], "open")

    def test_missing_surface_still_unknown(self):
        st, err = detail_via_published("tssl#96", None)
        self.assertIsNone(st)
        self.assertIn("发布面缺失", err)
        st, err = detail_via_published(
            "tssl#96", doc_of(entry(89)))
        self.assertIsNone(st)
        self.assertIn("不在组织仓状态发布面", err)


class RoutingTest(unittest.TestCase):
    def test_team_ref_zero_rest_local(self):
        local = lambda *a, **k: (200, {})  # noqa: E731
        self.assertIs(mergegate.ref_api("ops#286", local), local)
        self.assertIs(
            mergegate.ref_api_budget(
                "ops#286", local, lambda: 10, lambda: None),
            local)

    def test_member_live_read_preferred_auth_routed(self):
        seen = []

        def fake(method, repo, path, body=None):
            seen.append((repo, path, transport._auth_mode()))
            if path == "issues/101":
                return 200, {"state": "open", "title": "件",
                             "body": "首行",
                             "pull_request": {"url": "x"}}
            return 200, {"state": "open", "merged": False,
                         "head": {"sha": HEAD}}

        with mock.patch.object(mergegate.transport, "call_api",
                               side_effect=fake), \
                mock.patch.object(
                    orgfacts, "load_doc",
                    side_effect=AssertionError("现读成功不回退")):
            st, err = gh.Client(mergegate.ref_api(
                "tssl#101", lambda *a, **k: None)
            ).entity_detail("tssl#101")
        self.assertEqual(err, "")
        self.assertEqual(st["head"], HEAD[:8])
        self.assertTrue(all(
            s[0] == ORG and s[2] == ("surrogate",
                                     "custom.github-tssl")
            for s in seen), seen)

    def test_live_http_answer_not_masked_by_published(self):
        # 现读已答 404 为权威：发布面有旧 open 也不回退掩盖
        with mock.patch.object(
                mergegate.transport, "call_api",
                return_value=(404, {"message": "Not Found"})), \
                mock.patch.object(
                    orgfacts, "load_doc",
                    side_effect=AssertionError("已答不回退")):
            st, err = gh.Client(mergegate.ref_api(
                "tssl#96", lambda *a, **k: None)
            ).entity_detail("tssl#96")
        self.assertIsNone(st)
        self.assertIn("HTTP 404", err)

    def test_network_zero_falls_back(self):
        with mock.patch.object(
                mergegate.transport, "call_api",
                return_value=(0, "network error: boom")), \
                mock.patch.object(orgfacts, "load_doc",
                                  return_value=doc_of(entry(96))), \
                mock.patch.object(orgfacts.time, "time",
                                  return_value=NOW):
            st, err = gh.Client(mergegate.ref_api(
                "tssl#96", lambda *a, **k: None)
            ).entity_detail("tssl#96")
        self.assertEqual(err, "")
        self.assertEqual(st["state"], "open")

    def test_budget_gate_org_ref(self):
        hit = []
        api = mergegate.ref_api_budget(
            "tssl#96", lambda *a, **k: (200, {}),
            lambda: 0, lambda: hit.append(1))
        with self.assertRaises(TimeoutError):
            api("GET", ORG, "issues/96")
        self.assertEqual(hit, [1])


class ProducerTest(unittest.TestCase):
    def test_board_org_refs_whole_registry(self):
        rows = [mkrow(1, "tssl#89"), mkrow(2, "ops#286"),
                dict(mkrow(3, "tssl#89"), state="done"),
                mkrow(4, "TSSL-ISI/sword-world-2-5-1#96")]
        self.assertEqual(orgfacts.board_org_refs(rows),
                         ["tssl#89", "tssl#96"])

    def test_collect_true_404_and_transient_keeps_prev(self):
        def fake(method, repo, path, body=None):
            if path == "issues/999":
                return 404, {"message": "Not Found"}
            return 500, {"message": "boom"}

        prev = doc_of(entry(96))
        doc, errors = orgfacts.collect(
            ["tssl#96", "tssl#999"], NOW, prev=prev, api=fake)
        self.assertIn("error", doc["refs"]["tssl#999"])
        # 瞬时失败保留上一轮条目且 fetched_at 不刷新
        self.assertEqual(doc["refs"]["tssl#96"]["fetched_at"],
                         NOW - 60)
        self.assertEqual(len(errors), 1)

    def test_publish_throttle_fresh_surface(self):
        with mock.patch.object(
                orgfacts, "load_doc",
                return_value=doc_of(entry(96),
                                    generated=NOW - 60)):
            out = orgfacts.publish(
                "/nonexistent", "bai5",
                [mkrow(1, "tssl#96")], now=NOW)
        self.assertFalse(out["published"])
        self.assertIn("节流", out["reason"])

    def test_publish_writes_world_org_facts(self):
        calls = []

        class FakeStore:
            def __init__(self, backend):
                pass

            def write_file(self, path, text, message,
                           branch=None, retries=0,
                           on_retry=None):
                calls.append((path, text, message, branch))
                return 200

        def fake(method, repo, path, body=None):
            if path == "issues/89":
                return 200, {"state": "closed", "title": "件",
                             "body": "首行",
                             "closed_at": "2026-12-22T18:02:15Z",
                             "pull_request": {"url": "x"},
                             "user": {"login": "by940528-sudo"}}
            return 200, {"state": "closed", "merged": True,
                         "merged_at": "2026-12-22T18:02:15Z",
                         "head": {"sha": HEAD, "ref": "work/x"},
                         "base": {"ref": "dev"}}

        with mock.patch.object(orgfacts, "load_doc",
                               return_value=None), \
                mock.patch.object(orgfacts.store, "Store",
                                  FakeStore):
            out = orgfacts.publish(
                "/nonexistent", "bai5", [mkrow(1, "tssl#89")],
                now=NOW, api=fake, backend=object())
        self.assertTrue(out["published"])
        path, text, _msg, branch = calls[0]
        self.assertEqual(branch, "world")
        self.assertEqual(path, "org-facts.json")
        self.assertIn('"merged": true', text)

    def _publish(self, prev, api, rows):
        calls = []

        class FakeStore:
            def __init__(self, backend):
                pass

            def write_file(self, path, text, message,
                           branch=None, retries=0,
                           on_retry=None):
                calls.append((path, text, message, branch))
                return 200

        with mock.patch.object(orgfacts, "load_doc",
                               return_value=prev), \
                mock.patch.object(orgfacts.store, "Store",
                                  FakeStore):
            out = orgfacts.publish(
                "/nonexistent", "bai5", rows, now=NOW,
                api=api, backend=object())
        return out, calls

    def test_publish_all_fail_no_write_no_throttle_reset(self):
        # 无/失效组织凭据成员全失败：不写面、不刷
        # generated_at，节流窗不被失败成员重置饿死持凭据成员
        def boom(method, repo, path, body=None):
            raise RuntimeError("凭据通道缺失")

        prev = doc_of(entry(96, fetched=NOW - 900),
                      generated=NOW - 900)
        out, calls = self._publish(
            prev, boom, [mkrow(1, "tssl#96")])
        self.assertFalse(out["published"])
        self.assertEqual(calls, [])
        self.assertEqual(len(out["errors"]), 1)
        self.assertIn("不刷 generated_at", out["reason"])

    def test_publish_partial_success_still_writes(self):
        def fake(method, repo, path, body=None):
            if path == "issues/96":
                return 500, {"message": "boom"}
            return 200, {"state": "open", "title": "件",
                         "body": "首行",
                         "user": {"login": "by940528-sudo"}}

        prev = doc_of(entry(96, fetched=NOW - 900),
                      generated=NOW - 900)
        out, calls = self._publish(
            prev, fake, [mkrow(1, "tssl#96"),
                         mkrow(2, "tssl#101")])
        self.assertTrue(out["published"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(out["errors"]), 1)

    def test_publish_all_true_404_counts_as_fetched(self):
        # 真 404 error 条目算新鲜取到：照写面（权威读不到）
        def fake(method, repo, path, body=None):
            return 404, {"message": "Not Found"}

        out, calls = self._publish(
            None, fake, [mkrow(1, "tssl#999")])
        self.assertTrue(out["published"])
        self.assertEqual(len(calls), 1)
        self.assertIn("HTTP 404", calls[0][1])

    def test_publish_future_generated_at_not_throttled(self):
        # 时钟快 +1 天写出的毒面不得让全队节流跳过到该时刻
        def fake(method, repo, path, body=None):
            return 200, {"state": "open", "title": "件",
                         "body": "首行",
                         "user": {"login": "by940528-sudo"}}

        prev = doc_of(entry(96, fetched=NOW + 86400),
                      generated=NOW + 86400)
        out, calls = self._publish(
            prev, fake, [mkrow(1, "tssl#96")])
        self.assertTrue(out["published"])
        self.assertEqual(len(calls), 1)
        # 容差内未来 generated_at 仍认节流（正常时钟差）
        prev_ok = doc_of(
            entry(96),
            generated=NOW + orgfacts.FUTURE_SKEW_SEC)
        out, calls = self._publish(
            prev_ok, fake, [mkrow(1, "tssl#96")])
        self.assertFalse(out["published"])
        self.assertEqual(calls, [])
        self.assertIn("节流", out["reason"])

    def test_collect_drops_future_prev_entry(self):
        # 瞬时失败保留 prev 时，未来 fetched_at 毒条目不带进新面
        def fake(method, repo, path, body=None):
            return 500, {"message": "boom"}

        prev = doc_of(entry(96, fetched=NOW + 86400))
        doc, errors = orgfacts.collect(
            ["tssl#96"], NOW, prev=prev, api=fake)
        self.assertNotIn("tssl#96", doc["refs"])
        self.assertEqual(len(errors), 1)


if __name__ == "__main__":
    unittest.main()
