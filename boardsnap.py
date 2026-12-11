#!/usr/bin/env python3
"""boardsnap — 查询命令的只读进入路径（全程零写）。

为什么单开一层：现行 team 的 begin() 会写戳、cmd_next 会跑 reap，
巡查/查询若走那条路会污染状态（戳被刷新、行被回收，查着查着把
现场改了）。本模块只调 team.read_state()（git fetch＋本地读盘，
零 REST 写、零远端写），再补归档行内容与 teamlib 形状的戳，
拼成一份不可变快照给 teamquery 消费。查询命令一律从这里进。
"""
import importlib.machinery
import importlib.util
import os
from datetime import datetime

import teamlib

_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_team():
    loader = importlib.machinery.SourceFileLoader(
        "team_mod_boardsnap", os.path.join(_DIR, "team"))
    spec = importlib.util.spec_from_loader("team_mod_boardsnap", loader)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


team = _load_team()


def clone_dir():
    return team.CLONE


def _stamp_from_raw(epoch, raw):
    """read_state 的 (epoch, raw 字符串 dict) -> teamlib.parse_stamp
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
                    tzinfo=teamlib.JST).timestamp())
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
    all_rows、stamps（teamlib 形状 {代号: parsed}）、stamp_epochs、
    stamp_meta、archived_ids、bad_files、members（现算人员集合）、
    index（teamgraph 图索引）。"""
    rows, stamp_epochs, _shas, stamp_meta = team.read_state()
    arch = teamlib.load_board_dir(os.path.join(team.CLONE, "board-archive"))
    for r in arch:
        r["archived"] = True
    archived_ids = set(team.ARCHIVED_IDS) | {r["id"] for r in arch}
    stamps = {who: _stamp_from_raw(ep, stamp_meta.get(who, {}))
              for who, ep in stamp_epochs.items()}
    all_rows = list(rows) + arch
    import teamgraph
    return {
        "rows": rows,
        "archived_rows": arch,
        "all_rows": all_rows,
        "stamps": stamps,
        "stamp_epochs": stamp_epochs,
        "stamp_meta": stamp_meta,
        "archived_ids": archived_ids,
        "bad_files": list(team.LAST_BAD_FILES),
        "members": teamlib.derive_members(all_rows, stamps.keys()),
        "index": teamgraph.build_index(all_rows, archived_ids),
        "is_review_row": team.is_review_row,
    }
