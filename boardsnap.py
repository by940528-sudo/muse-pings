#!/usr/bin/env python3
"""boardsnap — 查询命令的只读进入路径（全程零写，事实层）。

为什么单开一层：现行 team 的 begin() 会写戳（回收只在 Actions，ops#655），
巡查/查询若走那条路会污染状态（戳被刷新、行被回收，查着查着把
现场改了）。本模块只调 facts.read_board_state()（git fetch＋本地
读盘，零 REST 写、零远端写），再补归档行内容与 facts 形状的戳，
拼成一份不可变快照给 teamquery 消费。查询命令一律从这里进。
判读（图索引/is_review_row 等）不在本层：teamquery 向判据层取。
"""
import os
from datetime import datetime

import facts


def clone_dir():
    return facts.default_clone_dir()


def _stamp_from_raw(epoch, raw):
    """read_board_state 的 (epoch, raw 字符串 dict) -> facts.parse_stamp
    同形状 dict（eligible/quota_numbers 的输入口径）。"""
    def _int(v):
        try:
            return int(str(v).strip())
        except (TypeError, ValueError):
            return None

    reset_at = None
    rv = (raw or {}).get("reset_at")
    if rv and rv != "unknown":
        try:
            reset_at = int(datetime.strptime(
                rv, "%Y-%m-%d %H:%M JST").replace(
                    tzinfo=facts.JST).timestamp())
        except ValueError:
            reset_at = None
    return {"epoch": epoch, "used_pct": _int((raw or {}).get("used_pct")),
            "quota_rem": _int((raw or {}).get("quota_rem")),
            "reset_at": reset_at,
            "team_ver": (raw or {}).get("team_ver"),
            "brief_ver": (raw or {}).get("brief_ver"),
            "round_gap": (raw or {}).get("round_gap"),
            "raw": raw or {}}


def snapshot():
    """当前板只读快照 dict：
    rows（活板行）、archived_rows（归档行，带 archived=True）、
    all_rows、stamps（facts 形状 {代号: parsed}）、stamp_epochs、
    stamp_meta、archived_ids、bad_files、members（现算人员集合）。"""
    clone = clone_dir()
    state = facts.read_board_state(clone)
    rows = state["rows"]
    stamp_epochs = state["stamps"]
    stamp_meta = state["stamp_meta"]
    arch = facts.load_board_dir(os.path.join(clone, "board-archive"))
    for r in arch:
        r["archived"] = True
    archived_ids = set(state["archived_ids"]) | {r["id"] for r in arch}
    stamps = {who: _stamp_from_raw(ep, stamp_meta.get(who, {}))
              for who, ep in stamp_epochs.items()}
    all_rows = list(rows) + arch
    return {
        "rows": rows,
        "archived_rows": arch,
        "all_rows": all_rows,
        "stamps": stamps,
        "stamp_epochs": stamp_epochs,
        "stamp_meta": stamp_meta,
        "archived_ids": archived_ids,
        "bad_files": list(state["bad_files"]),
        "members": facts.derive_members(all_rows, stamps.keys()),
    }
