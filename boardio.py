#!/usr/bin/env python3
"""boardio — 活板孤儿分支读法（迁移第一步）：读板时孤儿
分支 board/ 优先、main 兜底、同一行以新者为准；写仍写
main（写改投是第二步）。分支未建时读法静默回退 main，
与 stamps/archive 孤儿分支读法同形。只读、零 REST。"""
import subprocess

import schema


def merge_board_rows(main_rows, orphan_rows):
    """双读合并：孤儿优先、main 兜底、同一行以新者为准
    （updated 后 gen，全等取孤儿版）；两边独有行都保留
    （旧版工具仍写 main 的新行不被孤儿旧快照遮住），缺席
    不判删（删除对账口径第二步写改投时定）。按 id 排序。"""
    by_id = {r["id"]: r for r in main_rows or ()}
    for r in orphan_rows or ():
        cur = by_id.get(r["id"])
        if cur is None or (r.get("updated") or 0, r.get("gen") or 0) >= \
                (cur.get("updated") or 0, cur.get("gen") or 0):
            by_id[r["id"]] = r
    return [by_id[k] for k in sorted(by_id)]


def orphan_board_rows(clone, bad_files):
    """孤儿分支 board/*.tsv 全行；分支不存在/为空返回 []。
    坏文件记 bad_files（带 ref 前缀与 main 面区分）。"""
    r = subprocess.run(
        ["git", "-C", clone, "ls-tree", "-r",
         f"origin/{schema.BOARD_BRANCH}"],
        capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not r.stdout.strip():
        return []
    rows = []
    for line in r.stdout.splitlines():
        _m, path = line.split("\t", 1)
        if path.startswith("board/") and path.endswith(".tsv"):
            text = subprocess.run(
                ["git", "-C", clone, "show",
                 f"origin/{schema.BOARD_BRANCH}:{path}"],
                capture_output=True, text=True, timeout=120).stdout
            got, bad = schema.parse_board_checked(text)
            rows.extend(got)
            if bad:
                bad_files.append(f"origin/{schema.BOARD_BRANCH}:{path}")
    return rows
