#!/usr/bin/env python3
"""connector_gh 单测（by940528-sudo/muse-ops#486，板行 3212）。

钉计数行为不钉形状（EXP-0011）：假 opener 回放响应，断言连接器
调用经 team_transport 入同一账本——路径模板归一、HTTP 错误计数、
Git Data 接口计数、GraphQL 不进 REST 桶、网络层失败不记、打点
零新增请求；auth_label 明示 member 不受 TEAM_AUTH 环境影响；
CLI 形态输出契约（裸大写 JSON 出 stdout/状态码出 stderr、--status-first opt-in 首行状态码）；--install 备份不覆写且重跑幂等；doctor
连接器打点环只 WARN 不 FAIL。
用法：python3 clerk/tests/connector_gh_test.py [-v]"""
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import connector_gh  # noqa: E402
import team_transport as transport  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

API = "https://api.github.com"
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
    """按队列回放响应/异常，记录每次打开的请求（零新增断言用）。"""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.opens = []

    def open(self, request, timeout=None):
        self.opens.append((request.get_method(), request.full_url))
        self.last_data = request.data
        self.last_headers = dict(request.header_items())
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class ConnectorCountTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "TEAM_REST_COUNT_FILE": os.path.join(self.tmp.name, "c.json"),
            # 环境里是文员凭据时连接器仍须明示 member，不靠环境猜
            "TEAM_AUTH": "env:CLERK_GH_TOKEN"})
        self.env.start()
        transport._reset_counts_for_test()
        self.auth = mock.patch.object(connector_gh, "_apply_auth",
                                      lambda req: None)
        self.auth.start()
        self.read = mock.patch.object(connector_gh, "_read_body",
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
        with mock.patch.object(connector_gh, "_opener",
                               return_value=opener):
            result = fn()
        return result, opener

    def test_counts_into_same_ledger_normalized(self):
        (status, _h, payload), opener = self.run_with(
            [FakeResp()], lambda: connector_gh.request(
                "GET", "/repos/by940528-sudo/muse-ops/issues/486"))
        self.assertEqual((status, json.loads(payload)), (200, {"ok": True}))
        self.assertEqual(len(opener.opens), 1)  # 打点零新增请求
        snap = transport.snapshot_counts()
        self.assertEqual(snap["buckets"],
                         {"member|GET issues/{n}@muse-ops": 1})
        self.assertEqual(snap["last_used"], 7)
        # 同一账本文件：戳增量 peek 看得见连接器调用
        delta, used, rem, _snap = transport.peek_stamp_delta()
        self.assertEqual(delta, {"member|GET issues/{n}@muse-ops": 1})
        self.assertEqual((used, rem), (7, 4993))

    def test_git_data_and_http_error_counted(self):
        err = urllib.error.HTTPError(
            f"{API}/repos/by940528-sudo/muse-pings/git/trees",
            422, "unprocessable", headers(9, 4991), None)
        err.read = lambda: b'{"message": "bad tree"}'
        (status, _h, _p), opener = self.run_with(
            [FakeResp(201, b'{"sha": "abc"}'), err],
            lambda: (connector_gh.request(
                "POST", "/repos/by940528-sudo/muse-pings/git/blobs",
                {"content": "x"}),
                connector_gh.request(
                    "POST", "/repos/by940528-sudo/muse-pings/git/trees",
                    {"tree": []}))[1])
        self.assertEqual(status, 422)  # HTTP 错误不抛、照常返回
        self.assertEqual(len(opener.opens), 2)
        self.assertEqual(transport.snapshot_counts()["buckets"], {
            "member|POST git/blobs@muse-pings": 1,
            "member|POST git/trees@muse-pings": 1})

    def test_graphql_not_in_rest_bucket(self):
        self.run_with([FakeResp()], lambda: connector_gh.request(
            "POST", "/graphql", {"query": "{ viewer { login } }"}))
        snap = transport.snapshot_counts()
        self.assertEqual(snap["buckets"], {})
        self.assertEqual(snap["total"], 0)
        self.assertEqual(snap["graphql_total"], 1)

    def test_network_failure_not_counted_and_raises(self):
        opener = FakeOpener([urllib.error.URLError("down")])
        with mock.patch.object(connector_gh, "_opener",
                               return_value=opener):
            with self.assertRaises(urllib.error.URLError):
                connector_gh.request("GET", "/rate_limit")
        self.assertEqual(transport.snapshot_counts()["total"], 0)
        self.assertEqual(transport.peek_stamp_delta()[0], {})

    def test_auth_label_default_behavior_unchanged(self):
        # team_transport 缺省仍按环境推断（文员池），明示才覆盖
        url = f"{API}/repos/by940528-sudo/muse-pings/contents/board/1.tsv"
        self.assertTrue(transport.route_bucket("PUT", url)
                        .startswith("clerk-pat|"))
        self.assertTrue(transport.route_bucket(
            "PUT", url, auth_label="member").startswith("member|"))


class AuthScopeTest(unittest.TestCase):
    def test_allowed_hosts_and_error_body_path(self):
        # 打回点 3 钉住：allowed_hosts 只 api.github.com、错误体走 _read_body
        with open(os.path.join(ROOT, "connector_gh.py")) as f:
            src = f.read()
        self.assertIn('allowed_hosts=["api.github.com"]', src)
        self.assertNotIn('"github.com"]', src)
        self.assertIn("_read_body(e)", src)
        self.assertNotIn("e.read()", src)


class CliFormsTest(ConnectorCountTest):
    def cli(self, outcomes, argv):
        out, err = io.StringIO(), io.StringIO()
        opener = FakeOpener(outcomes)
        with mock.patch.object(connector_gh, "_opener",
                               return_value=opener):
            with redirect_stdout(out), redirect_stderr(err):
                code = connector_gh.main(argv)
        return code, out.getvalue(), err.getvalue(), opener

    def test_api_get_envelope(self):
        code, out, _err, opener = self.cli(
            [FakeResp()], ["api-get", "/rate_limit"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out),
                         {"status": 200, "body": {"ok": True}})
        self.assertEqual(len(opener.opens), 1)
        self.assertEqual(transport.snapshot_counts()["buckets"],
                         {"member|GET rate_limit@-": 1})

    def test_lowercase_bare_json_http_stderr(self):
        code, out, err, _o = self.cli([FakeResp()], ["get", "/rate_limit"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"ok": True})
        self.assertIn("HTTP 200", err)

    def test_uppercase_bare_json_stdout_status_stderr(self):
        # 裸大写契约：stdout 可直接 json 解析，HTTP 码出 stderr
        code, out, err, _o = self.cli([FakeResp()], ["GET", "/rate_limit"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"ok": True})
        self.assertIn("HTTP 200", err)
        # --raw 裸大写：原文出 stdout，状态码仍出 stderr
        code, out, err, _o = self.cli(
            [FakeResp(200, b"plain text\n")],
            ["--raw", "GET", "/repos/by940528-sudo/muse-ops/contents/x"])
        self.assertEqual((code, out), (0, "plain text\n"))
        self.assertIn("HTTP 200", err)
        # HTTP 错误：退出码 1，错误 JSON 仍可直接解析
        err_resp = urllib.error.HTTPError(
            f"{API}/rate_limit", 404, "not found", headers(), None)
        err_resp.read = lambda: b'{"message": "nope"}'
        code, out, err, _o = self.cli([err_resp], ["GET", "/rate_limit"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), {"message": "nope"})
        self.assertIn("HTTP 404", err)

    def test_status_first_opt_in(self):
        # 首行状态码形态只经显式 opt-in（bai11 旧 helper 存量契约）
        code, out, err, _o = self.cli(
            [FakeResp()], ["--status-first", "GET", "/rate_limit"])
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "200")
        self.assertEqual(json.loads("\n".join(lines[1:])), {"ok": True})
        self.assertEqual(err, "")
        code, out, _err, _o = self.cli(
            [FakeResp(200, b"plain text\n")],
            ["--raw", "--status-first", "GET",
             "/repos/by940528-sudo/muse-ops/contents/x"])
        self.assertEqual((code, out), (0, "200\nplain text\n"))

    def test_uppercase_flag_forms(self):
        # bai10 现行大写 flag 契约：--include-status 信封可解析
        code, out, _err, _o = self.cli(
            [FakeResp()], ["GET", "/rate_limit", "--include-status"])
        self.assertEqual(code, 0)
        env = json.loads(out)
        self.assertEqual(env["status"], 200)
        self.assertEqual(env["body"], {"ok": True})
        self.assertIn("x-ratelimit-used", env["headers"])
        # --data body 真达请求
        code, _out, _err, opener = self.cli(
            [FakeResp(201)], ["POST", "/x", "--data", '{"a": 1}'])
        self.assertEqual(code, 0)
        self.assertEqual(opener.last_data, b'{"a": 1}')
        # --data-file body 真达请求；- 读 stdin
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False) as f:
            f.write('{"b": 2}')
            fname = f.name
        try:
            code, _out, _err, opener = self.cli(
                [FakeResp(201)], ["POST", "/x", "--data-file", fname])
        finally:
            os.unlink(fname)
        self.assertEqual(code, 0)
        self.assertEqual(opener.last_data, b'{"b": 2}')
        with mock.patch.object(sys, "stdin", io.StringIO('{"c": 3}')):
            code, _out, _err, opener = self.cli(
                [FakeResp(201)], ["POST", "/x", "--data-file", "-"])
        self.assertEqual(opener.last_data, b'{"c": 3}')
        # --accept 定 Accept，配 --raw 取原文
        code, out, _err, opener = self.cli(
            [FakeResp(200, b"raw text\n")],
            ["--raw", "GET", "/x", "--accept",
             "application/vnd.github.raw+json"])
        self.assertEqual((code, out), (0, "raw text\n"))
        self.assertEqual(opener.last_headers.get("Accept"),
                         "application/vnd.github.raw+json")
        # --raw 方法后位置兼容（bai10 文档形态 --accept … --raw）
        code, out, _err, opener = self.cli(
            [FakeResp(200, b"raw text\n")],
            ["GET", "/x", "--accept",
             "application/vnd.github.raw+json", "--raw"])
        self.assertEqual((code, out), (0, "raw text\n"))
        code, out, _err, _o = self.cli(
            [FakeResp(200, b"raw text\n")], ["GET", "/x", "--raw"])
        self.assertEqual((code, out), (0, "raw text\n"))
        # -- 分隔逃逸：body 以 -- 开头照常发送
        code, _out, _err, opener = self.cli(
            [FakeResp(201)], ["POST", "/x", "--", "--not-a-flag"])
        self.assertEqual(code, 0)
        self.assertEqual(opener.last_data, b"--not-a-flag")

    def test_flag_misuse_rejected_no_request(self):
        # --status-first 配小写/信封、flag 置 body 位、多余参数、
        # 未知 --* flag、大写 flag 配小写：exit 2 不发请求
        for argv in (["--status-first", "get", "/x"],
                     ["--status-first", "api-get", "/x"],
                     ["get", "/x", "--raw"],
                     ["POST", "/x", "--status-first", "{}"],
                     ["GET", "/x", "{}", "extra"],
                     ["GET", "/x", "--bogus"],
                     ["POST", "/x", "--bogus", "{}"],
                     ["get", "/x", "--include-status"],
                     ["post", "/x", "--data", "{}"],
                     ["POST", "/x", "--data"],
                     ["POST", "/x", "{}", "--data", "{}"]):
            code, _out, _err, opener = self.cli([], argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(opener.opens, [], argv)

    def test_empty_body_forms(self):
        code, out, err, _o = self.cli([FakeResp(204, b"")], ["GET", "/x"])
        self.assertEqual((code, out), (0, ""))
        self.assertIn("HTTP 204", err)
        code, out, _err, _o = self.cli(
            [FakeResp(204, b"")], ["--status-first", "GET", "/x"])
        self.assertEqual((code, out), (0, "204\nnull\n"))

    def test_unknown_command(self):
        code, _out, err, opener = self.cli([], ["frobnicate", "/x"])
        self.assertEqual(code, 2)
        self.assertIn("unknown command: frobnicate", err)
        self.assertEqual(opener.opens, [])


class LedgerPathTest(unittest.TestCase):
    def test_ledger_resolution_priority(self):
        with mock.patch.dict(os.environ,
                             {"TEAM_REST_COUNT_FILE": "/x/c.json",
                              "TEAM_CLONE": "/clone"}):
            self.assertEqual(connector_gh._ledger_path(), "/x/c.json")
        with mock.patch.dict(os.environ, {"TEAM_CLONE": "/clone"}):
            os.environ.pop("TEAM_REST_COUNT_FILE", None)
            self.assertEqual(connector_gh._ledger_path(),
                             "/clone/.rest-counts.json")


class InstallTest(unittest.TestCase):
    def test_install_backup_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "bin", "gh.py")
            os.makedirs(os.path.dirname(target))
            with open(target, "w") as f:
                f.write("# old helper\n")
            action, _detail = connector_gh.install(target)
            self.assertEqual(action, "installed")
            with open(target) as f:
                shim = f.read()
            self.assertIn(connector_gh.SHIM_MARKER, shim)
            backup = target + ".pre-connector-gh"
            with open(backup) as f:
                self.assertEqual(f.read(), "# old helper\n")
            # 重跑幂等：无操作、不新增备份、不覆写
            action, _detail = connector_gh.install(target)
            self.assertEqual(action, "already")
            self.assertFalse(os.path.exists(backup + ".2"))
            with open(target) as f:
                self.assertEqual(f.read(), shim)

    def test_install_never_overwrites_existing_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "gh.py")
            with open(target, "w") as f:
                f.write("# current\n")
            with open(target + ".pre-connector-gh", "w") as f:
                f.write("# earlier backup\n")
            connector_gh.install(target)
            with open(target + ".pre-connector-gh") as f:
                self.assertEqual(f.read(), "# earlier backup\n")
            with open(target + ".pre-connector-gh.2") as f:
                self.assertEqual(f.read(), "# current\n")


class DoctorConnectorTest(unittest.TestCase):
    """ops#510：未装/落后自动安装，已装零动作，失败落行去重。"""

    def test_auto_install_uninstalled_with_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, "gh.py")
            with open(gh, "w") as f:
                f.write("# old helper without marker\n")
            status, detail = team.doctor_connector_check(
                gh_path=gh, clone=ROOT, me="bai3")
            self.assertEqual(status, "PASS")
            self.assertIn("已自动安装", detail)
            with open(gh) as f:
                self.assertIn(connector_gh.SHIM_MARKER, f.read())
            with open(gh + ".pre-connector-gh") as f:
                self.assertEqual(f.read(),
                                 "# old helper without marker\n")
            # 已装重跑零动作：无新备份、说明不含自动安装字样
            status, detail = team.doctor_connector_check(
                gh_path=gh, clone=ROOT, me="bai3")
            self.assertEqual(status, "PASS")
            self.assertNotIn("已自动安装", detail)
            self.assertFalse(os.path.exists(gh + ".pre-connector-gh.2"))

    def test_auto_install_missing_file_and_stale_shim(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, "bin", "gh.py")
            status, detail = team.doctor_connector_check(
                gh_path=gh, clone=ROOT, me="bai3")
            self.assertEqual((status, "已自动安装" in detail),
                             ("PASS", True))
            # shim 指向已不存在的旧克隆＝版本落后，自动重装指现行
            with open(gh, "w") as f:
                f.write(connector_gh._shim_text("/gone/connector_gh.py"))
            status, detail = team.doctor_connector_check(
                gh_path=gh, clone=ROOT, me="bai3")
            self.assertEqual(status, "PASS")
            self.assertIn("已自动安装", detail)
            with open(gh) as f:
                self.assertIn(os.path.join(ROOT, "connector_gh.py"),
                              f.read())

    def test_failure_warns_and_rows_once_no_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, "gh.py")
            os.makedirs(gh)  # target 是目录：安装必失败
            rows = []
            def add_row(me, title, ref, kind, idem):
                rows.append((me, title, ref, kind, idem))
            for _ in range(2):  # 连跑两次只落一行
                status, detail = team.doctor_connector_check(
                    gh_path=gh, clone=ROOT, me="bai3", add_row=add_row)
                self.assertEqual(status, "WARN")
                self.assertIn("自动安装失败", detail)
                self.assertIn("--install", detail)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][0], "bai3")
            self.assertEqual(rows[0][2], "ops#510")
            self.assertEqual(rows[0][3], "check")
            self.assertEqual(
                rows[0][4], "connector-gh-auto-install-fail:bai3")

    def test_missing_source_warns_never_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, "gh.py")
            with open(gh, "w") as f:
                f.write("# old helper\n")
            status, detail = team.doctor_connector_check(
                gh_path=gh, clone="/clone")
            self.assertEqual(status, "WARN")
            self.assertIn("python3 /clone/connector_gh.py --install",
                          detail)
            with open(gh) as f:  # 失败不动原文件
                self.assertEqual(f.read(), "# old helper\n")

    def test_opt_out_only_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, "gh.py")
            with open(gh, "w") as f:
                f.write("# old helper\n")
            with mock.patch.dict(
                    os.environ, {"TEAM_CONNECTOR_AUTO_INSTALL": "0"}):
                status, detail = team.doctor_connector_check(
                    gh_path=gh, clone=ROOT, me="bai3")
            self.assertEqual(status, "WARN")
            with open(gh) as f:
                self.assertEqual(f.read(), "# old helper\n")


if __name__ == "__main__":
    unittest.main()
