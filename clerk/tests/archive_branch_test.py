#!/usr/bin/env python3
"""board-archive 迁 archive 孤儿分支行为断言（ops#658）。

断言钉行为：归档行自 archive 分支读（全集/子集/单行/id 集）、
read_board_state archived_ids 走归档分支、schema 版本合并
main 历史与 archive 分支且迁移版去重、worldio 归档子集默认
读 origin/archive、clerk 归档写入按路径分流两分支。
"""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import archiveio
import schema  # noqa: E402
import worldio  # noqa: E402


def _row(rid, ref="ops#658", state="done", owner="bai15"):
    return {"id": rid, "owner": owner, "state": state,
            "blocked_by": [], "lease_until": 0, "gen": 2,
            "ref": ref, "title": f"归档行{rid}", "updated": 100 + rid,
            "kind": "work", "src": "", "due": 0, "holder": "",
            "meta": "", "branch": "", "next": "", "wo": ""}


class ArchiveBranchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.git("init", "-q", "-b", "main", self.root)
        self.git("config", "user.email", "t@t")
        self.git("config", "user.name", "t")
        with open(os.path.join(self.root, "README.md"), "w") as f:
            f.write("x\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "main")
        # board 孤儿分支：活板正本（ops#685 第三步）
        self.git("checkout", "-q", "--orphan", "board")
        self.git("rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(self.root, "board"))
        self._write("board/9.tsv", _row(9, state="ready"))
        self.git("add", "-A")
        self.git("commit", "-qm", "board")
        # archive 孤儿分支：只有 board-archive/ 树
        self.git("checkout", "-q", "--orphan", "archive")
        self.git("rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(self.root, "board-archive"))
        self._write("board-archive/7.tsv", _row(7))
        self._write("board-archive/8.tsv", _row(8, ref="ops#999"))
        self.git("add", "-A")
        self.git("commit", "-qm", "archive")
        self.git("checkout", "-q", "main")
        self.git("remote", "add", "origin", self.root)
        self.git("fetch", "-q", "origin",
                 "+refs/heads/main:refs/remotes/origin/main",
                 "+refs/heads/board:refs/remotes/origin/board",
                 "+refs/heads/archive:refs/remotes/origin/archive")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", "-C", self.root] + list(args),
                       check=True, capture_output=True)

    def _write(self, path, row):
        with open(os.path.join(self.root, path), "w") as f:
            f.write(schema.dump_row(row))

    def test_load_archive_rows_branch(self):
        rows = archiveio.load_archive_rows(self.root)
        self.assertEqual([r["id"] for r in rows], [7, 8])
        self.assertEqual(
            [r["id"] for r in
             archiveio.load_archive_rows(self.root, ids=[8])], [8])
        self.assertEqual(archiveio.archive_row(self.root, 7)["ref"],
                         "ops#658")
        self.assertIsNone(archiveio.archive_row(self.root, 42))
        self.assertEqual(archiveio.archived_ids_branch(self.root), {7, 8})

    def test_read_board_state_archived_ids(self):
        state = schema.read_board_state(self.root)
        self.assertEqual([r["id"] for r in state["rows"]], [9])
        self.assertEqual(state["archived_ids"], {7, 8})

    def test_missing_archive_ref_fail_closed(self):
        self.git("branch", "-qD", "archive")
        self.git("update-ref", "-d", "refs/remotes/origin/archive")
        with self.assertRaises(RuntimeError):
            archiveio.load_archive_rows(self.root)
        with self.assertRaises(RuntimeError):
            archiveio.archived_ids_branch(self.root)
        with self.assertRaises(RuntimeError):
            schema.read_board_state(self.root)

    def test_worldio_archived_subset_default_ref(self):
        rows, deg = worldio.read_archived_board_git(
            self.root, {"ops#658"})
        self.assertEqual(deg, [])
        self.assertEqual([r["id"] for r in rows], [7])

    def test_boardhist_versions_merge_and_dedupe(self):
        # 行 7 只在 archive 分支：版本一版
        versions = schema.row_versions(self.root, 7)
        self.assertEqual([r["id"] for _e, r in versions if r], [7])
        # 行 9 只在 board 分支活板
        versions = schema.row_versions(self.root, 9)
        self.assertEqual([r["state"] for _e, r in versions if r],
                         ["ready"])


class ArchiveWriteSplitTest(unittest.TestCase):
    def test_batch_archive_split_by_path(self):
        from reconciler import entry as clerk_routing
        entries = [("board-archive/7.tsv", "x"), ("board/7.tsv", None),
                   ("board-archive/8.tsv", "y"), ("board/8.tsv", None)]
        arch, board = clerk_routing.archive_batch_split(entries)
        self.assertEqual(arch, [("board-archive/7.tsv", "x"),
                                ("board-archive/8.tsv", "y")])
        self.assertEqual(board, [("board/7.tsv", None),
                                 ("board/8.tsv", None)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
