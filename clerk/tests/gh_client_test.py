#!/usr/bin/env python3
"""gh 单点行为断言（by940528-sudo/muse-ops#649 验收口径）。

①GitHub 读实现只在 gh 包：生产代码旧读入口名零命中、
urllib.request/api.github.com 只在 gh/transport.py。
②同进程缓存：Client 同键重复读不重复发请求，写后失效；
ETag 命中 304 回缓存体不重拉全量；since 增量只拉变更、
未变更实体零补取（夹具计数）。
③unknown 三值：读不到返回 None/标 degraded，不冒充空。
用法：python3 clerk/tests/gh_client_test.py [-v]"""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import gh  # noqa: E402
from gh import transport  # noqa: E402

OLD_ENTRIES = ("team_transport", "ghread", "ghclient",
               "ghsource", "xrepos")


class SinglePointTest(unittest.TestCase):
    def test_old_read_entries_zero_hits(self):
        offenders = []
        for root, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (
                ".git", "board", "board-archive", "metrics", "docs",
                "__pycache__", "tests")]
            for f in files:
                if not (f.endswith(".py") or f == "team"):
                    continue
                rel = os.path.relpath(os.path.join(root, f), ROOT)
                with open(os.path.join(root, f),
                          encoding="utf-8") as fh:
                    src = fh.read()
                for name in OLD_ENTRIES:
                    if name in src:
                        offenders.append(f"{rel}:{name}")
                if rel != os.path.join("gh", "transport.py") and (
                        "urllib.request" in src
                        or "api.github.com" in src):
                    # vendored 跨仓 CI lint 正本在 muse-ops，不在此列
                    if "cross-repo-ci-lint" not in rel:
                        offenders.append(f"{rel}:rest-direct")
        self.assertEqual(offenders, [])


class ClientCacheTest(unittest.TestCase):
    def test_repeat_read_no_repeat_request_write_invalidates(self):
        calls = []

        def api(method, repo, path, body=None):
            calls.append((method, path))
            if method == "GET" and path == "issues/1":
                return 200, {"state": "open", "title": "t",
                             "body": "b"}
            return 201, {}

        client = gh.Client(api)
        self.assertEqual(client.entity("ops#1")["state"], "open")
        self.assertEqual(client.entity("ops#1")["state"], "open")
        self.assertEqual(client.get("by940528-sudo/muse-ops",
                                    "issues/1")[0], 200)
        self.assertEqual(client.get("by940528-sudo/muse-ops",
                                    "issues/1")[0], 200)
        # entity 1 次 + get 1 次，重复读零新增请求
        self.assertEqual(len(calls), 2)
        client.call_api("POST", "by940528-sudo/muse-ops",
                        "issues/1/comments", {"body": "x"})
        client.entity("ops#1")
        self.assertEqual(len(calls), 4)  # 写后缓存失效重读

    def test_unknown_not_cached_not_empty(self):
        calls = []

        def api(method, repo, path, body=None):
            calls.append(path)
            return 500, {"message": "boom"}

        client = gh.Client(api)
        self.assertIsNone(client.entity("ops#1"))
        self.assertIsNone(client.entity("ops#1"))
        self.assertEqual(len(calls), 2)  # unknown 不缓存可重试


class ETagTest(unittest.TestCase):
    def test_etag_304_returns_cached_body(self):
        seen_headers = []

        class Resp:
            def __init__(self, status, body, hdrs):
                self.status, self._body, self.headers = \
                    status, body, hdrs

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        outcomes = [Resp(200, b'{"ok": true}', {"ETag": '"e1"'}),
                    Resp(304, b"", {"ETag": '"e1"'})]

        class Opener:
            def open(self, request, timeout=None):
                seen_headers.append(
                    request.get_header("If-none-match"))
                return outcomes.pop(0)

        transport._reset_counts_for_test()
        with mock.patch.object(transport, "_opener",
                               return_value=Opener()), \
                mock.patch.object(transport, "_apply_auth",
                                  lambda req, raw=None: None), \
                mock.patch.object(transport, "record_response",
                                  lambda *a, **k: None):
            s1, _h, p1 = transport.request_raw(
                "GET", "/repos/by940528-sudo/muse-ops/issues/1")
            s2, _h, p2 = transport.request_raw(
                "GET", "/repos/by940528-sudo/muse-ops/issues/1")
        self.assertEqual((s1, p1), (200, b'{"ok": true}'))
        self.assertEqual((s2, p2), (200, b'{"ok": true}'))
        self.assertEqual(seen_headers, [None, '"e1"'])


class SinceSyncTest(unittest.TestCase):
    def test_since_incremental_zero_supplement_unchanged(self):
        repo = "by940528-sudo/muse-ops"
        item = {"number": 1, "title": "t", "body": "b",
                "state": "open",
                "updated_at": "2026-12-19T00:00:00Z",
                "created_at": "2026-12-19T00:00:00Z",
                "user": {"login": "by940528-sudo"}}
        calls = []

        def api(method, r, path, body=None):
            calls.append(path)
            if path.startswith("issues?"):
                return 200, [item]
            if path.startswith("contents/"):
                return 404, {}
            return 404, {}

        client = gh.Client(api)
        first = client.sync(repos=[repo], now=1797300000)
        self.assertEqual(len(first.issues), 1)
        calls.clear()
        second = client.sync(prev=first, repos=[repo],
                             now=1797303600)
        self.assertEqual(len(second.issues), 1)
        # 第二轮只发 since 列表读（+writeback 探针），
        # 未变更实体零补取
        self.assertTrue(any("since=" in c for c in calls), calls)
        self.assertFalse(any(c.startswith("pulls/")
                             for c in calls), calls)

    def test_sync_unknown_repo_degraded_not_empty(self):
        def api(method, r, path, body=None):
            return 500, {"message": "boom"}

        facts = gh.Client(api).sync(
            repos=["by940528-sudo/muse-ops"], now=1797300000)
        self.assertTrue(facts.degraded)
        self.assertEqual(facts.unknown_repos,
                         ["by940528-sudo/muse-ops"])


class ReviewFixTest(unittest.TestCase):
    def test_get_non200_single_request_not_cached(self):
        calls = []

        def api(method, repo, path, body=None):
            calls.append(path)
            return 404, {}

        client = gh.Client(api)
        self.assertEqual(client.get("o/r", "issues/9")[0], 404)
        self.assertEqual(len(calls), 1)  # 一次 get 恰一次请求
        client.get("o/r", "issues/9")
        self.assertEqual(len(calls), 2)  # unknown 不缓存可重试

    def test_transport_write_invalidates_client(self):
        calls = []

        def api(method, repo, path, body=None):
            calls.append(method)
            return 200, {"state": "open"}

        client = gh.Client(api)
        client.get("o/r", "issues/1")
        client.get("o/r", "issues/1")
        self.assertEqual(len(calls), 1)
        transport._notify_write()  # 直调 transport 写同路通知
        client.get("o/r", "issues/1")
        self.assertEqual(len(calls), 2)

    def test_explicit_etag_not_cached_and_key_isolated(self):
        transport._reset_counts_for_test()
        seen = []

        class Resp:
            status = 200
            headers = {"ETag": '"e1"'}

            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(redirect):
            class O:
                def open(self, req, timeout=None):
                    seen.append(dict(req.header_items()))
                    return Resp()
            return O()

        with mock.patch.object(transport, "_opener", opener), \
                mock.patch.object(transport, "_apply_auth",
                                  lambda *a: None), \
                mock.patch.object(transport, "record_response",
                                  lambda *a, **k: None):
            transport.request_raw(
                "GET", "/repos/o/r/issues/1",
                headers={"If-None-Match": '"mine"'})
            self.assertEqual(transport._ETAG_CACHE, {})
            transport.request_raw("GET", "/repos/o/r/issues/1")
            self.assertEqual(len(transport._ETAG_CACHE), 1)
            # Accept 不同键不同：不串体
            transport.request_raw(
                "GET", "/repos/o/r/issues/1",
                headers={"Accept": "application/vnd.github.raw"})
            self.assertEqual(len(transport._ETAG_CACHE), 2)
            # GraphQL query 不清 ETag 缓存
            transport.request_raw(
                "POST", "/graphql", body={"query": "query { viewer }"})
            self.assertEqual(len(transport._ETAG_CACHE), 2)


if __name__ == "__main__":
    unittest.main()
