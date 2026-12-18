#!/usr/bin/env python3
"""传输层单点行为测试（by940528-sudo/muse-ops#609 R1）。

钉行为（EXP-0011）：四入口（connector_gh.request /
team_transport.call_api / patrol.rate_limit_core /
ghclient.batch_commit 缺省通道）全部经 team_transport.request_raw
一处实现，账本增量与实际请求数逐次一致（恰一次入账、不漏不重）；
HTTP 错误返回并入账、网络层失败抛/回 0 且不入账；旧别名
ghclient.call_api/call_root 与裸 REST CLI 形态已删。
用法：python3 clerk/tests/transport_single_test.py [-v]"""
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import connector_gh  # noqa: E402
import ghclient  # noqa: E402
import patrol  # noqa: E402
import team_transport as transport  # noqa: E402

RESET = 9999999999


def headers(used=7, rem=4993):
    return {"x-ratelimit-used": str(used),
            "x-ratelimit-remaining": str(rem),
            "x-ratelimit-reset": str(RESET)}


class FakeResp:
    def __init__(self, status=200, body=b'{"ok": true}', hdrs=None):
        self.status = status
        self.headers = hdrs if hdrs is not None else headers()
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.opens = []

    def open(self, request, timeout=None):
        self.opens.append((request.get_method(), request.full_url))
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class TransportSingleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "TEAM_REST_COUNT_FILE": os.path.join(self.tmp.name, "c.json"),
            "TEAM_AUTH": "env:CLERK_GH_TOKEN",
            "CLERK_GH_TOKEN": "dummy"})
        self.env.start()
        transport._reset_counts_for_test()
        self.auth_specs = []
        self.auth = mock.patch.object(
            transport, "_apply_auth",
            lambda req, raw=None: self.auth_specs.append(raw))
        self.auth.start()
        self.read = mock.patch.object(transport, "_read_body",
                                      lambda resp: resp.read())
        self.read.start()

    def tearDown(self):
        self.read.stop()
        self.auth.stop()
        self.env.stop()
        self.tmp.cleanup()
        transport._reset_counts_for_test()

    def run_with(self, outcomes, fn):
        opener = FakeOpener(outcomes)
        with mock.patch.object(transport, "_opener",
                               return_value=opener):
            result = fn()
        return result, opener

    def test_all_entries_one_ledger_increment_per_call(self):
        rate = json.dumps({"resources": {"core": {
            "used": 10, "remaining": 4990, "reset": RESET}}}).encode()
        outcomes = [FakeResp(), FakeResp(), FakeResp(body=rate)]

        def go():
            s1, _h, _p = connector_gh.request(
                "GET", "/repos/by940528-sudo/muse-ops/issues/609")
            s2, _d = transport.call_api(
                "GET", "by940528-sudo/muse-pings", "issues/1")
            core = patrol.rate_limit_core(
                env={"CLERK_GH_TOKEN": "dummy"})
            return s1, s2, core

        (s1, s2, core), opener = self.run_with(outcomes, go)
        self.assertEqual((s1, s2), (200, 200))
        self.assertEqual(core, {"used": 10, "remaining": 4990,
                                "reset": RESET})
        self.assertEqual(len(opener.opens), 3)
        delta, _u, _r, _snap = transport.peek_stamp_delta()
        # 增量合计 == 实际请求数；连接器 member、patrol clerk-pat
        # 分账不串（凭据明示，不靠 TEAM_AUTH 环境猜）。
        self.assertEqual(sum(delta.values()), len(opener.opens))
        self.assertEqual(delta.get(
            "member|GET issues/{n}@muse-ops"), 1)
        self.assertEqual(delta.get(
            "clerk-pat|GET rate_limit@-"), 1)
        # 凭据通道单点且明示：连接器 surrogate、patrol bearer
        self.assertEqual(self.auth_specs[0], "surrogate:custom.github")
        self.assertEqual(self.auth_specs[2], "bearer:dummy")

    def test_http_error_returned_and_counted_once(self):
        err = urllib.error.HTTPError(
            "https://api.github.com/repos/a/b/issues/1", 404,
            "not found", headers(), None)
        err.read = lambda: b'{"message": "nope"}'
        (status, _h, payload), opener = self.run_with(
            [err], lambda: transport.request_raw(
                "GET", "/repos/a/b/issues/1"))
        self.assertEqual(status, 404)
        self.assertIn(b"nope", payload)
        delta, _u, _r, _s = transport.peek_stamp_delta()
        self.assertEqual(sum(delta.values()), 1)
        self.assertEqual(len(opener.opens), 1)

    def test_network_failure_not_counted(self):
        # 连接器形态：抛 URLError、不入账
        with self.assertRaises(urllib.error.URLError):
            self.run_with([urllib.error.URLError("down")],
                          lambda: connector_gh.request(
                              "GET", "/rate_limit"))
        # team 形态：读重试耗尽回 (0, 说明)、不入账
        (status, _msg), opener = self.run_with(
            [urllib.error.URLError("down")] * 3,
            lambda: transport.call_root("GET", "rate_limit"))
        self.assertEqual(status, 0)
        self.assertEqual(len(opener.opens), 3)
        delta, _u, _r, _s = transport.peek_stamp_delta()
        self.assertEqual(delta, {})

    def test_ledger_lands_in_team_clone_when_pointing_elsewhere(self):
        # 首审必改 3：TEAM_CLONE 指向异克隆（与 team_transport.py
        # 所在克隆不同）且未钉 TEAM_REST_COUNT_FILE 时，传输层
        # 入账（patrol 路径不钉环境）落 TEAM_CLONE 旁账本，
        # _count_file 与 ledger_file 同一解析不分叉。
        clone = os.path.join(self.tmp.name, "other-clone")
        os.makedirs(clone)
        rate = json.dumps({"resources": {"core": {
            "used": 10, "remaining": 4990, "reset": RESET}}}).encode()
        with mock.patch.dict(os.environ, {"TEAM_CLONE": clone}):
            os.environ.pop("TEAM_REST_COUNT_FILE", None)
            self.assertEqual(transport.ledger_file(),
                             os.path.join(clone, ".rest-counts.json"))
            self.assertEqual(transport._count_file(),
                             transport.ledger_file())
            core, _opener = self.run_with(
                [FakeResp(body=rate)],
                lambda: patrol.rate_limit_core(
                    env={"CLERK_GH_TOKEN": "dummy"}))
            self.assertEqual(core["used"], 10)
            delta, _u, _r, _s = transport.peek_stamp_delta()
            self.assertEqual(delta.get(
                "clerk-pat|GET rate_limit@-"), 1)
        with open(os.path.join(clone, ".rest-counts.json"),
                  encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["buckets"].get(
            "clerk-pat|GET rate_limit@-"), 1)

    def test_download_str_payload_encoded_to_bytes(self):
        # 首审建议：download 与 request_raw 同口径 bytes 兜底。
        with mock.patch.object(transport.urllib.request, "urlopen",
                               return_value=FakeResp(body=b"zip")):
            with mock.patch.object(transport, "_read_body",
                                   lambda resp: "zip-text"):
                self.assertEqual(
                    transport.download("https://example.invalid/x"),
                    b"zip-text")

    def test_ci_poll_request_error_narrowing(self):
        # 首审必改 4：poll _request 只把网络层异常标 ApiError(0)，
        # 配置/编程错误原样漏出；未跟随 3xx 判失败（>=300）。
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "cross_repo_ci_poll",
            os.path.join(ROOT, ".github", "scripts",
                         "cross-repo-ci-poll.py"))
        poll = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(poll)
        with mock.patch.object(
                transport, "request_raw",
                side_effect=RuntimeError("token empty")):
            with self.assertRaises(RuntimeError):
                poll._request("GET", "/repos/a/b")
        with mock.patch.object(
                transport, "request_raw",
                side_effect=urllib.error.URLError("down")):
            with self.assertRaises(poll.ApiError) as cm:
                poll._request("GET", "/repos/a/b")
            self.assertEqual(cm.exception.status, 0)
        with mock.patch.object(
                transport, "request_raw",
                return_value=(302, {}, b"redirect")):
            with self.assertRaises(poll.ApiError) as cm:
                poll._request("GET", "/repos/a/b")
            self.assertEqual(cm.exception.status, 302)
        with mock.patch.object(
                transport, "request_raw",
                return_value=(200, {}, b"ok")):
            self.assertEqual(poll._request("GET", "/repos/a/b"), b"ok")

    def test_old_aliases_deleted(self):
        self.assertFalse(hasattr(ghclient, "call_api"))
        self.assertFalse(hasattr(ghclient, "call_root"))
        self.assertFalse(hasattr(connector_gh, "_apply_auth"))
        self.assertFalse(hasattr(connector_gh, "_ledger_path"))
        # 裸 REST CLI 形态已删：用法错误零请求
        self.assertEqual(
            ghclient.main(["ghclient.py", "GET", "a/b", "issues/1"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
