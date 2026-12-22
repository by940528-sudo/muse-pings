#!/usr/bin/env python3
"""传输层单点行为测试（by940528-sudo/muse-ops#609 R1）。

钉行为（EXP-0011）：四入口（connector_gh.request /
transport.call_api / patrol.rate_limit_core /
gh.batch_commit 缺省通道）全部经 transport.request_raw
一处实现，账本增量与实际请求数逐次一致（恰一次入账、不漏不重）；
HTTP 错误返回并入账、网络层失败抛/回 0 且不入账；旧别名
gh.call_api/call_root 与裸 REST CLI 形态已删。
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
import gh  # noqa: E402
import patrol  # noqa: E402
from gh import transport  # noqa: E402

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
        segs, cum, _snap = transport.peek_gm_delta()
        counts = segs[0]["counts"] if segs else {}
        self.assertEqual(sum(counts.values()), len(opener.opens) - 1)
        self.assertEqual(counts.get("member|issues_pulls_read"), 1)
        self.assertEqual(cum, 1)  # gm_cum 只计 members 标签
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
        segs, _cum, _s = transport.peek_gm_delta()
        self.assertEqual(sum(segs[0]["counts"].values()), 1)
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
        segs, _cum, _s = transport.peek_gm_delta()
        self.assertEqual(segs, [])

    def test_ledger_lands_in_team_clone_when_pointing_elsewhere(self):
        # 首审必改 3：TEAM_CLONE 指向异克隆（与 transport.py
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
                             os.path.join(clone, ".gm-ledger.json"))
            self.assertEqual(transport._count_file(),
                             transport.ledger_file())
            core, _opener = self.run_with(
                [FakeResp(body=rate)],
                lambda: patrol.rate_limit_core(
                    env={"CLERK_GH_TOKEN": "dummy"}))
            self.assertEqual(core["used"], 10)
            segs, _cum, _s = transport.peek_gm_delta()
            self.assertEqual(segs, [])  # /rate_limit 排除
            transport.record_response(
                "GET", "https://api.github.com/repos/o/r/issues/1",
                headers(), auth_label="clerk-pat", status=200)
        with open(os.path.join(clone, ".gm-ledger.json"),
                  encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["version"], 2)
        self.assertEqual(list(saved["gm"].values()), [1])

    def test_download_str_payload_encoded_to_bytes(self):
        # 首审建议：download 与 request_raw 同口径 bytes 兜底。
        with mock.patch.object(transport.urllib.request, "urlopen",
                               return_value=FakeResp(body=b"zip")):
            with mock.patch.object(transport, "_read_body",
                                   lambda resp: "zip-text"):
                self.assertEqual(
                    transport.download("https://example.invalid/x"),
                    b"zip-text")

    def test_counter_b_probe_header_case_insensitive(self):
        # ops#895 板行 8452：生产头名为 X-RateLimit-*（bai3
        # 实测），request_raw 返回普通 dict 后小写精确键查不到，
        # probe 恒 None、clerk_reading_b 恒 null。大小写任意
        # 形态都须读到，缺头仍回 None。
        forms = [
            {"X-RateLimit-Used": "321", "X-RateLimit-Remaining": "4679",
             "X-RateLimit-Reset": str(RESET), "X-RateLimit-Limit": "5000"},
            {"x-ratelimit-used": "321", "x-ratelimit-remaining": "4679",
             "x-ratelimit-reset": str(RESET), "x-ratelimit-limit": "5000"},
            {"X-RATELIMIT-USED": "321", "x-RateLimit-Remaining": "4679",
             "X-ratelimit-RESET": str(RESET), "x-ratelimit-LIMIT": "5000"},
        ]
        for hdrs in forms:
            with mock.patch.object(
                    transport, "request_raw",
                    return_value=(200, hdrs, b"[]")):
                r = transport.probe_counter_b_reading(
                    "clerk-pat", "clerk")
            self.assertIsNotNone(r, hdrs)
            self.assertEqual(
                (r["used"], r["remaining"], r["reset"], r["limit"],
                 r["channel"]),
                (321, 4679, RESET, 5000, "counter_b"))
        for hdrs in ({}, {"X-RateLimit-Used": "321"}, None):
            with mock.patch.object(
                    transport, "request_raw",
                    return_value=(200, hdrs, b"[]")):
                self.assertIsNone(transport.probe_counter_b_reading(
                    "clerk-pat", "clerk"))

    def test_header_lookup_case_insensitive_record_and_etag(self):
        # 同类通查：record_response 的 resource/remaining/reset
        # 与 etag 查找同走大小写不敏感归一（dict 形态入参）。
        transport.record_response(
            "GET", "https://api.github.com/repos/o/r/issues/1",
            {"X-RateLimit-Resource": "core",
             "X-RateLimit-Remaining": "4990",
             "X-RateLimit-Reset": str(RESET)},
            auth_label="clerk-pat", status=200)
        segs, _cum, _s = transport.peek_gm_delta()
        self.assertEqual([s["reset"] for s in segs], [RESET])
        self.assertEqual(transport.last_response_remaining(), 4990)
        self.assertEqual(
            transport._header_value({"eTaG": "abc"}, "etag"), "abc")
        self.assertIsNone(transport._header_value({}, "etag"))
        self.assertIsNone(transport._header_value(None, "etag"))

    def test_old_aliases_deleted(self):
        self.assertFalse(hasattr(gh.batch, "call_api"))
        self.assertFalse(hasattr(gh.batch, "call_root"))
        self.assertFalse(hasattr(connector_gh, "_apply_auth"))
        self.assertFalse(hasattr(connector_gh, "_ledger_path"))
        # 裸 REST CLI 形态已删：用法错误零请求
        self.assertEqual(
            gh.batch.main(["gh.py", "GET", "a/b", "issues/1"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
