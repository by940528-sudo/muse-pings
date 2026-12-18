#!/usr/bin/env python3
"""ghclient 打点夹具（by940528-sudo/muse-ops#487 子单 C，板行 3213）。

覆盖验收口径：已知次数的 ghclient 调用（含一次 Git Data 批量
提交）后，戳增量 peek_stamp_delta 与调用数逐桶对账一致；打点
零新增 REST（一次调用只发一次请求）；同一调用只入一账（ghclient
不另记）；批量提交重跑幂等（新树同基树不建空提交）；新建分支
路径（含新树同基树 changed=True）；保留基树既有 mode 不剥
100755、显式 mode 覆盖、非法 mode 零调用拒绝、基树 truncated
未显式 mode 拒绝；expect_shas 并发模拟（板行 3364）：备料后
基树被并发改动报错零写入、全符正常提交（含期望 None 防撞
并发新建）、不传旧行为不变、truncated 读不到 fail-closed
（含期望 None 不放行、已读回相符不误拦）、非 blob 条目
不读作不存在、非法形态零调用拒绝、CLI 清单透传；CLI
缺参/缺键收口非零
退出不裸抛；错误步抛
GhError 不静默跳过；git/ref/ 分桶折叠。
用法：python3 clerk/tests/ghclient_test.py [-v]"""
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

import ghclient  # noqa: E402
import team_transport as transport  # noqa: E402

REPO = "by940528-sudo/muse-pings"
BASE_SHA = "a" * 40
BASE_TREE = "b" * 40
NEW_TREE = "c" * 40
NEW_SHA = "d" * 40


def headers():
    return {"x-ratelimit-used": "10", "x-ratelimit-remaining": "4990",
            "x-ratelimit-reset": "9999999999"}


class FakeGitHub:
    """按 (method, path 后缀) 回放 Git Data 流程，记录每次请求。"""

    def __init__(self, tree_sha=NEW_TREE, branch_exists=True,
                 truncated=False, extra_tree=()):
        self.opens = []
        self.bodies = []
        self.tree_sha = tree_sha
        self.branch_exists = branch_exists
        self.truncated = truncated
        self.extra_tree = list(extra_tree)

    def open(self, request, timeout=None):
        url = request.full_url
        method = request.get_method()
        self.opens.append((method, url))
        self.bodies.append(json.loads(request.data)
                             if request.data else None)
        path = url.split(f"/repos/{REPO}/", 1)[-1].split("?", 1)[0]
        routes = {
            ("GET", "git/ref/heads/work/x"):
                (200, {"object": {"sha": BASE_SHA}})
                if self.branch_exists else (404, {"message": "Not Found"}),
            ("GET", "git/ref/heads/main"):
                (200, {"object": {"sha": BASE_SHA}}),
            ("GET", f"git/commits/{BASE_SHA}"):
                (200, {"tree": {"sha": BASE_TREE}}),
            ("GET", f"git/trees/{BASE_TREE}"):
                (200, {"sha": BASE_TREE, "truncated": self.truncated,
                       "tree": [
                           {"path": "a.md", "mode": "100755",
                            "type": "blob", "sha": "e" * 40},
                           {"path": "b.md", "mode": "100644",
                            "type": "blob", "sha": "f" * 40}]
                       + self.extra_tree}),
            ("POST", "git/trees"): (201, {"sha": self.tree_sha}),
            ("POST", "git/commits"): (201, {"sha": NEW_SHA}),
            ("PATCH", "git/refs/heads/work/x"):
                (200, {"object": {"sha": NEW_SHA}}),
            ("POST", "git/refs"): (201, {"object": {"sha": NEW_SHA}}),
            ("GET", "issues/487"): (200, {"number": 487}),
        }
        status, payload = routes.get((method, path),
                                     (500, {"message": f"unrouted {path}"}))
        if status >= 400:
            err = urllib.error.HTTPError(url, status, "err", headers(), None)
            err.read = lambda: json.dumps(payload).encode()
            raise err
        return _Resp(status, payload)


class _Resp:
    def __init__(self, status, payload):
        self.status, self._payload = status, payload
        self.headers = headers()

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class GhclientTest(unittest.TestCase):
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

    def run_with(self, fake, fn):
        with mock.patch("urllib.request.build_opener", return_value=fake):
            return fn()

    def test_batch_commit_counts_each_call_once(self):
        fake = FakeGitHub()
        result = self.run_with(fake, lambda: ghclient.batch_commit(
            REPO, "work/x", {"a.md": "x", "b.md": None}, "msg"))
        self.assertEqual(result, {"changed": True, "commit": NEW_SHA,
                                  "tree": NEW_TREE, "branch": "work/x"})
        # 读 ref＋读 commit＋读基树＋建树＋建 commit＋更新 ref
        # ＝6 次请求，打点零新增（请求数即调用数），逐桶对账：
        self.assertEqual(len(fake.opens), 6)
        delta, _, _, _ = transport.peek_stamp_delta()
        self.assertEqual(delta, {
            "member|GET git/ref/{ref}@muse-pings": 1,
            "member|GET git/commits/{sha}@muse-pings": 1,
            "member|GET git/trees/{sha}@muse-pings": 1,
            "member|POST git/trees@muse-pings": 1,
            "member|POST git/commits@muse-pings": 1,
            "member|PATCH git/refs/{ref}@muse-pings": 1,
        })
        self.assertEqual(sum(delta.values()), len(fake.opens))
        # a.md 基树为 100755、未显式给 mode：原样保留不剥；
        # b.md 删除条目带基树 mode。
        entries = {e["path"]: e for e in fake.bodies[3]["tree"]}
        self.assertEqual(entries["a.md"]["mode"], "100755")
        self.assertEqual(entries["b.md"]["mode"], "100644")
        self.assertIsNone(entries["b.md"]["sha"])

    def test_plain_call_counts_once_no_double_ledger(self):
        # 裸 REST 正路是传输层登记接口（ops#609 R1 删 ghclient
        # call_api/call_root 别名）：一次调用入账恰一次。
        self.assertFalse(hasattr(ghclient, "call_api"))
        self.assertFalse(hasattr(ghclient, "call_root"))
        fake = FakeGitHub()
        status, _ = self.run_with(
            fake, lambda: transport.call_api("GET", REPO, "issues/487"))
        self.assertEqual(status, 200)
        self.assertEqual(len(fake.opens), 1)
        delta, _, _, _ = transport.peek_stamp_delta()
        self.assertEqual(delta, {"member|GET issues/{n}@muse-pings": 1})

    def test_rerun_idempotent_no_empty_commit(self):
        fake = FakeGitHub(tree_sha=BASE_TREE)
        result = self.run_with(fake, lambda: ghclient.batch_commit(
            REPO, "work/x", {"a.md": "x"}, "msg"))
        self.assertEqual(result["changed"], False)
        self.assertEqual(result["commit"], BASE_SHA)
        # 停在 trees 步：4 次请求，无 commits/refs 写调用。
        self.assertEqual([m for m, _ in fake.opens],
                         ["GET", "GET", "GET", "POST"])
        delta, _, _, _ = transport.peek_stamp_delta()
        self.assertEqual(sum(delta.values()), 4)

    def test_new_branch_from_base(self):
        fake = FakeGitHub(branch_exists=False)
        result = self.run_with(fake, lambda: ghclient.batch_commit(
            REPO, "work/x", {"a.md": "x"}, "msg", base_branch="main"))
        self.assertTrue(result["changed"])
        # 读目标 ref(404 也入账)＋读基 ref＋读 commit＋读基树＋
        # 建树＋建 commit＋建 ref＝7 次，逐次入账不漏 404。
        self.assertEqual(len(fake.opens), 7)
        delta, _, _, _ = transport.peek_stamp_delta()
        self.assertEqual(delta["member|GET git/ref/{ref}@muse-pings"], 2)
        self.assertEqual(delta["member|POST git/refs@muse-pings"], 1)
        self.assertEqual(sum(delta.values()), 7)

    def test_error_step_raises_not_silent(self):
        fake = FakeGitHub(branch_exists=False)
        with self.assertRaises(ghclient.GhError) as ctx:
            self.run_with(fake, lambda: ghclient.batch_commit(
                REPO, "work/x", {"a.md": "x"}, "msg"))
        self.assertEqual(ctx.exception.status, 404)

    def test_explicit_mode_overrides_and_new_file_default(self):
        fake = FakeGitHub()
        self.run_with(fake, lambda: ghclient.batch_commit(
            REPO, "work/x",
            {"a.md": {"content": "x", "mode": "100644"},
             "c.sh": {"content": "y", "mode": "100755"},
             "d.md": "z"}, "msg"))
        entries = {e["path"]: e for e in fake.bodies[3]["tree"]}
        self.assertEqual(entries["a.md"]["mode"], "100644")
        self.assertEqual(entries["c.sh"]["mode"], "100755")
        self.assertEqual(entries["d.md"]["mode"], "100644")

    def test_invalid_mode_rejected_before_any_call(self):
        fake = FakeGitHub()
        with self.assertRaises(ValueError):
            self.run_with(fake, lambda: ghclient.batch_commit(
                REPO, "work/x",
                {"a.md": {"content": "x", "mode": "100664"}}, "msg"))
        self.assertEqual(fake.opens, [])

    def test_truncated_base_tree_requires_explicit_mode(self):
        fake = FakeGitHub(truncated=True)
        with self.assertRaises(ValueError):
            self.run_with(fake, lambda: ghclient.batch_commit(
                REPO, "work/x", {"a.md": "x"}, "msg"))
        # 停在读基树步：3 次请求，未建树。
        self.assertEqual([m for m, _ in fake.opens],
                         ["GET", "GET", "GET"])

    def test_new_branch_same_tree_changed_true(self):
        fake = FakeGitHub(tree_sha=BASE_TREE, branch_exists=False)
        result = self.run_with(fake, lambda: ghclient.batch_commit(
            REPO, "work/x", {"a.md": "x"}, "msg", base_branch="main"))
        # ref 确已创建：commit 未动但 changed=True。
        self.assertEqual(result, {"changed": True, "commit": BASE_SHA,
                                  "tree": BASE_TREE, "branch": "work/x"})
        self.assertEqual(len(fake.opens), 6)
        delta, _, _, _ = transport.peek_stamp_delta()
        self.assertEqual(sum(delta.values()), 6)

    def test_cli_missing_args_no_traceback(self):
        self.assertEqual(ghclient.main(["ghclient.py", "batch"]), 2)
        self.assertEqual(
            ghclient.main(["ghclient.py", "batch", "/nonexistent.json"]), 2)
        spec = os.path.join(self.tmp.name, "spec.json")
        with open(spec, "w", encoding="utf-8") as f:
            json.dump({"repo": REPO}, f)
        self.assertEqual(ghclient.main(["ghclient.py", "batch", spec]), 2)
        self.assertEqual(ghclient.main(["ghclient.py"]), 2)
        self.assertEqual(ghclient.main(
            ["ghclient.py", "GET", REPO, "issues/487",
             "--body-file"]), 2)

    def test_empty_files_rejected_before_any_call(self):
        fake = FakeGitHub()
        with self.assertRaises(ValueError):
            self.run_with(fake, lambda: ghclient.batch_commit(
                REPO, "work/x", {}, "msg"))
        self.assertEqual(fake.opens, [])

    def test_expect_shas_concurrent_change_zero_write(self):
        # 备料时 a.md 为 0*40，落盘前基树已是 e*40（并发改过）：
        # 409 报错指出 path/期望/实际，且只有 GET、零写入。
        fake = FakeGitHub()
        with self.assertRaises(ghclient.GhError) as ctx:
            self.run_with(fake, lambda: ghclient.batch_commit(
                REPO, "work/x", {"a.md": "stale"}, "msg",
                expect_shas={"a.md": "0" * 40, "b.md": "f" * 40}))
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.data["expect_shas_mismatch"],
                         [{"path": "a.md", "expected": "0" * 40,
                           "actual": "e" * 40}])
        self.assertEqual([m for m, _ in fake.opens],
                         ["GET", "GET", "GET"])

    def test_expect_shas_all_match_commits(self):
        # 全符（含 c.md 期望 None＝备料时不存在）正常提交；
        # 核对复用既有基树读，仍 6 次请求零新增 REST；
        # ref 更新明写 force=False 护核对后窗口。
        fake = FakeGitHub()
        result = self.run_with(fake, lambda: ghclient.batch_commit(
            REPO, "work/x", {"a.md": "x", "c.md": "y"}, "msg",
            expect_shas={"a.md": "e" * 40, "c.md": None}))
        self.assertTrue(result["changed"])
        self.assertEqual(len(fake.opens), 6)
        self.assertEqual(fake.bodies[5],
                         {"sha": NEW_SHA, "force": False})

    def test_expect_shas_absent_old_behavior(self):
        # 不传 expect_shas：旧行为不变，基底已前进也照常覆盖
        # （向后兼容，核对是调用方 opt-in）。
        fake = FakeGitHub()
        result = self.run_with(fake, lambda: ghclient.batch_commit(
            REPO, "work/x", {"a.md": "stale"}, "msg"))
        self.assertTrue(result["changed"])
        self.assertEqual(len(fake.opens), 6)

    def test_expect_shas_truncated_unreadable_fail_closed(self):
        # truncated 且期望路径读不到：即使显式 mode 绕过 mode
        # 拒绝，expect 核对仍 fail-closed 零写入。
        fake = FakeGitHub(truncated=True)
        with self.assertRaises(ghclient.GhError) as ctx:
            self.run_with(fake, lambda: ghclient.batch_commit(
                REPO, "work/x",
                {"z.md": {"content": "x", "mode": "100644"}}, "msg",
                expect_shas={"z.md": "1" * 40}))
        self.assertEqual(ctx.exception.status, 409)
        self.assertTrue(ctx.exception.data["base_tree_truncated"])
        self.assertEqual([m for m, _ in fake.opens],
                         ["GET", "GET", "GET"])

    def test_expect_shas_truncated_none_expect_fail_closed(self):
        # truncated＋期望 None（备料时不存在）＋显式 mode：
        # 路径未读回时读不到≠确实不存在，截断面外可能已被
        # 并发新建，一律 409 零写入，不许 None==None 放行。
        fake = FakeGitHub(truncated=True)
        with self.assertRaises(ghclient.GhError) as ctx:
            self.run_with(fake, lambda: ghclient.batch_commit(
                REPO, "work/x",
                {"z.md": {"content": "x", "mode": "100644"}}, "msg",
                expect_shas={"z.md": None}))
        self.assertEqual(ctx.exception.status, 409)
        self.assertTrue(ctx.exception.data["base_tree_truncated"])
        self.assertEqual(ctx.exception.data["expect_shas_mismatch"],
                         [{"path": "z.md", "expected": None,
                           "actual": None}])
        self.assertEqual([m for m, _ in fake.opens],
                         ["GET", "GET", "GET"])

    def test_expect_shas_truncated_read_back_match_commits(self):
        # truncated 但期望路径已读回且 sha 相符：正常提交，
        # 防 fail-closed 修过头误拦可核对路径。
        fake = FakeGitHub(truncated=True)
        result = self.run_with(fake, lambda: ghclient.batch_commit(
            REPO, "work/x",
            {"a.md": {"content": "x", "mode": "100755"}}, "msg",
            expect_shas={"a.md": "e" * 40}))
        self.assertTrue(result["changed"])
        self.assertEqual(len(fake.opens), 6)

    def test_expect_shas_non_blob_entry_not_absent(self):
        # 期望 None 的路径现为 tree/commit 条目：算已存在、
        # 判不符零写入，不读作不存在（同形漏检）。
        for entry_type, mode in (("tree", "040000"),
                                 ("commit", "160000")):
            fake = FakeGitHub(extra_tree=[
                {"path": "c.md", "mode": mode,
                 "type": entry_type, "sha": "9" * 40}])
            with self.assertRaises(ghclient.GhError) as ctx:
                self.run_with(fake, lambda: ghclient.batch_commit(
                    REPO, "work/x", {"c.md": "x"}, "msg",
                    expect_shas={"c.md": None}))
            self.assertEqual(ctx.exception.status, 409)
            self.assertEqual(
                ctx.exception.data["expect_shas_mismatch"],
                [{"path": "c.md", "expected": None,
                  "actual": "9" * 40, "actual_type": entry_type}])
            self.assertEqual([m for m, _ in fake.opens],
                             ["GET", "GET", "GET"])

    def test_expect_shas_invalid_rejected_before_any_call(self):
        fake = FakeGitHub()
        for bad in (["a.md"], {"a.md": 123}, {"": "e" * 40}):
            with self.assertRaises(ValueError):
                self.run_with(fake, lambda bad=bad: ghclient.batch_commit(
                    REPO, "work/x", {"a.md": "x"}, "msg",
                    expect_shas=bad))
        self.assertEqual(fake.opens, [])

    def test_cli_manifest_passes_expect_shas(self):
        spec = os.path.join(self.tmp.name, "spec.json")
        with open(spec, "w", encoding="utf-8") as f:
            json.dump({"repo": REPO, "branch": "work/x",
                       "files": {"a.md": "stale"}, "message": "msg",
                       "expect_shas": {"a.md": "0" * 40}}, f)
        fake = FakeGitHub()
        rc = self.run_with(
            fake, lambda: ghclient.main(["ghclient.py", "batch", spec]))
        self.assertEqual(rc, 1)  # 409 收口非零，不裸抛
        self.assertEqual([m for m, _ in fake.opens],
                         ["GET", "GET", "GET"])
        with open(spec, "w", encoding="utf-8") as f:
            json.dump({"repo": REPO, "branch": "work/x",
                       "files": {"a.md": "x"}, "message": "msg",
                       "expect_shas": {"a.md": "e" * 40}}, f)
        fake = FakeGitHub()
        rc = self.run_with(
            fake, lambda: ghclient.main(["ghclient.py", "batch", spec]))
        self.assertEqual(rc, 0)
        self.assertEqual(len(fake.opens), 6)


if __name__ == "__main__":
    unittest.main()
