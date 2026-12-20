#!/usr/bin/env python3
"""worldio — world 快照组装与发布（by940528-sudo/muse-ops#649）。

GitHub 事实读只走 gh.Client.sync（Facts 增量读模型，since
水位/缓存/unknown 口径在 gh 包）；本模块只剩 git 读板与戳
（board/ 孤儿分支优先＋main 兜底双读迁移第二步、
stamps/ 孤儿分支，fetch+ls-tree+cat-file
批量读零 REST，解析复用 facts 单点）、快照组装（verdict
身份线索反查补齐、内容哈希去重）与发布。输出快照形状与
derive.py 文件头接口一致。

用法：python3 worldio.py snapshot [--root .] [--prev world.json]
      [--out world.json] [--no-git]
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import boardio  # noqa: E402  活板孤儿分支双读合并
import schema  # noqa: E402  板/戳解析唯一正本
import gh  # noqa: E402  GitHub 读单点

OWNER = gh.OWNER
SNAPSHOT_VERSION = 1


def _iso(epoch):
    return datetime.fromtimestamp(
        epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git_runner(repo_root):
    def run(args, input_bytes=None, env_extra=None):
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        r = subprocess.run(["git", "-C", repo_root] + list(args),
                           input=input_bytes, capture_output=True,
                           timeout=300, env=env)
        # 失败时 stderr 并入 out：fetch 缺席判据（couldn't find
        # remote ref）与 schema 同口径，成功路 out 不变。
        return r.returncode, (r.stdout if r.returncode == 0
                              else r.stdout + r.stderr)
    return run


def _read_tree_files(run, ref, prefix, degraded, label):
    """git ls-tree + cat-file --batch 批量读 ref 下 prefix/* 文件。
    返回 {path: text}；整树读不到返回 {} 并 degraded 出声。"""
    rc, out = run(["ls-tree", "-r", "-z", ref, "--", prefix])
    if rc != 0:
        degraded.append(f"{label} ls-tree {ref} 失败（rc={rc}）")
        return {}
    entries = []  # (blob_sha, path)
    for rec in out.split(b"\0"):
        if not rec or b"\t" not in rec:
            continue
        meta, path = rec.split(b"\t", 1)
        parts = meta.split()
        if len(parts) >= 3 and parts[1] == b"blob":
            entries.append((parts[2].decode(), path.decode()))
    if not entries:
        return {}
    rc, out = run(["cat-file", "--batch"],
                  input_bytes=("\n".join(s for s, _ in entries)
                               + "\n").encode())
    if rc != 0:
        degraded.append(f"{label} cat-file --batch 失败（rc={rc}）")
        return {}
    files = {}
    pos = 0
    for sha, path in entries:
        nl = out.find(b"\n", pos)
        if nl < 0:
            degraded.append(f"{label} cat-file 输出截断于 {path}")
            break
        header = out[pos:nl].decode(errors="replace").split()
        pos = nl + 1
        if len(header) < 3 or header[1] != "blob":
            degraded.append(f"{label} 文件 {path} 读取失败（{header}）")
            continue
        size = int(header[2])
        files[path] = out[pos:pos + size].decode(errors="replace")
        pos += size + 1  # 内容后跟一个换行
    return files


def _rows_from_files(files, degraded, label):
    rows = []
    for path in sorted(files):
        if not path.endswith(".tsv"):
            continue
        parsed, bad = schema.parse_board_checked(files[path])
        rows += parsed
        for line in bad:
            degraded.append(f"{label}坏行 {path}: {line[:80]}")
    return rows


def _archived_tombstone(run, arch_ref, rows, orows, fetch,
                        degraded):
    """归档墓碑集＋候选归档版行 -> (archived_ids, {id: row})。"""
    # 归档墓碑集：archive 分支文件名即 id（与
    # archiveio.archived_ids_branch 同口径，ref
    # 形态随 orphan_ref）；读不到 degraded 出声，
    # 不冒充已剔除。重开判据须归档版行：只按合并候选 id 子集 cat-file
    # 批量读 blob，不读归档全集；候选 blob 读
    # 失败 degraded 出声且该 id 无归档版证据，
    # 合并 fail-closed 剔除不放行复活。
    arc, aout = run(["ls-tree", "-r",
                     arch_ref, "--", "board-archive/"])
    arch_rows = {}
    if arc == 0:
        arch_shas = {}
        for line in aout.decode(
                "utf-8", "replace").splitlines():
            if "\t" not in line:
                continue
            meta, path = line.split("\t", 1)
            parts = meta.split()
            stem = os.path.basename(path)[:-4]
            if (len(parts) >= 3
                    and parts[1] == "blob"
                    and stem.isdigit()):
                arch_shas[int(stem)] = parts[2]
        archived = set(arch_shas)
        cand = sorted(
            {r["id"] for r in rows + orows}
            & archived)
        if cand:
            crc, cout = run(
                ["cat-file", "--batch"],
                input_bytes=("\n".join(
                    arch_shas[i] for i in cand)
                    + "\n").encode())
            if crc != 0:
                degraded.append(
                    "归档版候选行不可读，相关行"
                    "按墓碑剔除")
            else:
                pos = 0
                for rid in cand:
                    nl = cout.find(b"\n", pos)
                    if nl < 0:
                        degraded.append(
                            "归档版候选行读取截断，"
                            "相关行按墓碑剔除")
                        break
                    header = cout[pos:nl].decode(
                        errors="replace").split()
                    pos = nl + 1
                    if len(header) < 3 or \
                            header[1] != "blob":
                        degraded.append(
                            f"归档版行 {rid} 读取"
                            "失败，按墓碑剔除")
                        continue
                    size = int(header[2])
                    text = cout[pos:pos + size].decode(
                        "utf-8", "surrogateescape")
                    pos += size + 1
                    parsed, bad = \
                        schema.parse_board_checked(text)
                    for r in parsed:
                        arch_rows[r["id"]] = r
                    if bad:
                        degraded.append(
                            f"归档版行 {rid} 坏行，"
                            "按墓碑剔除")
    else:
        archived = ()
        if fetch:
            degraded.append(
                "归档墓碑集不可读，合并未剔除已归档行")
    return archived, arch_rows


def read_board_git(repo_root, ref="origin/main", fetch=True, runner=None):
    """git 读活板：fetch 后批量读 board/*.tsv，facts 解析。
    返回 (rows, degraded)；坏行进 degraded 不炸全板。

    双读（迁移第二步）：ref 为 main 面时再读活板孤儿分支
    board/ 并 boardio.merge_board_rows 合并（孤儿优先、main
    兜底、gen 优先再 updated、归档墓碑剔除）；孤儿分支
    未建（远端明确无 ref，与 schema 缺席判据收敛）静默只
    读 main、不进 degraded，其余 fetch 失败 degraded 出声。
    ref 已是孤儿分支本身时不重复双读。"""
    run = runner or _git_runner(repo_root)
    degraded = []
    branch = ref.split("/", 1)[1] if "/" in ref else ref
    if fetch:
        rc, _ = run(schema.fetch_args(branch))  # 显式 refspec，防单分支克隆冻结 origin/<branch>
        if rc != 0:
            degraded.append(f"活板 fetch origin {branch} 失败（rc={rc}），"
                            f"按本地 {ref} 读")
    files = _read_tree_files(run, ref, "board/", degraded, "活板")
    rows = _rows_from_files(files, degraded, "活板")
    if branch != schema.BOARD_BRANCH:
        orphan_ref = (f"origin/{schema.BOARD_BRANCH}"
                      if "/" in ref else schema.BOARD_BRANCH)
        absent = False
        fetch_failed = False
        if fetch:
            rc, out = run(schema.fetch_args(schema.BOARD_BRANCH))
            absent = (rc != 0 and b"couldn't find remote ref"
                      in (out or b""))
            fetch_failed = rc != 0 and not absent
        if not absent:
            rc, _ = run(["ls-tree", "-r", "-z", orphan_ref,
                         "--", "board/"])
            if rc == 0:
                if fetch_failed:
                    degraded.append(
                        f"活板孤儿分支 fetch 失败，按本地 {orphan_ref} 读")
                ofiles = _read_tree_files(run, orphan_ref, "board/",
                                          degraded, "活板孤儿分支")
                orows = _rows_from_files(ofiles, degraded,
                                         "活板孤儿分支")
                arch_ref = ("origin/archive" if "/" in ref
                            else "archive")
                archived, arch_rows = _archived_tombstone(
                    run, arch_ref, rows, orows, fetch, degraded)
                rows = boardio.merge_board_rows(
                    rows, orows, archived, conflicts=degraded,
                    archived_rows=arch_rows)
            elif fetch_failed or not fetch:
                # fetch 非缺席失败且本地无引用、或未 fetch 且
                # 本地无引用：孤儿面状态未知，出声不冒充只有
                # main（fetch=False 的本地夹具无 board 分支
                # 时由调用方 ref 形态决定，见测试口径）。
                if fetch_failed:
                    degraded.append(
                        "活板孤儿分支 fetch 失败且本地无引用，"
                        "按 main 读")
    rows.sort(key=lambda r: r["id"])
    return rows, degraded


def read_archived_board_git(repo_root, open_refs, ref="origin/archive",
                            runner=None, extra_ids=()):
    """git 读归档子集：archive 分支中 ref 指向 open_refs 的行，
    外加 extra_ids 身份线索行（板行 4682）；待关判据必要一半
    （板行 4456）。返回 (rows, degraded)，坏行进 degraded。"""
    run = runner or _git_runner(repo_root)
    degraded = []
    files = _read_tree_files(run, ref, "board-archive/",
                             degraded, "归档板")
    rows = []
    for path in sorted(files):
        if not path.endswith(".tsv"):
            continue
        parsed, bad = schema.parse_board_checked(files[path])
        for r in parsed:
            if schema.normalize_ref(r.get("ref") or "") in open_refs \
                    or r.get("id") in extra_ids:
                rows.append(r)
        for line in bad:
            degraded.append(f"归档板坏行 {path}: {line[:80]}")
    rows.sort(key=lambda r: r["id"])
    return rows, degraded


def read_stamps_git(repo_root, ref="origin/stamps", fetch=True, runner=None):
    """git 读心跳戳：stamps 孤儿分支 stamps/*.txt，facts 解析。
    返回 (heartbeats, degraded)，heartbeats 形状
    {代号: {at, used_pct, quota_rem, reset_at, brief_ver, ...}}。"""
    run = runner or _git_runner(repo_root)
    degraded = []
    if fetch:
        branch = ref.split("/", 1)[1] if "/" in ref else ref
        rc, _ = run(schema.fetch_args(branch))  # 显式 refspec，防单分支克隆冻结 origin/<branch>
        if rc != 0:
            degraded.append(f"戳 fetch origin {branch} 失败（rc={rc}），"
                            f"按本地 {ref} 读")
    files = _read_tree_files(run, ref, "stamps/", degraded, "戳")
    heartbeats = {}
    for path in sorted(files):
        if not path.endswith(".txt"):
            continue
        member = os.path.basename(path)[:-len(".txt")]
        st = schema.parse_stamp(files[path])
        if st is None:
            degraded.append(f"戳文件 {path} 解析不出戳")
            continue
        heartbeats[member] = {
            "at": st["epoch"], "used_pct": st["used_pct"],
            "quota_rem": st["quota_rem"], "reset_at": st["reset_at"],
            "team_ver": st["team_ver"], "brief_ver": st["brief_ver"],
            "brief_gap": st.get("brief_gap"),
            "degraded": False, "reason": ""}
    return heartbeats, degraded


# ---------------------------------------------------------------- 快照与去重

def canonical_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def content_hash(snapshot):
    """快照内容哈希：只算事实面，易变字段（generated_at/rest）
    不进哈希——事实未变则哈希恒等，发布去重据此判。"""
    core = {k: snapshot.get(k) for k in
            ("version", "facts", "board", "board_archived",
             "heartbeats", "watermarks", "degraded")}
    return hashlib.sha256(canonical_json(core).encode()).hexdigest()


def _candidate_ids(entry, cand_key, legacy_key):
    """条目身份候选行号集（归档 extra_ids 收集）：新 board_candidates 全带，旧裸 board_row 兼容。"""
    ids = {c[0] for c in entry.get(cand_key) or [] if isinstance(c, (list, tuple)) and c}
    if entry.get(legacy_key) is not None:
        ids.add(entry[legacy_key])
    return ids


def _resolve_identity_entry(entry, by_key, cand_key, legacy_key, rows, pr_ref,
                            label, tail, degraded, pr_label):
    """assemble 板行候选反查：判据单点 schema.resolve_board_candidates
    （署名语境或本 PR 审查行，引用行跳过）。认出写 by 并清线索；合格候选查不到保留
    线索下轮重试＋degraded；只有引用行则身份未知 degraded 后清线索（不误认 owner）。"""
    cands = entry.get(cand_key)
    if cands is None and entry.get(legacy_key) is not None:
        cands = [entry[legacy_key]]
    if entry.get(by_key) or not cands:
        entry.pop(cand_key, None); entry.pop(legacy_key, None); return
    owner, pending = schema.resolve_board_candidates(cands, rows, pr_ref)
    if owner:
        entry[by_key] = owner
        entry.pop(cand_key, None); entry.pop(legacy_key, None)
    elif pending:
        entry[cand_key] = [c for c in cands
                           if (c[0] if isinstance(c, (list, tuple)) else c) in pending]
        entry[legacy_key] = pending[0]
        degraded.append(f"{pr_label} {label}身份未知 degraded：板行 {pending[0]} "
                        f"owner 查不到/非成员代号，{tail}")
    else:
        entry.pop(cand_key, None); entry.pop(legacy_key, None)
        degraded.append(f"{pr_label} {label}身份未知 degraded：只有引用板行"
                        f"（非署名语境/非本 PR 审查行），{tail}")


def assemble_snapshot(api, repo_root=None, prev=None, now=None,
                      repos=None, owner=OWNER, git_fetch=True):
    """组装一份完整 world 快照：gh Facts 增量 + git 板/戳。
    repo_root 为 None 时跳过 git 面（board/heartbeats 置空并
    degraded 出声，不冒充读到）。"""
    if now is None:
        now = int(time.time())
    got = gh.Client(api).sync(prev=prev, repos=repos,
                              owner=owner, now=now).as_dict()
    degraded = list(got["degraded"])
    if repo_root:
        board, deg = read_board_git(repo_root, fetch=git_fetch)
        degraded += deg
        # 归档子集（板行 4456）：open 单名下归档行供 derive待关判读；另带身份线索行号（板行 4682）供下方反查，已关单其余归档行不进快照，claim 面现查归档全集。
        open_refs = { schema.normalize_ref(
                f"{i.get('repo')}#{i.get('number')}")
            for i in got["facts"].get("issues") or []
            if i.get("state") == "open"}
        id_ids = set()
        for pr in got["facts"].get("prs") or []:
            for e in (pr.get("verdicts") or []) + \
                    (pr.get("rework_done") or []) + \
                    (pr.get("suspended_reviews") or []):
                id_ids |= _candidate_ids(
                    e, "board_candidates", "board_row")
            id_ids |= _candidate_ids(pr, "head_pusher_candidates",
                                     "head_pusher_board_row")
        if git_fetch:
            rc, _ = _git_runner(repo_root)(schema.fetch_args(
                schema.ARCHIVE_BRANCH))
            if rc != 0:
                degraded.append(f"归档 fetch origin "
                    f"{schema.ARCHIVE_BRANCH} 失败（rc={rc}），"
                    f"按本地 origin/{schema.ARCHIVE_BRANCH} 读")
        board_archived, deg = read_archived_board_git(
            repo_root, open_refs, extra_ids=id_ids - {None})
        degraded += deg
        heartbeats, deg = read_stamps_git(repo_root, fetch=git_fetch)
        degraded += deg
    else:
        board, board_archived, heartbeats = [], [], {}
        degraded.append("未给 repo_root：板/戳未读（git 面跳过）")
    # verdict 板行候选反查 owner 补齐 by（muse-ops#500 裁定四第三顺位）：反查面活板＋归档行并集（板行 4682，审查行合入后归档）；只认署名语境/本 PR 审查行，引用裁定/
    # 实施行不作线索（板行 4725，实证 pings#209）；合格候选查不到保持未知出声且保留线索下轮重试。
    id_rows = schema.identity_rows(board, board_archived)
    for pr in (got["facts"].get("prs") or []):
        pr_ref = schema.make_ref(pr.get("repo") or "",
                                pr.get("number") or 0)
        pr_label = f"{pr.get('repo')}#{pr.get('number')}"
        # 评论信号三面（verdict/返工回执 ops#600/挂起续审板行 4767）板行候选同口径反查，表驱动不各写一份。
        for key, label, tail in (
                ("verdicts", "verdict ", "不计数不排除"),
                ("rework_done", "返工回执", "信号不成立"),
                ("suspended_reviews", "挂起续审", "信号不成立")):
            for e in pr.get(key) or []:
                _resolve_identity_entry(
                    e, "by", "board_candidates", "board_row",
                    id_rows, pr_ref, label, tail, degraded, pr_label)
        # 推头者板行候选同口径反查（板行 3462）
        _resolve_identity_entry(
            pr, "head_pusher", "head_pusher_candidates",
            "head_pusher_board_row", id_rows, pr_ref, "推头者",
            "不排除", degraded, pr_label)
    snap = {"version": SNAPSHOT_VERSION, "generated_at": now,
            "generated_at_iso": _iso(now),
            "watermarks": got["watermarks"], "facts": got["facts"],
            "board": board, "board_archived": board_archived,
            "heartbeats": heartbeats,
            "degraded": degraded, "rest": got["rest"]}
    snap["content_hash"] = content_hash(snap)
    # 新鲜度三元组与快照标识随快照发布（ops#589）：消费方 （门铃/next）以同一标识判同快照，不各拼时刻。
    snap["freshness"] = schema.freshness(
        now, "world", now, schema.WORLD_FRESH_SEC)
    snap["snapshot_id"] = schema.snapshot_id(
        "world", now, snap["content_hash"])
    return snap


def snapshot_text(snapshot):
    """world.json 落盘文本（稳定排序，尾随换行）。"""
    return json.dumps(snapshot, ensure_ascii=False, sort_keys=True,
                      indent=1) + "\n"


def publish(snapshot, prev_hash, writer):
    """哈希去重发布：与 prev_hash 相同则不调 writer。
    writer(files: {path: text}) 负责实际落盘/提交；
    返回 {published, content_hash, reason}。"""
    h = snapshot.get("content_hash") or content_hash(snapshot)
    if prev_hash and prev_hash == h:
        return {"published": False, "content_hash": h,
                "reason": "内容哈希未变，去重跳过"}
    writer({"world.json": snapshot_text(snapshot)})
    return {"published": True, "content_hash": h, "reason": "内容已变"}


def write_world_dir(directory):
    """本地目录 writer：原子写（临时文件 + os.replace）。"""
    def writer(files):
        os.makedirs(directory, exist_ok=True)
        for path, text in files.items():
            target = os.path.join(directory, path)
            os.makedirs(os.path.dirname(target) or directory,
                        exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target)
                                       or directory)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(tmp, target)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
    return writer


# ---------------------------------------------------------------- CLI

def _load_prev(path):
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return None


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="world IO 适配层")
    sub = ap.add_subparsers(dest="cmd", required=True)
    snap = sub.add_parser("snapshot", help="增量取事实+读板戳，组装快照")
    snap.add_argument("--root", default=".",
                      help="muse-pings 克隆根（git 读板/戳）")
    snap.add_argument("--prev", default=None,
                      help="上一份 world.json（增量水位来源；缺省取 --out）")
    snap.add_argument("--out", default="world.json",
                      help="快照输出文件（哈希未变不重写）")
    snap.add_argument("--no-git", action="store_true",
                      help="跳过 git 板/戳面")
    args = ap.parse_args(argv)
    if args.cmd == "snapshot":
        from gh import transport
        prev = _load_prev(args.prev or args.out)
        snapshot = assemble_snapshot(
            transport.call_api,
            repo_root=None if args.no_git else args.root, prev=prev)
        out_dir = os.path.dirname(os.path.abspath(args.out))
        out_name = os.path.basename(args.out)

        def writer(files):
            write_world_dir(out_dir)({out_name: files["world.json"]})

        result = publish(snapshot, (prev or {}).get("content_hash"),
                         writer)
        print(json.dumps({
            "content_hash": result["content_hash"],
            "published": result["published"], "reason": result["reason"],
            "prs": len(snapshot["facts"]["prs"]),
            "issues": len(snapshot["facts"]["issues"]),
            "board_rows": len(snapshot["board"]),
            "heartbeats": len(snapshot["heartbeats"]),
            "watermarks": snapshot["watermarks"],
            "rest": snapshot["rest"],
            "degraded": snapshot["degraded"],
        }, ensure_ascii=False, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
