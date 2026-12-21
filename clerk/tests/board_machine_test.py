#!/usr/bin/env python3
"""活板迁孤儿分支第二步 2b 机器面断言：写目标随 board 分支
在/缺席、unknown fail-closed、main 独有行物化/归档、巡查
提交只碰触碰路径、FakeBackend 分支维度；5981 已归档旧
副本双面清扫与归档同批删 main 副本。断言钉行为不钉
形状。"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)

import boardio  # noqa: E402
import patrol  # noqa: E402
import schema  # noqa: E402
import store  # noqa: E402
from reconciler import apply as apply_mod  # noqa: E402


def row(rid, title="x", updated=10, state="ready", gen=1):
    return {"id": rid, "owner": "pool", "state": state,
            "blocked_by": [], "lease_until": 0, "gen": gen,
            "ref": "ops#685", "title": title, "updated": updated,
            "kind": "work", "src": "", "due": 0, "holder": "",
            "meta": "", "branch": "", "next": "", "wo": ""}


def git(repo, *args):
    subprocess.run(["git", "-C", repo] + list(args),
                   check=True, capture_output=True)


def git_out(repo, *args):
    return subprocess.run(["git", "-C", repo] + list(args),
                          check=True, capture_output=True,
                          text=True).stdout.strip()


def make_repo(with_board=True):
    """main(board/1 main版、board/2 main独有)＋可选孤儿
    board(board/1 孤儿新版、board/3 孤儿独有)；origin 指
    向自身。返回仓根。"""
    tmp = tempfile.mkdtemp()
    subprocess.run(["git", "init", "-q", "-b", "main", tmp],
                   check=True, capture_output=True)
    git(tmp, "config", "user.email", "t@t")
    git(tmp, "config", "user.name", "t")
    os.makedirs(os.path.join(tmp, "board"))
    for r in (row(1, "main版"), row(2, "main独有")):
        with open(os.path.join(tmp, "board", f"{r['id']}.tsv"),
                  "w") as f:
            f.write(schema.dump_row(r))
    git(tmp, "add", "-A")
    git(tmp, "commit", "-qm", "main board")
    if with_board:
        git(tmp, "checkout", "-q", "--orphan", "board")
        git(tmp, "rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(tmp, "board"))
        for r in (row(1, "孤儿新版", updated=20), row(3, "孤儿独有")):
            with open(os.path.join(tmp, "board", f"{r['id']}.tsv"),
                      "w") as f:
                f.write(schema.dump_row(r))
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "orphan board")
        git(tmp, "checkout", "-q", "main")
    git(tmp, "remote", "add", "origin", tmp)
    return tmp


class MachineSnapshotTest(unittest.TestCase):
    def test_present_merges_and_main_only(self):
        tmp = make_repo()
        main_rows = schema.load_board_dir(os.path.join(tmp, "board"))
        snap = boardio.machine_snapshot(tmp, main_rows, {}, set(), [])
        self.assertEqual(snap["write_branch"], "board")
        self.assertEqual({r["id"]: r["title"] for r in snap["rows"]},
                         {1: "孤儿新版", 2: "main独有", 3: "孤儿独有"})
        self.assertEqual(snap["main_only_ids"], {2})
        self.assertIn("board/1.tsv", snap["shas"])
        self.assertNotIn("board/2.tsv", snap["shas"])

    def test_absent_is_main(self):
        tmp = make_repo(with_board=False)
        main_rows = schema.load_board_dir(os.path.join(tmp, "board"))
        snap = boardio.machine_snapshot(tmp, main_rows, {}, set(), [])
        self.assertEqual(snap["write_branch"], "main")
        self.assertEqual([r["id"] for r in snap["rows"]], [1, 2])

    def test_unknown_when_remote_unreachable(self):
        tmp = make_repo(with_board=False)
        git(tmp, "remote", "set-url", "origin",
            os.path.join(tmp, "no-such-remote"))
        snap = boardio.machine_snapshot(tmp, [], {}, set(), [])
        self.assertEqual(snap["write_branch"], "unknown")


class ApplyBranchTest(unittest.TestCase):
    def _applier(self, backend):
        ap = apply_mod.ActionApplier(store.Store(backend), board_branch="main")
        ap.board_branch = "board"
        return ap

    def test_new_and_update_land_on_board_branch(self):
        backend = store.FakeBackend(files={
            "board:board/1.tsv": schema.dump_row(row(1))})
        ap = self._applier(backend)
        shas = {"board/1.tsv": store.blob_sha(
            backend.files["board:board/1.tsv"])}
        result = ap.apply(
            [{"writes": True,
              "update": {"id": 1, "set": {"title": "改后"}}},
             {"writes": True, "row": row(5, "新行")}],
            [row(1)], shas, now=100)
        self.assertEqual(result["failed"], [])
        self.assertIn("board:board/1.tsv", backend.files)
        self.assertIn("board:board/2.tsv", backend.files)  # id 顺延分配
        self.assertNotIn("board/1.tsv", backend.files)
        self.assertEqual(set(backend.write_branches), {"board"})

    def test_main_only_archive_copy_only(self):
        backend = store.FakeBackend(files={
            "board/2.tsv": schema.dump_row(row(2, state="done"))})
        ap = self._applier(backend)
        ap.main_only_ids = {2}
        result = ap.apply([{"writes": True, "archive": 2}],
                          [row(2, state="done")], {}, now=100)
        self.assertEqual(result["failed"], [])
        self.assertEqual(result["archived"], [2])
        self.assertIn("archive:board-archive/2.tsv", backend.files)
        # main 原件不删（墓碑过滤），孤儿面无删除写
        self.assertIn("board/2.tsv", backend.files)
        self.assertNotIn("board:board/2.tsv", backend.files)

    def test_transfer_stays_main(self):
        backend = store.FakeBackend(files={"transfer/x.txt": "x"})
        ap = self._applier(backend)
        result = ap.apply(
            [{"writes": True,
              "delete_file": {"path": "transfer/x.txt",
                              "sha": store.blob_sha("x")}}],
            [], {}, now=100)
        self.assertEqual(result["deleted"], ["transfer/x.txt"])
        self.assertEqual(backend.write_branches, ["main"])


class PatrolBoardTest(unittest.TestCase):
    def test_materialize_and_commit_touched_only(self):
        tmp = make_repo()
        self.assertEqual(patrol.materialize_board(tmp, []), "board")
        names = sorted(os.listdir(os.path.join(tmp, "board")))
        self.assertEqual(names, ["1.tsv", "2.tsv", "3.tsv"])
        with open(os.path.join(tmp, "board", "1.tsv")) as f:
            self.assertIn("孤儿新版", f.read())
        # 巡查改一行后提交：main 独有行物化 create＋改行，
        # 全部落 board 分支，main 树不动
        git(tmp, "fetch", "-q", "origin", "main")
        main_head = git_out(tmp, "rev-parse", "origin/main")
        with open(os.path.join(tmp, "board", "3.tsv"), "w") as f:
            f.write(schema.dump_row(row(3, "巡查改", updated=30)))
        self.assertEqual(patrol.commit_board(tmp), 0)
        self.assertEqual(git_out(tmp, "rev-parse", "origin/main"),
                         main_head)
        tree = git_out(tmp, "ls-tree", "-r", "--name-only",
                       "origin/board").splitlines()
        self.assertEqual(sorted(tree),
                         ["board/1.tsv", "board/2.tsv", "board/3.tsv"])
        self.assertIn("巡查改", git_out(
            tmp, "show", "origin/board:board/3.tsv"))
        self.assertIn("main独有", git_out(
            tmp, "show", "origin/board:board/2.tsv"))

    def test_materialize_drops_archived_stale_main_copy(self):
        # 墓碑回归：main 独有行 2 为归档前旧 ready 副本
        # （归档版 gen2 done），物化不得把它写进孤儿面
        # 复活；合并行只剩 1/3。
        tmp = make_repo()
        arch = [row(2, "归档版", updated=20, state="done",
                    gen=2)]
        self.assertEqual(patrol.materialize_board(tmp, arch),
                         "board")
        names = sorted(os.listdir(os.path.join(tmp, "board")))
        self.assertEqual(names, ["1.tsv", "3.tsv"])

    def test_commit_conflict_abandons_not_overwrite(self):
        tmp = make_repo()
        self.assertEqual(patrol.materialize_board(tmp, []), "board")
        with open(os.path.join(tmp, "board", "3.tsv"), "w") as f:
            f.write(schema.dump_row(row(3, "巡查改", updated=30)))
        # 并发写者先落 board 分支同行：提交须撞快照 expect
        # 整轮放弃，不得以提交时树 sha 覆盖并发版。
        backend = store.GitBackend(tmp, ident="t")
        cur = schema.dump_row(row(3, "孤儿独有"))
        st, _ = backend.batch_write(
            "r", "board",
            [("board/3.tsv", schema.dump_row(row(3, "并发改", updated=40)))],
            "concurrent", expect_shas={"board/3.tsv": store.blob_sha(cur)})
        self.assertIn(st, (200, 201))
        self.assertEqual(patrol.commit_board(tmp), 0)
        git(tmp, "fetch", "-q", "origin", "board")
        self.assertIn("并发改", git_out(
            tmp, "show", "origin/board:board/3.tsv"))

    def test_commit_absent_lands_main(self):
        tmp = make_repo(with_board=False)
        # origin 指向自身时模拟 Actions detached checkout：
        # 允许 push 更新当前分支（生产 GitBackend 推 main 同路）
        git(tmp, "checkout", "-q", "--detach", "main")
        self.assertEqual(patrol.materialize_board(tmp, []), "main")
        with open(os.path.join(tmp, "board", "2.tsv"), "w") as f:
            f.write(schema.dump_row(row(2, "巡查改", updated=30)))
        self.assertEqual(patrol.commit_board(tmp), 0)
        git(tmp, "fetch", "-q", "origin", "main")
        self.assertIn("巡查改", git_out(
            tmp, "show", "origin/main:board/2.tsv"))


class CriticRegressionTest(unittest.TestCase):
    def test_archive_batch_main_only_conflict_retry(self):
        # archive 段首撞 409 重试：main 独有标记贯穿，不生成
        # 向 board 分支的删除条目，副本不被清。
        class Flaky(store.FakeBackend):
            def __init__(self):
                super().__init__(files={
                    "board/2.tsv": schema.dump_row(row(2, state="done"))})
                self.calls = 0
            def batch_write(self, repo, branch, entries, message,
                            expect_shas=None):
                self.calls += 1
                if self.calls == 1:
                    return 409, {"message": "conflict"}
                return super().batch_write(repo, branch, entries,
                                           message, expect_shas)
        backend = Flaky()
        ap = apply_mod.ActionApplier(store.Store(backend),
                                     board_branch="board")
        ap.main_only_ids = {2}
        result = ap.apply([{"writes": True, "archive": 2}],
                          [row(2, state="done")], {}, now=100)
        self.assertEqual(result["archived"], [2], result)
        self.assertIn("archive:board-archive/2.tsv", backend.files)
        self.assertIn("board/2.tsv", backend.files)

    def test_archive_one_main_only_no_keyerror(self):
        backend = store.FakeBackend(files={
            "board/2.tsv": schema.dump_row(row(2, state="done"))})
        ap = apply_mod.ActionApplier(store.Store(backend),
                                     board_branch="board")
        ap.main_only_ids = {2}
        ok, fail = ap._archive_one(row(2, state="done"), {})
        self.assertTrue(ok, fail)
        self.assertIn("archive:board-archive/2.tsv", backend.files)

    def test_main_won_cas_mismatch_blocks_write(self):
        backend = store.FakeBackend(files={
            "board/2.tsv": schema.dump_row(row(2, "并发新版", updated=99))})
        ap = apply_mod.ActionApplier(store.Store(backend),
                                     board_branch="board")
        ap.main_only_ids = {2}
        ap.main_won_ids = {2}
        ap.main_shas = {"board/2.tsv": store.blob_sha(
            schema.dump_row(row(2, "快照旧版")))}
        result = ap.apply(
            [{"writes": True,
              "update": {"id": 2, "set": {"title": "机器改"}}}],
            [row(2, "快照旧版")], {}, now=100)
        self.assertEqual(result["failed"], [2])
        self.assertNotIn("board:board/2.tsv", backend.files)

    def test_unknown_board_branch_apply_refused(self):
        ap = apply_mod.ActionApplier(store.Store(store.FakeBackend()))
        with self.assertRaises(store.WriteError):
            ap.apply([], [], {}, now=100)

    def test_commit_without_manifest_refused(self):
        tmp = make_repo()
        self.assertEqual(patrol.commit_board(tmp), 2)

    def test_bad_orphan_file_fail_closed(self):
        tmp = make_repo()
        git(tmp, "checkout", "-q", "board")
        with open(os.path.join(tmp, "board", "9.tsv"), "w") as f:
            f.write("not-a-board-row\n")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "bad row")
        git(tmp, "checkout", "-q", "main")
        with self.assertRaises(RuntimeError):
            patrol.materialize_board(tmp, [])

    def test_cli_command_unknown_and_board(self):
        from reconciler.commands import cli_command
        vals = {"--ref": "ops#685", "--reason": "", "--idem": "",
                "--pr-head": "", "--target": "", "--request": "",
                "--default": "", "--deadline-sec": "", "--object": "",
                "--action": "", "--who": ""}
        backend = store.FakeBackend()
        rc = cli_command("bai12", ["command", "ready"], dict(vals),
                         False, lambda: ([], {}, {}, {}),
                         store.Store(backend), [], 100,
                         board_target=lambda: ("unknown", {}, set()))
        self.assertEqual(rc, 1)
        self.assertEqual(backend.files, {})


class FakeBackendBranchTest(unittest.TestCase):
    def test_same_path_different_branch_isolated(self):
        backend = store.FakeBackend(files={"board/1.tsv": "main\n"})
        st, _ = backend.put_contents(
            "r", "board/1.tsv", "board\n", "m", branch="board")
        self.assertEqual(st, 201)
        self.assertEqual(
            backend.get_contents("r", "board/1.tsv")[1], "main\n")
        self.assertEqual(backend.get_contents(
            "r", "board/1.tsv", branch="board")[1], "board\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)

class StaleArchiveCopiesTest(unittest.TestCase):
    """5981（5978 裁定）：已归档行旧副本物理清理判据与
    归档同批删双面、存量清扫。"""

    def test_stale_copies_judgement(self):
        arch = {1: row(1, state="done", gen=2, updated=200),
                2: row(2, state="done", gen=2, updated=200),
                3: row(3, state="done", gen=2, updated=200),
                4: row(4, state="done", gen=2, updated=200)}
        face = [row(1, state="ready", gen=1, updated=100),   # gen 倒挂
                row(2, state="done", gen=2, updated=200),    # 同 gen 同刻
                row(3, state="doing", gen=3, updated=300),   # 重开保留
                row(4, state="done", gen=3, updated=300),    # 新于正本保留
                row(5, state="ready", gen=1, updated=100)]   # 未归档保留
        shas = {f"board/{i}.tsv": f"sha{i}" for i in range(1, 6)}
        got = boardio.stale_archive_copies(face, shas, arch)
        self.assertEqual([i for i, _p, _s in got], [1, 2])
        # 无 sha 不列（CAS 无据不删）
        self.assertEqual(
            boardio.stale_archive_copies(face, {}, arch), [])

    def test_machine_snapshot_stale_copies_both_faces(self):
        tmp = make_repo()
        main_rows = schema.load_board_dir(os.path.join(tmp, "board"))
        main_shas = {f"board/{r['id']}.tsv": store.blob_sha(
            schema.dump_row(r)) for r in main_rows}
        arch = {1: row(1, state="done", gen=2, updated=200),
                2: row(2, state="done", gen=2, updated=200)}
        snap = boardio.machine_snapshot(
            tmp, main_rows, main_shas, {1, 2}, [],
            archived_rows=arch)
        self.assertEqual(
            [i for i, _p, _s in snap["stale_copies"]["main"]],
            [1, 2])
        self.assertEqual(
            [i for i, _p, _s in snap["stale_copies"]["board"]],
            [1])
        self.assertEqual(set(snap["main_copy_shas"]),
                         {"board/1.tsv", "board/2.tsv"})
        self.assertEqual([r["id"] for r in snap["rows"]], [3])  # 墓碑剔除不复活

    def test_archive_batch_deletes_main_copy_same_round(self):
        done = row(2, state="done", gen=2, updated=200)
        stale_main = schema.dump_row(row(2, state="ready", gen=1))
        backend = store.FakeBackend(files={
            "board/2.tsv": stale_main,
            "board:board/2.tsv": schema.dump_row(done)})
        ap = apply_mod.ActionApplier(store.Store(backend),
                                     board_branch="board")
        ap.main_copy_shas = {"board/2.tsv": store.blob_sha(stale_main)}
        shas = {"board/2.tsv": store.blob_sha(schema.dump_row(done))}
        result = ap.apply([{"writes": True, "archive": 2}],
                          [done], shas, now=100)
        self.assertEqual(result["archived"], [2], result)
        self.assertIn("archive:board-archive/2.tsv", backend.files)
        self.assertNotIn("board:board/2.tsv", backend.files)
        self.assertNotIn("board/2.tsv", backend.files)  # main 同批删

    def test_archive_main_only_deletes_main_original(self):
        done = row(2, state="done", gen=2, updated=200)
        backend = store.FakeBackend(files={
            "board/2.tsv": schema.dump_row(done)})
        ap = apply_mod.ActionApplier(store.Store(backend),
                                     board_branch="board")
        ap.main_only_ids = {2}
        ap.main_copy_shas = {"board/2.tsv": store.blob_sha(
            schema.dump_row(done))}
        result = ap.apply([{"writes": True, "archive": 2}],
                          [done], {}, now=100)
        self.assertEqual(result["archived"], [2], result)
        self.assertIn("archive:board-archive/2.tsv", backend.files)
        self.assertNotIn("board/2.tsv", backend.files)

    def test_sweep_deletes_both_faces_cas_guarded(self):
        backend = store.FakeBackend(files={
            "board/1.tsv": "old-main",
            "board:board/1.tsv": "old-board",
            "board/9.tsv": "live"})
        ap = apply_mod.ActionApplier(store.Store(backend),
                                     board_branch="board")
        stale = {"main": [(1, "board/1.tsv",
                           store.blob_sha("old-main"))],
                 "board": [(1, "board/1.tsv",
                            store.blob_sha("old-board"))]}
        deleted, failed = ap.sweep_stale_copies(stale)
        self.assertEqual(sorted(deleted),
                         [("board", 1), ("main", 1)])
        self.assertEqual(failed, [])
        self.assertNotIn("board/1.tsv", backend.files)
        self.assertNotIn("board:board/1.tsv", backend.files)
        self.assertIn("board/9.tsv", backend.files)
        # CAS 不符：不删、失败披露（下轮重算重试）
        deleted, failed = ap.sweep_stale_copies(
            {"main": [(9, "board/9.tsv", "wrong-sha")]})
        self.assertEqual(deleted, [])
        self.assertEqual(failed, [(9, "stale-copy-cleanup-failed")])
        self.assertIn("board/9.tsv", backend.files)
