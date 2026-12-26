#!/usr/bin/env python3
"""poolqueue — pool 队列容量聚合判读与聚合义务落行单点
（出处见 rules.registry）。

产能受限时同根因排队项（pool stale 原行＋行级归因行＋
blocker 为 ready pool 行的 blocker_idle 下游）合并为一个
队列容量根因计数：检出逐项保留，只派生一条聚合归因义务，
不逐行派生归因行、不对同一稳定指纹逐轮重复落巡查行。
目标已终结的存量行级归因行（聚合落地前目标已 done、key
永不进聚合集）在聚合承接中同由聚合义务收尾（判据
resolved_stock_closeable）。容量只作派生聚合信号呈现
（pool ready 深度分列归因存量/能力门/真可认领余量、
可派人数/over 人数均排除 bai0、最老排队年龄），不给单行
设等待期、不抑制认领呈现、不挂门控。真卡死逐项照报。判读零 I/O（annotate），
落行只写板目录（apply_row/close_stock），patrol 消费。"""
import json
import os
import re

import boardactivity
import stuckloop
import teamgraph
import teamlib
from rules.policy import (  # noqa: E402 阈值单点
    DUE_URGENT_SEC, POOL_QUEUE_DEPTH_PER_ASSIGNABLE,
    POOL_QUEUE_MIN_DEPTH, POOL_QUEUE_REREPORT_SEC)

# slug 判读单点在 boardactivity（stale_entity 单级抑制与本模块
# 分列同源复用，不复制判读，出处见 rules.registry）；此处
# 再导出供既有调用点（add/correct-meta 入口）不变。
CAPABILITY_SLUG_RE = boardactivity.CAPABILITY_SLUG_RE
valid_capability_slug = boardactivity.valid_capability_slug
valid_capability_value = boardactivity.valid_capability_value
parse_capability_value = boardactivity.parse_capability_value


def parse_excluded_list(value):
    """correct-meta excluded 补登值解析单点（出处见
    rules.registry）：逗号分隔 baiN 列表 -> 去重保序列表；
    空值/空分量/非法代号返回 None（与 add --excluded 同
    MEMBER_SHAPE 形状关）。"""
    parts = [p.strip() for p in (value or "").split(",")]
    if any(not re.fullmatch(teamlib.MEMBER_SHAPE, p)
           for p in parts):
        return None
    out = []
    for p in parts:
        if p not in out:
            out.append(p)
    return out


def marker_value_error(key, value):
    """correct-meta 可认领性标记值校验单点（出处见
    rules.registry）：ref_anchor 只许 evidence、capability
    须 slug 清单（逗号分隔多 slug 全持语义）、excluded 须 baiN 列表；合法返回 None，非法
    返回拒收文案。"""
    if key == "ref_anchor" and value != "evidence":
        return (f"correct-meta ref_anchor 只许补登 evidence："
                f"{value!r} 硬拒（不许任意值、不许借此清除标记）")
    if key == "capability" and not valid_capability_value(value):
        return (f"correct-meta capability 新值非法：{value!r}"
                "（须小写 slug 或逗号分隔 slug 清单，如 "
                "supabase-mcp-deploy,sw25-pl-dev-login）")
    if key == "excluded" and parse_excluded_list(value) is None:
        return (f"correct-meta excluded 新值非法：{value!r}"
                "（须逗号分隔 baiN 列表，如 bai12,bai15）")
    return None


def merge_excluded_backfill(row, meta, value, error):
    """correct-meta excluded 只增不减补登（出处见
    rules.registry）：value 为补登后完整排除名单，须含
    既有 row_excluded 全部合法成员（含存量单值 exclude）；
    缺既有成员＝移除涉事排除硬拒，合并去重（既有顺序在前、
    新增按 value 顺序），与既有相同＝no-op 硬拒。成功时
    存量 exclude 折入 excluded 并清旧键（既有非法残值不
    受只增保护、随折入清除，旧名单全文进 corrected_from
    留痕），返回 (旧名单文本, 新名单文本)；失败整笔不动。"""
    parsed = parse_excluded_list(value)
    if parsed is None:  # 入口 marker_value_error 已拦，防直调绕过
        raise error(marker_value_error("excluded", value))
    old_all = teamlib.row_excluded(row)
    existing = [p for p in old_all
                if re.fullmatch(teamlib.MEMBER_SHAPE, p)]
    removed = [p for p in existing if p not in parsed]
    if removed:
        raise error(
            f"#{row['id']} correct-meta excluded 只增不减："
            f"新值缺既有 {'、'.join(removed)}，移除涉事排除"
            "不许经补登入口，硬拒（补登须填含既有成员的"
            "完整名单）")
    merged = existing + [p for p in parsed if p not in existing]
    if merged == existing:
        raise error(
            f"#{row['id']} excluded 已是 {','.join(existing)}"
            "（no-op），correct-meta 硬拒")
    meta.pop("exclude", None)
    return ",".join(old_all), ",".join(merged)


# 能力门 suspected 标题启发词（出处见 rules.registry）：只作呈现
# 分列、不门控、不抑制认领呈现、不进真卡死判定；confirmed
# 只认机读 meta capability=<slug 清单>（整值判读单点在 boardactivity）。
CAPABILITY_SUSPECTED_WORDS = (
    "migration", "部署", "デプロイ", "supabase mcp", "mcp",
    "deploy", "ログイン済み", "実機確認", "を持つ者のみ",
    "logged-in", "持有者认领", "登录持有者", "登录", "ログイン", "実機", "スマホ")


def capability_suspected(row):
    """标题启发疑似能力门（呈现分列用，判读见上）。"""
    title = (row.get("title") or "").lower()
    return any(w in title for w in CAPABILITY_SUSPECTED_WORDS)


def queue_breakdown(queue):
    """pool ready 深度三类互斥分列单点（出处见 rules.registry）：
    归因存量（boardactivity.is_attribution_row 单点判读，优先于
    能力门）／能力门（confirmed 机读标记＋suspected 标题
    启发两档）／真可认领余量；三类求和恒等于总深度。返回
    计数＋行号清单（suspected 清单供存量逐行核后补登）。"""
    out = {"attribution_row_ids": [],
           "capability_confirmed_row_ids": [],
           "capability_suspected_row_ids": [],
           "claimable_row_ids": []}
    for r in queue or ():
        meta = teamlib.parse_meta(r.get("meta") or "")
        if stuckloop.is_attribution_row(r):
            out["attribution_row_ids"].append(r["id"])
        elif valid_capability_value(meta.get("capability")):
            out["capability_confirmed_row_ids"].append(r["id"])
        elif capability_suspected(r):
            out["capability_suspected_row_ids"].append(r["id"])
        else:
            out["claimable_row_ids"].append(r["id"])
    for ids in out.values():
        ids.sort()
    out["attribution_count"] = len(out["attribution_row_ids"])
    out["capability_confirmed_count"] = len(
        out["capability_confirmed_row_ids"])
    out["capability_suspected_count"] = len(
        out["capability_suspected_row_ids"])
    out["capability_count"] = (out["capability_confirmed_count"]
                               + out["capability_suspected_count"])
    out["claimable_count"] = len(out["claimable_row_ids"])
    return out


def breakdown_text(queue):
    """深度分列一句话（stuck/inbox/聚合行标题同呈现单点）；
    旧 payload 无分列字段返回空串、呈现不变。"""
    q = queue or {}
    if "claimable_count" not in q:
        return ""
    return (f"深度构成：归因存量 {q.get('attribution_count')}／"
            f"能力门 {q.get('capability_count')}"
            f"（confirmed {q.get('capability_confirmed_count')}"
            f"＋suspected {q.get('capability_suspected_count')}）"
            f"／真可认领 {q.get('claimable_count')}")


def pool_queue_capacity(rows, stamp_epochs, stamp_meta, now, ages=None):
    """pool 队列容量派生信号单点（出处见 rules.registry）：pool ready 深度分列归因存量/能力门/真可认领
    （queue_breakdown）、可派人数（load_assignable 同口径：
    戳新鲜＋额度 ok＋负载不高于中位，pool 人群口径排除
    bai0——bai0 不是 pool 行认领者，只改本容量口径、不改
    load_assignable 全员呈现）、额度 over 人数（同排除
    bai0）、最老排队年龄。深度达下限且超过可派人数倍数判
    产能受限（constrained 分子暂仍总深度、只分列披露，
    未决点见 rules.registry）。容量只作聚合信号呈现：不给单行设等待期、
    不抑制认领呈现、不挂门控（防复活口径见 rules.registry）。无戳数据
    时 known=False 且不受限——容量未知不聚合，真卡死逐项
    照报，不拿缺失数据当排队根因。"""
    by_id = {r["id"]: r for r in rows or ()}
    queue = [r for r in rows or ()
             if r.get("owner") == "pool" and r.get("state") == "ready"
             and teamgraph._unblocked(r, by_id, ())
             and not teamlib.is_broadcast(r)
             and not teamlib.is_held(r)]
    members = [m for m in teamlib.derive_members(
        rows, (stamp_epochs or {}).keys()) if m != "pool"]
    entries = {}
    for name in members:
        ep = (stamp_epochs or {}).get(name)
        stamp = ({"epoch": ep,
                  "raw": (stamp_meta or {}).get(name) or {}}
                 if ep else None)
        entries[name] = teamgraph.load_breakdown(rows, name, stamp, now, ages)
    teamgraph.load_assignable(entries)
    assignable = sorted(n for n, e in entries.items()
                        if e["assignable"] and n != "bai0")
    over = sorted(n for n, e in entries.items()
                  if e["quota"]["state"] == "over" and n != "bai0")
    oldest_id, oldest_age = None, None
    for r in queue:
        basis = (ages or {}).get(r["id"]) or r.get("updated") or 0
        if basis and 0 < basis <= now:
            age = now - basis
            if oldest_age is None or age > oldest_age:
                oldest_id, oldest_age = r["id"], age
    known = bool(stamp_epochs)
    depth = len(queue)
    constrained = bool(
        known and depth >= POOL_QUEUE_MIN_DEPTH
        and depth > POOL_QUEUE_DEPTH_PER_ASSIGNABLE
        * max(len(assignable), 1))
    return {"known": known, "constrained": constrained,
            "pool_ready_depth": depth, **queue_breakdown(queue),
            "assignable_count": len(assignable),
            "assignable": assignable,
            "over_count": len(over), "over": over,
            "member_count": len(members),
            "oldest_row_id": oldest_id,
            "oldest_queue_age_sec": oldest_age}


def _queue_row_blocked(row, members, bad_row_ids):
    """pool 行是否属真卡死面（不进队列聚合、逐项照报）：
    呈现/数据异常——ref 损坏、被全员 excluded、门控误挂
    （title_gate/dangling 同行命中）、个人绑定只许本人认领、
    pool ready 却带 holder、kind 不在登记表。"""
    if row["id"] in bad_row_ids:
        return True
    ref = row.get("ref") or ""
    if ref and teamlib.ref_target(ref) is None:
        return True
    kind = row.get("kind") or ""
    if kind and kind not in teamlib.ROW_KINDS:
        return True
    if row.get("holder"):
        return True
    meta = teamlib.parse_meta(row.get("meta") or "")
    if meta.get("personal_owner"):
        return True
    excluded = set(teamlib.row_excluded(row))
    claimants = {m for m in members if m != "bai0"}
    if claimants and claimants <= excluded:
        return True
    return False


def annotate(findings, rows, stamp_epochs, stamp_meta,
                         now, ages=None):
    """产能受限时标同根因排队 finding（queue_aggregated=1，
    逐项清单不删）：stale_unblocked 的 pool 原行与其行级
    归因 check 行、blocker 为 ready pool 行的 blocker_idle
    下游。具名 owner、closed_issue_open_rows、
    progress_stalled、真卡死面 pool 行不标，逐项照报；
    产能充足/未知不标，长期未认领照旧逐行归因。返回容量
    信号 dict（含聚合项稳定键 items：类别/行号/owner/ref/
    blocker/blocked_by，去分钟数与静默时长易变量）。"""
    cap = pool_queue_capacity(rows, stamp_epochs, stamp_meta,
                              now, ages)
    cap["aggregated_count"] = 0
    cap["items"] = []
    if not cap["constrained"]:
        return cap
    by_id = {r["id"]: r for r in rows or ()}
    members = [m for m in teamlib.derive_members(
        rows, (stamp_epochs or {}).keys()) if m != "pool"]
    bad = {f["row_id"] for f in findings
           if f.get("category") in ("title_gate_mismatch",
                                    "dangling_block")}
    items = []
    for f in findings:
        cat = f.get("category")
        row = by_id.get(f.get("row_id")) or {}
        target = None
        if cat == "stale_unblocked" and f.get("owner") == "pool":
            target = row
        elif cat == "blocker_idle" and not f.get("relay_pending") \
                and not f.get("capability_pending"):
            blocker = by_id.get(f.get("blocker_id")) or {}
            if blocker.get("owner") == "pool" \
                    and blocker.get("state") == "ready" \
                    and teamgraph._unblocked(blocker, by_id, ()):
                target = blocker
        if not target or _queue_row_blocked(target, members, bad):
            continue
        f["queue_aggregated"] = 1
        items.append([cat, f.get("row_id"), f.get("owner") or "",
                      f.get("ref") or "", f.get("blocker_id"),
                      sorted(b for b in target.get("blocked_by")
                             or () if isinstance(b, int))])
    cap["items"] = sorted(items)
    cap["aggregated_count"] = len(items)
    return cap

def apply_row(board_dir, archive_rows, payload, now,
              latest_verified_done):
    """pool 队列容量聚合义务落行（出处见 rules.registry）：同根因排队项
    只落一条 kind=check 聚合归因行（src=patrol-pool-queue）。
    指纹只含稳定键 items（去分钟数/静默时长/容量易变量）：
    活行已在不重落；已核销同指纹 24h 内不重落，超 24h
    同项仍在再报；指纹变化（新增行/计数或下游恶化/owner·
    blocked_by·ref 变化）落新行。无聚合项（产能恢复或队列
    消解）自动收尾未认领聚合行，doing 不抢——产能恢复后
    仍未认领的 pool 行由逐行 stale 归因照旧承接。返回动作
    dict。"""
    queue = (payload.get("disclosures") or {}).get("pool_queue") or {}
    items = queue.get("items") or []
    rows = teamlib.load_board_dir(board_dir)
    open_rows = [r for r in rows
                 if r.get("src") == teamlib.POOL_QUEUE_SRC
                 and r["state"] != "done"]
    if not items:
        closed = []
        for r in open_rows:
            if r["state"] != "ready":
                continue
            r["state"] = "done"
            r["gen"] = int(r.get("gen") or 1) + 1
            r["updated"] = now
            r["lease_until"] = 0
            meta = teamlib.parse_meta(r.get("meta") or "")
            meta["patrol_closed"] = "pool_queue_resolved"
            r["meta"] = teamlib.fmt_meta(meta)
            with open(os.path.join(board_dir, f"{r['id']}.tsv"),
                      "w", encoding="utf-8") as fh:
                fh.write(teamlib.dump_row(r))
            closed.append(r["id"])
        return {"action": "closed" if closed else "none",
                "row_ids": closed}
    if open_rows:
        return {"action": "exists", "row_id": open_rows[0]["id"],
                "owner": open_rows[0]["owner"]}
    fp, canon = teamlib.conclusion_fingerprint(
        "patrol-pool-queue", {"items": items})
    prev = latest_verified_done(
        rows, archive_rows, {teamlib.POOL_QUEUE_SRC}).get(
            teamlib.POOL_QUEUE_SRC)
    prev_meta = teamlib.parse_meta((prev or {}).get("meta") or "")
    if prev is not None and prev_meta.get("queue_fp") == fp:
        basis = max(prev.get("updated") or 0,
                    int(prev_meta.get("detected_at") or 0)
                    if str(prev_meta.get("detected_at") or "").isdigit()
                    else 0)
        if now - basis < POOL_QUEUE_REREPORT_SEC:
            return {"action": "suppressed_fp",
                    "row_id": prev["id"], "fp": fp[:12]}
    arch = {r["id"] for r in archive_rows or ()}
    row_ids = sorted({i[1] for i in items if i[1] is not None})
    meta = {"pool_queue": "1", "attribution": "1",
            "queue_fp": fp, "queue_count": str(len(items)),
            "queue_row_ids": ",".join(str(i) for i in row_ids),
            "pool_ready_depth": str(queue.get("pool_ready_depth")),
            "attribution_count": str(queue.get("attribution_count")),
            "capability_count": str(queue.get("capability_count")),
            "capability_confirmed_count": str(
                queue.get("capability_confirmed_count")),
            "capability_suspected_count": str(
                queue.get("capability_suspected_count")),
            "claimable_count": str(queue.get("claimable_count")),
            "assignable_count": str(queue.get("assignable_count")),
            "over_count": str(queue.get("over_count")),
            "oldest_row_id": str(queue.get("oldest_row_id")),
            "oldest_queue_age_sec": str(
                queue.get("oldest_queue_age_sec")),
            "detected_at": now}
    blob = json.dumps(canon, ensure_ascii=False, sort_keys=True)
    if len(blob) <= 1200:
        meta["queue_inputs"] = blob
    title = teamlib.with_advance_duty(
        f"[pool 队列聚合归因] 产能受限同根因排队 {len(items)} 项"
        f"合并一条义务（pool ready 深度 "
        f"{queue.get('pool_ready_depth')}"
        + (f"（{breakdown_text(queue)}）"
           if breakdown_text(queue) else "")
        + f"／可派 "
        f"{queue.get('assignable_count')} 人／额度 over "
        f"{queue.get('over_count')} 人／最老排队行 "
        f"#{queue.get('oldest_row_id')}）：逐项清单见 world "
        "分支 inbox/patrol.md，请认领核呈现正常与真卡死拆出、"
        "归因登记 gap_category（队列容量缺状态表达登记 "
        "missing_state）；不逐行派生归因行，新增/恶化/超 24h/"
        "产能恢复后仍未认领再报（出处见 rules.registry）")
    nxt = ("核 inbox/patrol.md 逐项清单与容量信号，登记 "
           "gap_category；真卡死项拆逐行处置；"
           + stuckloop.CHECKER_NORM)
    row = {"id": teamlib.next_row_id(rows, arch), "owner": "pool",
           "state": "ready", "blocked_by": [], "lease_until": 0,
           "gen": 1, "ref": "ops#286", "title": title,
           "updated": now, "kind": "check",
           "src": teamlib.POOL_QUEUE_SRC, "holder": "",
           "meta": teamlib.fmt_meta(meta), "due": 0,
           "branch": "", "next": nxt, "wo": "ops#286"}
    teamlib.with_origin_meta(row, now)
    os.makedirs(board_dir, exist_ok=True)
    path = os.path.join(board_dir, f"{row['id']}.tsv")
    if os.path.exists(path):
        return {"action": "id_taken", "row_id": row["id"]}
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(teamlib.dump_row(row))
    return {"action": "added", "row_id": row["id"],
            "owner": row["owner"]}


def decide_reason(queue):
    """巡查结论里聚合义务一句话（无聚合返回 None）。"""
    if not (queue or {}).get("aggregated_count"):
        return None
    bd = breakdown_text(queue)
    return ("其中 pool 队列同根因 %d 项合并一条聚合义务"
            "（pool ready 深度 %s%s／可派 %s 人／额度 over %s 人"
            "／最老排队 %s 秒）" % (
                queue["aggregated_count"],
                queue.get("pool_ready_depth"),
                f"（{bd}）" if bd else "",
                queue.get("assignable_count"),
                queue.get("over_count"),
                queue.get("oldest_queue_age_sec")))


def inbox_lines(queue):
    """巡查收件箱聚合段（逐项清单在卡住段，本段只给计数）。"""
    if not (queue or {}).get("aggregated_count"):
        return []
    return ["", "## pool 队列容量聚合（一条聚合义务）", "",
            f"- 同根因排队 {queue['aggregated_count']} 项合并计数"
            f"（pool ready 深度 {queue.get('pool_ready_depth')}"
            + (f"（{breakdown_text(queue)}）"
               if breakdown_text(queue) else "")
            + f"／可派 {queue.get('assignable_count')} 人"
            f"／额度 over {queue.get('over_count')} 人"
            f"／最老排队行 #{queue.get('oldest_row_id')}"
            f" 年龄 {queue.get('oldest_queue_age_sec')} 秒）；"
            "逐项清单见上卡住段，不逐行派生归因行；"
            "新增/恶化/超 24h/产能恢复后仍未认领再报。"]


def _capability_groups(cap):
    by_slug = {}
    for f in cap or ():
        by_slug.setdefault(f.get("capability_slug") or "?",
                           []).append(f)
    return [(slug, by_slug[slug]) for slug in sorted(by_slug)]


def capability_inbox_lines(cap):
    """巡查收件箱 capability-pending 单列段（出处见
    rules.registry）：按 slug 分组、行号与最老静默起算保留，
    组内逐行列出（stuck JSON 同口径可审计）；patrol 只消费
    capability_pending 标记、不重判。"""
    if not cap:
        return []
    lines = ["", f"## capability-pending {len(cap)} 项"
             "（等能力持有者，聚合巡查不唤醒；静默超 24h 或"
             "持有者可派超 4h 按 slug 合并复报）", ""]
    for slug, grp in _capability_groups(cap):
        oldest = min((f.get("since") or 0) for f in grp)
        lines.append(f"- {slug.replace(',', '＋')}×{len(grp)}（行号 "
                     + "、".join("#" + str(f["row_id"]) for f in grp)
                     + (f"，最老静默起算 {oldest}" if oldest else "")
                     + "）")
        for f in grp:
            ref = f"（{f['ref']}）" if f.get("ref") else ""
            lines.append(f"- [{f.get('category')}] 板行 "
                         f"{f['row_id']} {ref}"
                         f"{f.get('waiting_on') or ''}"
                         f"（owner {f.get('owner') or '?'}）")
            if f.get("action"):
                lines.append(f"  - 建议：{f['action']}")
    return lines


def capability_stuck_lines(cap, fmt_ts, emit):
    """team stuck 文本面 capability-pending 单列段：按 slug
    分组标题行＋逐行 emit（呈现单点，判据不在此）。"""
    if not cap:
        return []
    lines = [f"capability-pending {len(cap)} 项"
             "（等能力持有者，聚合巡查不唤醒；静默超 24h "
             "或持有者可派超 4h 按 slug 合并复报）："]
    for slug, grp in _capability_groups(cap):
        oldest = min((f.get("since") or 0) for f in grp)
        lines.append(f"  {slug.replace(',', '＋')}×{len(grp)}（行号 "
                     + "、".join("#" + str(f["row_id"]) for f in grp)
                     + (f"，最老静默起算 {fmt_ts(oldest)}"
                        if oldest else "") + "）")
        for f in grp:
            emit(f, lines)
    return lines


def stuck_line(queue):
    """team stuck 文本面聚合一句话（无聚合返回 None）。"""
    if not (queue or {}).get("aggregated_count"):
        return None
    return (f"pool 队列容量聚合：同根因排队 "
            f"{queue['aggregated_count']} 项合并一条义务"
            f"（pool ready 深度 {queue.get('pool_ready_depth')}"
            + (f"（{breakdown_text(queue)}）"
               if breakdown_text(queue) else "")
            + f"／可派 {queue.get('assignable_count')} 人"
            f"／额度 over {queue.get('over_count')} 人"
            f"／最老排队行 #{queue.get('oldest_row_id')} "
            f"年龄 {queue.get('oldest_queue_age_sec')} 秒）；"
            "逐项清单保留，新增/恶化/超 24h/产能恢复再报")


def _aggregate_gap_carrier(row, rows_by_id, archive_by_id=None):
    """已登记 gap 的聚合行承接者 id（无则 None）：聚合行
    gap_at 不早于本行 detected_at 才算归因已实际承接本轮
    存量行，旧轮次 gap 不销新行（出处见 rules.registry）。"""
    meta = teamlib.parse_meta(row.get("meta") or "")
    detected = meta.get("detected_at") or ""
    detected = int(detected) if str(detected).isdigit() else 0
    for cand in list((rows_by_id or {}).values()) + \
            list((archive_by_id or {}).values()):
        if cand.get("src") != teamlib.POOL_QUEUE_SRC:
            continue
        cmeta = teamlib.parse_meta(cand.get("meta") or "")
        gap_at = cmeta.get("gap_at") or ""
        if cmeta.get("gap_category") and \
                str(gap_at).isdigit() and \
                int(gap_at) >= detected:
            return cand["id"]
    return None


def carried_stock_carrier(row, rows_by_id, archive_by_id=None):
    """存量行级归因行已被聚合义务承接的承接聚合行 id
    （未承接 None，派发面单点，出处见 rules.registry）：
    ready 未认领且本行未登记 gap（patrol close_stock 会
    收尾的形态；已登记/doing 不抢、照常认领收口）、检出
    时目标 owner=pool、目标行已终结（活板/归档 done）、
    聚合行已登记 gap 且不早于本行检出。只认已登记分支，
    不认本轮产能受限未登记分支——归因尚未实际承接前不
    藏行，逐行归因义务保留。team next 呈现与 team claim
    硬门共用本判据，与 patrol 收尾同源。"""
    if row.get("state") != "ready":
        return None
    src = row.get("src") or ""
    if not src.startswith(teamlib.STALE_ROW_SRC_PREFIX):
        return None
    key = src[len(teamlib.STALE_ROW_SRC_PREFIX):]
    if not key.isdigit():
        return None
    meta = teamlib.parse_meta(row.get("meta") or "")
    if meta.get("gap_category") or \
            meta.get("stale_owner") != "pool":
        return None
    target = (rows_by_id or {}).get(int(key))
    if target is None:
        target = (archive_by_id or {}).get(int(key))
    if target is None or target.get("state") != "done":
        return None
    return _aggregate_gap_carrier(row, rows_by_id,
                                  archive_by_id)


def carried_stock_carriers(rows, archive_rows=None):
    """活板上已被聚合承接的存量归因行 {行号: 聚合行号}。"""
    rows_by_id = {r["id"]: r for r in rows or ()}
    archive_by_id = {r["id"]: r for r in archive_rows or ()}
    out = {}
    for r in rows or ():
        carrier = carried_stock_carrier(r, rows_by_id,
                                        archive_by_id)
        if carrier is not None:
            out[r["id"]] = carrier
    return out


def carried_stock_carriers_live(rows, load_archive):
    """活板面承接映射：无 ready 存量归因行候选时不读归档；
    有候选才 load_archive() 全集判读，读失败抛错
    fail-closed，不把读不到当未承接派发。"""
    if not any(r.get("state") == "ready" and
               (r.get("src") or "").startswith(
                   teamlib.STALE_ROW_SRC_PREFIX)
               for r in rows or ()):
        return {}
    return carried_stock_carriers(rows, load_archive())


def carried_claim_block(rows, tid, load_archive):
    """claim 硬门文案（未承接 None）：已被聚合承接的存量
    归因行拒绝认领，指明承接行与自动收尾出口。"""
    carrier = carried_stock_carriers_live(
        rows, load_archive).get(tid)
    if carrier is None:
        return None
    return (f"#{tid} 已被 pool 队列聚合行 #{carrier} 承接"
            "（gap 已登记、目标行已终结），勿认领重复归因，"
            "patrol 下轮自动收尾（出处见 rules.registry）")


# 名下优先硬门（出处见 rules.registry）：模板与呈现都把
# 名下 ready 排在池段之前，但 claim 转换不设顺序门，成员
# 认领池 work 行绕过名下 ready 行不留痕；一轮只派一件、
# 轮次间隔可达 1.5 小时以上时被绕过行必然静默满阈值，
# 回收改派又要等 owner 戳过期/SLA 退池（均慢于 stale 检出）。
# 判据单点：呈现（team pool_split）与 claim 硬门（板行号
# claim、claim <ref> 派生 work）共用本函数，不分叉。
NAMED_FIRST_KINDS = ("work", "review", "decide", "", "task")
POOL_WORK_KINDS = ("work", "", "task")


def named_ready_rows(rows, me, archived_ids=()):
    """认领者名下未卡 ready 实质行（出处见 rules.registry）：
    owner=me、state=ready、kind 属实质行（work/review/
    decide/legacy，ask/veto/silence/check 机制行不触发）、
    未 hold、非广播、personal_owner 不指向他人、本人不在
    excluded、blocked_by 为空或已全解。按行号升序。"""
    rows = list(rows or ())
    by_id = {r["id"]: r for r in rows}
    out = []
    for r in rows:
        if r.get("owner") != me or r.get("state") != "ready":
            continue
        if (r.get("kind") or "") not in NAMED_FIRST_KINDS:
            continue
        if teamlib.is_held(r) or teamlib.is_broadcast(r):
            continue
        _po = teamlib.personal_owner(r)
        if _po and _po != me:
            continue
        if me in teamlib.row_excluded(r):
            continue
        blocked = r.get("blocked_by") or []
        if blocked and not teamlib.blocked_resolved(
                blocked, by_id, archived_ids):
            continue
        out.append(r)
    return sorted(out, key=lambda r: r["id"])


def due_urgent(row, now):
    """时限紧迫判读单点（出处见 rules.registry）：行带
    机读 due 且已到或 DUE_URGENT_SEC 窗内到期。now 缺省
    （存量调用未传时刻）不判紧迫，呈现/claim 调用方须传
    本轮时刻，防无时刻面误豁免。"""
    due = (row or {}).get("due") or 0
    return bool(now and due and int(due) <= now + DUE_URGENT_SEC)


def pool_ok_key(row, now, wait_min, mentioned):
    """池可接段呈现排序键（出处见 rules.registry）：用户
    点名最前，其次 due 紧迫时限行（due 升序，到班值班行
    已等时长最短、只按已等时长排必然沉底），其余按已等
    时长降序。"""
    urgent = due_urgent(row, now)
    return (0 if mentioned else 1, 0 if urgent else 1,
            int(row.get("due") or 0) if urgent else 0,
            -wait_min, row["id"])


def duty_due_guard(title, kind, due_text):
    """值班时段行入口守卫文案（放行 None，出处见
    rules.registry）：标题呈值班时段形态且非 decide 时
    必须带 --due 机读化时限——时段只写标题散文则 due
    为零，紧迫派生无从触发、到班行沉底无人认领。确非
    时限行改标题去掉时段形态。"""
    if kind != "decide" and not due_text and "值班" in title and \
            re.search(r"\d{1,2}:\d{2}\s*[-–—~]\s*\d{1,2}:\d{2}",
                      title):
        return ("add refused: 值班时段行必须带 --due "
                "<班次开始时刻> 机读化时限（如 --due "
                "'2026-12-26 12:00'），未落行；时限只写标题"
                "散文工具派生不了紧迫、到班无人认领")
    return None


def named_first_claim_block(rows, me, target, archived_ids=(),
                            decider="", now=None):
    """池 work 认领名下优先硬门文案（放行 None，出处见
    rules.registry）：认领者名下有未卡 ready 实质行时，
    池行 work 认领拒绝并回明名下行号与出口（先认领名下行
    转 doing 后可再认领池行并行派工，或 gate 写明等谁、
    交棒/escape）。豁免：目标非 work（审查/decide/check
    等高 rank 时效优先）、审查行形态、用户点名池行、
    decider 专属行（decider=me，等同点名行）、due 紧迫
    时限行（due_urgent 单点，值班到班行不被名下行挡住，
    出处见 rules.registry）。target 为
    板行 dict；claim <ref> 派生 work 义务传 {"kind": "work"}
    同门。"""
    target = target or {}
    if (target.get("kind") or "") not in POOL_WORK_KINDS:
        return None
    if teamlib.is_review_row(target):
        return None
    if teamlib.is_user_mention_row(target):
        return None
    if decider and decider == me:
        return None
    if due_urgent(target, now):
        return None
    named = named_ready_rows(rows, me, archived_ids)
    if not named:
        return None
    ids = "、".join(f"#{r['id']}" for r in named[:5])
    more = f"等 {len(named)} 行" if len(named) > 5 else ""
    return (f"名下优先：你名下有未卡 ready 行 {ids}{more}，"
            "池 work 行认领拒绝——先认领名下行（转 doing 后"
            "可再认领池行并行派工），或 gate 写明等谁、交棒/"
            "escape 后再认领池行（出处见 rules.registry）")


def named_first_claim_gate(rows, me, target, archived_ids, decider, error,
                           now=None):
    """claim 入口硬门（出处见 rules.registry）：判据命中即以
    调用方业务异常拒绝，team 两 claim 入口共用不分叉。"""
    block = named_first_claim_block(rows, me, target, archived_ids,
                                    decider=decider, now=now)
    if block:
        raise error(block)


def filter_derived_work_obs(obs, rows, me, archived_ids):
    """派生 work 义务呈现同门（出处见 rules.registry）：名下
    未卡 ready 实质行未办时派生 work 义务不呈现可认领（板行
    work 已由 pool_split 分段不在此过滤，用户点名豁免只在
    板行面判读）；返回 (保留列表, 提示行或 None)。"""
    block = named_first_claim_block(rows, me, {"kind": "work"},
                                    archived_ids)
    if not block:
        return obs, None
    kept = [o for o in obs if o.get("board_id") is not None
            or o.get("kind") != "work"
            or (o.get("decider") or "") == me]
    if len(kept) == len(obs):
        return obs, None
    return kept, "  [名下优先] " + block + "（派生 work 义务暂不呈现）"


def resolved_stock_closeable(payload, row, key, rows_by_id,
                             archive_by_id=None):
    """目标已终结的存量行级归因行可否由聚合义务承接收尾
    （出处见 rules.registry）：聚合落行只收目标仍在聚合集
    的存量行，目标在聚合机制落地前已 done 的存量行此后
    永不产生 stale finding、key 永不进聚合集，只被
    annotate_resolved 标注而无出口、反派生二阶归因行。
    出口条件全满足才关：同根因已由一条聚合义务承接——
    本轮产能受限且有聚合项，或聚合行已登记 gap_category
    且 gap_at 不早于本行 detected_at（归因已实际承接是
    历史事实，不随产能恢复消失；只要求本轮受限时，产能
    先恢复的存量行永无出口、反派生二阶归因行，板行
    9899：目标 9816 已 done、聚合机制已落地，存量行仍
    挂池至被逐行认领，且已派生二阶行 10003；聚合行仅
    被产能恢复自动收尾、未登记 gap 的不算承接，逐行
    归因义务保留）、检出时目标 owner=pool（meta
    stale_owner，容量排队形态；具名静默不借聚合销账）、
    目标行有终结证据（活板 done，或不在活板但在归档集
    且归档行 done；不在活板又不在归档集可能是异常删除／
    从未存在，保留归因行作待查信号、不关）。ready 未登记
    gap 的把关在 close_stock。"""
    queue = (payload.get("disclosures") or {}).get(
        "pool_queue") or {}
    meta = teamlib.parse_meta(row.get("meta") or "")
    carried = bool(queue.get("constrained")
                   and queue.get("aggregated_count")) or \
        _aggregate_gap_carrier(row, rows_by_id,
                               archive_by_id) is not None
    if not carried:
        return False
    if meta.get("stale_owner") != "pool":
        return False
    if not str(key).isdigit():
        return False
    target = (rows_by_id or {}).get(int(key))
    if target is not None:
        return target.get("state") == "done"
    archived = (archive_by_id or {}).get(int(key))
    return archived is not None and \
        archived.get("state") == "done"


def close_resolved_stock(board_dir, payload, row, key, now,
                         rows, archive_rows):
    """存量归因行目标已终结出口单点（patrol 收尾段调用）：
    判据 resolved_stock_closeable 不满足返回 None（调用方
    照旧标注消解）；满足则交 close_stock 把关收尾，返回
    其动作 dict，或 False（已登记 gap 等 close_stock 拒绝、
    调用方不再标注）。"""
    if not resolved_stock_closeable(
            payload, row, key, {x["id"]: x for x in rows or ()},
            {x["id"]: x for x in archive_rows or ()}):
        return None
    return close_stock(board_dir, row, key, now) or False


def close_stock(board_dir, row, key, now):
    """存量同根归因行由聚合义务承接收尾：ready 未认领且未
    登记 gap_category 才关，doing/已登记不抢。返回动作
    dict 或 None。"""
    if row["state"] != "ready" or teamlib.parse_meta(
            row.get("meta") or "").get("gap_category"):
        return None
    row["state"] = "done"
    row["gen"] = int(row.get("gen") or 1) + 1
    row["updated"] = now
    row["lease_until"] = 0
    meta = teamlib.parse_meta(row.get("meta") or "")
    meta["patrol_closed"] = "pool_queue_aggregated"
    row["meta"] = teamlib.fmt_meta(meta)
    with open(os.path.join(board_dir, f"{row['id']}.tsv"),
              "w", encoding="utf-8") as fh:
        fh.write(teamlib.dump_row(row))
    return {"action": "closed", "ref": key, "row_id": row["id"]}


def split_findings(payload, category, key_fn):
    """一类 finding 分聚合/逐行：返回 (逐行 findings,
    聚合键集)。聚合项不逐行落归因行，存量同根行收尾。"""
    agg = {key_fn(f) for f in payload.get("findings") or ()
           if category == "stale_unblocked"
           and f.get("category") == category
           and f.get("queue_aggregated") and key_fn(f)}
    rows = [f for f in payload.get("findings") or ()
            if f.get("category") == category
            and not f.get("queue_aggregated") and key_fn(f)]
    return rows, agg
