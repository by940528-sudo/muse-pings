#!/usr/bin/env python3
"""connector_gh 单测（by940528-sudo/muse-ops#486，板行 3212）。

钉计数行为不钉形状（EXP-0011）：假 opener 回放响应，断言连接器
调用经 gh.transport 入同一账本——路径模板归一、HTTP 错误计数、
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
import re
import subprocess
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
import gh  # noqa: E402
from gh import transport  # noqa: E402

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
        # REST 单点在 gh.transport（ops#609 R1）：mock 落传输层
        self.auth = mock.patch.object(transport, "_apply_auth",
                                      lambda req, raw=None: None)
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
        with mock.patch.object(transport, "_opener",
                               return_value=opener):
            with self.assertRaises(urllib.error.URLError):
                connector_gh.request("GET", "/rate_limit")
        self.assertEqual(transport.snapshot_counts()["total"], 0)
        self.assertEqual(transport.peek_stamp_delta()[0], {})

    def test_auth_label_default_behavior_unchanged(self):
        # gh.transport 缺省仍按环境推断（文员池），明示才覆盖
        url = f"{API}/repos/by940528-sudo/muse-pings/contents/board/1.tsv"
        self.assertTrue(transport.route_bucket("PUT", url)
                        .startswith("clerk-pat|"))
        self.assertTrue(transport.route_bucket(
            "PUT", url, auth_label="member").startswith("member|"))


class AuthScopeTest(unittest.TestCase):
    def test_allowed_hosts_and_error_body_path(self):
        # 打回点 3 钉住（单点迁移后落 gh.transport，ops#609）：
        # allowed_hosts 只 api.github.com、错误体走 _read_body；
        # connector_gh 不再自拼 urllib/API 地址。
        with open(os.path.join(ROOT, "gh", "transport.py")) as f:
            src = f.read()
        self.assertIn('allowed_hosts=["api.github.com"]', src)
        self.assertNotIn('"github.com"]', src)
        self.assertIn("_read_body(e)", src)
        self.assertNotIn("e.read()", src)
        with open(os.path.join(ROOT, "connector_gh.py")) as f:
            csrc = f.read()
        self.assertNotIn("urllib.request", csrc)
        self.assertNotIn("api.github.com", csrc)


class CliFormsTest(ConnectorCountTest):
    def cli(self, outcomes, argv):
        out, err = io.StringIO(), io.StringIO()
        opener = FakeOpener(outcomes)
        with mock.patch.object(transport, "_opener",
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
            self.assertEqual(transport.ledger_file(), "/x/c.json")
        with mock.patch.dict(os.environ, {"TEAM_CLONE": "/clone"}):
            os.environ.pop("TEAM_REST_COUNT_FILE", None)
            self.assertEqual(transport.ledger_file(),
                             "/clone/.rest-counts.json")


class InstallTest(unittest.TestCase):
    def test_shim_references_all_exported(self):
        # pings#294 夹具：shim 文本引用的每个 _mod.<name> 必须
        # 在 connector_gh 中真导出且可调用——模板与导出面漂移
        # 在此机械变红，不等成员机 import 期才崩。
        names = re.findall(r"_mod\.(\w+)", connector_gh._shim_text())
        self.assertIn("repo_read", names)
        self.assertEqual(connector_gh._missing_shim_exports(), [])

    def test_repo_read_export_delegates(self):
        # 导出面口径：connector_gh.repo_read 转调 gh.repo_read，
        # 缺省注入本模块 request（绊线+账本），显式传参可覆盖。
        with mock.patch.object(gh, "repo_read",
                               return_value={"ok": 1}) as m:
            self.assertEqual(connector_gh.repo_read("muse-pings"),
                             {"ok": 1})
            m.assert_called_once_with(
                "muse-pings", None, request=connector_gh.request)
        fake = object()
        with mock.patch.object(gh, "repo_read") as m:
            connector_gh.repo_read("muse-pings", "dev", request=fake)
            m.assert_called_once_with(
                "muse-pings", "dev", request=fake)

    def test_install_smoke_rejects_missing_export(self):
        # pings#294 验收：故意删一个导出名（source 缺 repo_read）
        # 时 install 拒绝落盘——原文件不动、不建备份、不新建。
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "connector_gh.py")
            with open(source, "w") as f:
                f.write("def request(*a, **k): pass\n"
                        "def main(argv=None): return 0\n")
            target = os.path.join(tmp, "bin", "gh.py")
            os.makedirs(os.path.dirname(target))
            with open(target, "w") as f:
                f.write("# old helper\n")
            with self.assertRaises(connector_gh.ShimSmokeError):
                connector_gh.install(target, source=source)
            with open(target) as f:
                self.assertEqual(f.read(), "# old helper\n")
            self.assertFalse(
                os.path.exists(target + ".pre-connector-gh"))
            missing = os.path.join(tmp, "bin2", "gh.py")
            with self.assertRaises(connector_gh.ShimSmokeError):
                connector_gh.install(missing, source=source)
            self.assertFalse(os.path.exists(missing))

    def test_installed_shim_imports_and_runs(self):
        # pings#294 验收（本地半）：全新 install 后 shim 真能
        # import 且入口可达——子进程跑 --help 与 repo-read
        # 缺参 usage（exit 2），不发网络请求。
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "bin", "gh.py")
            action, _detail = connector_gh.install(target)
            self.assertEqual(action, "installed")
            r = subprocess.run([sys.executable, target, "--help"],
                               capture_output=True, text=True,
                               timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("repo-read", r.stdout)
            r = subprocess.run([sys.executable, target, "repo-read"],
                               capture_output=True, text=True,
                               timeout=30)
            self.assertEqual(r.returncode, 2, r.stderr)

    def test_main_install_failure_exits_nonzero(self):
        err = io.StringIO()
        with mock.patch.object(
                connector_gh, "install",
                side_effect=connector_gh.ShimSmokeError("拒落盘")):
            with redirect_stderr(err):
                code = connector_gh.main(["--install", "/x/gh.py"])
        self.assertEqual(code, 1)
        self.assertIn("--install 失败", err.getvalue())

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

    def test_installed_shim_missing_export_warns_not_pass(self):
        # pings#294：shim 文本一致但模块删了导出时 doctor
        # 不得报 PASS——WARN 并落 check 行。
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, "gh.py")
            with open(gh, "w") as f:
                f.write(connector_gh._shim_text(
                    os.path.join(ROOT, "connector_gh.py")))
            rows = []
            saved = connector_gh.repo_read
            del connector_gh.repo_read
            try:
                status, detail = team.doctor_connector_check(
                    gh_path=gh, clone=ROOT, me="bai3",
                    add_row=lambda *a: rows.append(a))
            finally:
                connector_gh.repo_read = saved
            self.assertEqual(status, "WARN")
            self.assertIn("repo_read", detail)
            self.assertEqual(len(rows), 1)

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


class TripwireTest(ConnectorCountTest):
    """ops#581：逐文件读滚动窗口提醒/拦截，写与非逐文件读不计。"""

    def setUp(self):
        super().setUp()
        self.state = os.path.join(self.tmp.name, "window.json")
        self.env2 = mock.patch.dict(os.environ, {
            "TEAM_FILE_READ_STATE": self.state,
            "TEAM_FILE_READ_WARN": "3",
            "TEAM_FILE_READ_BLOCK": "5",
            "TEAM_FILE_WRITE_WARN": "2",
            "TEAM_FILE_WRITE_BLOCK": "4"})
        self.env2.start()

    def tearDown(self):
        self.env2.stop()
        super().tearDown()

    def test_warn_then_block_zero_send(self):
        path = "/repos/by940528-sudo/muse-trpg/contents/README.md"
        opener = FakeOpener([FakeResp()] * 5)
        with mock.patch.object(transport, "_opener",
                               return_value=opener):
            results = [connector_gh.request("GET", path)
                       for _ in range(6)]
        self.assertEqual(len(opener.opens), 5)  # 第 6 次零发送
        self.assertNotIn("X-Connector-Warning", results[1][1])
        self.assertIn("repo-read", results[2][1]["X-Connector-Warning"])
        status, hdrs, payload = results[5]
        self.assertEqual(status, 429)
        self.assertEqual(hdrs.get("X-Connector-Tripwire"), "blocked")
        self.assertIn("repo-read", json.loads(payload)["repo_read"])
        # 拦截未达 GitHub：账本只记已发送的 5 次
        self.assertEqual(transport.snapshot_counts()["total"], 5)

    def test_non_file_get_not_counted(self):
        opener = FakeOpener([FakeResp()] * 6)
        with mock.patch.object(transport, "_opener",
                               return_value=opener):
            for _ in range(6):
                s, h, _p = connector_gh.request(
                    "GET", "/repos/by940528-sudo/muse-trpg/issues/1")
                self.assertEqual(s, 200)
                self.assertNotIn("X-Connector-Warning", h)
        self.assertEqual(len(opener.opens), 6)

    def test_write_warn_then_block_zero_send(self):
        # ops#674：PUT contents 逐次提交计数，提醒 2/拦截 4
        path = "/repos/by940528-sudo/muse-trpg/contents/x"
        opener = FakeOpener([FakeResp()] * 4)
        with mock.patch.object(transport, "_opener",
                               return_value=opener):
            results = [connector_gh.request(
                "PUT", path, {"content": "eA==", "message": "m"})
                for _ in range(5)]
        self.assertEqual(len(opener.opens), 4)  # 第 5 次零发送
        self.assertNotIn("X-Connector-Warning", results[0][1])
        self.assertIn("gh.py push",
                      results[1][1]["X-Connector-Warning"])
        status, hdrs, payload = results[4]
        self.assertEqual(status, 429)
        self.assertEqual(hdrs.get("X-Connector-Tripwire"), "blocked")
        self.assertIn("整树", json.loads(payload)["message"])

    def test_batch_blob_tree_not_counted_commit_counts_once(self):
        # 整树批量：多 blob/tree 不计，一次 commit 计 1
        opener = FakeOpener([FakeResp()] * 12)
        with mock.patch.object(transport, "_opener",
                               return_value=opener):
            for _ in range(6):
                s, h, _p = connector_gh.request(
                    "POST",
                    "/repos/by940528-sudo/muse-trpg/git/blobs",
                    {"content": "eA=="})
                self.assertEqual(s, 200)
                self.assertNotIn("X-Connector-Warning", h)
            for _ in range(3):
                s, h, _p = connector_gh.request(
                    "POST",
                    "/repos/by940528-sudo/muse-trpg/git/trees",
                    {"tree": []})
                self.assertEqual(s, 200)
                self.assertNotIn("X-Connector-Warning", h)
            s, h, _p = connector_gh.request(
                "POST",
                "/repos/by940528-sudo/muse-trpg/git/commits",
                {"message": "m", "tree": "abc"})
            self.assertEqual(s, 200)
            self.assertNotIn("X-Connector-Warning", h)
        self.assertEqual(len(opener.opens), 10)

    def test_read_write_windows_separate(self):
        # 读侧打满不连累写侧，反之亦然（键分 read:/write:）
        opener = FakeOpener([FakeResp()] * 9)
        with mock.patch.object(transport, "_opener",
                               return_value=opener):
            for _ in range(5):
                connector_gh.request(
                    "GET",
                    "/repos/by940528-sudo/muse-trpg/contents/x")
            s, h, _p = connector_gh.request(
                "PUT", "/repos/by940528-sudo/muse-trpg/contents/x",
                {"content": "eA==", "message": "m"})
            self.assertEqual(s, 200)
            self.assertNotIn("X-Connector-Warning", h)

    def test_stale_window_pruned(self):
        import time as _time
        with open(self.state, "w") as f:
            json.dump({"by940528-sudo/muse-trpg":
                       [int(_time.time()) - 7200] * 10}, f)
        opener = FakeOpener([FakeResp()])
        with mock.patch.object(transport, "_opener",
                               return_value=opener):
            s, h, _p = connector_gh.request(
                "GET",
                "https://api.github.com/repos/by940528-sudo/"
                "muse-trpg/git/blobs/abc123")
        self.assertEqual(s, 200)
        self.assertNotIn("X-Connector-Warning", h)
        with open(self.state) as f:
            state = json.load(f)
        self.assertEqual(
            len(state["read:by940528-sudo/muse-trpg"]), 1)
        self.assertNotIn("by940528-sudo/muse-trpg", state)

    def test_cli_warning_stderr_and_envelope(self):
        path = "/repos/by940528-sudo/muse-trpg/contents/README.md"
        opener = FakeOpener([FakeResp()] * 4)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(transport, "_opener",
                               return_value=opener):
            with redirect_stdout(out), redirect_stderr(err):
                for _ in range(3):
                    code = connector_gh.main(["GET", path])
                self.assertEqual(code, 0)
                self.assertIn('"ok": true', out.getvalue())
                self.assertIn("warning:", err.getvalue())
                self.assertIn("repo-read", err.getvalue())
                out.truncate(0); out.seek(0)
                code = connector_gh.main(["api-get", path])
                self.assertEqual(code, 0)
                self.assertIn("repo-read",
                              json.loads(out.getvalue())["warning"])


class RepoReadTest(unittest.TestCase):
    """ops#581：repo_read 快照/git 双通道行为。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "TEAM_REPO_CACHE": os.path.join(self.tmp.name, "cache")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _zip_bytes(self):
        import io as _io
        import zipfile as _zf
        buf = _io.BytesIO()
        with _zf.ZipFile(buf, "w") as z:
            z.writestr("repo-main/README.md", "hello\n")
            z.writestr("repo-main/sub/a.txt", "a\n")
        return buf.getvalue()

    def test_snapshot_then_304(self):
        calls = []

        def fake_request(method, path, body=None, raw=False,
                         accept=None, headers=None):
            calls.append((method, path, dict(headers or {})))
            if "/commits/" in path:
                if (headers or {}).get("If-None-Match") == '"e1"':
                    return 304, {"ETag": '"e1"'}, b""
                return 200, {"ETag": '"e1"'}, json.dumps(
                    {"sha": "abc123"}).encode()
            if "/zipball/" in path:
                return 302, {"Location": "https://example.invalid/z"}, b""
            raise AssertionError(path)

        with mock.patch.object(gh.repo, "_repo_read_git",
                               return_value=None), \
                mock.patch.object(connector_gh, "request",
                                  side_effect=fake_request), \
                mock.patch.object(transport, "download",
                                  return_value=self._zip_bytes()) as dl:
            r1 = gh.repo_read("muse-trpg", request=fake_request)
            self.assertEqual((r1["mode"], r1["rest_calls"],
                              r1["head"], r1["changed"]),
                             ("snapshot", 2, "abc123", True))
            with open(os.path.join(r1["path"], "README.md")) as f:
                self.assertEqual(f.read(), "hello\n")
            self.assertTrue(os.path.isfile(
                os.path.join(r1["path"], "sub", "a.txt")))
            r2 = gh.repo_read("by940528-sudo/muse-trpg",
                              request=fake_request)
            self.assertEqual((r2["rest_calls"], r2["changed"]),
                             (1, False))
            self.assertEqual(dl.call_count, 1)  # 304 不下载
        self.assertEqual(calls[-1][2].get("If-None-Match"), '"e1"')

    def test_git_channel_refresh(self):
        import subprocess as _sp
        src = os.path.join(self.tmp.name, "src")
        os.makedirs(src)
        def git(*a, cwd=src):
            _sp.run(["git"] + list(a), cwd=cwd, check=True,
                    capture_output=True,
                    env={**os.environ, "GIT_AUTHOR_NAME": "t",
                         "GIT_AUTHOR_EMAIL": "t@t",
                         "GIT_COMMITTER_NAME": "t",
                         "GIT_COMMITTER_EMAIL": "t@t"})
        git("init", "-b", "main")
        with open(os.path.join(src, "f.txt"), "w") as f:
            f.write("v1\n")
        git("add", "."); git("commit", "-m", "v1")
        bare = os.path.join(self.tmp.name, "bare.git")
        _sp.run(["git", "clone", "--bare", src, bare], check=True,
                capture_output=True)
        base = os.path.join(self.tmp.name, "cache",
                            "by940528-sudo__muse-trpg@main")
        tree = os.path.join(base, "tree")
        os.makedirs(base)
        _sp.run(["git", "clone", bare, tree], check=True,
                capture_output=True)
        with open(os.path.join(src, "f.txt"), "w") as f:
            f.write("v2\n")
        git("commit", "-am", "v2")
        git("push", bare, "main")
        r = gh.repo_read(
            "muse-trpg",
            request=lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("REST")))
        self.assertEqual((r["mode"], r["rest_calls"]), ("git", 0))
        with open(os.path.join(tree, "f.txt")) as f:
            self.assertEqual(f.read(), "v2\n")

    def test_cli_repo_read(self):
        fake = {"repo": "by940528-sudo/muse-trpg", "branch": "main",
                "path": "/x/tree", "head": "abc", "mode": "snapshot",
                "rest_calls": 2, "changed": True}
        out = io.StringIO()
        with mock.patch.object(gh, "repo_read",
                               return_value=fake):
            with redirect_stdout(out):
                code = connector_gh.main(["repo-read", "muse-trpg"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue()), fake)
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(connector_gh.main(["repo-read"]), 2)


class OneLineTest(unittest.TestCase):
    """一行命令（ops#590）：stdout 纯 JSON 可管道解析、状态不混入；
    署名/提及校验零请求拒绝；push blob→tree→commit→ref 读回核 sha、
    双亲 parents 透传；失败非零且 stdout 为空。"""

    def setUp(self):
        self.calls = []
        self.routes = {}
        self.patch = mock.patch.object(connector_gh, "request",
                                       self._fake)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def _fake(self, method, path, body=None, raw=False, accept=None,
              headers=None):
        self.calls.append((method, path, body))
        status, data = self.routes[(method, path)]
        return status, {}, json.dumps(data).encode()

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = connector_gh.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_issue_stdout_pure_json_with_latest_comment(self):
        self.routes[("GET", "/repos/by940528-sudo/muse-ops/issues/590")] = (
            200, {"title": "t", "state": "open", "body": "[bai10] b",
                  "user": {"login": "by940528-sudo"}, "comments": 1,
                  "html_url": "u"})
        self.routes[("GET", "/repos/by940528-sudo/muse-ops/issues/590"
                            "/comments?per_page=100&page=1")] = (
            200, [{"id": 1, "body": "[bai8] hi", "html_url": "cu",
                   "user": {"login": "by940528-sudo"},
                   "created_at": "2026-12-18T00:00:00Z"}])
        code, out, _err = self.run_cli(["issue", "muse-ops", "590"])
        self.assertEqual(code, 0)
        d = json.loads(out)  # stdout 可直接管道解析、无状态行
        self.assertEqual((d["author"], d["is_pr"]), ("bai10", False))
        self.assertEqual(d["latest_comment"]["author"], "bai8")

    def test_comment_signature_and_mention_rejected_zero_request(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".md", delete=False) as f:
            f.write("无署名正文")
            path = f.name
        code, out, err = self.run_cli(
            ["comment", "muse-ops", "590", "--file", path])
        self.assertEqual((code, out, self.calls), (1, "", []))
        self.assertIn("署名", err)
        with open(path, "w") as f:
            f.write("[bai8] 请看 @bai9")
        code, out, _err = self.run_cli(
            ["comment", "muse-ops", "590", "--file", path])
        self.assertEqual((code, out, self.calls), (1, "", []))

    def test_comment_returns_url_only(self):
        self.routes[("POST", "/repos/by940528-sudo/muse-ops/issues/590"
                             "/comments")] = (
            201, {"html_url": "https://example/c1"})
        with tempfile.NamedTemporaryFile(
                "w", suffix=".md", delete=False) as f:
            f.write("[bai8] 正文")
            path = f.name
        code, out, _err = self.run_cli(
            ["comment", "muse-ops", "590", "--file", path])
        self.assertEqual((code, out), (0, "https://example/c1\n"))

    def test_push_blob_tree_commit_ref_readback_and_parents(self):
        R = "/repos/by940528-sudo/muse-pings"
        self.routes[("POST", R + "/git/blobs")] = (201, {"sha": "blob1"})
        self.routes[("GET", R + "/git/ref/heads/bai8/x")] = (
            404, {"message": "Not Found"})
        self.routes[("GET", R + "/git/ref/heads/main")] = (
            200, {"object": {"sha": "base1"}})
        self.routes[("GET", R + "/git/commits/base1")] = (
            200, {"tree": {"sha": "tree0"}})
        self.routes[("GET", R + "/git/trees/tree0?recursive=1")] = (
            200, {"tree": [], "truncated": False})
        self.routes[("POST", R + "/git/trees")] = (201, {"sha": "tree1"})
        self.routes[("POST", R + "/git/commits")] = (201, {"sha": "c1"})
        self.routes[("POST", R + "/git/refs")] = (201, {})
        self.routes[("GET", R + "/git/ref/heads/bai8/x")] = (
            200, {"object": {"sha": "c1"}})
        # 404 首读与读回同键：用队列覆盖
        seq = [(404, {"message": "Not Found"}),
               (200, {"object": {"sha": "c1"}})]
        orig = self._fake

        def fake(method, path, body=None, **kw):
            if (method, path) == ("GET", R + "/git/ref/heads/bai8/x"):
                self.calls.append((method, path, body))
                status, data = seq.pop(0)
                return status, {}, json.dumps(data).encode()
            return orig(method, path, body, **kw)
        with mock.patch.object(connector_gh, "request", fake):
            with tempfile.NamedTemporaryFile(
                    "wb", delete=False) as f:
                f.write(b"x" * 200000)
                local = f.name
            code, out, err = self.run_cli(
                ["push", "muse-pings", "bai8/x", "--base", "main",
                 "--message", "m", "--file", f"big.bin={local}",
                 "--parent", "extra1"])
        self.assertEqual(code, 0, err)
        d = json.loads(out)
        self.assertEqual((d["commit"], d["readback"]), ("c1", "c1"))
        commit_body = [b for m, p, b in self.calls
                       if p.endswith("/git/commits")][0]
        self.assertEqual(commit_body["parents"], ["base1", "extra1"])
        tree_body = [b for m, p, b in self.calls
                     if p.endswith("/git/trees")][0]
        self.assertEqual(tree_body["tree"][0]["sha"], "blob1")

    def _push_routes(self):
        R = "/repos/by940528-sudo/muse-pings"
        self.routes[("GET", R + "/git/ref/heads/bai10/x")] = (
            200, {"object": {"sha": "c1"}})
        self.routes[("GET", R + "/git/commits/c1")] = (
            200, {"tree": {"sha": "tree0"}})
        self.routes[("GET", R + "/git/trees/tree0?recursive=1")] = (
            200, {"tree": [], "truncated": False})
        self.routes[("POST", R + "/git/trees")] = (201, {"sha": "tree1"})
        self.routes[("POST", R + "/git/commits")] = (201, {"sha": "c1"})
        self.routes[("PATCH", R + "/git/refs/heads/bai10/x")] = (200, {})
        self.routes[("POST", R + "/git/blobs")] = (201, {"sha": "blob1"})
        return R

    def test_push_many_text_files_zero_blob_uploads(self):
        # ops#672：整树文本一棵树内联，逐 blob 计数为零且显式标注
        self._push_routes()
        argv = ["push", "muse-pings", "bai10/x", "--message", "m"]
        with tempfile.TemporaryDirectory() as d:
            for i in range(30):
                local = os.path.join(d, f"f{i}.md")
                with open(local, "w", encoding="utf-8") as f:
                    f.write(f"正文{i}\n")
                argv += ["--file", f"docs/f{i}.md={local}"]
            code, out, err = self.run_cli(argv)
        self.assertEqual(code, 0, err)
        d = json.loads(out)
        self.assertEqual((d["inline_files"], d["blob_uploads"]), (30, 0))
        self.assertIn("逐 blob 上传 0 个", err)
        self.assertFalse([1 for m, pth, _b in self.calls
                          if pth.endswith("/git/blobs")])
        tree_body = [b for _m, pth, b in self.calls
                     if pth.endswith("/git/trees")][0]
        self.assertEqual(len(tree_body["tree"]), 30)
        self.assertTrue(all("content" in e for e in tree_body["tree"]))

    def test_push_binary_over_blob_limit_rejected_zero_request(self):
        # ops#672：逐 blob 超上限整批拒绝、零 REST，指路 git 协议
        self._push_routes()
        argv = ["push", "muse-pings", "bai10/x", "--message", "m"]
        with tempfile.TemporaryDirectory() as d:
            for i in range(connector_gh._PUSH_MAX_BLOB_UPLOADS + 1):
                local = os.path.join(d, f"b{i}.bin")
                with open(local, "wb") as f:
                    f.write(b"\x00\xff" + bytes([i]))
                argv += ["--file", f"b{i}.bin={local}"]
            code, out, err = self.run_cli(argv)
        self.assertEqual((code, out, self.calls), (1, "", []))
        self.assertIn("git 协议", err)

    def test_push_mixed_counts_blob_uploads(self):
        self._push_routes()
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "a.md")
            with open(txt, "w", encoding="utf-8") as f:
                f.write("hi\n")
            binp = os.path.join(d, "b.bin")
            with open(binp, "wb") as f:
                f.write(b"\x00\x01")
            code, out, err = self.run_cli(
                ["push", "muse-pings", "bai10/x", "--message", "m",
                 "--file", f"a.md={txt}", "--file", f"b.bin={binp}"])
        self.assertEqual(code, 0, err)
        d = json.loads(out)
        self.assertEqual((d["inline_files"], d["blob_uploads"]), (1, 1))
        self.assertIn("逐 blob 上传 1 个", err)

    # ops#713 语言门：sw 仓（REPO_LANG=ja）中文长评论/长
    # 提交信息本地拒绝零 REST；日语通过；短文本不拒；
    # 其他仓行为零变化。
    _ZH_LONG = ("[bai12] 这是一条足够长的中文评论，用来验证"
                "语言门会不会在发送之前拒绝非日语文本。")
    _JA_LONG = ("[bai12] これは十分に長い日本語のコメントです。"
                "送信前に言語ゲートで判定されます。")

    def _comment_file(self, text):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".md", delete=False) as f:
            f.write(text)
            return f.name

    def test_lang_gate_comment_sw_rejects_chinese_zero_request(self):
        code, out, err = self.run_cli(
            ["comment", "sw", "1", "--file",
             self._comment_file(self._ZH_LONG)])
        self.assertEqual((code, out, self.calls), (1, "", []))
        self.assertIn("日语", err)
        self.assertIn("零 REST", err)

    def test_lang_gate_comment_sw_japanese_and_short_pass(self):
        self.routes[("POST", "/repos/by940528-sudo/sw-2.5.1"
                             "/issues/1/comments")] = (
            201, {"html_url": "https://example/sw1"})
        for text in (self._JA_LONG, "[bai12] 修复问题"):
            code, out, err = self.run_cli(
                ["comment", "sw-2.5.1", "1", "--file",
                 self._comment_file(text)])
            self.assertEqual((code, out), (0, "https://example/sw1\n"),
                             err)

    def test_lang_gate_comment_other_repo_chinese_unchanged(self):
        self.routes[("POST", "/repos/by940528-sudo/muse-ops"
                             "/issues/713/comments")] = (
            201, {"html_url": "https://example/ops1"})
        code, out, err = self.run_cli(
            ["comment", "muse-ops", "713", "--file",
             self._comment_file(self._ZH_LONG)])
        self.assertEqual((code, out), (0, "https://example/ops1\n"), err)

    def test_lang_gate_push_sw_rejects_chinese_message_zero(self):
        with tempfile.TemporaryDirectory() as d:
            local = os.path.join(d, "a.md")
            with open(local, "w", encoding="utf-8") as f:
                f.write("hi\n")
            code, out, err = self.run_cli(
                ["push", "sw-2.5.1", "bai12/x", "--message",
                 "这是一条足够长的中文提交信息，用来验证语言门"
                 "在发送之前拒绝非日语文本",
                 "--file", f"a.md={local}"])
        self.assertEqual((code, out, self.calls), (1, "", []))
        self.assertIn("提交信息", err)

    def test_lang_gate_push_sw_japanese_message_passes(self):
        R = "/repos/by940528-sudo/sw-2.5.1"
        self.routes[("GET", R + "/git/ref/heads/bai12/x")] = (
            200, {"object": {"sha": "c1"}})
        self.routes[("GET", R + "/git/commits/c1")] = (
            200, {"tree": {"sha": "tree0"}})
        self.routes[("GET", R + "/git/trees/tree0?recursive=1")] = (
            200, {"tree": [], "truncated": False})
        self.routes[("POST", R + "/git/trees")] = (201, {"sha": "tree1"})
        self.routes[("POST", R + "/git/commits")] = (201, {"sha": "c1"})
        self.routes[("PATCH", R + "/git/refs/heads/bai12/x")] = (200, {})
        with tempfile.TemporaryDirectory() as d:
            local = os.path.join(d, "a.md")
            with open(local, "w", encoding="utf-8") as f:
                f.write("これはファイル内容です。言語門は判定しません。\n")
            code, out, err = self.run_cli(
                ["push", "sw-2.5.1", "bai12/x", "--message",
                 "[bai12] 言語ゲートのテスト用ファイルを追加する",
                 "--file", f"a.md={local}"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["readback"], "c1")

    def test_failure_nonzero_stdout_empty(self):
        self.routes[("GET", "/repos/by940528-sudo/muse-ops/issues/1")] = (
            404, {"message": "Not Found"})
        code, out, err = self.run_cli(["issue", "muse-ops", "1"])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("404", err)


if __name__ == "__main__":
    unittest.main()


