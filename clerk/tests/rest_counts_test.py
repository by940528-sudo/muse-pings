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


class GmLedgerTest(unittest.TestCase):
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

    def _rec(self, method, path, status=200, label=None):
        transport.record_response(
            method, f"{API}{path}", headers(100, 4900, self.reset),
            auth_label=label, status=status)

    def test_gm_aggregation_and_exclusions(self):
        self._rec("GET", "/repos/by940528-sudo/muse-ops/issues/437")
        self._rec("GET", "/repos/by940528-sudo/muse-ops/issues/438/comments")
        self._rec("POST", "/repos/by940528-sudo/muse-ops/issues/437/comments")
        self._rec("GET", "/rate_limit")
        self._rec("GET", "/search/code?q=x")
        self._rec("GET", "/repos/by940528-sudo/muse-ops/issues/437",
                  status=304)
        snap = transport.gm_snapshot()
        self.assertEqual(snap["segments"], {
            f"{self.reset}|member|issues_pulls_read": 2,
            f"{self.reset}|member|issues_pulls_write": 1})
        self.assertEqual(snap["cum"], 3)
        self.assertEqual(snap["quarantine"], 0)

    def test_no_response_quarantine_and_labels(self):
        self._rec("GET", "/repos/by940528-sudo/muse-ops/issues/1",
                  status=None)
        self._rec("GET", "/repos/by940528-sudo/muse-ops/issues/1",
                  label="actions-token")
        self._rec("GET", "/repos/by940528-sudo/muse-ops/issues/1",
                  label="clerk-pat")
        snap = transport.gm_snapshot()
        self.assertEqual(snap["quarantine"], 1)
        self.assertEqual(snap["cum"], 0)
        self.assertIn(f"{self.reset}|actions-token|issues_pulls_read",
                      snap["segments"])

    def test_peek_commit_two_phase(self):
        self._rec("GET", "/repos/by940528-sudo/muse-ops/issues/437")
        segs, cum, snap = transport.peek_gm_delta()
        self.assertEqual(cum, 1)
        self.assertEqual(segs, [{"reset": self.reset, "counts": {
            "member|issues_pulls_read": 1}}])
        self.assertEqual(transport.peek_gm_delta()[0], segs)
        transport.commit_gm_delta(snap)
        self.assertEqual(transport.peek_gm_delta()[0], [])
        self._rec("GET", "/repos/by940528-sudo/muse-ops/issues/437")
        self.assertEqual(transport.peek_gm_delta()[1], 2)

    def test_old_ledger_not_read(self):
        with open(self.count_file, "w") as f:
            json.dump({"buckets": {"member|GET issues/{n}@x": 9},
                       "cum_member": 9}, f)
        snap = transport.gm_snapshot()
        self.assertEqual(snap["segments"], {})
        self.assertEqual(snap["cum"], 0)

    def test_counting_never_raises(self):
        transport.record_response("GET", "not a url", None)
        transport.record_response(None, None, None)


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
            transport.gm_snapshot()
            _, _, snap = transport.peek_gm_delta()
            transport.commit_gm_delta(snap)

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
        snap = transport.gm_snapshot()
        self.assertEqual(snap["segments"], {
            "9999999999|member|issues_pulls_read": 1})
        self.assertEqual(snap["cum"], 1)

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
        self.assertEqual(transport.gm_snapshot()["segments"], {})

        class NetOpener:
            def open(self, request, timeout=None):
                raise urllib.error.URLError("down")

        with mock.patch("urllib.request.build_opener",
                        return_value=NetOpener()):
            status, _ = transport.call_root("GET", "rate_limit")
        self.assertEqual(status, 0)
        self.assertEqual(transport.gm_snapshot()["segments"], {})


class StampFormatTest(unittest.TestCase):
    def test_gm_roundtrip(self):
        segs = [{"reset": 1797183600, "counts": {
            "member|repo_read": 3, "tssl-org|other_read": 1}}]
        text = teamlib.format_gm_segments(segs)
        self.assertEqual(
            text, "core@1797183600:member|repo_read=3,"
                  "tssl-org|other_read=1")
        self.assertEqual(teamlib.parse_gm_segments(text), segs)
        self.assertEqual(teamlib.format_gm_segments([]), "")

    def test_old_stamp_tolerated(self):
        old = ("1797180000\nused_pct: 3\nquota_rem: 4000\n"
               "rest_delta: GET issues/{n}@muse-ops=2\n"
               "rest_cum: 4567\nrest_segments: core@1:member|x=1\n")
        st = teamlib.parse_stamp(old)
        self.assertIsNotNone(st)
        self.assertEqual(st["quota_rem"], 4000)
        self.assertIsNone(st["gm_cum"])

    def test_new_stamp_lines_parse(self):
        lines = teamlib.gm_stamp_lines(
            [{"reset": 1797183600,
              "counts": {"member|repo_read": 2}}], gm_cum=4567)
        text = "1797180000\nused_pct: 3\n" + "\n".join(lines) + "\n"
        st = teamlib.parse_stamp(text)
        self.assertEqual(st["gm_cum"], 4567)
        self.assertEqual(st["gm_segments"], [
            {"reset": 1797183600, "counts": {"member|repo_read": 2}}])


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
        snap = transport.gm_snapshot()
        self.assertEqual(snap["segments"], {
            f"{self.reset}|actions-token|issues_pulls_read": 1,
            f"{self.reset}|clerk-pat|issues_pulls_read": 1})
        import reconciler
        with tempfile.TemporaryDirectory() as root:
            doc = reconciler.emit_gm(
                root, "schedule", "dry-run", self.reset, full_scan=False)
        self.assertEqual(doc["gm"]["actor"], "clerk")
        self.assertEqual(doc["gm"]["cum"], 1)
        # ops#866 裁定 B：本地账本仍计 actions-token（上文
        # snap 断言），发射文档 segments/ledger_segments
        # 只含已登记标签，未登记桶停发。
        self.assertEqual(doc["gm"]["segments"], {
            f"{self.reset}|clerk-pat|issues_pulls_read": 1})
        self.assertEqual(doc["gm"]["ledger_segments"], {
            f"{self.reset}|clerk-pat|issues_pulls_read": 1})
        self.assertNotIn("buckets", doc)
        # ops#895 未归因定位面：全标签账本段与每计数器 used
        # 跨度随 doc 发射（segments 发射口径不变）。本例
        # actions 段 used=55、clerk 段 used=351，各跨度 1，
        # 与段合计相等即 job 内无未入账增量；生产跨度大于
        # 段合计的差额即同令牌未入账量。
        self.assertEqual(doc["gm"]["ledger_segments_all"], {
            f"{self.reset}|actions-token|issues_pulls_read": 1,
            f"{self.reset}|clerk-pat|issues_pulls_read": 1})
        self.assertEqual(doc["gm"]["ledger_used_range"], {
            f"{self.reset}|actions-token": [55, 55],
            f"{self.reset}|clerk-pat": [351, 351]})


class SingleBucketDocTest(unittest.TestCase):
    """机器文档 readings 双计数器契约：同一凭据的
    core 响应头按端点族分两套重置时刻，两计数器各一条直读
    读数入档（/rate_limit 一条、issues 探针一条），探针失败
    发空、不回退包络。"""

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
        self.probe_b = mock.patch.object(
            transport, "probe_counter_b_reading", return_value=None)
        self.probe_b.start()

    def tearDown(self):
        self.probe_b.stop()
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

    def test_clerk_doc_gm_schema_and_reading(self):
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues",
            headers(100, 4900, self.reset), auth_label="clerk-pat",
            status=200)
        probe = self._probe()
        with mock.patch.object(transport, "probe_core_reading",
                               return_value=probe):
            import reconciler
            with tempfile.TemporaryDirectory() as root:
                doc = reconciler.emit_gm(
                    root, "schedule", "dry-run", self.reset,
                    full_scan=False)
        self.assertEqual(doc["clerk_reading"], probe)
        self.assertEqual(doc["gm"]["segments"], {
            f"{self.reset}|clerk-pat|issues_pulls_read": 1})
        self.assertEqual(doc["gm"]["cum"], 1)
        for old in ("buckets", "total", "readings", "last_used"):
            self.assertNotIn(old, doc)

    def test_emit_gm_cumulative_across_fresh_ledgers(self):
        # Actions 每轮 fresh checkout、账本不跨轮：发射须以
        # restore 的上一份 gm 段为基数累加，第二轮计数小于
        # 首轮也不丢。旧 schema 首轮
        # 基数 0；同一账本重发不重复累加。
        import reconciler
        key = f"{self.reset}|clerk-pat|issues_pulls_read"
        other = f"{self.reset}|actions-token|issues_pulls_read"

        def rec(label):
            transport.record_response(
                "GET", f"{API}/repos/o/r/issues",
                headers(100, 4900, self.reset), auth_label=label,
                status=200)

        def fresh_ledger():
            count_file = os.environ["TEAM_REST_COUNT_FILE"]
            if os.path.exists(count_file):
                os.remove(count_file)
            transport._reset_counts_for_test()

        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "metrics"))
            path = os.path.join(root, "metrics", "rest-clerk.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"generated_at": 1000,
                           "buckets": {"clerk-pat|GET x": 9},
                           "total": 9}, f)
            with mock.patch.object(
                    transport, "probe_core_reading",
                    return_value=None):
                rec("clerk-pat"); rec("clerk-pat")
                rec("actions-token")
                doc = reconciler.emit_gm(
                    root, "schedule", "dry-run", 2000,
                    full_scan=False)
                # ops#866 裁定 B：未登记桶停发，segments 与
                # ledger_segments 均无 actions-token 键。
                self.assertEqual(doc["gm"]["segments"], {key: 2})
                self.assertEqual(doc["gm"]["ledger_segments"],
                                 {key: 2})
                self.assertEqual(doc["gm"]["cum"], 2)
                for now, want in ((3000, 3), (4000, 4)):
                    with open(path, "w", encoding="utf-8") as f:
                        json.dump(doc, f)
                    fresh_ledger()
                    rec("clerk-pat")
                    doc = reconciler.emit_gm(
                        root, "schedule", "dry-run", now,
                        full_scan=False)
                    self.assertEqual(doc["gm"]["segments"][key],
                                     want)
                    self.assertNotIn(other, doc["gm"]["segments"])
                    self.assertNotIn(
                        other, doc["gm"]["ledger_segments"])
                    self.assertEqual(doc["gm"]["cum"], want)
                # 同一账本再记一笔重发：基数扣回账本量，不翻倍。
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(doc, f)
                rec("clerk-pat")
                doc = reconciler.emit_gm(
                    root, "schedule", "dry-run", 5000,
                    full_scan=False)
                self.assertEqual(doc["gm"]["segments"][key], 5)
                self.assertEqual(doc["gm"]["cum"], 5)

    def test_emit_gm_stops_unregistered_segments(self):
        # ops#866 裁定 B 验收钉：含 actions-token 的账本与
        # 残留未登记键的旧文档，发射后 segments/
        # ledger_segments 无该标签、clerk-pat 累计精确、
        # 二次发射（同账本重发 + fresh 账本）不复活不双计；
        # 本地账本计数保留；新文档经摄入 quarantined=0、
        # 无 unregistered errors（隔离逻辑本身由
        # gitmonitor/test_ingest 继续钉住）。
        import reconciler
        from gitmonitor.collector import Store
        from gitmonitor.ingest import ingest_clerk_doc
        key = f"{self.reset}|clerk-pat|issues_pulls_read"
        other = f"{self.reset}|actions-token|issues_pulls_read"

        def rec(label):
            transport.record_response(
                "GET", f"{API}/repos/o/r/issues",
                headers(100, 4900, self.reset), auth_label=label,
                status=200)

        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "metrics"))
            path = os.path.join(root, "metrics", "rest-clerk.json")
            with mock.patch.object(
                    transport, "probe_core_reading",
                    return_value=None):
                # 同一账本已记 clerk 3 / actions 4，旧文档
                # 累计 clerk 5（账本量 2）/ actions 7（账本量 3）：
                # 基数 clerk 5-2=3，发射累计 3+3=6，未登记键
                # 不得随 restore 复活。
                for _ in range(3):
                    rec("clerk-pat")
                for _ in range(4):
                    rec("actions-token")
                ledger_id = transport.gm_snapshot()["ledger_id"]
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"generated_at": 1000, "gm": {
                        "actor": "clerk", "cum": 5,
                        "segments": {key: 5, other: 7},
                        "ledger_segments": {key: 2, other: 3},
                        "ledger_id": ledger_id,
                        "interval_start": 900}}, f)
                doc = reconciler.emit_gm(
                    root, "schedule", "dry-run", 2000,
                    full_scan=False)
                self.assertEqual(doc["gm"]["segments"], {key: 6})
                self.assertEqual(doc["gm"]["ledger_segments"],
                                 {key: 3})
                self.assertEqual(doc["gm"]["cum"], 6)
                # 本地账本审计切分保留：快照仍有 actions-token。
                self.assertEqual(
                    transport.gm_snapshot()["segments"][other], 4)
                # 同账本再记 clerk 1 重发：累计 7，不双计。
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(doc, f)
                rec("clerk-pat"); rec("actions-token")
                doc = reconciler.emit_gm(
                    root, "schedule", "dry-run", 3000,
                    full_scan=False)
                self.assertEqual(doc["gm"]["segments"], {key: 7})
                self.assertEqual(doc["gm"]["cum"], 7)
                # fresh 账本（Actions 新一轮）：累计 8，
                # 未登记键仍不复活。
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(doc, f)
                count_file = os.environ["TEAM_REST_COUNT_FILE"]
                if os.path.exists(count_file):
                    os.remove(count_file)
                transport._reset_counts_for_test()
                rec("clerk-pat"); rec("actions-token")
                doc = reconciler.emit_gm(
                    root, "schedule", "dry-run", 4000,
                    full_scan=False)
                self.assertEqual(doc["gm"]["segments"], {key: 8})
                self.assertEqual(doc["gm"]["ledger_segments"],
                                 {key: 1})
                self.assertEqual(doc["gm"]["cum"], 8)
            # 新文档经摄入：零隔离、零 unregistered errors。
            with tempfile.TemporaryDirectory() as data_dir:
                state = {"member_cum": {}, "clerk_segments": {},
                         "clerk_reading_at": 0}
                result, _reading = ingest_clerk_doc(
                    Store(data_dir), state, doc)
                self.assertEqual(result["quarantined"], 0)
                self.assertEqual(result["errors"], [])
                self.assertEqual(result["stamps"], 8)

    def test_emit_gm_three_process_actors_same_ledger(self):
        # ops#872：clerk/patrol/world 共用同一账本文件、靠
        # TEAM_GM_ACTOR 分段；文员步内先发射、巡查/发布后
        # workflow 末尾同账本再发射，累计含三进程且不翻倍。
        import reconciler

        def rec(actor, n):
            with mock.patch.dict(os.environ,
                                 {"TEAM_GM_ACTOR": actor}):
                for _ in range(n):
                    transport.record_response(
                        "GET", f"{API}/repos/o/r/issues",
                        headers(100, 4900, self.reset),
                        auth_label="clerk-pat", status=200)

        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "metrics"))
            path = os.path.join(root, "metrics", "rest-clerk.json")
            with mock.patch.object(
                    transport, "probe_core_reading",
                    return_value=None):
                rec("clerk", 2)
                doc = reconciler.emit_gm(
                    root, "schedule", "dry-run", 2000,
                    full_scan=False)
                self.assertEqual(doc["gm"]["cum"], 2)
                self.assertEqual(doc["gm"]["actors"], ["clerk"])
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(doc, f)
                rec("patrol", 3)
                rec("world", 4)
                doc = reconciler.emit_gm(
                    root, "gm-flush", "dry-run", 3000,
                    full_scan=False)
            seg = doc["gm"]["segments"]
            self.assertEqual(
                seg[f"{self.reset}|clerk-pat|clerk|"
                    "issues_pulls_read"], 2)
            self.assertEqual(
                seg[f"{self.reset}|clerk-pat|patrol|"
                    "issues_pulls_read"], 3)
            self.assertEqual(
                seg[f"{self.reset}|clerk-pat|world|"
                    "issues_pulls_read"], 4)
            self.assertEqual(doc["gm"]["cum"], 9)
            self.assertEqual(doc["gm"]["actors"],
                             ["clerk", "patrol", "world"])

    def test_emit_gm_zero_spend_leg_present_not_counted(self):
        # by940528-sudo/muse-ops#872 条件1 裁定 B：patrol
        # 零可计数花费也须显式 present（legs_present 登记
        # 时刻 + actors 并入），且不产生计数段、不改 cum
        # （总量/未归因口径不变）；正计数腿不翻倍、重复
        # 发射幂等、present 跨发射携带。
        import reconciler

        def rec(actor, n):
            with mock.patch.dict(os.environ,
                                 {"TEAM_GM_ACTOR": actor}):
                for _ in range(n):
                    transport.record_response(
                        "GET", f"{API}/repos/o/r/issues",
                        headers(100, 4900, self.reset),
                        auth_label="clerk-pat", status=200)

        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "metrics"))
            path = os.path.join(root, "metrics", "rest-clerk.json")
            with mock.patch.object(
                    transport, "probe_core_reading",
                    return_value=None):
                rec("clerk", 2)
                rec("world", 4)
                # patrol 腿真跑但零花费：只登记 present。
                with mock.patch.dict(
                        os.environ, {"TEAM_GM_ACTOR": "patrol"}):
                    legs = transport.register_gm_leg(now=2500)
                    # 重复登记幂等、保留首次时刻。
                    legs = transport.register_gm_leg(now=2600)
                self.assertEqual(legs, {"patrol": 2500})
                doc = reconciler.emit_gm(
                    root, "gm-flush", "dry-run", 3000,
                    full_scan=False)
                self.assertEqual(doc["gm"]["legs_present"],
                                 {"patrol": 2500})
                self.assertEqual(doc["gm"]["actors"],
                                 ["clerk", "patrol", "world"])
                # 零标记不凑数：无 patrol 段、cum 只含正计数。
                self.assertFalse(any(
                    "|patrol|" in k
                    for k in doc["gm"]["segments"]))
                self.assertEqual(doc["gm"]["cum"], 6)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(doc, f)
                # 同账本重发：正计数不翻倍、present 不丢。
                doc = reconciler.emit_gm(
                    root, "gm-flush", "dry-run", 4000,
                    full_scan=False)
                self.assertEqual(doc["gm"]["cum"], 6)
                self.assertEqual(doc["gm"]["legs_present"],
                                 {"patrol": 2500})
                self.assertIn("patrol", doc["gm"]["actors"])
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(doc, f)
                # 下一 job 新账本 patrol 真花费：段入账且只计
                # 一次（累计基数不重加旧账本量），present
                # 时刻跨账本刷新取较新者。
                os.remove(os.environ["TEAM_REST_COUNT_FILE"])
                rec("patrol", 3)
                with mock.patch.dict(
                        os.environ, {"TEAM_GM_ACTOR": "patrol"}):
                    transport.register_gm_leg(now=4500)
                doc = reconciler.emit_gm(
                    root, "gm-flush", "dry-run", 5000,
                    full_scan=False)
            self.assertEqual(
                doc["gm"]["segments"][
                    f"{self.reset}|clerk-pat|patrol|"
                    "issues_pulls_read"], 3)
            self.assertEqual(doc["gm"]["cum"], 9)
            self.assertEqual(doc["gm"]["legs_present"],
                             {"patrol": 4500})
            self.assertEqual(doc["gm"]["actors"],
                             ["clerk", "patrol", "world"])

    def test_register_gm_leg_noop_without_actor(self):
        # 未置 TEAM_GM_ACTOR（成员本机）不登记、不建计数。
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TEAM_GM_ACTOR", None)
            self.assertEqual(transport.register_gm_leg(), {})
        snap = transport.gm_snapshot()
        self.assertEqual(snap["legs_present"], {})
        self.assertEqual(snap["segments"], {})
        self.assertEqual(snap["cum"], 0)

    def test_clerk_doc_reading_none_when_probe_fails(self):
        transport.record_response(
            "GET", f"{API}/repos/o/r/issues",
            headers(100, 4900, self.reset), auth_label="clerk-pat",
            status=200)
        with mock.patch.object(transport, "probe_core_reading",
                               return_value=None):
            import reconciler
            with tempfile.TemporaryDirectory() as root:
                doc = reconciler.emit_gm(
                    root, "push", "dry-run", self.reset,
                    full_scan=False)
        self.assertIsNone(doc["clerk_reading"])
        self.assertEqual(doc["gm"]["cum"], 1)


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
                auth_raw=self.ORG, status=200)
            transport.record_response(
                "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/1",
                self._h(701), status=200)
        snap = transport.gm_snapshot()
        self.assertIn(f"{self.reset}|tssl-org|issues_pulls_read",
                      snap["segments"])
        self.assertIn(f"{self.reset}|clerk-pat|issues_pulls_read",
                      snap["segments"])

    def test_org_calls_in_member_stamp_delta_not_member(self):
        with mock.patch.dict(os.environ,
                             {"TEAM_AUTH": "surrogate:custom.github"}):
            transport.record_response(
                "GET", self.ORG_URL, self._h(50),
                auth_raw=self.ORG, status=200)
            transport.record_response(
                "GET", f"{API}/repos/by940528-sudo/muse-ops/issues/1",
                self._h(51), status=200)
        segs, cum, _snap = transport.peek_gm_delta()
        self.assertEqual(segs, [{"reset": self.reset, "counts": {
            "member|issues_pulls_read": 1,
            "tssl-org|issues_pulls_read": 1}}])
        self.assertEqual(cum, 2)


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



if __name__ == "__main__":
    unittest.main()
