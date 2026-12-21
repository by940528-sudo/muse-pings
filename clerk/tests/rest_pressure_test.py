#!/usr/bin/env python3
"""REST 压量单测（by940528-sudo/muse-ops#452，板行 2794）。

覆盖行为（EXP-0011 断言行为不断言形状）：
- clerk 快照 GraphQL 路径产出与 REST 路径同形，REST 只剩开放
  PR pulls/{n}（mergeable_state）＋check-runs 每仓探一次；
- GraphQL 单仓失败只该仓回退 REST、其余仓保留 GraphQL
  （ops#563，旧整轮回退是单轮 ~270 次 REST 的放大器）；
- 传输层 IncompleteRead 等瞬时截断对读重试、写不重试（ops#563）；
- 全量扫描冷却时钟 last_full_scan_at 跳过轮不推进（ops#563）；
- 跟进三件（pings#210 一审）：全 error 不推进时钟、混合回退
  base_ref 合并后补取、事件轮全量写独立时钟文件；
- REST 路径 check-runs 403 后同仓其余 PR 不再试；
- gh.xrepo 探针仅 401/403 抑制同仓其余 PR，404/5xx 等单 PR/
  瞬时错误不抑制、第二张仍实际尝试（bai3 一审打回项）；
- worldio check-runs 每仓探一次（403 后其余记同一错误）；
- gh.transport GraphQL 计数单列，不进 REST 分桶、不覆盖
  REST used/remaining。
用法：python3 clerk/tests/rest_pressure_test.py [-v]"""
import http.client
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "clerk"))

from gh import transport  # noqa: E402
import worldio  # noqa: E402
import gh  # noqa: E402

NOW = 1797218400  # 2026-12-14 12:20 JST


def gql_comment(cid, body):
    return {"databaseId": cid, "body": body,
            "createdAt": "2026-12-14T01:00:00Z",
            "url": f"https://example.invalid/c{cid}",
            "authorAssociation": "NONE",
            "author": {"login": "by940528-sudo"}}


def gql_conn(nodes):
    return {"totalCount": len(nodes),
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": nodes}


class FakeGraphQL:
    """按连接名路由的假 GraphQL：一仓四连接。"""

    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, query, variables=None):
        self.calls.append((query, variables))
        if self.fail:
            return 403, {"message": "no graphql"}
        repo = (variables or {}).get("name")
        if "openIssues:" in query:
            nodes = []
            if repo == "muse-ops":
                nodes = [{
                    "id": "I1", "number": 452, "title": "压量单",
                    "body": "正文", "createdAt": "2026-12-14T00:00:00Z",
                    "updatedAt": "2026-12-14T03:00:00Z",
                    "closedAt": None,
                    "comments": gql_conn([gql_comment(1, "证据帖")])}]
            return 200, {"data": {"repository": {
                "openIssues": gql_conn(nodes)}}}
        if "closedIssues:" in query:
            return 200, {"data": {"repository": {
                "closedIssues": gql_conn([])}}}
        if "openPrs:" in query:
            nodes = [{
                "id": "P1", "number": 10, "title": "[bai1] 改动",
                "body": "by940528-sudo/muse-ops#452", "createdAt": "2026-12-14T00:00:00Z",
                "updatedAt": "2026-12-14T03:00:00Z",
                "mergedAt": None, "closedAt": None,
                "headRefOid": "a" * 40, "headRefName": "work/bai1/x",
                "baseRefName": "main",
                "commits": {"nodes": [{"commit": {
                    "committedDate": "2026-12-14T02:00:00Z"}}]},
                "comments": gql_conn([gql_comment(2, "/verdict pass")])},
                {
                "id": "P2", "number": 11, "title": "[bai2] 改动",
                "body": "", "createdAt": "2026-12-14T00:00:00Z",
                "updatedAt": "2026-12-14T03:00:00Z",
                "mergedAt": None, "closedAt": None,
                "headRefOid": "b" * 40, "headRefName": "work/bai2/y",
                "baseRefName": "main",
                "commits": {"nodes": [{"commit": {
                    "committedDate": "2026-12-14T02:30:00Z"}}]},
                "comments": gql_conn([])}]
            return 200, {"data": {"repository": {
                "openPrs": gql_conn(nodes)}}}
        if "closedPrs:" in query:
            nodes = [{
                "id": "P0", "number": 9, "title": "[bai1] 已合入",
                "body": "Closes #452",
                "createdAt": "2026-12-13T00:00:00Z",
                "updatedAt": "2026-12-14T01:00:00Z",
                "mergedAt": "2026-12-14T01:00:00Z",
                "closedAt": "2026-12-14T01:00:00Z",
                "baseRefName": "main"}]
            return 200, {"data": {"repository": {
                "closedPrs": gql_conn(nodes)}}}
        return 400, {"errors": [{"message": "unknown query"}]}


class FakeRest:
    def __init__(self, check_status=403):
        self.calls = []
        self.check_status = check_status

    def __call__(self, method, repo, path):
        self.calls.append((method, repo, path))
        if path.startswith("pulls/"):
            n = int(path.split("/")[1])
            return 200, {"head": {"sha": ("a" if n == 10 else "b") * 40,
                                  "ref": "work/x"},
                         "mergeable_state": "clean",
                         "base": {"ref": "main"}}
        if path.endswith("/check-runs"):
            if self.check_status == 200:
                return 200, {"check_runs": [{
                    "name": "ci", "status": "completed",
                    "conclusion": "success", "id": 1,
                    "started_at": "", "completed_at": ""}]}
            return self.check_status, {"message": "no checks"}
        if path.startswith("commits/"):
            return 200, {"commit": {"committer": {
                "date": "2026-12-14T02:00:00Z"}}}
        if path.startswith("issues?state=open"):
            return 200, [{"number": 452, "title": "压量单",
                          "body": "正文",
                          "created_at": "2026-12-14T00:00:00Z"}]
        if path.startswith("issues?state=closed"):
            return 200, []
        if path.endswith("/comments?per_page=100&page=1"):
            return 200, []
        return 404, {}


class GraphQLSnapshotTest(unittest.TestCase):
    def test_graphql_snapshot_rest_only_pulls_and_probe(self):
        rest, gql = FakeRest(), FakeGraphQL()
        src = gh.XRepoSource(api=rest, graphql=gql)
        snap = src.build_snapshot(repos=("muse-ops",), now=NOW)
        self.assertEqual(src.last_fallback, "")
        e = snap["muse-ops"]
        self.assertEqual([p["number"] for p in e["open_prs"]],
                         [10, 11])
        self.assertEqual(e["open_prs"][0]["base_ref"], "main")
        self.assertEqual([i["number"] for i in e["open_issues"]],
                         [452])
        self.assertEqual(e["issue_comments"]["452"][0]["body"],
                         "证据帖")
        self.assertEqual(e["pr_comments"]["10"][0]["body"],
                         "/verdict pass")
        self.assertEqual(e["pr_heads"]["10"]["sha"], "a" * 40)
        self.assertEqual(e["pr_heads"]["10"]["ts"],
                         "2026-12-14T02:00:00Z")
        self.assertNotIn("11", e["pr_heads"])  # 无 verdict 不补头
        self.assertEqual([p["number"] for p in e["merged_prs"]], [9])
        self.assertEqual(e["merged_prs"][0]["base_ref"], "main")
        # 关联单 452 在开放列表内，零 REST 补读
        self.assertEqual(e["issue_states"], {"452": "open"})
        # CI 面：mergeable_state 来自 REST pulls，check-runs
        # 403 探一次后第二张不再试
        self.assertEqual(e["pr_checks"]["10"]["mergeable_state"],
                         "clean")
        self.assertEqual(e["pr_checks"]["10"]["checks_error"], "403")
        self.assertEqual(e["pr_checks"]["11"]["checks_error"], "403")
        rest_paths = [p for _, _, p in rest.calls]
        self.assertEqual(sorted(rest_paths), [
            "commits/" + "a" * 40 + "/check-runs",
            "pulls/10", "pulls/11"])
        self.assertEqual(len(gql.calls), 4)  # 一仓四连接

    def test_probe_suppresses_only_401_403(self):
        # 401/403＝仓级无 Checks 权限：探一次即抑制第二张；
        # 404/500＝单 PR/瞬时错误：第二张仍实际尝试，不记
        # 同一错误跳过（与 worldio 口径一致）。
        for status, want_calls in ((401, 1), (403, 1),
                                   (404, 2), (500, 2)):
            with self.subTest(status=status):
                rest = FakeRest(check_status=status)
                src = gh.XRepoSource(api=rest,
                                         graphql=FakeGraphQL())
                snap = src.build_snapshot(repos=("muse-ops",),
                                          now=NOW)
                e = snap["muse-ops"]
                check_calls = [p for _, _, p in rest.calls
                               if p.endswith("/check-runs")]
                self.assertEqual(len(check_calls), want_calls)
                self.assertEqual(
                    e["pr_checks"]["10"]["checks_error"],
                    str(status))
                self.assertEqual(
                    e["pr_checks"]["11"]["checks_error"],
                    str(status))

    def test_graphql_failure_falls_back_to_rest(self):
        rest, gql = FakeRest(), FakeGraphQL(fail=True)
        src = gh.XRepoSource(api=rest, graphql=gql)
        snap = src.build_snapshot(repos=("muse-ops",), now=NOW)
        self.assertIn("403", src.last_fallback)
        # REST 全量路径照常产出，不卡单
        self.assertEqual(
            [i["number"] for i in snap["muse-ops"]["open_issues"]],
            [452])
        self.assertTrue(any(p.startswith("issues?state=open")
                            for _, _, p in rest.calls))


class WorldProbeTest(unittest.TestCase):
    def test_check_runs_probe_once_per_repo(self):
        calls = []

        def api(method, repo, path):
            calls.append((repo, path))
            base = path.split("?", 1)[0]
            if base == "issues":
                items = []
                for n in (1, 2, 3):
                    items.append({
                        "number": n, "state": "open",
                        "title": "[bai1] 改动", "body": "",
                        "created_at": "2026-12-14T00:00:00Z",
                        "updated_at": "2026-12-14T01:00:00Z",
                        "html_url": "https://example.invalid/",
                        "user": {"login": "by940528-sudo"},
                        "pull_request": {"merged_at": None}})
                return 200, items
            if base.startswith("pulls/"):
                n = int(base.split("/")[1])
                return 200, {"head": {"sha": str(n) * 40,
                                      "ref": f"work/{n}"},
                             "base": {"ref": "main"},
                             "mergeable_state": "clean"}
            if base.endswith("/check-runs"):
                return 403, {"message": "no checks"}
            if base.startswith("commits/"):
                return 200, {"commit": {"committer": {
                    "date": "2026-12-14T01:00:00Z"}}}
            if base.startswith("issues/") and base.endswith(
                    "/comments"):
                return 200, []
            if base.startswith("contents/"):
                return 404, {}
            return 404, {}

        out = gh.fetch_facts(
            api, repos=["by940528-sudo/muse-ops"], now=NOW)
        check_calls = [p for _, p in calls if "check-runs" in p]
        self.assertEqual(len(check_calls), 1)  # 三张 PR 只探一次
        for pr in out["facts"]["prs"]:
            self.assertIsNone(pr["checks"])
            self.assertEqual(pr["checks_error"], "403")


class TransportGraphQLCountTest(unittest.TestCase):
    def test_graphql_count_separate_from_rest(self):
        transport._reset_counts_for_test()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {
            "TEAM_REST_COUNT_FILE": os.path.join(tmp.name, "c.json")})
        env.start()
        self.addCleanup(env.stop)
        transport.record_response(
            "GET", "https://api.github.com/repos/o/r/issues/1",
            {"x-ratelimit-used": "100", "x-ratelimit-remaining": "4900",
             "x-ratelimit-reset": "1797222000"}, status=200)
        transport.record_response(
            "POST", "https://api.github.com/graphql",
            {"x-ratelimit-used": "5", "x-ratelimit-remaining": "4995",
             "x-ratelimit-reset": "1797222000"}, status=200)
        snap = transport.gm_snapshot()
        self.assertEqual(snap["segments"], {
            "1797222000|member|issues_pulls_read": 1})
        self.assertEqual(transport.last_response_remaining(), 4995)



class PerRepoFallbackTest(unittest.TestCase):
    def test_one_repo_failure_only_that_repo_rest(self):
        rest = FakeRest()
        inner = FakeGraphQL()

        def gql(query, variables=None):
            if (variables or {}).get("name") == "muse-trpg":
                return 403, {"message": "no graphql"}
            return inner(query, variables)

        src = gh.XRepoSource(api=rest, graphql=gql)
        snap = src.build_snapshot(repos=("muse-ops", "muse-trpg"),
                                  now=NOW)
        self.assertIn("muse-trpg", src.last_fallback)
        self.assertNotIn("muse-ops:", src.last_fallback)
        # muse-ops 走 GraphQL：REST 只剩 pulls 探针面，无 issues 列表
        ops_rest = [p for _, repo, p in rest.calls
                    if repo.endswith("muse-ops")]
        self.assertFalse(any(p.startswith("issues?")
                             for p in ops_rest))
        # muse-trpg 走 REST 全量：有 issues 列表读
        trpg_rest = [p for _, repo, p in rest.calls
                     if repo.endswith("muse-trpg")]
        self.assertTrue(any(p.startswith("issues?state=open")
                            for p in trpg_rest))
        self.assertIn("muse-ops", snap)
        self.assertIn("muse-trpg", snap)


class _FakeResp:
    status = 200
    headers = {}

    def __init__(self, text='{"ok": true}', fail_read=False):
        self._text, self._fail = text, fail_read

    def read(self):
        if self._fail:
            raise http.client.IncompleteRead(b"partial")
        return self._text.encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TransportRetryTest(unittest.TestCase):
    def _run_with_opener(self, responses, method, url, body=None):
        calls = []

        class Opener:
            def open(self, request, timeout=None):
                calls.append(request)
                return responses[len(calls) - 1]

        orig = transport.urllib.request.build_opener
        transport.urllib.request.build_opener = lambda *a: Opener()
        os.environ["TEAM_AUTH"] = "env:CLERK_GH_TOKEN"
        os.environ["CLERK_GH_TOKEN"] = "test-only"
        try:
            return transport._request(method, url, body), len(calls)
        finally:
            transport.urllib.request.build_opener = orig

    def test_incomplete_read_retried_for_get(self):
        (status, data), n = self._run_with_opener(
            [_FakeResp(fail_read=True), _FakeResp()],
            "GET", "https://api.github.com/repos/o/r/issues/1")
        self.assertEqual((status, data), (200, {"ok": True}))
        self.assertEqual(n, 2)

    def test_incomplete_read_retried_for_graphql_query(self):
        (status, _data), n = self._run_with_opener(
            [_FakeResp(fail_read=True), _FakeResp()],
            "POST", "https://api.github.com/graphql",
            {"query": "query { viewer { login } }"})
        self.assertEqual(status, 200)
        self.assertEqual(n, 2)

    def test_write_not_retried(self):
        (status, _data), n = self._run_with_opener(
            [_FakeResp(fail_read=True)],
            "POST", "https://api.github.com/repos/o/r/issues/1/comments",
            {"body": "x"})
        self.assertEqual(status, 0)
        self.assertEqual(n, 1)


class CooldownClockTest(unittest.TestCase):
    def test_skipped_round_preserves_last_full_scan_at(self):
        import reconciler
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "metrics"))
            path = os.path.join(root, "metrics", "rest-clerk.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"generated_at": 1000,
                           "last_full_scan_at": 900}, f)
            self.assertEqual(
                reconciler._prev_full_scan_at(root), 900)
            doc = reconciler.emit_gm(
                root, "schedule", "dry-run", 1200, full_scan=False)
            self.assertEqual(doc["last_full_scan_at"], 900)
            doc = reconciler.emit_gm(
                root, "schedule", "dry-run", 2000, full_scan=True)
            self.assertEqual(doc["last_full_scan_at"], 2000)

    def test_all_error_snapshot_not_full_scan_success(self):
        import reconciler
        self.assertFalse(reconciler.full_scan_succeeded({}))
        self.assertFalse(reconciler.full_scan_succeeded(
            {"a": {"error": "x"}, "b": {"error": "y"}}))
        self.assertTrue(reconciler.full_scan_succeeded(
            {"a": {"error": "x"}, "b": {"open_prs": []}}))

    def test_event_full_scan_writes_clock_file(self):
        import reconciler
        puts = []
        orig_call, orig_put = transport.call, transport.put_contents
        transport.call = lambda method, repo, path, body=None, ref=None: (
            200, {"content": "eA==", "sha": "sha0"})
        transport.put_contents = (
            lambda repo, path, text, msg, sha, branch=None:
            puts.append((path, text)) or (200, {}))
        try:
            with tempfile.TemporaryDirectory() as root:
                os.makedirs(os.path.join(root, "metrics"))
                with open(os.path.join(
                        root, "metrics", "rest-clerk.json"),
                        "w", encoding="utf-8") as f:
                    json.dump({"generated_at": 1000,
                               "last_full_scan_at": 900}, f)
                doc = reconciler.emit_gm(
                    root, "pr-opened", "live", 2000, full_scan=True)
                self.assertEqual(doc["last_full_scan_at"], 2000)
                self.assertEqual([p for p, _ in puts],
                                 ["metrics/rest-clerk.json",
                                  "metrics/last-full-scan.json"])
                clock = json.loads(dict(puts)[
                    "metrics/last-full-scan.json"])
                self.assertEqual(clock, {"last_full_scan_at": 2000})
                self.assertEqual(
                    reconciler._prev_full_scan_at(root), 2000)
                with open(os.path.join(
                        root, "metrics", "rest-clerk.json"),
                        encoding="utf-8") as f:
                    doc2 = json.load(f)
                self.assertEqual(doc2["generated_at"], 2000)
                self.assertIn("gm", doc2)
                puts.clear()
                reconciler.emit_gm(
                    root, "pr-opened", "live", 3000, full_scan=False)
                self.assertEqual([p for p, _ in puts],
                                 ["metrics/rest-clerk.json"])
                self.assertEqual(
                    reconciler._prev_full_scan_at(root), 2000)
        finally:
            transport.call, transport.put_contents = \
                orig_call, orig_put


class MixedFallbackBaseRefTest(unittest.TestCase):
    def test_rest_repo_merged_pr_base_ref_filled_after_merge(self):
        # muse-ops 走 GraphQL（开放单 452 在位）、muse-trpg
        # 回退 REST 且有已合入 PR 显式关联 ops#452：单仓
        # REST 时 _ops_close_extras 见不到 ops 单，合并后
        # 补跑才补 base_ref；ops 评论不经 REST 重取。
        class Rest(FakeRest):
            def __call__(self, method, repo, path):
                if (repo.endswith("muse-trpg")
                        and path.startswith("issues?state=closed")):
                    self.calls.append((method, repo, path))
                    return 200, [{
                        "number": 20, "title": "已合入",
                        "body": "Closes by940528-sudo/muse-ops#452",
                        "created_at": "2026-12-13T00:00:00Z",
                        "pull_request": {
                            "merged_at": "2026-12-14T01:00:00Z"}}]
                return super().__call__(method, repo, path)

        rest, inner = Rest(), FakeGraphQL()

        def gql(query, variables=None):
            if (variables or {}).get("name") == "muse-trpg":
                return 403, {"message": "no graphql"}
            return inner(query, variables)

        src = gh.XRepoSource(api=rest, graphql=gql)
        snap = src.build_snapshot(repos=("muse-ops", "muse-trpg"),
                                  now=NOW)
        merged = snap["muse-trpg"]["merged_prs"]
        self.assertEqual([p["number"] for p in merged], [20])
        self.assertEqual(merged[0]["base_ref"], "main")
        ops_rest = [p for _, repo, p in rest.calls
                    if repo.endswith("muse-ops")]
        self.assertFalse(any("comments" in p for p in ops_rest))


if __name__ == "__main__":
    unittest.main()
