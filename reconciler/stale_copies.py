#!/usr/bin/env python3
"""reconciler 已归档副本清理：archive 先写副本回收与双面旧
副本物理删除（ActionApplier mixin）。判据在
boardio.stale_archive_copies；删除整批一次 publish 带
expect sha CAS，失败不回滚已归档正本，下轮清扫凭快照
重算重试（可重入批外幂等尾步）。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import store  # noqa: E402 写板单点（CAS/重试/三后端）

COMMIT_PREFIX = "[clerk]"


class StaleCopyCleanup:
    """已归档副本清理方法集，宿主须备 store/board_branch/
    board_dir_name/archive_dir_name/main_copy_shas 与
    _archive_branch。"""

    def _cleanup_archive_copies(self, copy_ids, msg, failed_detail):
        """清先写副本，不留活行与副本并存（读不到行由调用方
        排除：可能已被并发归档，副本是唯一件）。"""
        copy_ids = list(dict.fromkeys(copy_ids))
        if not copy_ids:
            return
        entries = [(f"{self.archive_dir_name}/{i}.tsv", None)
                   for i in copy_ids]  # 删除条目
        try:
            self.store.publish(lambda: (entries, {}, []), msg, branch=self._archive_branch,
                               retries=2, on_retry=lambda *a: None)
        except store.WriteError:
            failed_detail.extend((i, "archive-copy-cleanup-failed")
                                 for i in copy_ids)

    def _delete_face_copies(self, branch, items, msg):
        """整批删一面旧副本 items=[(id, path, sha)]，expect
        sha CAS 一次 publish。返回失败 [(id, 原因)]，成功
        空表。删除失败不回滚已归档正本：存量清扫下轮凭
        boardio.stale_archive_copies 重算重试（可重入，
        EXP-0013 批外幂等尾步）。"""
        items = list(dict.fromkeys(items))
        if not items:
            return []
        entries = [(path, None) for _i, path, _sha in items]
        expect = {path: sha for _i, path, sha in items}
        try:
            self.store.publish(
                lambda: (entries, expect, [i for i, _p, _s in items]),
                msg, branch=branch, retries=2,
                on_retry=lambda *a: None)
            return []
        except store.WriteError:
            return [(i, "stale-copy-cleanup-failed")
                    for i, _p, _s in items]

    def sweep_stale_copies(self, stale_copies, msg=None):
        """存量清扫：删双面已归档旧副本（清单由
        boardio.machine_snapshot 按 archive 正本 gen/updated
        不低于副本算出）。返回 (已删 [(branch,id)], 失败
        [(id,原因)])；逐面整批一次 publish，不逐文件。"""
        deleted, failed = [], []
        for branch in sorted(stale_copies or {}):
            items = stale_copies[branch]
            if not items:
                continue
            bad = self._delete_face_copies(
                branch, items,
                msg or f"{COMMIT_PREFIX} sweep archived stale copies")
            bad_ids = {i for i, _r in bad}
            deleted.extend((branch, i) for i, _p, _s in items
                           if i not in bad_ids)
            failed.extend(bad)
        return deleted, failed

    def _delete_main_copies(self, ids, msg):
        """归档同批删 main 面副本：写目标为 board
        时 board 删除只落 board 面，main 旧副本须同批删，
        不再靠墓碑过滤长期留存；main_only 行同理（此前只
        落 archive 副本、main 原件永留）。无 main 副本 sha
        的行跳过（存量清扫兜底）。"""
        if self.board_branch != "board":
            return []
        items = [(i, f"{self.board_dir_name}/{i}.tsv",
                  self.main_copy_shas[f"{self.board_dir_name}/{i}.tsv"])
                 for i in ids
                 if self.main_copy_shas.get(
                     f"{self.board_dir_name}/{i}.tsv")]
        return [(i, "archive-main-copy-cleanup-failed")
                for i, _r in self._delete_face_copies(
                    "main", items, msg)]

