#!/usr/bin/env python3
"""boardio — 活板孤儿分支读法（迁移第三步收尾）：活板正本
只在 board 孤儿分支，读板只读该分支、写板只落该分支，
main 上无 board/、无双读/兜底/合并。分支缺席或在/缺席
未明一律 fail-closed（成员面见 schema.read_board_state、
机器面见 machine_snapshot），不退 main。归档墓碑过滤保留：
已归档行在 board 面留下的旧副本不复活、归档后重开行保留。
只读、零 REST。"""
import json
import os
import subprocess
import sys

import archiveio
import schema
import store


def _is_tombstoned(row, archived_ids, archived_rows=None):
    """归档墓碑：已归档行不进活板，唯重开行保留。

    板面唯一删除是归档（副本落 archive＋删原件）。删除未落
    地时 board 面留下的旧副本可能是归档前的任意快照
    （ready/gen1、doing/旧 updated 皆然），只剔
    done/cancelled 副本会让旧快照复活为活行。故判据为与
    归档版比新旧（先 gen 后 updated）：活行非终结态（非
    done 且无 cancelled_by）且 (gen, updated) 严格高于
    归档版，才是归档后重开（claim/回收/交接均 gen+1，
    同 gen 重开 updated 亦晚于归档版 done 时刻），保留；
    其余一律墓碑剔除——含终结态副本、同 gen 同刻异状态
    （墓碑赢平局）、以及无归档版行证据时（archived_rows
    缺该 id，fail-closed 不放行复活，重开须有证据）。"""
    if row["id"] not in archived_ids:
        return False
    arch = (archived_rows or {}).get(row["id"])
    if arch is None:
        return True
    if row.get("state") == "done" or schema.parse_meta(
            row.get("meta") or "").get("cancelled_by"):
        return True
    return (row.get("gen") or 0, row.get("updated") or 0) <= \
        (arch.get("gen") or 0, arch.get("updated") or 0)


def live_rows(rows, archived_ids=(), archived_rows=None):
    """board 分支行集 -> 活板行：归档墓碑剔除（重开行保留，
    调用方须传候选归档版 archived_rows 供重开判据，缺证据
    fail-closed 剔除），按 id 排序。"""
    archived = set(archived_ids or ())
    return sorted(
        (r for r in rows or ()
         if not _is_tombstoned(r, archived, archived_rows)),
        key=lambda r: r["id"])


def _archived_candidate_rows(clone, rows, archived_ids):
    """候选中已归档 id 的归档版行 {id: row}：只按 ids 子集
    批量读（archiveio.load_archive_rows 一进程
    cat-file --batch），不逐轮加载归档全集；候选为空零
    读。archive 不可读抛 RuntimeError，调用方按各自
    fail-closed 口径处置（成员面抛错、机器面 unknown），
    不得静默按无归档放行复活。"""
    cand = {r["id"] for r in rows or ()} & set(archived_ids or ())
    if not cand:
        return {}
    return {r["id"]: r for r in archiveio.load_archive_rows(
        clone, ids=cand)}


def stale_archive_copies(face_rows, face_shas, archived_rows):
    """board 面上可物理删除的已归档旧副本
    [(id, path, sha)]（治根面）。

    判据：archive 正本存在且终结态、(gen, updated) 不低于
    副本（gen 倒挂 archive>副本与同 gen 同刻皆含），且副本
    按墓碑判据不进活板。重开行（非终结且新于归档版）与
    新于归档版的副本（待再归档）一律保留——删前正本在
    archive 且不旧于副本，删除不丢唯一件。无 sha 不列
    （CAS 无据不删）。"""
    out = []
    for r in face_rows or ():
        arch = (archived_rows or {}).get(r["id"])
        if arch is None or arch.get("state") != "done":
            continue
        if (arch.get("gen") or 0, arch.get("updated") or 0) < \
                (r.get("gen") or 0, r.get("updated") or 0):
            continue
        if not _is_tombstoned(r, {r["id"]}, archived_rows):
            continue
        path = f"board/{r['id']}.tsv"
        sha = (face_shas or {}).get(path)
        if sha:
            out.append((r["id"], path, sha))
    return sorted(out)


def board_branch_snapshot(clone, bad_files):
    """board 孤儿分支快照 -> (rows, shas, present)。present
    ＝本地 origin/board 引用可读；shas 为该树 board 路径
    blob sha（CAS 配此树）。ls-tree 取 sha＋
    cat-file --batch 一进程批量读（同 archiveio 形）；坏
    文件记 bad_files（带 ref 前缀）。"""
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


def read_board_branch(clone, archived_ids, bad_files):
    """成员面读板：board 分支行经归档墓碑过滤 ->
    (活板行, shas, present)。归档版候选子集读失败抛
    RuntimeError（fail-closed，与 schema.read_board_state
    读 archived_ids 同口径），不静默放行旧副本复活。"""
    rows, shas, present = board_branch_snapshot(clone, bad_files)
    if not present:
        return [], {}, False
    arch_rows = _archived_candidate_rows(clone, rows, archived_ids)
    return live_rows(rows, archived_ids, arch_rows), shas, True


def fetch_board_branch(clone):
    """显式 fetch 孤儿分支 -> "present"/"absent"/"unknown"。
    远端明确无 ref 才判 absent（不读本地残留旧引用冒充
    在）；其余 fetch 失败时本地 origin/board 可读判
    present（CAS expect 兜底陈旧），本地也无引用判
    unknown。absent/unknown 调用方一律 fail-closed，
    不退 main。"""
    branch = schema.BOARD_BRANCH
    try:
        r = subprocess.run(
            ["git", "-C", clone, "fetch", "-q", "origin",
             f"+refs/heads/{branch}:refs/remotes/origin/{branch}"],
            capture_output=True, text=True, timeout=120)
    except (subprocess.TimeoutExpired, OSError):
        return "unknown"
    if r.returncode == 0:
        return "present"
    if "couldn't find remote ref" in (r.stderr or ""):
        return "absent"
    probe = subprocess.run(
        ["git", "-C", clone, "rev-parse", "--verify", "-q",
         f"origin/{branch}"],
        capture_output=True, text=True, timeout=30)
    return "present" if probe.returncode == 0 else "unknown"


def machine_snapshot(clone, archived_ids, bad_files,
                     archived_rows=None):
    """机器面（reconciler/patrol）快照 -> dict(rows, shas,
    write_branch, stale_copies)。只读 board 分支：行经归档
    墓碑过滤、shas 配 board 树；stale_copies 为 board 面
    已归档旧副本物理删除清单 [(id, path, sha)]（文员每轮
    清扫存量，判据 stale_archive_copies）。分支缺席/未明、
    坏文件、归档版不可读一律 write_branch="unknown" 且
    rows 为空，调用方必须拒绝写板（fail-closed，不退
    main）。archived_rows 为调用方已载归档行 {id: row}
    （复用免重读）；未给则按候选 id 子集读归档分支。"""
    unknown = {"rows": [], "shas": {}, "write_branch": "unknown",
               "stale_copies": []}
    if fetch_board_branch(clone) != "present":
        return unknown
    bad_before = len(bad_files)
    rows, shas, present = board_branch_snapshot(clone, bad_files)
    if not present or len(bad_files) > bad_before:
        # board 面坏文件：行集缺该行，继续写会误删原件/复用
        # 行号，整轮 fail-closed（unknown 口径）。
        return unknown
    try:
        arch_rows = archived_rows if archived_rows is not None \
            else _archived_candidate_rows(clone, rows, archived_ids)
    except RuntimeError:
        # 归档版不可读：重开/旧副本无从区分，整轮
        # fail-closed（unknown 口径），不放行复活也不误删
        # 重开行。
        return unknown
    return {"rows": live_rows(rows, archived_ids, arch_rows),
            "shas": shas,
            "write_branch": schema.BOARD_BRANCH,
            "stale_copies": stale_archive_copies(
                rows, shas, arch_rows)}


def _manifest_path(root):
    git_dir = os.path.join(root, ".git")
    return os.path.join(git_dir if os.path.isdir(git_dir) else root,
                        "board-snapshot.json")


def materialize_board(root, archive_rows):
    """巡查落行前把 board/ 工作区物化为 board 分支板面：
    活板行（归档墓碑过滤）逐行写回 board_dir、活板外
    .tsv 删除；分支缺席/未明/坏文件抛 RuntimeError，
    调用方 fail-closed 本轮不落行。物化完成后写快照清单
    （.git/board-snapshot.json）供提交步 CAS：expect 钉
    物化时刻 board 树 sha。返回写目标分支（恒 "board"）。"""
    board_dir = os.path.join(root, "board")
    bad = []
    snap = machine_snapshot(
        root, {r["id"] for r in archive_rows or ()}, bad,
        archived_rows={r["id"]: r
                       for r in archive_rows or ()})
    if snap["write_branch"] == "unknown":
        raise RuntimeError("board 分支缺席/未明或板面坏文件，拒绝落行")
    if bad:
        print(f"巡查 board 读板披露：{'、'.join(bad)}",
              file=sys.stderr)
    desired = {f"{r['id']}.tsv": schema.dump_row(r)
               for r in snap["rows"]}
    os.makedirs(board_dir, exist_ok=True)
    for name in sorted(os.listdir(board_dir)):
        if name.endswith(".tsv") and name not in desired:
            os.remove(os.path.join(board_dir, name))
    for name, content in sorted(desired.items()):
        path = os.path.join(board_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                cur = f.read()
        except OSError:
            cur = None
        if cur != content:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
    with open(_manifest_path(root), "w", encoding="utf-8") as f:
        json.dump({"write_branch": snap["write_branch"],
                   "shas": {k: v for k, v in snap["shas"].items()
                            if k.startswith("board/")}}, f)
    return snap["write_branch"]


def commit_board(root):
    """巡查 board 改动提交（workflow 提交步调用）：必须有
    本轮物化快照清单（无清单/损坏拒绝，不退化整盘 diff）；
    只提交相对快照的触碰路径，经 store GitBackend 临时
    index 以 origin/board 为父落单提交，expect 钉快照
    sha、冲突整轮放弃下轮重做。清单读后即消费删除。
    返回进程退出码。"""
    try:
        with open(_manifest_path(root), encoding="utf-8") as f:
            manifest = json.load(f)
        os.remove(_manifest_path(root))
    except (OSError, ValueError):
        print("error: 无本轮物化快照清单，拒绝提交巡查板面",
              file=sys.stderr)
        return 2
    if fetch_board_branch(root) != "present":
        print("error: board 分支缺席/未明，拒绝提交巡查板面",
              file=sys.stderr)
        return 2
    target = schema.BOARD_BRANCH
    if manifest.get("write_branch") != target:
        print("巡查板面快照写目标已变，整轮放弃下轮重做",
              file=sys.stderr)
        return 0
    backend = store.GitBackend(root, ident="patrol")
    parent = backend.head(target)
    if not parent:
        print(f"error: origin/{target} 读不到，拒绝提交巡查板面",
              file=sys.stderr)
        return 2
    tree = backend._tree_shas(parent)
    board_dir = os.path.join(root, "board")
    disk = {}
    if os.path.isdir(board_dir):
        for name in sorted(os.listdir(board_dir)):
            if name.endswith(".tsv"):
                with open(os.path.join(board_dir, name),
                          encoding="utf-8") as f:
                    disk[f"board/{name}"] = f.read()
    base = manifest.get("shas") or {}
    entries, expect = [], {}
    for path in sorted(set(disk) | set(base)):
        if path in disk and store.blob_sha(disk[path]) != base.get(path):
            if path not in base and path in tree and \
                    store.blob_sha(disk[path]) != tree[path]:
                print(f"巡查板面提交撞并发新建 {path}，整轮放弃"
                      "下轮重做", file=sys.stderr)
                return 0
            if store.blob_sha(disk[path]) == tree.get(path):
                continue
            entries.append((path, disk[path]))
            if path in base:
                expect[path] = base[path]
        elif path not in disk and path in tree:
            entries.append((path, None))
            expect[path] = base[path]
    if not entries:
        print(f"巡查板面无改动（目标分支 {target}）")
        return 0
    try:
        store.Store(backend).publish(
            lambda: (entries, expect, len(entries)),
            "[reconcile] 巡查检查行更新",
            branch=target, retries=1, on_retry=lambda *a: None)
    except store.WriteError as e:
        if e.status in (store.CONFLICT_STATUS,
                        store.CREATE_EXISTS_STATUS):
            print(f"巡查板面提交撞并发（{e.detail}），整轮放弃"
                  "下轮重做", file=sys.stderr)
            return 0
        print(f"error: 巡查板面提交失败：{e}", file=sys.stderr)
        return 2
    print(f"巡查板面已提交 {len(entries)} 路径到 {target} 分支")
    return 0
