#!/usr/bin/env python3
"""boardio — 活板孤儿分支读法（迁移第二步）：读板双读孤儿
优先、main 兜底；写目标由分支在/缺席决定（在→board，
缺席→main，在/缺席未明→unknown 写 fail-closed，成员面见
schema.read_board_state、机器面见 machine_snapshot）。
分支未建时行为与迁移前逐字一致。只读、零 REST。"""
import json
import os
import subprocess
import sys

import archiveio
import schema
import store


def _is_tombstoned(row, archived_ids, archived_rows=None):
    """归档墓碑：已归档行不进活板，唯重开行保留。

    板面唯一删除是归档（副本落 archive＋删原件）。删除只落
    写目标面时，另一面留下的旧副本可能是归档前的任意快照
    （ready/gen1、doing/旧 updated 皆然，实证板行
    main 旧 ready 副本），
    只剔 done/cancelled 副本会让旧快照复活为活行。故判据
    改为与归档版比新旧（与合并序同口径：先 gen 后
    updated）：活行非终结态（非 done 且无 cancelled_by）
    且 (gen, updated) 严格高于归档版，才是归档后重开
    （claim/回收/交接均 gen+1，同 gen 重开 updated 亦晚于
    归档版 done 时刻），保留；其余一律墓碑剔除——含终结
    态副本（原行为）、同 gen 同刻异状态（墓碑赢平局）、
    以及无归档版行证据时（archived_rows 缺该 id，
    fail-closed 不放行复活，重开须有证据）。"""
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


def _archived_candidate_rows(clone, main_rows, orphan_rows,
                             archived_ids):
    """合并候选中已归档 id 的归档版行 {id: row}：只按 ids
    子集批量读（archiveio.load_archive_rows 一进程
    cat-file --batch），不逐轮加载归档全集；候选为空零
    读。archive 不可读抛 RuntimeError，调用方按各自
    fail-closed 口径处置（成员面抛错、机器面 unknown），
    不得静默按无归档合并放行复活。"""
    cand = {r["id"] for r in list(main_rows or ())
            + list(orphan_rows or ())} & set(archived_ids or ())
    if not cand:
        return {}
    return {r["id"]: r for r in archiveio.load_archive_rows(
        clone, ids=cand)}


def stale_archive_copies(face_rows, face_shas, archived_rows):
    """一面（main/board）上可物理删除的已归档旧副本
    [(id, path, sha)]（板行 5981，5978 裁定治根面）。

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


def merge_board_rows(main_rows, orphan_rows, archived_ids=(),
                     conflicts=None, archived_rows=None):
    """双读合并：孤儿优先、main 兜底。同一行先比 gen（owner/
    state 转移围栏，旧 gen 晚写不得覆盖新 claim）再比
    updated，全等取孤儿版；两边独有行都保留（旧版仍写
    main 的新行不被孤儿旧快照遮住）；归档墓碑行剔除
    （_is_tombstoned：旧副本不复活、重开行保留，调用方
    须传候选归档版 archived_rows 供重开判据，缺证据
    fail-closed 剔除）。按 id 排序。"""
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
            if not _is_tombstoned(by_id[k], archived,
                                  archived_rows)]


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
    # 归档版候选子集读失败抛 RuntimeError（成员面
    # fail-closed，与 schema.read_board_state 读
    # archived_ids 同口径）：不静默放行旧副本复活。
    arch_rows = _archived_candidate_rows(
        clone, rows, orphan_rows, archived_ids)
    rows = merge_board_rows(rows, orphan_rows, archived_ids,
                            conflicts=bad_files,
                            archived_rows=arch_rows)
    shas = {k: v for k, v in shas.items() if not (
        k.startswith("board/") and k.endswith(".tsv"))}
    shas.update(orphan_shas)
    return rows, shas, schema.BOARD_BRANCH, "board+main"


def fetch_board_branch(clone):
    """显式 fetch 孤儿分支 -> "present"/"absent"/"unknown"。
    远端明确无 ref 才判 absent（不读本地残留旧引用冒充在）；
    其余 fetch 失败时本地 origin/board 可读判 present（与
    schema.read_board_state 同口径，CAS expect 兜底陈旧），
    本地也无引用判 unknown，调用方写 fail-closed。"""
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


def machine_snapshot(clone, main_rows, main_shas, archived_ids,
                     bad_files, archived_rows=None):
    """机器面（reconciler/patrol）双读快照 -> dict(rows, shas,
    write_branch, main_only_ids)。main_rows/main_shas 为调用方
    同源 main 快照（rows 与 sha 同一快照，CAS 配对不破）；
    分支在则合并行＋shas 配孤儿树、main 独有行 id 单列
    （写时在孤儿新建物化）；stale_copies 为双面已归档旧
    副本物理删除清单 {branch: [(id, path, sha)]}（5981：
    归档同批删双面＋文员每轮清扫存量，判据
    stale_archive_copies）；main_copy_shas 为 main 面全部
    board 文件 sha（归档同批删 main 副本 CAS 用，不限 main
    胜出行；main_shas 仍只 main 胜出行供巡查提交核对）；
    缺席原样 main；unknown 原样返回 main 面行但 write_branch
    ="unknown"，调用方必须拒绝写板防双写。archived_rows
    为调用方已载归档行 {id: row}（复用免重读）；未给则按
    合并候选 id 子集读归档分支，读失败 unknown
    fail-closed。"""
    state = fetch_board_branch(clone)
    if state == "absent":
        return {"rows": main_rows, "shas": main_shas,
                "write_branch": "main", "main_only_ids": set(),
                "main_won_ids": set(), "main_shas": {},
                "stale_copies": {}, "main_copy_shas": {}}
    if state == "unknown":
        return {"rows": main_rows, "shas": main_shas,
                "write_branch": "unknown", "main_only_ids": set(),
                "main_won_ids": set(), "main_shas": {},
                "stale_copies": {}, "main_copy_shas": {}}
    bad_before = len(bad_files)
    orphan_rows, orphan_shas, present = orphan_board_snapshot(
        clone, bad_files)
    if not present or len(bad_files) > bad_before:
        # 孤儿面坏文件：合并行缺该行，继续写会误删原件/复用
        # 行号，整轮 fail-closed（unknown 口径）。
        return {"rows": main_rows, "shas": main_shas,
                "write_branch": "unknown", "main_only_ids": set(),
                "main_won_ids": set(), "main_shas": {},
                "stale_copies": {}, "main_copy_shas": {}}
    try:
        arch_rows = archived_rows if archived_rows is not None \
            else _archived_candidate_rows(
                clone, main_rows, orphan_rows, archived_ids)
    except RuntimeError:
        # 归档版不可读：重开/旧副本无从区分，整轮
        # fail-closed（unknown 口径），不放行复活也不误删
        # 重开行。
        return {"rows": main_rows, "shas": main_shas,
                "write_branch": "unknown", "main_only_ids": set(),
                "main_won_ids": set(), "main_shas": {},
                "stale_copies": {}, "main_copy_shas": {}}
    rows = merge_board_rows(main_rows, orphan_rows, archived_ids,
                            conflicts=bad_files,
                            archived_rows=arch_rows)
    shas = {k: v for k, v in main_shas.items() if not (
        k.startswith("board/") and k.endswith(".tsv"))}
    shas.update(orphan_shas)
    orphan_ids = {r["id"] for r in orphan_rows}
    merged = {r["id"]: r for r in rows}
    main_only = {r["id"] for r in main_rows
                 if r["id"] not in orphan_ids and r["id"] in merged}
    # main 版胜出行（含 main 独有）：落写前须核 main 现行 sha
    # 与快照一致，否则快照后 main 更新会被 board 版遮住。
    main_won = {r["id"] for r in main_rows
                if merged.get(r["id"]) == r}
    return {"rows": rows, "shas": shas,
            "write_branch": schema.BOARD_BRANCH,
            "main_only_ids": main_only, "main_won_ids": main_won,
            "main_shas": {k: v for k, v in main_shas.items()
                          if k.startswith("board/")
                          and k[6:-4].isdigit()
                          and int(k[6:-4]) in main_won},
            "main_copy_shas": {k: v for k, v in main_shas.items()
                               if k.startswith("board/")
                               and k[6:-4].isdigit()},
            "stale_copies": {
                "main": stale_archive_copies(
                    main_rows, main_shas, arch_rows),
                schema.BOARD_BRANCH: stale_archive_copies(
                    orphan_rows, orphan_shas, arch_rows)}}

def _manifest_path(root):
    git_dir = os.path.join(root, ".git")
    return os.path.join(git_dir if os.path.isdir(git_dir) else root,
                        "board-snapshot.json")


def materialize_board(root, archive_rows):
    """巡查落行前把 board/ 工作区物化为双读合并板面（迁移
    第二步 2b）：分支在则合并行（gen 围栏＋归档墓碑）逐行
    写回 board_dir、合并外 .tsv 删除，main 独有行由此显式
    物化进孤儿面；缺席原样 main 不动；unknown/坏文件抛
    RuntimeError，调用方 fail-closed 本轮不落行。物化完成
    后写快照清单（.git/board-snapshot.json）供提交步 CAS：
    expect 钉物化时刻写目标树 sha，main 版胜出行另记 main
    快照 sha 供提交前核对。返回写目标分支。"""
    board_dir = os.path.join(root, "board")
    main_rows = schema.load_board_dir(board_dir)
    main_shas = {}
    if os.path.isdir(board_dir):
        for name in sorted(os.listdir(board_dir)):
            if name.endswith(".tsv"):
                with open(os.path.join(board_dir, name),
                          encoding="utf-8") as f:
                    main_shas[f"board/{name}"] = store.blob_sha(f.read())
    if len(main_shas) != len(main_rows):
        raise RuntimeError("main 板面有坏文件，拒绝落行")
    bad = []
    snap = machine_snapshot(
        root, main_rows, main_shas,
        {r["id"] for r in archive_rows or ()}, bad,
        archived_rows={r["id"]: r
                       for r in archive_rows or ()})
    if snap["write_branch"] == "unknown":
        raise RuntimeError("board 分支在/缺席未明或孤儿面坏文件，拒绝落行")
    if bad:
        print(f"巡查 board 双读合并披露：{'、'.join(bad)}",
              file=sys.stderr)
    if snap["write_branch"] == "board":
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
                            if k.startswith("board/")},
                   "main_shas": snap.get("main_shas") or {}}, f)
    return snap["write_branch"]


def commit_board(root):
    """巡查 board 改动提交（workflow 提交步调用）：必须有
    本轮物化快照清单（无清单/损坏拒绝，不退化整盘 diff）；
    只提交相对快照的触碰路径，经 store GitBackend 临时
    index 以 origin/<目标> 为父落单提交，expect 钉快照
    sha、冲突整轮放弃下轮重做；main 版胜出行提交前核
    origin/main 现行 sha 与快照一致。清单读后即消费删除。
    返回进程退出码。"""
    try:
        with open(_manifest_path(root), encoding="utf-8") as f:
            manifest = json.load(f)
        os.remove(_manifest_path(root))
    except (OSError, ValueError):
        print("error: 无本轮物化快照清单，拒绝提交巡查板面",
              file=sys.stderr)
        return 2
    state = fetch_board_branch(root)
    if state == "unknown":
        print("error: board 分支在/缺席未明，拒绝提交巡查板面",
              file=sys.stderr)
        return 2
    target = "board" if state == "present" else "main"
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
    if target == "board" and manifest.get("main_shas"):
        main_parent = backend.head("main")
        main_tree = backend._tree_shas(main_parent)
        for path, sha in manifest["main_shas"].items():
            if main_tree.get(path) != sha:
                print(f"巡查板面 main 快照已变 {path}，整轮放弃"
                      "下轮重做", file=sys.stderr)
                return 0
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
