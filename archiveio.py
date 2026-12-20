#!/usr/bin/env python3
"""archiveio — 归档行读法（ops#658）：归档住 archive 孤儿分支
board-archive/<id>.tsv，main 不再留归档分片。只读：git fetch
显式 refspec＋ls-tree＋cat-file --batch 批量读 blob，零 REST。
写入在 clerk 传输层（batch_archive 分流两分支）。"""
import subprocess

import schema


def _git(clone, *args):
    return subprocess.run(["git", "-C", clone] + list(args),
                          capture_output=True, text=True, timeout=120)


def archive_tree(clone, fetch=False):
    """归档分支树 {board-archive/<id>.tsv: blob sha}。

    origin/archive 不可读即抛 RuntimeError（fail-closed）：
    静默空集会让 find/show/chain 查不到归档行、next_row_id
    复用已归档 id、patrol 重落已抑制行。"""
    if fetch:
        f = _git(clone, *schema.fetch_args(schema.ARCHIVE_BRANCH))
        if f.returncode != 0:
            raise RuntimeError(
                f"fetch origin/{schema.ARCHIVE_BRANCH} 失败："
                f"{f.stderr.strip()[:200]}")
    r = _git(clone, "ls-tree", "-r",
             f"origin/{schema.ARCHIVE_BRANCH}")
    if r.returncode != 0:
        raise RuntimeError(
            f"origin/{schema.ARCHIVE_BRANCH} 不可读："
            f"{r.stderr.strip()[:200]}")
    out = {}
    for line in r.stdout.splitlines():
        meta, path = line.split("\t", 1)
        parts = meta.split()
        if (len(parts) >= 3 and parts[1] == "blob"
                and path.startswith(schema.ARCHIVE_DIR + "/")
                and path.endswith(".tsv")):
            out[path] = parts[2]
    return out


def _stem_id(path):
    stem = path[len(schema.ARCHIVE_DIR) + 1:-len(".tsv")]
    return int(stem) if stem.isdigit() else None


def archived_ids_branch(clone, fetch=False):
    """归档分支内 <id>.tsv 文件名 -> id 集合（不读内容）。"""
    return {i for i in (_stem_id(p)
                        for p in archive_tree(clone, fetch=fetch))
            if i is not None}


def load_archive_rows(clone, fetch=False, ids=None):
    """归档分支全集（或 ids 子集）行列表，按 id 数值排序。

    git cat-file --batch 一进程批量读 blob，免逐文件 git show
    的固定调用税（归档四千余文件）。"""
    want = None if ids is None else {int(x) for x in ids}
    entries = sorted(
        (i, sha) for p, sha in archive_tree(clone, fetch=fetch).items()
        for i in [_stem_id(p)]
        if i is not None and (want is None or i in want))
    if not entries:
        return []
    proc = subprocess.Popen(
        ["git", "-C", clone, "cat-file", "--batch"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    rows = []
    try:
        for _rid, sha in entries:
            proc.stdin.write((sha + "\n").encode())
            proc.stdin.flush()
            header = proc.stdout.readline().decode(
                "utf-8", "replace").rstrip("\n")
            parts = header.split(" ")
            if len(parts) < 3 or parts[1] != "blob":
                continue
            size = int(parts[2])
            data = b""
            while len(data) < size:
                chunk = proc.stdout.read(size - len(data))
                if not chunk:
                    raise OSError("cat-file 输出截断")
                data += chunk
            proc.stdout.read(1)
            rows.extend(schema.parse_board(
                data.decode("utf-8", "surrogateescape")))
    finally:
        try:
            proc.stdin.close()
            proc.stdout.close()
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    rows.sort(key=lambda r: r["id"])
    return rows


def archive_row(clone, rid, fetch=False):
    """归档分支单行；不存在返回 None。"""
    rows = load_archive_rows(clone, fetch=fetch, ids=[rid])
    return rows[0] if rows else None


def archive_batch_split(entries, archive_dir=None):
    """归档批 entries 按路径分流（ops#658）：归档副本落
    archive 分支，board 原件删除落写目标分支（board/main）。"""
    prefix = (archive_dir or schema.ARCHIVE_DIR) + "/"
    arch = [(p, c) for p, c in entries if p.startswith(prefix)]
    board = [(p, c) for p, c in entries if not p.startswith(prefix)]
    return arch, board
