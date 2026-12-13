#!/usr/bin/env python3
"""唤醒简报＋续航包＋转达攒页（by940528-sudo/muse-ops#308，设计 §4.1/§4.2/§9 Phase 4 任务 2）。

纯函数、零 IO：输入板行/派生义务/转达清单，输出 ≤40 行简报行。
回滚口径：调用方（team next）以 TEAM_WAKE_BRIEF=full 切回全文呈现；
本模块不读环境、不写板、不执行义务。

口径要点：
- 首行固定轻轮口径（父轮 ≤10 分钟预算：5 分钟小件当场办、重活派
  子 agent 落 dispatch、派完即收轮）。
- 空轮一行：首行与「无义务」同行，落心跳确认即收轮。
- 续航包固定顺序：本人租约（doing/ready/review，带分支/next/
  dispatch 与 origin 出处；无 origin 明示缺失提示）→ 收件箱义务
  （旁一行使用点提示）→ 池可认领 → 转达清单一页。
- bai0 自动档位呈现（by940528-sudo/muse-ops#361 登记口径）：不列
  池接活段（整段标注不适用），只呈现点名行与转达清单。
- 转达攒页：decider=bai0|user 事项由引擎攒成一页，送达义务进
  pool 供认领、认领者经 bai0 送达；认领后 RELAY_TIMEOUT_SEC 内
  未送达（无 done 落痕）自动回 pool 重新呈现、原认领者排除，
  不滞留、不静默丢失（去值日口径 by940528-sudo/muse-ops#324）。
  阈值 2 小时：bai0 恒 45 分钟档，覆盖其两轮唤醒＋认领者一轮
  送达窗口；施工留痕见 by940528-sudo/muse-ops#308 交件帖。
"""
import teamlib

FIRST_LINE = ("本轮轻轮：先分活，重活派子 agent 并落 dispatch 标记，"
              "派完即收轮，子 agent 交件下一轮待收口段判读"
              "（父轮 ≤10 分钟预算：5 分钟内小件当场办）。")
MAX_LINES = 40
RELAY_TIMEOUT_SEC = 2 * 3600

_HINTS = {
    "review": "认领后先留接审、只审当前头",
    "re-review": "复审只看新头与原打回意见",
    "rework": "原分支改完推新头并核复审行",
    "conflict": "先合入目标分支解冲突再推新头",
    "unblock": "先解阻塞行，下游在等",
    "close": "证据齐当场关单并引用证据",
    "decide": "认领即唯一裁决者，当事人回避",
    "relay": "认领后核对清单、经 bai0 送达、回音分发回各单",
    "degraded": "池内认领处置，涉事成员除外",
    "stale-lease": "送回池供认领，原行留痕",
    "work": "认领开工，先读 origin 出处",
}


def origin_of(row=None, obligation=None):
    """出处：义务 origin 优先，其次板行 meta.design / wo。无则 ''。"""
    if obligation and obligation.get("origin"):
        return str(obligation["origin"])
    if row:
        meta = teamlib.parse_meta(row.get("meta") or "")
        return meta.get("design") or meta.get("origin") or ""
    return ""


def origin_line(row=None, obligation=None):
    origin = origin_of(row, obligation)
    if origin:
        return f"origin: {origin}（开工先读出处全文再动手）"
    return "⚠ origin 缺失：出处未登记，开工前先补 origin/design 并读出处，不得凭标题施工"


def _row_line(row):
    bits = [f"板行 {row.get('id')} [{row.get('state')}] {row.get('title') or ''}"]
    if row.get("ref"):
        bits.append(f"ref={row['ref']}")
    if row.get("branch"):
        bits.append(f"分支={row['branch']}")
    if row.get("next"):
        bits.append(f"next={row['next']}")
    meta = teamlib.parse_meta(row.get("meta") or "")
    if meta.get("dispatched"):
        bits.append("已派子 agent（待收口判读）")
    return " ".join(bits)


def _ob_line(ob):
    target = ob.get("target") or {}
    ref = target.get("ref") or ob.get("ref") or ""
    hint = _HINTS.get(ob.get("kind"), ob.get("command") or "")
    line = f"[{ob.get('kind')}] {ref} {ob.get('evidence') or ''}".strip()
    if hint:
        line += f"｜{hint}"
    return line


def relay_status(item, board, now, timeout=RELAY_TIMEOUT_SEC):
    """转达件送达状态（纯判读）：claimable / claimed / returned_to_pool。

    认领痕迹＝板行 meta relay=1 且 ref 对齐转达件（ref 全称或短名
    均认，teamlib.normalize_ref 归一比对）；认领时刻取 meta
    relay_claimed_at，缺失取行 updated。超时未 done 即回池并排除
    原认领者；done 行视为已送达（delivered，不再呈现）。
    """
    ref = teamlib.normalize_ref(item.get("ref") or "")
    for row in board or ():
        meta = teamlib.parse_meta(row.get("meta") or "")
        if meta.get("relay") != "1":
            continue
        if teamlib.normalize_ref(row.get("ref") or "") != ref:
            continue
        if row.get("state") == "done":
            return {"status": "delivered", "claimant": row.get("owner"),
                    "row": row.get("id")}
        claimed = meta.get("relay_claimed_at") or row.get("updated") or 0
        try:
            claimed = int(float(claimed))
        except (TypeError, ValueError):
            claimed = 0
        if claimed and now - claimed > timeout:
            return {"status": "returned_to_pool",
                    "claimant": row.get("owner"), "row": row.get("id"),
                    "claimed_at": claimed, "timeout_sec": timeout}
        return {"status": "claimed", "claimant": row.get("owner"),
                "row": row.get("id"), "claimed_at": claimed}
    return {"status": "claimable", "claimant": None, "row": None}


def relay_obligations(relay, board, now, timeout=RELAY_TIMEOUT_SEC):
    """转达清单 -> 池内送达义务（已送达/已认领未超时者不进池）。"""
    out = []
    for item in relay or ():
        st = relay_status(item, board, now, timeout)
        if st["status"] not in ("claimable", "returned_to_pool"):
            continue
        excluded = [st["claimant"]] if st["status"] == "returned_to_pool" \
            and st.get("claimant") else []
        evidence = item.get("question") or "decider 专属事项待转达"
        if st["status"] == "returned_to_pool":
            evidence += (f"（转达超时回池：原认领者 {st['claimant']} "
                         f"逾 {timeout // 60} 分钟未送达，换人认领）")
        out.append({
            "kind": "relay", "pool": True, "assignee": None,
            "target": {"type": "issue", "ref": item.get("ref") or ""},
            "evidence": evidence, "command": _HINTS["relay"],
            "origin": item.get("origin") or "", "excluded": excluded,
            "decider": item.get("decider") or "",
            "relay_status": st["status"],
        })
    return out


def render_relay_page(relay, board, now, timeout=RELAY_TIMEOUT_SEC):
    """引擎攒页：一页列全待转达件及送达状态（无件返回空列表）。"""
    items = list(relay or ())
    if not items:
        return []
    lines = [f"-- 转达清单（引擎攒页，共 {len(items)} 件；池内认领者经 bai0 送达，"
             f"认领逾 {timeout // 60} 分钟未送达自动回池） --"]
    for item in items:
        st = relay_status(item, board, now, timeout)
        label = {"claimable": "待认领送达", "claimed": f"已认领（{st['claimant']}）",
                 "returned_to_pool": "超时回池待换人",
                 "delivered": "已送达"}[st["status"]]
        lines.append(f"  [{label}] {item.get('ref')} "
                     f"decider={item.get('decider')} "
                     f"{item.get('question') or ''}".rstrip())
        lines.append("    " + origin_line(obligation=item))
    return lines


def render_wake_brief(me, rows=(), inbox=(), pool=(), relay=(), now=0,
                      extra=()):
    """唤醒简报（续航包＋收件箱）行列表，≤MAX_LINES 行。

    rows=全板行（取本人 doing/ready/review 作续航包）；inbox/pool=
    派生义务；relay=转达清单；extra=调用方必带行（如离线被改派走、
    本轮回收），排在续航包前且不截断（事故信号优先于行数上限，
    超限时先截池段、再截收件箱段，extra 与本人行永不截）。
    """
    mine = [r for r in rows or ()
            if r.get("owner") == me and r.get("state") in
            ("doing", "ready", "review") and not r.get("blocked_by")]
    mine.sort(key=lambda r: ({"doing": 0, "review": 1, "ready": 2}
                             .get(r.get("state"), 3), r.get("id") or 0))
    pool_obs = [] if me == "bai0" else list(pool or ())
    relay_lines = render_relay_page(relay, rows, now)
    if not (mine or inbox or pool_obs or relay_lines or extra):
        return [FIRST_LINE + " 无义务：落心跳确认即收轮。"]
    lines = [FIRST_LINE]
    lines.extend(extra or ())
    if mine:
        lines.append("-- 续航包（本人租约） --")
        for row in mine:
            lines.append("  " + _row_line(row))
            lines.append("    " + origin_line(row=row))
    if inbox:
        lines.append("-- 收件箱 --")
        for ob in inbox:
            lines.append("  " + _ob_line(ob))
            lines.append("    " + origin_line(obligation=ob))
    if me == "bai0":
        lines.append("-- 池接活段：不适用（bai0 不认领池任务，只办点名行与转达清单） --")
    elif pool_obs:
        lines.append("-- 池里可认领 --")
        for ob in pool_obs:
            lines.append("  " + _ob_line(ob))
    lines.extend(relay_lines)
    if len(lines) > MAX_LINES:
        keep = lines[:MAX_LINES - 1]
        keep.append(f"  ……简报截断至 {MAX_LINES} 行（余 {len(lines) - MAX_LINES + 1} 行，"
                    "全文呈现 TEAM_WAKE_BRIEF=full）")
        lines = keep
    return lines
