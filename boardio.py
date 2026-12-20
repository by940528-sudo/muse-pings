#!/usr/bin/env python3
"""boardio — 活板孤儿分支读法（迁移第二步）：读板双读孤儿
优先、main 兜底；写目标由分支在/缺席决定（在→board，
缺席→main，见 schema.read_board_state）。分支未建时行为
与迁移前逐字一致。只读、零 REST。"""
import subprocess

import schema


def _is_tombstoned(row, archived_ids):
    """归档墓碑：done/cancelled 且已归档的行不进活板。板面
    唯一删除是归档（副本落 archive＋删原件），任一面删后
    另一面旧副本靠此不复活；非 done 重开行保留。"""
    if row["id"] not in archived_ids:
        return False
    if row.get("state") == "done":
        return True
    return bool(schema.parse_meta(
        row.get("meta") or "").get("cancelled_by"))


def merge_board_rows(main_rows, orphan_rows, archived_ids=(), conflicts=None):
    """双读合并：孤儿优先、main 兜底。同一行先比 gen（owner/
    state 转移围栏，旧 gen 晚写不得覆盖新 claim）再比
    updated，全等取孤儿版；两边独有行都保留（旧版仍写
    main 的新行不被孤儿旧快照遮住）；归档墓碑行剔除。
    按 id 排序。"""
    archived = set(archived_ids or ())
    by_id = {r["id"]: r for r in main_rows or ()}
    for r in orphan_rows or ():
        cur = by_id.get(r["id"])
        if cur is not None and conflicts is not None and \
                (r.get("gen") or 0, r.get("updated") or 0) == \
                (cur.get("gen") or 0, cur.get("updated") or 0) \
                and r != cur:
            conflicts.append(f"board-merge-conflict:{r['id']}")  # 同 gen 同刻异内容：不静默选边
        if cur is None or (r.get("gen") or 0, r.get("updated") or 0) >= \
                (cur.get("gen") or 0, cur.get("updated") or 0):
            by_id[r["id"]] = r
    return [by_id[k] for k in sorted(by_id)
            if not _is_tombstoned(by_id[k], archived)]


def orphan_board_snapshot(clone, bad_files):
    """孤儿分支快照 -> (rows, shas, present)。present＝本地
    origin/board 引用可读（分支已建）；shas 为孤儿树 board
    路径 blob sha（写改投后 CAS 配此树）。ls-tree 取 sha＋
    cat-file --batch 一进程批量读（同 archiveio 形）；坏
    文件记 bad_files（带 ref 前缀与 main 面区分）。"""
    ref = f"origin/{schema.BOARD_BRANCH}"
    r = subprocess.run(
        ["git", "-C", clone, "ls-tree", "-r", ref],
        capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return [], {}, False
    entries = []
    for line in r.stdout.splitlines():
        meta, path = line.split("\t", 1)
        parts = meta.split()
        if (len(parts) >= 3 and parts[1] == "blob"
                and path.startswith("board/")
                and path.endswith(".tsv")):
            entries.append((path, parts[2]))
    shas = dict(entries)
    if not entries:
        return [], shas, True
    proc = subprocess.Popen(
        ["git", "-C", clone, "cat-file", "--batch"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    rows = []
    try:
        for path, sha in entries:
            proc.stdin.write((sha + "\n").encode())
            proc.stdin.flush()
            header = proc.stdout.readline().decode(
                "utf-8", "replace").rstrip("\n")
            parts = header.split(" ")
            if len(parts) < 3 or parts[1] != "blob":
                bad_files.append(f"{ref}:{path}")
                continue
            size = int(parts[2])
            data = b""
            while len(data) < size:
                chunk = proc.stdout.read(size - len(data))
                if not chunk:
                    raise OSError("cat-file 输出截断")
                data += chunk
            proc.stdout.read(1)
            got, bad = schema.parse_board_checked(
                data.decode("utf-8", "surrogateescape"))
            rows.extend(got)
            if bad:
                bad_files.append(f"{ref}:{path}")
    finally:
        try:
            proc.stdin.close()
            proc.stdout.close()
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    return rows, shas, True


def orphan_board_rows(clone, bad_files):
    """孤儿分支 board/*.tsv 全行；分支不存在/为空返回 []。"""
    return orphan_board_snapshot(clone, bad_files)[0]


def apply_orphan_snapshot(clone, rows, shas, archived_ids, bad_files):
    """双读合并＋写目标：孤儿分支在则 (合并行, 配孤儿树的
    shas, "board", "board+main")；不在则原样 (rows, shas,
    "main", "main")——缺席时与迁移前逐字一致，建分支即
    自动切换。main 独有行 shas 缺席＝在孤儿新建。"""
    orphan_rows, orphan_shas, present = orphan_board_snapshot(
        clone, bad_files)
    if not present:
        return rows, shas, "main", "main"
    rows = merge_board_rows(rows, orphan_rows, archived_ids,
                            conflicts=bad_files)
    shas = {k: v for k, v in shas.items() if not (
        k.startswith("board/") and k.endswith(".tsv"))}
    shas.update(orphan_shas)
    return rows, shas, schema.BOARD_BRANCH, "board+main"
