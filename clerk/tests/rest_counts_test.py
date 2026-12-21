#!/usr/bin/env python3
"""REST 打点单测（by940528-sudo/muse-ops#437 行 A，板行 2422）。

覆盖：路由模板 ID 归一分桶、假响应头回放计数准确性（used/rem
最新值、限额窗滚动 pending 携带）、戳增量 peek/commit 销账语义
（写戳自身调用留下一戳）、戳格式向后兼容（旧戳缺行可读、零增量
none 与缺行区分）、打点零 REST 断言（计数路径不触发任何请求，
_request 一次调用只发一次请求）、worldbuild 计数文件随文件集
捎带且不进内容哈希。
用法：python3 clerk/tests/rest_counts_test.py [-v]"""
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import gh
import store  # noqa: E402
from gh import transport  # noqa: E402
import teamlib  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import worldbuild  # noqa: E402

API = "https://api.github.com"


def headers(used, rem, reset):
    return {"x-ratelimit-used": str(used),
            "x-ratelimit-remaining": str(rem),
            "x-ratelimit-reset": str(reset)}


class BucketTest(unittest.TestCase):
    def test_route_normalization(self):
        cases = [
            ("GET", f"{API}/repos/by940528-sudo/muse-ops/issues/437",
             "member|GET issues/{n}@muse-ops"),
            ("GET", f"{API}/repos/by940528-sudo/muse-ops/issues/437/comments?per_page=100",
             "member|GET issues/{n}/comments@muse-ops"),
            ("PUT", f"{API}/repos/by940528-sudo/muse-pings/contents/board/2422.tsv",
             "member|PUT contents/{path}@muse-pings"),
            ("GET", f"{API}/repos/by940528-sudo/muse-pings/branches/work%2Fbai10%2Frest-counts",
             "member|GET branches/{branch}@muse-pings"),
            ("GET", f"{API}/repos/by940528-sudo/muse-pings/git/trees/HEAD?recursive=1",
             "member|GET git/trees/HEAD@muse-pings"),
            ("GET", f"{API}/repos/by940528-sudo/muse-pings/commits/0706ff3c1abc",
             "member|GET commits/{sha}@muse-pings"),
            ("GET", f"{API}/rate_limit", "member|GET rate_limit@-"),
            ("GET", f"{API}/search/code?q=x", "member|GET search/code@-"),
        ]
        for method, url, want in cases:
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TEAM_AUTH", None)
                self.assertEqual(transport.route_bucket(method, url), want)

    def test_auth_labels_split_pools(self):
        url = f"{API}/repos/by940528-sudo/muse-pings/contents/board/1.tsv"
        with mock.patch.dict(os.environ,
                             {"TEAM_AUTH": "env:CLERK_GH_TOKEN"}):
            self.assertTrue(transport.route_bucket("PUT", url)
                            .startswith("clerk-pat|"))
        with mock.patch.dict(os.environ,
                             {"TEAM_AUTH": "env:GH_BOARD_TOKEN"}):
            self.assertTrue(transport.route_bucket("PUT", url)
                            .startswith("actions-token|"))


class CountFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.count_file = os.path.join(self.tmp.name, "counts.json")
        self.env = mock.patch.dict(
            os.environ, {"TEAM_REST_COUNT_FILE": self.count_file})
        self.env.start()
        os.environ.pop("TEAM_AUTH", None)
        transport._reset_counts_for_test()
        self.reset = int(time.time()) + 3600

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()
        transport._reset_counts_for_test()

    def test_replay_accuracy_and_latest_headers(self):
        transport.record_response(
            "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/437",
            headers(100, 4900, self.reset))
        transport.record_response(
            "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/438/comments",
            headers(101, 4899, self.reset))
        transport.record_response(
            "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/437",
            headers(102, 4898, self.reset))
        snap = transport.snapshot_counts()
        self.assertEqual(snap["total"], 3)
        self.assertEqual(snap["buckets"], {
            "member|GET issues/{n}@muse-ops": 2,
            "member|GET issues/{n}/comments@muse-ops": 1})
        self.assertEqual(snap["last_used"], 102)
        self.assertEqual(snap["last_remaining"], 4898)

    def test_peek_commit_delta(self):
        transport.record_response(
            "GET", f"{API}/rate_limit", headers(10, 4990, self.reset))
        delta, used, rem, snap = transport.peek_stamp_delta()
        self.assertEqual(delta, {"member|GET rate_limit@-": 1})
        self.assertEqual((used, rem), (10, 4990))
        # peek 不销账：重复 peek 同增量
        self.assertEqual(transport.peek_stamp_delta()[0], delta)
        # 写戳自身调用在 peek 后到达，commit 不得误销
        transport.record_response(
            "PUT", f"{API}/repos/by940528-sudo/muse-pings/contents/stamps/bai10.txt",
            headers(11, 4989, self.reset))
        transport.commit_stamp_delta(snap)
        delta2, _, _, _ = transport.peek_stamp_delta()
        self.assertEqual(
            delta2, {"member|PUT contents/{path}@muse-pings": 1})

    def test_window_roll_carries_pending(self):
        past = int(time.time()) - 10
        transport.record_response(
            "GET", f"{API}/rate_limit", headers(4990, 10, past))
        # 新窗首个响应触发滚动：旧窗未报增量进 pending 不丢
        transport.record_response(
            "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/1",
            headers(1, 4999, past + 3600))
        delta, used, _, snap = transport.peek_stamp_delta()
        self.assertEqual(delta, {"member|GET rate_limit@-": 1,
                                 "member|GET issues/{n}@muse-ops": 1})
        self.assertEqual(used, 1)
        transport.commit_stamp_delta(snap)
        self.assertEqual(transport.peek_stamp_delta()[0], {})

    def test_stamp_delta_segments_split_by_reset(self):
        # ops#808：区间跨重置点时增量按段给出——旧窗段与新窗段
        # 分开、各段之和等于平桶增量；commit 后段增量清零。
        past = int(time.time()) - 10
        for _ in range(2):
            transport.record_response(
                "GET", f"{API}/rate_limit", headers(4990, 10, past))
        for _ in range(3):
            transport.record_response(
                "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/1",
                headers(3, 4997, past + 3600))
        delta, _used, _rem, snap = transport.peek_stamp_delta()
        self.assertEqual(sum(delta.values()), 5)
        segments = snap["segments"]
        self.assertEqual(
            [(s["reset"], s["resource"], sum(s["buckets"].values()))
             for s in segments],
            [(past, "core", 2), (past + 3600, "core", 3)])
        self.assertEqual(
            sum(sum(s["buckets"].values()) for s in segments),
            sum(delta.values()))
        # 戳行往返：rest_segments 行经 parse_stamp 原样回读
        lines = teamlib.rest_stamp_lines(
            delta, rest_cum=snap.get("cum_member"), segments=segments)
        self.assertEqual(len(lines), 3)
        st = teamlib.parse_stamp("1797180000\n" + "\n".join(lines) + "\n")
        self.assertEqual(st["rest_segments"], segments)
        transport.commit_stamp_delta(snap)
        delta2, _u2, _r2, snap2 = transport.peek_stamp_delta()
        self.assertEqual(delta2, {})
        self.assertEqual(snap2["segments"], [])

    def test_peek_carries_reset_and_cum(self):
        # peek 快照捎带 reset/cum；cum 只增、窗滚动不清，
        # clerk-pat 支出不进成员累计。
        transport.record_response(
            "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/1",
            headers(10, 4990, self.reset))
        transport.record_response(
            "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/2",
            headers(11, 4989, self.reset),
            auth_label="clerk-pat")
        _d, _u, _r, snap = transport.peek_stamp_delta()
        self.assertEqual(snap["reset"], self.reset)
        self.assertEqual(snap["cum_member"], 1)
        transport.commit_stamp_delta(snap)
        transport.record_response(
            "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/3",
            headers(12, 4988, self.reset))
        _d, _u, _r, snap2 = transport.peek_stamp_delta()
        self.assertEqual(snap2["cum_member"], 2)

    def test_counting_never_raises(self):
        with mock.patch.dict(
                os.environ,
                {"TEAM_REST_COUNT_FILE": "/nonexistent-dir/x/counts.json"}):
            transport.record_response(
                "GET", f"{API}/rate_limit", headers(1, 2, self.reset))
        transport.record_response("GET", f"{API}/rate_limit", None)
        transport.record_response("GET", f"{API}/rate_limit",
                                  {"x-ratelimit-used": "bad"})


class ZeroRestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "TEAM_REST_COUNT_FILE": os.path.join(self.tmp.name, "c.json"),
            "TEAM_AUTH": "env:TEAM_REST_TEST_TOKEN",
            "TEAM_REST_TEST_TOKEN": "dummy"})
        self.env.start()
        transport._reset_counts_for_test()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()
        transport._reset_counts_for_test()

    def test_counting_paths_make_no_requests(self):
        with mock.patch("urllib.request.build_opener",
                        side_effect=AssertionError("打点不得发请求")):
            transport.record_response(
                "GET", f"{API}/rate_limit", headers(5, 4995, 9999999999))
            transport.snapshot_counts()
            _, _, _, snap = transport.peek_stamp_delta()
            transport.commit_stamp_delta(snap)

    def test_request_counts_once_and_sends_once(self):
        opens = []

        class FakeResp:
            status = 200
            headers = headers(7, 4993, 9999999999)

            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class FakeOpener:
            def open(self, request, timeout=None):
                opens.append(request.full_url)
                return FakeResp()

        with mock.patch("urllib.request.build_opener",
                        return_value=FakeOpener()):
            status, data = transport.call_api(
                "GET", "by940528-sudo/muse-ops", "issues/437")
        self.assertEqual((status, data), (200, {"ok": True}))
        self.assertEqual(len(opens), 1)  # 打点零新增请求
        snap = transport.snapshot_counts()
        self.assertEqual(snap["buckets"],
                         {"member|GET issues/{n}@muse-ops": 1})
        self.assertEqual(snap["last_used"], 7)

    def test_http_error_counted_network_error_not(self):
        err = urllib.error.HTTPError(
            f"{API}/rate_limit", 403, "forbidden",
            headers(5000, 0, 9999999999), None)
        err.read = lambda: b'{"message": "rate limit"}'

        class ErrOpener:
            def open(self, request, timeout=None):
                raise err

        with mock.patch("urllib.request.build_opener",
                        return_value=ErrOpener()):
            status, _ = transport.call_root("GET", "rate_limit")
        self.assertEqual(status, 403)
        self.assertEqual(transport.snapshot_counts()["total"], 1)

        class NetOpener:
            def open(self, request, timeout=None):
                raise urllib.error.URLError("down")

        with mock.patch("urllib.request.build_opener",
                        return_value=NetOpener()):
            status, _ = transport.call_root("GET", "rate_limit")
        self.assertEqual(status, 0)
        self.assertEqual(transport.snapshot_counts()["total"], 1)


class StampFormatTest(unittest.TestCase):
    def test_delta_roundtrip(self):
        delta = {"member|GET issues/{n}@muse-ops": 3,
                 "member|PUT contents/{path}@muse-pings": 1}
        text = teamlib.format_rest_delta(delta)
        self.assertEqual(text, "GET issues/{n}@muse-ops=3,"
                               "PUT contents/{path}@muse-pings=1")
        self.assertEqual(teamlib.parse_rest_delta(text), delta)
        self.assertEqual(teamlib.format_rest_delta({}), "none")
        self.assertEqual(teamlib.parse_rest_delta("none"), {})

    def test_old_stamp_compatible(self):
        old = ("1797180000\nused_pct: 3\nquota_rem: 4000\n"
               "reset_at: unknown\nteam_ver: v34\nbrief_ver: 48\n"
               "round_gap: 900\nnext_interval_min: 15\n")
        st = teamlib.parse_stamp(old)
        self.assertIsNotNone(st)
        self.assertEqual(st["quota_rem"], 4000)
        self.assertIsNone(st["rest_delta"])  # 缺行＝未报
        self.assertIsNone(st["rest_used"])
        self.assertIsNone(st["rest_rem"])
        self.assertIsNone(st["rest_reset"])
        self.assertIsNone(st["rest_cum"])

    def test_new_stamp_lines_parse(self):
        # 新戳只带归因两行：池级 used/rem/reset 裸标量不再发射
        lines = teamlib.rest_stamp_lines(
            {"member|GET rate_limit@-": 2}, rest_cum=4567)
        self.assertEqual(len(lines), 2)
        text = "1797180000\nused_pct: 3\n" + "\n".join(lines) + "\n"
        st = teamlib.parse_stamp(text)
        self.assertEqual(st["rest_delta"],
                         {"member|GET rate_limit@-": 2})
        self.assertIsNone(st["rest_used"])
        self.assertIsNone(st["rest_rem"])
        self.assertIsNone(st["rest_reset"])
        self.assertEqual(st["rest_cum"], 4567)
        # 历史戳的池级标量行仍可解析（只读兼容，不作池总量样本）
        hist = teamlib.parse_stamp(
            "1797180000\nrest_used: 123\nrest_rem: 4877\n"
            "rest_reset: 1797183600\n")
        self.assertEqual(hist["rest_used"], 123)
        self.assertEqual(hist["rest_reset"], 1797183600)
        zero = teamlib.parse_stamp(
            "1797180000\n" + "\n".join(
                teamlib.rest_stamp_lines({})) + "\n")
        self.assertEqual(zero["rest_delta"], {})  # none＝零增量，非未报
        self.assertIsNone(zero["rest_used"])
        self.assertIsNone(zero["rest_cum"])


class WorldbuildCountsTest(unittest.TestCase):
    def test_rest_counts_file_rides_along_not_in_hash(self):
        snap = {"version": 1, "generated_at": 1797110000,
                "content_hash": "abc123", "watermarks": {},
                "degraded": [], "rest": {"total": 6},
                "rest_buckets": {"buckets": {"clerk-pat|GET issues/{n}@muse-ops": 4},
                                 "total": 4, "last_used": 200,
                                 "last_remaining": 4800,
                                 "doc_readings": [{
                                     "pool": "clerk-pat",
                                     "resource": "core", "used": 200,
                                     "remaining": 4800,
                                     "reset": 1797200000, "limit": 5000,
                                     "at": 1797110000,
                                     "source": "worldbuild",
                                     "channel": "rate_limit"}],
                                 "readings_probe": "ok"},
                "facts": {"prs": [], "issues": [], "branches": []},
                "board": [], "heartbeats": {}}
        files, _, digest = inbox.build_world(snap, 1797110000)
        doc = json.loads(files["metrics/rest-counts.json"])
        self.assertEqual(doc["source"], "worldbuild")
        self.assertEqual(doc["total"], 4)
        self.assertEqual(doc["last_used"], 200)
        self.assertEqual([r["used"] for r in doc["readings"]], [200])
        self.assertTrue(worldbuild._is_managed("metrics/rest-counts.json"))
        snap2 = dict(snap, rest_buckets={"buckets": {}, "total": 0,
                                         "last_used": 201,
                                         "last_remaining": 4799,
                                         "doc_readings": [{
                                             "pool": "clerk-pat",
                                             "resource": "core",
                                             "used": 201,
                                             "remaining": 4799,
                                             "reset": 1797200000,
                                             "limit": 5000,
                                             "at": 1797110060,
                                             "source": "worldbuild",
                                             "channel": "rate_limit"}],
                                         "readings_probe": "ok"})
        _, _, digest2 = inbox.build_world(snap2, 1797110060)
        self.assertEqual(digest, digest2)  # 计数变化不单独触发发布


class BatchPublishTest(unittest.TestCase):
    """板行 3268：store.publish（RestBackend）固定 5 次 REST/批
    （与文件数无关），ref 撞并发重读分支头只重试一次（重试归
    store，ops#647）。板行 3354：带 expect_shas 时每轮多读 1 次
    基树核对 snapshot sha，不符回 409 零写入，ref 撞并发重试
    轮重新核对（不带旧核对落盘）。"""

    def _publish(self, entries, expect_shas=None):
        return store.Store(store.RestBackend(),
                           sleep=lambda attempt: None).publish(
            lambda: (entries, expect_shas, None), "msg", branch="main",
            retries=2, on_retry=lambda *a: None)

    def _fake_api(self, ref_statuses, tree_entries=()):
        calls = []

        def fake(method, repo, path, body=None):
            calls.append((method, path, body))
            if path.startswith("git/ref/heads/"):
                return 200, {"object": {"sha": "a" * 40}}
            if path.startswith("git/commits/"):
                return 200, {"tree": {"sha": "b" * 40}}
            if path.startswith("git/trees/"):
                return 200, {"tree": list(tree_entries)}
            if path == "git/trees":
                return 201, {"sha": "c" * 40}
            if path == "git/commits":
                return 201, {"sha": "d" * 40}
            if path.startswith("git/refs/heads/"):
                return ref_statuses.pop(0), {}
            raise AssertionError(path)

        return calls, fake

    def test_six_rest_regardless_of_entries(self):
        calls, fake = self._fake_api([200])
        entries = [(f"board-archive/{i}.tsv", "x") for i in range(50)]
        entries += [(f"board/{i}.tsv", None) for i in range(50)]
        with mock.patch.object(transport, "call_api", fake):
            self._publish(entries)
        self.assertEqual(len(calls), 5)
        tree_body = [b for _m, p, b in calls if p == "git/trees"][0]
        self.assertEqual(len(tree_body["tree"]), 100)
        deletes = [e for e in tree_body["tree"]
                   if "sha" in e and e["sha"] is None]
        self.assertEqual(len(deletes), 50)

    def test_ref_conflict_retries_once(self):
        calls, fake = self._fake_api([422, 200])
        with mock.patch.object(transport, "call_api", fake):
            self._publish(
                [("board-archive/9.tsv", "x"), ("board/9.tsv", None)])
        self.assertEqual(len(calls), 10)
    def _fake_api_tree(self, tree_entries, ref_statuses):
        calls = []

        def fake(method, repo, path, body=None):
            calls.append((method, path, body))
            if path.startswith("git/ref/heads/"):
                return 200, {"object": {"sha": "a" * 40}}
            if path.startswith("git/commits/"):
                return 200, {"tree": {"sha": "b" * 40}}
            if path.startswith("git/trees/"):
                return 200, {"tree": tree_entries}
            if path == "git/trees":
                return 201, {"sha": "c" * 40}
            if path == "git/commits":
                return 201, {"sha": "d" * 40}
            if path.startswith("git/refs/heads/"):
                return ref_statuses.pop(0), {}
            raise AssertionError(path)

        return calls, fake

    def test_expect_shas_match_six_rest(self):
        tree = [{"path": "board/9.tsv", "type": "blob", "sha": "s9"}]
        calls, fake = self._fake_api_tree(tree, [200])
        with mock.patch.object(transport, "call_api", fake):
            self._publish(
                [("board-archive/9.tsv", "x"), ("board/9.tsv", None)],
                expect_shas={"board/9.tsv": "s9"})
        self.assertEqual(len(calls), 6)  # 5 + 基树核对 1

    def test_expect_shas_mismatch_409_zero_write(self):
        # 快照后并发 rounds 更新已落（基树 sha 变）：409 且不建
        # tree/commit、不动 ref，stale 副本不覆盖。
        tree = [{"path": "board/9.tsv", "type": "blob", "sha": "s9new"}]
        calls, fake = self._fake_api_tree(tree, [200])
        with mock.patch.object(transport, "call_api", fake):
            with self.assertRaises(store.ConflictError) as cm:
                self._publish(
                    [("board-archive/9.tsv", "x"), ("board/9.tsv", None)],
                    expect_shas={"board/9.tsv": "s9"})
        self.assertEqual(cm.exception.status, 409)
        self.assertIn("board/9.tsv", cm.exception.detail)
        paths = [path for _m, path, _b in calls]
        self.assertNotIn("git/trees", paths)
        self.assertNotIn("git/commits", paths)
        self.assertFalse(any(p.startswith("git/refs/") for p in paths))

    def test_expect_shas_rechecked_after_ref_conflict(self):
        # 第一轮核对通过但 ref 撞并发；重试轮基树已变（并发更新
        # 落在两轮之间）须重新核对并 409，不带旧核对落盘。
        trees = [[{"path": "board/9.tsv", "type": "blob", "sha": "s9"}],
                 [{"path": "board/9.tsv", "type": "blob",
                   "sha": "s9new"}]]
        calls = []

        def fake(method, repo, path, body=None):
            calls.append(path)
            if path.startswith("git/ref/heads/"):
                return 200, {"object": {"sha": "a" * 40}}
            if path.startswith("git/commits/"):
                return 200, {"tree": {"sha": "b" * 40}}
            if path.startswith("git/trees/"):
                return 200, {"tree": trees.pop(0)}
            if path == "git/trees":
                return 201, {"sha": "c" * 40}
            if path == "git/commits":
                return 201, {"sha": "d" * 40}
            if path.startswith("git/refs/heads/"):
                return 422, {}
            raise AssertionError(path)

        with mock.patch.object(transport, "call_api", fake):
            with self.assertRaises(store.ConflictError) as cm:
                self._publish(
                    [("board-archive/9.tsv", "x"), ("board/9.tsv", None)],
                    expect_shas={"board/9.tsv": "s9"})
        self.assertEqual(cm.exception.status, 409)
        self.assertEqual(
            sum(1 for p in calls if p.startswith("git/trees/")), 2)

    def test_step_failure_no_blind_retry(self):
        calls = []

        def fake(method, repo, path, body=None):
            calls.append(path)
            return 403, {}

        with mock.patch.object(transport, "call_api", fake):
            with self.assertRaises(store.WriteError) as cm:
                self._publish([("board-archive/9.tsv", "x")])
        self.assertEqual(cm.exception.status, 403)
        self.assertEqual(len(calls), 1)


class RequestTimePoolBindingTest(unittest.TestCase):
    """ops#807：读数的池标签绑定在发请求时实际施加的凭据上。

    文员会话双凭据并行：请求在飞期间 ambient auth 被并发切换
    时，响应读数不得改归另一个池；graphql 读数不得标成 core。
    包络只作进程内观测，发射文档 readings 只许探针单读数。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "TEAM_REST_COUNT_FILE": os.path.join(self.tmp.name, "c.json"),
            "TEAM_AUTH": "env:GH_BOARD_TOKEN",
            "GH_BOARD_TOKEN": "dummy-board",
            "CLERK_GH_TOKEN": "dummy-clerk"})
        self.env.start()
        transport.set_thread_auth(None)
        transport._reset_counts_for_test()
        self.reset = int(time.time()) + 3600

    def tearDown(self):
        transport.set_thread_auth(None)
        self.env.stop()
        self.tmp.cleanup()
        transport._reset_counts_for_test()

    def _h(self, used, resource="core"):
        h = headers(used, 5000 - used, self.reset)
        h["x-ratelimit-resource"] = resource
        h["x-ratelimit-limit"] = "5000"
        return h

    def test_dual_credential_session_readings_stay_separated(self):
        test = self

        class FakeResp:
            def __init__(self, hdrs):
                self.status = 200
                self.headers = hdrs

            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class FakeOpener:
            def open(self, request, timeout=None):
                url = request.full_url
                if url.endswith("/issues/1"):
                    # 请求在飞期间 ambient 被并发切换成文员凭据：
                    # 本响应由写板凭据产生，标签不得随之改归。
                    os.environ["TEAM_AUTH"] = "env:CLERK_GH_TOKEN"
                    return FakeResp(test._h(55))
                if url.endswith("/graphql"):
                    return FakeResp(test._h(66, "graphql"))
                return FakeResp(test._h(351))

        with mock.patch("urllib.request.build_opener",
                        return_value=FakeOpener()):
            status, _h, _p = transport.request_raw(
                "GET", f"{API}/repos/o/r/issues/1")
            self.assertEqual(status, 200)
            os.environ["TEAM_AUTH"] = "env:GH_BOARD_TOKEN"
            old = transport.set_thread_auth("env:CLERK_GH_TOKEN")
            try:
                transport.request_raw(
                    "GET", f"{API}/repos/o/r/issues/2")
                transport.request_raw(
                    "POST", f"{API}/graphql",
                    {"query": "query { viewer { login } }"})
            finally:
                transport.set_thread_auth(old)
        snap = transport.snapshot_counts()
        by_key = {(r["pool"], r["resource"]): r["used"]
                  for r in snap["readings"]}
        self.assertEqual(by_key, {("actions-token", "core"): 55,
                                  ("clerk-pat", "core"): 351,
                                  ("clerk-pat", "graphql"): 66})
        self.assertTrue(any(k.startswith("actions-token|")
                            for k in snap["buckets"]))
        self.assertTrue(any(k.startswith("clerk-pat|")
                            for k in snap["buckets"]))
        # 发射文档不再整包带包络：包络混有两池与多 resource，
        # 文档 readings 只许探针单读数；本轮探针形态不合（假
        # opener 回的不是 /rate_limit 体）即发空并披露，不回退。
        import reconciler
        with tempfile.TemporaryDirectory() as root:
            doc = reconciler.emit_rest_counts(
                root, "schedule", "dry-run", self.reset, full_scan=False)
        self.assertEqual(doc["readings"], [])
        self.assertEqual(doc["readings_probe"], "missing")
        self.assertIsNone(doc["last_used"])
        self.assertIsNone(doc["last_reset"])


class SingleBucketDocTest(unittest.TestCase):
    """机器文档 readings 单桶契约：同一凭据的 core 响应头按
    端点族分两套重置时刻，包络整包入档必然双链；文档只许
    /rate_limit 直读的单条读数，探针失败发空、不回退包络。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "TEAM_REST_COUNT_FILE": os.path.join(self.tmp.name, "c.json"),
            "TEAM_AUTH": "env:GH_BOARD_TOKEN",
            "GH_BOARD_TOKEN": "dummy-board",
            "CLERK_GH_TOKEN": "dummy-clerk"})
        self.env.start()
        transport.set_thread_auth(None)
        transport._reset_counts_for_test()
        self.reset = int(time.time()) + 3600

    def tearDown(self):
        transport.set_thread_auth(None)
        self.env.stop()
        self.tmp.cleanup()
        transport._reset_counts_for_test()

    def _probe(self, used=321, source="clerk"):
        return {"pool": "clerk-pat", "resource": "core", "used": used,
                "remaining": 5000 - used, "reset": self.reset,
                "limit": 5000, "at": int(time.time()),
                "source": source, "channel": "rate_limit"}

    def test_probe_parses_rate_limit_core_only(self):
        payload = json.dumps({"resources": {
            "core": {"limit": 5000, "used": 42, "remaining": 4958,
                     "reset": self.reset},
            "graphql": {"limit": 5000, "used": 7, "remaining": 4993,
                        "reset": self.reset + 999}}}).encode()
        with mock.patch.object(
                transport, "request_raw",
                return_value=(200, {}, payload)) as req:
            r = transport.probe_core_reading(
                "clerk-pat", "clerk", auth="env:CLERK_GH_TOKEN",
                auth_label="clerk-pat")
        self.assertEqual(req.call_args[0][1], "/rate_limit")
        self.assertEqual((r["used"], r["reset"], r["channel"]),
                         (42, self.reset, "rate_limit"))
        with mock.patch.object(
                transport, "request_raw",
                return_value=(403, {}, b"{}")):
            self.assertIsNone(transport.probe_core_reading(
                "clerk-pat", "clerk"))
        with mock.patch.object(
                transport, "request_raw",
                return_value=(200, {}, b'{"resources": {}}')):
            self.assertIsNone(transport.probe_core_reading(
                "clerk-pat", "clerk"))

    def test_gate_rejects_mismatch_and_missing(self):
        ok, status = transport.single_doc_readings(
            self._probe(), "clerk-pat", "clerk")
        self.assertEqual((len(ok), status), (1, "ok"))
        for bad in (None, "x",
                    dict(self._probe(), pool="member"),
                    dict(self._probe(), resource="graphql"),
                    dict(self._probe(), source="worldbuild"),
                    dict(self._probe(), channel="envelope"),
                    dict(self._probe(), used=None)):
            got, status = transport.single_doc_readings(
                bad, "clerk-pat", "clerk")
            self.assertEqual(got, [])
            self.assertIn(status, ("missing", "rejected"))

    def test_clerk_doc_carries_probe_only_not_envelope(self):
        # 包络先混入两套重置链（同池同 resource、不同 reset）
        for used, reset in ((100, self.reset), (50, self.reset + 892)):
            transport.record_response(
                "GET", f"{API}/repos/o/r/issues",
                headers(used, 5000 - used, reset),
                auth_label="clerk-pat")
        probe = self._probe()
        with mock.patch.object(transport, "probe_core_reading",
                               return_value=probe):
            import reconciler
            with tempfile.TemporaryDirectory() as root:
                doc = reconciler.emit_rest_counts(
                    root, "schedule", "dry-run", self.reset,
                    full_scan=False)
        self.assertEqual(doc["readings"], [probe])
        self.assertEqual(doc["readings_probe"], "ok")
        self.assertEqual(doc["last_used"], probe["used"])
        self.assertEqual(doc["last_reset"], probe["reset"])
        self.assertEqual(doc["pool"], "clerk-pat")

    def test_clerk_doc_empty_when_probe_fails(self):
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues",
            headers(100, 4900, self.reset), auth_label="clerk-pat")
        with mock.patch.object(transport, "probe_core_reading",
                               return_value=None):
            import reconciler
            with tempfile.TemporaryDirectory() as root:
                doc = reconciler.emit_rest_counts(
                    root, "schedule", "dry-run", self.reset,
                    full_scan=False)
        self.assertEqual(doc["readings"], [])
        self.assertEqual(doc["readings_probe"], "missing")
        self.assertIsNone(doc["last_used"])

    def test_worldbuild_doc_carries_probe_only(self):
        mixed = [dict(self._probe(100, "worldbuild"),
                      reset=self.reset, channel="envelope"),
                 dict(self._probe(50, "worldbuild"),
                      reset=self.reset + 2710, channel="envelope")]
        probe = self._probe(321, "worldbuild")
        snap = {"rest_buckets": {
            "buckets": {}, "total": 0, "last_used": 999,
            "last_remaining": 1, "last_reset": self.reset + 2710,
            "readings": mixed, "doc_readings": [probe],
            "readings_probe": "ok"}}
        doc = inbox._rest_counts_doc(snap, self.reset)
        self.assertEqual(doc["readings"], [probe])
        self.assertEqual(doc["last_used"], 321)
        snap["rest_buckets"].pop("doc_readings")
        doc = inbox._rest_counts_doc(snap, self.reset)
        self.assertEqual(doc["readings"], [])
        self.assertIsNone(doc["last_used"])
        self.assertIsNone(doc["last_reset"])


class OrgConnLabelTest(unittest.TestCase):
    """组织共用连接（surrogate:custom.github-tssl）是它自己桶的
    独立标签 tssl-org：组织令牌有独立限额桶与重置时刻，哪个进程
    用它都记它自己的池——不许随进程主人落进 member/clerk-pat。
    判据是连接名（凭据标识），不按仓名特判。"""

    ORG = "surrogate:custom.github-tssl"
    ORG_URL = f"{API}/repos/TSSL-ISI/sword-world-2-5/pulls/3"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.count_file = os.path.join(self.tmp.name, "c.json")
        self.env = mock.patch.dict(os.environ, {
            "TEAM_REST_COUNT_FILE": self.count_file,
            "CLERK_GH_TOKEN": "dummy-clerk"})
        self.env.start()
        transport.set_thread_auth(None)
        transport._reset_counts_for_test()
        self.reset = int(time.time()) + 3600

    def tearDown(self):
        transport.set_thread_auth(None)
        self.env.stop()
        self.tmp.cleanup()
        transport._reset_counts_for_test()

    def _h(self, used):
        h = headers(used, 5000 - used, self.reset)
        h["x-ratelimit-resource"] = "core"
        h["x-ratelimit-limit"] = "5000"
        return h

    def test_label_follows_credential_not_process(self):
        # 显式 auth、线程 auth、环境三路都认连接名；同一组织凭据
        # 在文员进程与成员进程里标签一致。
        self.assertEqual(transport._auth_label(self.ORG), "tssl-org")
        with mock.patch.dict(os.environ,
                             {"TEAM_AUTH": "env:CLERK_GH_TOKEN"}):
            self.assertEqual(transport._auth_label(self.ORG),
                             "tssl-org")
            self.assertEqual(transport._auth_label(), "clerk-pat")
        with mock.patch.dict(os.environ,
                             {"TEAM_AUTH": "surrogate:custom.github"}):
            self.assertEqual(transport._auth_label(self.ORG),
                             "tssl-org")
            self.assertEqual(transport._auth_label(), "member")
        with mock.patch.dict(os.environ, {"TEAM_AUTH": self.ORG}):
            self.assertEqual(transport._auth_label(), "tssl-org")
        old = transport.set_thread_auth(self.ORG)
        try:
            self.assertEqual(transport._auth_label(), "tssl-org")
        finally:
            transport.set_thread_auth(old)

    def test_org_calls_counted_in_own_pool_under_clerk_process(self):
        with mock.patch.dict(os.environ,
                             {"TEAM_AUTH": "env:CLERK_GH_TOKEN"}):
            transport.record_response(
                "GET", self.ORG_URL, self._h(700),
                auth_raw=self.ORG)
            transport.record_response(
                "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/1",
                self._h(701))
        snap = transport.snapshot_counts()
        self.assertIn("tssl-org|GET pulls/{n}@sword-world-2-5",
                      snap["buckets"])
        self.assertIn("clerk-pat|GET issues/{n}@muse-ops",
                      snap["buckets"])
        by_key = {(r["pool"], r["resource"]): r["used"]
                  for r in snap["readings"]}
        self.assertEqual(by_key[("tssl-org", "core")], 700)
        self.assertEqual(by_key[("clerk-pat", "core")], 701)

    def test_org_calls_in_member_stamp_delta_not_member(self):
        with mock.patch.dict(os.environ,
                             {"TEAM_AUTH": "surrogate:custom.github"}):
            transport.record_response(
                "GET", self.ORG_URL, self._h(50),
                auth_raw=self.ORG)
            transport.record_response(
                "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/1",
                self._h(51))
        delta, _used, _rem, _snap = transport.peek_stamp_delta()
        self.assertEqual(
            delta.get("tssl-org|GET pulls/{n}@sword-world-2-5"), 1)
        self.assertEqual(
            delta.get("member|GET issues/{n}@muse-ops"), 1)
        # 分段同样带组织标签（段键嵌桶键），且组织调用不进成员
        # 本机累计 cum_member（rest_cum 差分补漏只认成员本人）。
        with open(self.count_file, encoding="utf-8") as f:
            d = json.load(f)
        self.assertTrue(any(
            k.endswith("|tssl-org|GET pulls/{n}@sword-world-2-5")
            for k in (d.get("seg_buckets") or {})), d.get("seg_buckets"))
        self.assertEqual(d.get("cum_member"), 1)


class StoreIssueApiAuthTest(unittest.TestCase):
    """ops#807：RestBackend 的 issue 侧切换走线程级，不改进程
    环境——进程环境切换会串改并发请求的凭据与读数标签。"""

    def test_issue_api_thread_switch_leaves_process_env(self):
        seen = {}

        def fake_call_api(method, repo, path, body=None):
            seen["label"] = transport._auth_label()
            seen["env"] = os.environ.get("TEAM_AUTH")
            return 200, {}

        with mock.patch.dict(os.environ, {
                "TEAM_AUTH": "env:GH_BOARD_TOKEN",
                "CLERK_GH_TOKEN": "dummy-clerk"}):
            transport.set_thread_auth(None)
            with mock.patch.object(transport, "call_api", fake_call_api):
                status, _ = store.RestBackend()._issue_api(
                    "GET", "o/r", "issues/1")
            self.assertEqual(status, 200)
            self.assertEqual(seen, {"label": "clerk-pat",
                                    "env": "env:GH_BOARD_TOKEN"})
            self.assertEqual(transport._auth_label(), "actions-token")


class PoolReadingsTest(unittest.TestCase):
    """ops#679：读数按凭据池/resource 分开，窗内包络单调。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "TEAM_REST_COUNT_FILE": os.path.join(self.tmp.name, "c.json")})
        self.env.start()
        os.environ.pop("TEAM_AUTH", None)
        transport._reset_counts_for_test()
        self.reset = int(time.time()) + 3600

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()
        transport._reset_counts_for_test()

    def _h(self, used, resource="core", reset=None):
        h = headers(used, 5000 - used, reset or self.reset)
        h["x-ratelimit-resource"] = resource
        h["x-ratelimit-limit"] = "5000"
        return h

    def test_readings_split_by_pool_and_resource(self):
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues/1", self._h(1000),
            auth_label="clerk-pat")
        transport.record_response(
            "PUT", f"{API}/repos/o/r/contents/x", self._h(55),
            auth_label="actions-token")
        transport.record_response(
            "GET", f"{API}/search/code", self._h(3, "search"),
            auth_label="clerk-pat")
        transport.record_response(
            "POST", f"{API}/graphql", self._h(200, "graphql"),
            auth_label="clerk-pat")
        snap = transport.snapshot_counts()
        by_key = {(r["pool"], r["resource"]): r["used"]
                  for r in snap["readings"]}
        self.assertEqual(by_key, {("clerk-pat", "core"): 1000,
                                  ("actions-token", "core"): 55,
                                  ("clerk-pat", "search"): 3,
                                  ("clerk-pat", "graphql"): 200})
        for r in snap["readings"]:
            self.assertEqual(r["reset"], self.reset)
            self.assertIn("at", r)
        # search/graphql 不覆盖 core 旧字段
        self.assertEqual(snap["last_used"], 55)  # 最近 core 响应

    def test_same_window_low_reading_suppressed(self):
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues/1", self._h(1433),
            auth_label="clerk-pat")
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues/2", self._h(727),
            auth_label="clerk-pat")
        snap = transport.snapshot_counts()
        (r,) = snap["readings"]
        self.assertEqual(r["used"], 1433)
        self.assertEqual(r["dropped_low"], 1)
        # reset 变新换窗，低读数正常入账
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues/3",
            self._h(170, reset=self.reset + 3600),
            auth_label="clerk-pat")
        (r,) = transport.snapshot_counts()["readings"]
        self.assertEqual(r["used"], 170)
        self.assertEqual(r["reset"], self.reset + 3600)

    def test_stamp_used_is_member_core_envelope(self):
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues/1", self._h(300),
            auth_label="member")
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues/2", self._h(4000),
            auth_label="clerk-pat")
        _delta, used, rem, snap = transport.peek_stamp_delta()
        self.assertEqual((used, rem), (300, 4700))
        self.assertEqual(snap["pool"], "member")
        self.assertEqual(snap["resource"], "core")
        self.assertIsNotNone(snap["reading_at"])

    def test_peek_no_bare_scalar_fallback(self):
        # 只有其它凭据池读数时 used/rem/reset 回 None，
        # 不回退无池别 last_* 裸标量冒充成员池读数
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues/1", self._h(4000),
            auth_label="clerk-pat")
        _delta, used, rem, snap = transport.peek_stamp_delta()
        self.assertIsNone(used)
        self.assertIsNone(rem)
        self.assertIsNone(snap["reset"])
        self.assertIsNone(snap["pool"])

if __name__ == "__main__":
    unittest.main()
