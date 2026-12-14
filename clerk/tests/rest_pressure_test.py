#!/usr/bin/env python3
"""REST 压量单测（by940528-sudo/muse-ops#452，板行 2794）。

覆盖行为（EXP-0011 断言行为不断言形状）：
- clerk 快照 GraphQL 路径产出与 REST 路径同形，REST 只剩开放
  PR pulls/{n}（mergeable_state）＋check-runs 每仓探一次；
- GraphQL 失败整轮回退 REST 全量、last_fallback 留痕；
- REST 路径 check-runs 403 后同仓其余 PR 不再试；
- xrepos 探针仅 401/403 抑制同仓其余 PR，404/5xx 等单 PR/
  瞬时错误不抑制、第二张仍实际尝试（bai3 一审打回项）；
- worldio check-runs 每仓探一次（403 后其余记同一错误）；
- team_transport GraphQL 计数单列，不进 REST 分桶、不覆盖
  REST used/remaining。
用法：python3 clerk/tests/rest_pressure_test.py [-v]"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "clerk"))

import team_transport as transport  # noqa: E402
import worldio  # noqa: E402
import xrepos  # noqa: E402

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
        src = xrepos.XRepoSource(api=rest, graphql=gql)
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
                src = xrepos.XRepoSource(api=rest,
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
        src = xrepos.XRepoSource(api=rest, graphql=gql)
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

        out = worldio.fetch_facts(
            api, repos=["by940528-sudo/muse-ops"], now=NOW)
        check_calls = [p for _, p in calls if "check-runs" in p]
        self.assertEqual(len(check_calls), 1)  # 三张 PR 只探一次
        for pr in out["facts"]["prs"]:
            self.assertIsNone(pr["checks"])
            self.assertEqual(pr["checks_error"], "403")


class TransportGraphQLCountTest(unittest.TestCase):
    def test_graphql_count_separate_from_rest(self):
        transport._reset_counts_for_test()
        transport.record_response(
            "GET", "https://api.github.com/repos/o/r/issues/1",
            {"x-ratelimit-used": "100", "x-ratelimit-remaining": "4900",
             "x-ratelimit-reset": "1797222000"})
        transport.record_response(
            "POST", "https://api.github.com/graphql",
            {"x-ratelimit-used": "5", "x-ratelimit-remaining": "4995",
             "x-ratelimit-reset": "1797222000"})
        snap = transport.snapshot_counts()
        self.assertEqual(snap["graphql_total"], 1)
        self.assertEqual(snap["total"], 1)  # REST 分桶只算 REST
        self.assertEqual(snap["last_used"], 100)
        self.assertEqual(snap["last_remaining"], 4900)


if __name__ == "__main__":
    unittest.main()
