#!/usr/bin/env python3
"""boardhist — 板的 git 历史层（只读）：按行走版本、版本时间、转移序列。

为什么存在：年龄口径（设计稿 5.3）要「当前 (state, owner) 组合的
进入时刻」，这只能从 pings 仓 git 历史里走出来——每次板变更都是一
次提交，历史即时间序列，不落新快照（设计稿六节）。本模块是唯一
历史读法：show 的全史、load/stuck 的版本年龄、stats_extract 的
转移事件都建在它上面，不许各命令另拼 git log。

全部只读：只跑 git log / git show，不写工作区、不写远端。
"""
import subprocess

import teamlib


def _git(clone, *args):
    r = subprocess.run(["git", "-C", clone] + list(args),
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return ""
    return r.stdout


def _row_at(clone, sha, rid):
    """某提交时该行的内容（先活板路径后归档路径）；不存在返回 None。"""
    for path in (f"board/{rid}.tsv", f"board-archive/{rid}.tsv"):
        text = _git(clone, "show", f"{sha}:{path}")
        if text:
            rows = teamlib.parse_board(text)
            if rows:
                return rows[0]
    return None


def row_versions(clone, rid):
    """该行全部版本 [(epoch, row|None)]，时刻升序。None＝该提交后
    文件不存在（删除点；归档是移动，删除点后通常紧跟归档版本）。"""
    out = _git(clone, "log", "--reverse", "--format=%H %ct", "--",
               f"board/{rid}.tsv", f"board-archive/{rid}.tsv")
    versions = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        sha, epoch = parts[0], int(parts[1])
        versions.append((epoch, _row_at(clone, sha, rid)))
    return versions


def transitions(versions):
    """版本序列 -> 转移序列：每项 {epoch, gen, state, owner,
    lease_until, dispatched（set/cleared/None）, changed（变化字段名）,
    present}。首个版本 changed 记为 ["created"]（或归档首现）。"""
    out = []
    prev = None
    for epoch, row in versions:
        if row is None:
            if prev is not None:
                out.append({"epoch": epoch, "gen": prev.get("gen"),
                            "state": prev.get("state"),
                            "owner": prev.get("owner"),
                            "lease_until": prev.get("lease_until"),
                            "dispatched": None, "changed": ["deleted"],
                            "present": False})
            prev = None
            continue
        meta = teamlib.parse_meta(row.get("meta") or "")
        disp = "set" if meta.get("dispatched") else None
        if prev is None:
            changed = ["created"]
        else:
            changed = [k for k in ("state", "owner", "gen", "lease_until",
                                   "blocked_by", "kind", "ref", "title")
                       if row.get(k) != prev.get(k)]
            pmeta = teamlib.parse_meta(prev.get("meta") or "")
            if bool(pmeta.get("dispatched")) != bool(meta.get("dispatched")):
                disp = "set" if meta.get("dispatched") else "cleared"
                changed.append("dispatched")
            elif meta.get("dispatched") and \
                    meta.get("dispatched") != pmeta.get("dispatched"):
                disp = "set"
                changed.append("dispatched")
        out.append({"epoch": epoch, "gen": row.get("gen"),
                    "state": row.get("state"), "owner": row.get("owner"),
                    "lease_until": row.get("lease_until"),
                    "dispatched": disp, "changed": changed,
                    "present": True})
        prev = row
    return out


def entered_at(versions):
    """当前 (state, owner) 组合的进入时刻（版本时间）：从最新版本
    往回走，组合不变则继续，变了即停，取该段最早版本的时刻。
    无版本或最新版本不存在（行已删）返回 None。"""
    if not versions:
        return None
    latest = versions[-1][1]
    if latest is None:
        return None
    combo = (latest.get("state"), latest.get("owner"))
    since = versions[-1][0]
    for epoch, row in reversed(versions[:-1]):
        if row is None or (row.get("state"), row.get("owner")) != combo:
            break
        since = epoch
    return since


def ages_for(clone, rids):
    """批量取版本进入时刻 {rid: epoch|None}（load/stuck 的年龄源）。
    逐行走版本——只对需要年龄的行调用（在办/池 ready），不全板走。"""
    return {rid: entered_at(row_versions(clone, rid)) for rid in rids}


def board_commits(clone):
    """全量走一遍板历史：生成 (epoch, sha, [(status, path), ...])，
    时刻升序。status 为 git name-status 的首字母（A/M/D/R/C）。
    stats_extract 的唯一历史入口（设计稿第 5 步）。"""
    out = _git(clone, "log", "--reverse", "--format=COMMIT %H %ct",
               "--name-status", "--", "board", "board-archive")
    cur = None
    for line in out.splitlines():
        if line.startswith("COMMIT "):
            if cur is not None:
                yield cur
            _c, sha, epoch = line.split()
            cur = (int(epoch), sha, [])
        elif line.strip() and cur is not None:
            parts = line.split("\t")
            status = parts[0][:1]
            path = parts[-1]  # rename 取新路径
            if (path.startswith("board/") or
                    path.startswith("board-archive/")) \
                    and path.endswith(".tsv"):
                cur[2].append((status, path))
    if cur is not None:
        yield cur


def file_row_at(clone, sha, path):
    """某提交时某路径的行内容；不存在/解析不出返回 None。"""
    text = _git(clone, "show", f"{sha}:{path}")
    if not text:
        return None
    rows = teamlib.parse_board(text)
    return rows[0] if rows else None
