#!/usr/bin/env python3
"""板行 3335 并发模拟：文员计轮等元数据更新不得复活已 done 行。

实发（2026-12-15，板行 3331）：done 提交 c86eedbef 后 3 秒被文员
update 404baa68e 覆盖回 doing（加 rounds=1）。根因：行内容取
workflow 开局同步的本地快照，blob sha 却在落盘时现取远端 HEAD
树——新 sha 配旧行整行写回，CAS 形同虚设。

本测试以替身远端（PUT sha 不符回 409、同 GitHub Contents 口径）
模拟 done 与 rounds 同窗两序，断言终态恒 done 且 rounds 保留：
  A. done 先落、计轮后写（快照 sha 必撞 409、重读合并保留终态）
  B. 计轮先落、done 后写（done 计划基于计轮前快照，撞 409 合并
     后 rounds 不丢）
  C. 整类同窗写：带生命周期字段的 update（如租约回收改派
     state/lease_until/holder/owner）与 done 同窗，冲突重放时
     守卫不许把终态写回，只放行 meta 增量
  D. snapshot_shas 与 git blob sha 同算法（CAS 配对的机械保证）
  E. 快照本就 done 的计轮载体行照常更新（守卫不误伤正当计轮）
  F. 同轮多动作：先 close 置 done、后租约回收 update，同批不得
     复活（base 须为规划快照，非已被前一动作改写的行）
  G. 同轮 rounds 先落、lease 后写：lease 的 meta 增量不得把
     rounds/rounds_src 当删键抹掉
  H. 归档整批同窗（板行 3354）：快照 done 行落盘前并发 rounds
     更新，batch expect_shas 核对撞 409、重读合并后归档副本带
     rounds，不被 stale 快照吞掉
  I. 归档时现行行已非 done／无 snapshot sha：不归档、进 failed，
     原件不动（fail-closed，不无条件覆盖）
  J. 逐行归档回退同窗：删原件 CAS 撞 409 后重读合并重写副本，
     不拿新 sha 直接删
  K. 两段落盘副本段成、main 段败：pending 副本清掉，不留活行
     与归档副本并存
  L. 终同步段败（board 删除已落地）：报 archived 不报全批失败，
     failed_detail 出声 archive-copy-sync-failed
  M. 逐行回退副本写成、删原件败：副本清掉（K 同类）

用法：python3 clerk/tests/iolive_race_test.py [-v]
"""
import hashlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from reconciler import apply as iolive  # noqa: E402
import store  # noqa: E402
import teamlib  # noqa: E402

NOW = 1797288555


def review_row(**kw):
    r = {"id": 3331, "owner": "bai1", "state": "doing",
         "blocked_by": [], "lease_until": 1797291691, "gen": 1,
         "ref": "pings#159", "title": "[审] pings#159 派生评审认领",
         "updated": NOW - 400, "kind": "review",
         "src": "derive-review-pings-159", "due": 0,
         "holder": "bai1/ad9bd248ad94a3be",
         "meta": "claimed_at=1797288091;obligation=3a434a39b4c8",
         "branch": "", "next": "审当前头并 /verdict 落痕", "wo": ""}
    r.update(kw)
    return r


def done_row(**kw):
    base = {"state": "done", "lease_until": 0, "holder": "",
            "updated": NOW - 7,
            "meta": "claimed_at=1797288091;obligation=3a434a39b4c8;"
                    "verdict=changes;verdict_by=bai1"}
    base.update(kw)
    return review_row(**base)


def rounds_action(snap):
    meta = teamlib.parse_meta(snap["meta"])
    meta["rounds"] = "1"
    meta["rounds_src"] = "c7716516523=1"
    return {"kind": "rounds-count", "text": "行 #3331 轮次计数 0->1",
            "writes": 1, "draft": None,
            "update": {"id": 3331,
                       "set": {"meta": teamlib.fmt_meta(meta)}}}


class Remote:
    """替身远端板：path -> [text, sha]；PUT sha 与现行不符回 409。"""

    def __init__(self, row, sha):
        self.files = {f"board/{row['id']}.tsv":
                      [teamlib.dump_row(row), sha]}
        self.puts = []

    def put_contents(self, repo, path, content, message, sha=None, branch=None):
        self.puts.append((path, sha))
        cur = self.files.get(path)
        if cur is not None and sha != cur[1]:
            return 409, {}
        self.files[path] = [content, f"sha-w{len(self.puts)}"]
        return 201, {}

    def get_contents(self, repo, path, branch=None):
        cur = self.files.get(path)
        if cur is None:
            return 404, None, None
        return 200, cur[0], cur[1]

    def stored(self, rid=3331):
        return teamlib.parse_board(self.files[f"board/{rid}.tsv"][0])[0]


class DoneRoundsRaceTest(unittest.TestCase):
    def test_a_done_first_then_rounds(self):
        # 文员快照=doing（sha-snap），并发 done 先落远端（sha-done）
        snap = review_row()
        ft = Remote(done_row(), "sha-done")
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [rounds_action(snap)], [snap],
            {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["written"], [3331])
        self.assertEqual(res["failed"], [])
        self.assertEqual([s for _p, s in ft.puts],
                         ["sha-snap", "sha-done"])  # 撞 409 后新 sha 重试
        stored = ft.stored()
        self.assertEqual(stored["state"], "done")  # 不复活
        self.assertEqual(stored["lease_until"], 0)
        self.assertEqual(stored["holder"], "")
        meta = teamlib.parse_meta(stored["meta"])
        self.assertEqual(meta["rounds"], "1")  # 计轮保留
        self.assertIn("c7716516523", meta["rounds_src"])
        self.assertEqual(meta["verdict"], "changes")  # 并发 meta 键不抹

    def test_b_rounds_first_then_done(self):
        # 计轮先落远端；done 计划基于计轮前快照，撞 409 合并
        snap = review_row()
        landed = review_row(
            meta=snap["meta"] + ";rounds=1;rounds_src=c7716516523%3D1")
        ft = Remote(landed, "sha-rounds")
        act = {"kind": "row-done", "text": "审查收口 done", "writes": 1,
               "draft": None, "done": 3331,
               "update": {"id": 3331, "set": {"lease_until": 0,
                                              "holder": ""}}}
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [act], [snap], {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["written"], [3331])
        self.assertEqual(res["failed"], [])
        stored = ft.stored()
        self.assertEqual(stored["state"], "done")
        self.assertEqual(stored["lease_until"], 0)
        self.assertEqual(stored["holder"], "")
        meta = teamlib.parse_meta(stored["meta"])
        self.assertEqual(meta["rounds"], "1")  # 先落的计轮不丢
        self.assertEqual(meta["done_by"], "clerk")

    def test_c_lifecycle_update_vs_done_guarded(self):
        # 整类同窗写：update 带生命周期字段（租约回收/改派形态）
        # 与并发 done 同窗——快照 sha 撞 409 后重放，守卫只放行
        # meta 增量，state/lease_until/holder/owner 保留终态值。
        snap = review_row()
        ft = Remote(done_row(), "sha-done")
        act = rounds_action(snap)
        # 生命周期字段全取与终态不同的值，断言才有区分力；gen 为
        # 租约代次，真实回收/handoff 的 set 都带 gen=快照+1。
        act["update"]["set"].update(
            {"state": "ready", "lease_until": 1797299999,
             "holder": "bai2/xyz", "owner": "pool", "gen": 2})
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [act], [snap], {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["written"], [3331])
        stored = ft.stored()
        self.assertEqual(stored["state"], "done")
        self.assertEqual(stored["lease_until"], 0)
        self.assertEqual(stored["holder"], "")
        self.assertEqual(stored["owner"], "bai1")
        self.assertEqual(stored["gen"], 1)
        self.assertEqual(teamlib.parse_meta(stored["meta"])["rounds"],
                         "1")

    def test_d_snapshot_shas_match_git_blob(self):
        row = review_row()
        text = teamlib.dump_row(row)
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "3331.tsv"), "w",
                      encoding="utf-8") as f:
                f.write(text)
            with open(os.path.join(d, "note.txt"), "w") as f:
                f.write("非板文件不入表")
            shas = iolive.snapshot_shas(d)
        data = text.encode()
        expect = hashlib.sha1(
            b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        self.assertEqual(shas, {"board/3331.tsv": expect})
        self.assertEqual(iolive.snapshot_shas("/nonexistent-dir"), {})
        # 已知 git blob 向量（"hello\n" 的 blob sha 为 git 常量），
        # 防公式与实作同错的同义反复。
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "1.tsv"), "w") as f:
                f.write("hello\n")
            self.assertEqual(
                iolive.snapshot_shas(d),
                {"board/1.tsv":
                 "ce013625030ba8dba906f756967f9e9ca394464a"})

    def test_e_done_carrier_rounds_update_still_applies(self):
        # 快照本就 done 的计轮载体（reconcile_xrepo_rounds 常态）：守卫
        # 不误伤，rounds 照常落、终态不变。
        snap = done_row()
        ft = Remote(done_row(), "sha-done")
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [rounds_action(snap)], [snap],
            {"board/3331.tsv": "sha-done"}, NOW)
        self.assertEqual(res["written"], [3331])
        stored = ft.stored()
        self.assertEqual(stored["state"], "done")
        meta = teamlib.parse_meta(stored["meta"])
        self.assertEqual(meta["rounds"], "1")
        self.assertEqual(meta["verdict"], "changes")

    def test_f_same_batch_close_then_lease_no_resurrect(self):
        # 同轮多动作（自审必改）：reconcile_scan 中 slash 扫描在租约
        # 回收之前、两者都对原始快照规划。先 close 型 update 置
        # done，后回收型 update（state=ready/owner=pool/gen+1）
        # 同批执行不得复活。
        snap = review_row()
        ft = Remote(review_row(), "sha-snap")
        close = {"kind": "slash-close", "text": "/close 收口",
                 "writes": 1, "draft": None,
                 "update": {"id": 3331, "set": {
                     "state": "done", "lease_until": 0, "holder": ""}}}
        lease = {"kind": "lease-expired", "text": "租约回收改派",
                 "writes": 1, "draft": None,
                 "update": {"id": 3331, "set": {
                     "state": "ready", "owner": "pool", "gen": 2,
                     "lease_until": 0, "holder": ""}}}
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [close, lease], [snap], {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["failed"], [])
        stored = ft.stored()
        self.assertEqual(stored["state"], "done")
        self.assertEqual(stored["owner"], "bai1")
        self.assertEqual(stored["gen"], 1)

    def test_g_same_batch_rounds_then_lease_keeps_rounds(self):
        # 同轮 rounds 先落、lease 后写：lease 的 meta 按快照拼
        # （无 rounds），增量 base 须为规划快照，否则 rounds/
        # rounds_src 被当删键抹掉。
        snap = review_row()
        ft = Remote(review_row(), "sha-snap")
        lease_meta = teamlib.parse_meta(snap["meta"])
        lease_meta["returned_from"] = "bai1"
        lease = {"kind": "lease-expired", "text": "租约回收改派",
                 "writes": 1, "draft": None,
                 "update": {"id": 3331, "set": {
                     "state": "ready", "owner": "pool", "gen": 2,
                     "lease_until": 0, "holder": "",
                     "meta": teamlib.fmt_meta(lease_meta)}}}
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [rounds_action(snap), lease], [snap],
            {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["failed"], [])
        stored = ft.stored()
        self.assertEqual(stored["state"], "ready")  # 回收本身照常
        meta = teamlib.parse_meta(stored["meta"])
        self.assertEqual(meta["rounds"], "1")
        self.assertIn("c7716516523", meta["rounds_src"])
        self.assertEqual(meta["returned_from"], "bai1")


class ArchiveRemote:
    """替身远端（归档同窗）：path -> [text, sha]。batch_write
    按 expect_shas 核对现行 sha，任一不符回 409 零写入（同
    transport.batch_commit 基树核对口径）；put 既有文件无
    sha 回 422、sha 不符回 409，delete sha 不符回 409（同
    GitHub Contents 口径）。"""

    def __init__(self, files):
        self.files = {path: [text, sha] for path, (text, sha)
                      in files.items()}
        self.batch_calls = []

    def batch_write(self, repo, branch, entries, message, expect_shas=None):
        self.batch_calls.append((entries, dict(expect_shas or {})))
        for path, sha in (expect_shas or {}).items():
            cur = self.files.get(path)
            if cur is None or cur[1] != sha:
                return 409, {}
        for path, content in entries:
            if content is None:
                self.files.pop(path, None)
            else:
                self.files[path] = [content, f"sha-a{len(self.batch_calls)}"]
        return 200, {}

    def put_contents(self, repo, path, content, message, sha=None, branch=None):
        cur = self.files.get(path)
        if cur is not None and sha is None:
            return 422, {}
        if cur is not None and sha != cur[1]:
            return 409, {}
        self.files[path] = [content, f"sha-p{len(content)}"]
        return 201, {}

    def delete_contents(self, repo, path, message, sha=None, branch=None):
        cur = self.files.get(path)
        if cur is None:
            return 404, {}
        if sha != cur[1]:
            return 409, {}
        del self.files[path]
        return 200, {}

    def get_contents(self, repo, path, branch=None):
        cur = self.files.get(path)
        if cur is None:
            return 404, None, None
        return 200, cur[0], cur[1]

    def archived(self, rid=3331):
        return teamlib.parse_board(
            self.files[f"board-archive/{rid}.tsv"][0])[0]


def archive_action(rid=3331):
    return {"kind": "archive-row", "text": "归档", "writes": 1,
            "draft": None, "archive": rid}


class ArchiveRaceTest(unittest.TestCase):
    def test_h_batch_write_keeps_concurrent_rounds(self):
        # 快照=done（无 rounds，sha-snap）；落盘前并发 rounds 更新
        # 先落远端（sha-rounds）。旧路整批覆盖＋删除会把 rounds
        # 吞掉；现行 expect 核对撞 409 后重读合并重试。
        snap = done_row()
        fresh = done_row(meta=snap["meta"]
                         + ";rounds=1;rounds_src=c7716516523%3D1")
        ft = ArchiveRemote(
            {"board/3331.tsv": (teamlib.dump_row(fresh), "sha-rounds")})
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [archive_action()], [snap],
            {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["archived"], [3331])
        self.assertEqual(res["failed"], [])
        # 两段落盘（ops#658）：副本段＋main 删除段 409 重试＋
        # 副本终同步，共 4 次 batch；expect 核对只在 main 段。
        self.assertEqual(len(ft.batch_calls), 4)
        self.assertEqual(ft.batch_calls[1][1],
                         {"board/3331.tsv": "sha-snap"})
        self.assertEqual(ft.batch_calls[2][1],
                         {"board/3331.tsv": "sha-rounds"})
        self.assertNotIn("board/3331.tsv", ft.files)
        meta = teamlib.parse_meta(ft.archived()["meta"])
        self.assertEqual(meta["rounds"], "1")  # 并发更新不被吞
        self.assertEqual(ft.archived()["state"], "done")

    def test_i_batch_write_no_longer_done_and_no_sha(self):
        # 现行行已被重开（非 done）：不归档、原件不动、进 failed。
        snap = done_row()
        reopened = review_row()
        ft = ArchiveRemote(
            {"board/3331.tsv": (teamlib.dump_row(reopened), "sha-re")})
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [archive_action()], [snap],
            {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["archived"], [])
        self.assertEqual(res["failed"], [3331])
        self.assertIn(("archive-no-longer-done"),
                      [st for _i, st in res["failed_detail"]])
        self.assertIn("board/3331.tsv", ft.files)
        self.assertNotIn("board-archive/3331.tsv", ft.files)
        # 无 snapshot sha：fail-closed，batch 一次都不调。
        ft2 = ArchiveRemote(
            {"board/3331.tsv": (teamlib.dump_row(snap), "sha-snap")})
        res2 = iolive.ActionApplier(store.Store(ft2), board_branch="main").apply(
            [archive_action()], [done_row()], {}, NOW)
        self.assertEqual(res2["archived"], [])
        self.assertEqual(res2["failed"], [3331])
        self.assertEqual(ft2.batch_calls, [])
        self.assertIn("board/3331.tsv", ft2.files)

    def test_j_single_archive_keeps_concurrent_rounds(self):
        # 无 batch_write 的传输走逐行回退：删原件 CAS 撞 409
        # 后重读合并重写副本，不拿新 sha 直接删吞 rounds。
        snap = done_row()
        fresh = done_row(meta=snap["meta"]
                         + ";rounds=1;rounds_src=c7716516523%3D1")

        class SingleRemote(ArchiveRemote):
            batch_write = None

        ft = SingleRemote(
            {"board/3331.tsv": (teamlib.dump_row(fresh), "sha-rounds")})
        # ActionApplier 以 getattr 判 batch 能力：None 视为不具备
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [archive_action()], [snap],
            {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["archived"], [3331])
        self.assertEqual(res["failed"], [])
        self.assertNotIn("board/3331.tsv", ft.files)
        meta = teamlib.parse_meta(ft.archived()["meta"])
        self.assertEqual(meta["rounds"], "1")

    def test_k_batch_board_stage_failure_cleans_copies(self):
        # 副本段落 archive 分支成功、main 删除段 500：原件仍活，
        # 先写副本必须清掉，否则 archived_ids 含活行 id。
        snap = done_row()

        class BoardFailRemote(ArchiveRemote):
            def batch_write(self, repo, branch, entries, message,
                            expect_shas=None):
                if branch == "main":
                    self.batch_calls.append(
                        (entries, dict(expect_shas or {})))
                    return 500, {}
                return super().batch_write(
                    repo, branch, entries, message,
                    expect_shas=expect_shas)

        ft = BoardFailRemote(
            {"board/3331.tsv": (teamlib.dump_row(snap), "sha-snap")})
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [archive_action()], [snap],
            {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["archived"], [])
        self.assertEqual(res["failed"], [3331])
        self.assertIn("board/3331.tsv", ft.files)
        self.assertNotIn("board-archive/3331.tsv", ft.files)

    def test_l_batch_final_sync_failure_not_full_failure(self):
        # board 删除已落地、副本终同步 500：行已归档，不得报
        # 全批失败误导重试；failed_detail 出声同步失败。
        snap = done_row()

        class SyncFailRemote(ArchiveRemote):
            def __init__(self, files):
                super().__init__(files)
                self.archive_calls = 0

            def batch_write(self, repo, branch, entries, message,
                            expect_shas=None):
                if branch == "archive":
                    self.archive_calls += 1
                    if self.archive_calls == 2:
                        self.batch_calls.append(
                            (entries, dict(expect_shas or {})))
                        return 500, {}
                return super().batch_write(
                    repo, branch, entries, message,
                    expect_shas=expect_shas)

        ft = SyncFailRemote(
            {"board/3331.tsv": (teamlib.dump_row(snap), "sha-snap")})
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [archive_action()], [snap],
            {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["archived"], [3331])
        self.assertEqual(res["failed"], [])
        self.assertIn((3331, "archive-copy-sync-failed"),
                      res["failed_detail"])
        self.assertNotIn("board/3331.tsv", ft.files)
        self.assertIn("board-archive/3331.tsv", ft.files)

    def test_m_single_delete_failure_cleans_copy(self):
        # 逐行回退：副本写成、删原件 500，副本清掉原件保留。
        snap = done_row()

        class DeleteFailRemote(ArchiveRemote):
            batch_write = None

            def delete_contents(self, repo, path, message, sha=None,
                                branch=None):
                if path.startswith("board/"):
                    return 500, {}
                return super().delete_contents(
                    repo, path, message, sha=sha, branch=branch)

        ft = DeleteFailRemote(
            {"board/3331.tsv": (teamlib.dump_row(snap), "sha-snap")})
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [archive_action()], [snap],
            {"board/3331.tsv": "sha-snap"}, NOW)
        self.assertEqual(res["archived"], [])
        self.assertEqual(res["failed"], [3331])
        self.assertIn("board/3331.tsv", ft.files)
        self.assertNotIn("board-archive/3331.tsv", ft.files)


if __name__ == "__main__":
    unittest.main()
