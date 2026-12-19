#!/usr/bin/env python3
"""store 写板单点行为测试（by940528-sudo/muse-ops#647 终稿第 8 条）。

验收三类行为用同一组 plan 用例在 FakeBackend 上断言：
①409 重放（plan 重读重算、不覆盖并发改动）；②业务异常直接
上抛（不重试、不落写）；③幂等重入（同 plan 重跑零新写）。
另钉 GitBackend 本地 git 落盘/冲突与 FakeBackend 影子落盘。
用法：python3 clerk/tests/store_test.py [-v]"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import store  # noqa: E402


def make_store(backend):
    return store.Store(backend, sleep=lambda attempt: None)


def append_plan(st, path, suffix, calls):
    """同一组用例的 plan：读现行内容、追加 suffix、带 sha CAS 写；
    已含 suffix 则零写（幂等重入）。"""
    def plan():
        calls.append(1)
        _st, text, sha = st.read(path)
        if text and suffix in text:
            return [], text
        return [store.Write(path, (text or "") + suffix, sha)], \
            (text or "") + suffix
    return plan


class TransactBehaviorTest(unittest.TestCase):
    def test_409_replay_rereads_and_preserves_concurrent(self):
        backend = store.FakeBackend(files={"board/1.tsv": "base\n"})
        st = make_store(backend)
        calls = []
        plan = append_plan(st, "board/1.tsv", "mine\n", calls)
        # 首轮 plan 后、落写前并发改动先落：用替身后端在首写时
        # 先改文件再回 409，模拟快照后被并发提交。
        orig_put = backend.put_contents
        state = {"raced": False}

        def racing_put(repo, path, content, message, sha=None,
                       branch=None):
            if not state["raced"]:
                state["raced"] = True
                backend.files[path] = "base\nconcurrent\n"
                return 409, {"message": "conflict"}
            return orig_put(repo, path, content, message, sha,
                            branch=branch)
        backend.put_contents = racing_put
        result = st.transact(plan, "msg", retries=3,
                             on_retry=lambda *a: None)
        self.assertEqual(len(calls), 2)  # 整轮重放
        self.assertEqual(backend.files["board/1.tsv"],
                         "base\nconcurrent\nmine\n")  # 并发改动不被覆盖
        self.assertEqual(result, "base\nconcurrent\nmine\n")

    def test_business_exception_propagates_without_retry_or_write(self):
        backend = store.FakeBackend(files={"board/1.tsv": "base\n"})
        st = make_store(backend)
        calls = []

        class Business(Exception):
            pass

        def plan():
            calls.append(1)
            raise Business("已被他人认领")

        with self.assertRaises(Business):
            st.transact(plan, "msg", retries=5,
                        on_retry=lambda *a: None)
        self.assertEqual(len(calls), 1)  # 不重试
        self.assertEqual(backend.files["board/1.tsv"], "base\n")
        self.assertEqual(backend.writes, [])

    def test_idempotent_reentry_zero_new_write(self):
        backend = store.FakeBackend(files={"board/1.tsv": "base\n"})
        st = make_store(backend)
        calls = []
        plan = append_plan(st, "board/1.tsv", "mine\n", calls)
        st.transact(plan, "msg", on_retry=lambda *a: None)
        writes_after_first = list(backend.writes)
        result = st.transact(plan, "msg", on_retry=lambda *a: None)
        self.assertEqual(backend.writes, writes_after_first)  # 零新写
        self.assertEqual(backend.files["board/1.tsv"], "base\nmine\n")
        self.assertEqual(result, "base\nmine\n")

    def test_non_conflict_write_error_raises_immediately(self):
        backend = store.FakeBackend(files={"board/1.tsv": "base\n"})
        backend.put_contents = lambda *a, **k: (403, {"message": "no"})
        st = make_store(backend)
        calls = []
        with self.assertRaises(store.WriteError) as cm:
            st.transact(append_plan(st, "board/1.tsv", "x\n", calls),
                        "msg", retries=5, on_retry=lambda *a: None)
        self.assertEqual(cm.exception.status, 403)
        self.assertEqual(len(calls), 1)

    def test_conflict_exhausted_raises_conflict_error(self):
        backend = store.FakeBackend(files={"board/1.tsv": "base\n"})
        backend.put_contents = lambda *a, **k: (409, {"message": "c"})
        st = make_store(backend)
        calls = []
        with self.assertRaises(store.ConflictError):
            st.transact(append_plan(st, "board/1.tsv", "x\n", calls),
                        "msg", retries=3, on_retry=lambda *a: None)
        self.assertEqual(len(calls), 3)

    def test_publish_conflict_replays_plan(self):
        backend = store.FakeBackend(files={"board/9.tsv": "done\n"})
        st = make_store(backend)
        calls = []

        def plan():
            calls.append(1)
            _st, text, sha = st.read("board/9.tsv")
            return ([("board-archive/9.tsv", text), ("board/9.tsv", None)],
                    {"board/9.tsv": sha}, text)
        orig_batch = backend.batch_write
        state = {"raced": False}

        def racing_batch(repo, branch, entries, message,
                         expect_shas=None):
            if not state["raced"]:
                state["raced"] = True
                backend.files["board/9.tsv"] = "done\nrounds=1\n"
                return 409, {"message": "expect mismatch"}
            return orig_batch(repo, branch, entries, message,
                              expect_shas=expect_shas)
        backend.batch_write = racing_batch
        result = st.publish(plan, "archive", retries=2,
                            on_retry=lambda *a: None)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result, "done\nrounds=1\n")  # 并发更新随副本
        self.assertEqual(backend.files["board-archive/9.tsv"],
                         "done\nrounds=1\n")
        self.assertNotIn("board/9.tsv", backend.files)


class FakeBackendShadowTest(unittest.TestCase):
    def test_root_persists_files_and_shadow_issues(self):
        with tempfile.TemporaryDirectory() as root:
            backend = store.FakeBackend(root)
            st = make_store(backend)
            st.transact(
                lambda: ([store.Write("board-shadow/1.tsv", "row\n",
                                       None)], None), "msg")
            with open(os.path.join(root, "board-shadow", "1.tsv")) as f:
                self.assertEqual(f.read(), "row\n")
            backend.post_comment("by940528-sudo/muse-ops", 647, "hi")
            _st, comments = backend.list_comments(
                "by940528-sudo/muse-ops", 647)
            self.assertEqual(comments, [{"body": "hi"}])
            self.assertTrue(os.path.exists(os.path.join(
                root, "clerk-issues-shadow", "muse-ops", "647.json")))


class GitBackendTest(unittest.TestCase):
    def _repo(self):
        tmp = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "-b", "main", tmp],
                       check=True)
        subprocess.run(["git", "-C", tmp, "config", "user.email", "t@t"],
                       check=True)
        subprocess.run(["git", "-C", tmp, "config", "user.name", "t"],
                       check=True)
        with open(os.path.join(tmp, "board.txt"), "w") as f:
            f.write("base\n")
        subprocess.run(["git", "-C", tmp, "add", "."], check=True)
        subprocess.run(["git", "-C", tmp, "commit", "-qm", "init"],
                       check=True)
        return tmp

    def test_local_git_write_and_cas_conflict(self):
        root = self._repo()
        backend = store.GitBackend(root, push=False, ident="test")
        st = make_store(backend)
        _st, text, sha = st.read("board.txt")
        self.assertEqual((text, sha), ("base\n", store.blob_sha("base\n")))
        st.transact(lambda: ([store.Write("board.txt", "next\n", sha)],
                             None), "msg")
        out = subprocess.check_output(
            ["git", "-C", root, "show", "main:board.txt"], text=True)
        self.assertEqual(out, "next\n")
        # 旧 sha 再写必撞 409（CAS），不覆盖
        status, _data = backend.put_contents(
            store.REPO, "board.txt", "stale\n", "msg", sha)
        self.assertEqual(status, 409)
        # 新建撞已有 422
        status, _data = backend.put_contents(
            store.REPO, "board.txt", "x\n", "msg", None)
        self.assertEqual(status, 422)


if __name__ == "__main__":
    unittest.main()
