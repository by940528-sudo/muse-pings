#!/usr/bin/env python3
"""reconciler 命令评论类（ops#653 ④）：/ask /blocked /hold /ready /done /handoff 与斜杠扫描——命令评论是唯一事件形输入（终稿 §4.4-3）。"""

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import teamlib  # noqa: E402
from schema import (  # noqa: E402
    find_command, has_command, parse_signer,
)
from rules import policy  # noqa: E402 阈值单点（ops#661）
from rules.predicates import (  # noqa: E402 判据单点
    PREFIX, jst, _members, fmt_duration, parse_ask, parse_blocked, parse_done_human, done_human_authorized, user_mention_item, thread_ref, event_authorized, _needs_human_src, _src_already_built, _handoff_srcs, parse_command_signer, _cmd_src_key, _cmd_seen, _with_cmd_src, _signer_rows, _cmd_rest, _comment_epoch, parse_handoff,
)
from .close import (  # noqa: E402
    _close_command_actions,
)
from .common import (  # noqa: E402
    needs_human, noop,
)
from .review import (  # noqa: E402
    reconcile_round,
)



def reconcile_ask(ev, rows, now, stamps=None):
    """`/ask @对象 所求一句 ｜ 默认：…… ｜ 期限：4h`（收敛稿 §4）：建行，确认文本进新行 meta.note（行号以落盘实号填）。
    默认与期限记进行标题；期限到期的“默认生效”翻转属第 3 步老化，本步只记录。"""
    a = parse_ask(ev["body"])
    n = ev["number"]
    if not a:
        return [noop("含 /ask 但格式无法解析（须为 `/ask @对象 所求一句`），不建行")]
    if not teamlib.valid_owner(a["target"], _members(rows, stamps)):
        return [noop(f"/ask 对象 {a['target']} 不在现算成员集合/pool，不建行")]
    ref = thread_ref(ev)
    src = f"comment-{ev['comment_id']}" if ev.get("comment_id") else None
    if src and any(r.get("src") == src and r.get("kind") == "ask"
                   for r in rows):
        return [noop(f"来源评论已建过 /ask 行（src={src}），不再建行")]
    dup = next((r for r in rows if r["ref"] == ref and r["state"] != "done"
                and r["owner"] == a["target"] and a["request"] in r["title"]), None)
    if dup:
        return [noop(f"同请求行 #{dup['id']} 已在（owner={a['target']}），不再建行")]
    deadline = now + a["deadline_sec"]
    default_txt = a["default"] or "无"
    dur = fmt_duration(a["deadline_sec"])
    title = f"[问] {a['request']} ｜ 默认：{default_txt} ｜ 期限：{dur}（至 {jst(deadline)}）"
    signer = parse_signer(ev["body"])
    addr = signer or "bai0"
    miss = "" if signer else "（提问者身份缺失：评论未署名 [代号]，src 记来源评论 id）"
    draft = (f"@{addr} 已建行 #{{row_id}} 给 @{a['target']}：{a['request']}。{miss}\n"
             f"默认：{default_txt}；期限 {dur}（至 {jst(deadline)}，到期未复则默认生效，bai0 有 24 小时否决窗）。")
    meta = {"default": a["default"]} if a["default"] else {}
    if not signer:
        meta["identity"] = "missing"
    row = {"owner": a["target"], "state": "ready", "ref": ref, "title": title,
           "kind": "ask", "src": src or signer or "comment-None",
           "due": deadline, "meta": teamlib.fmt_meta(meta)}
    return [{"kind": "ask-row",
             "text": f"建行给 {a['target']}（行号以落盘实号为准）：ref={ref}，标题「{title}」",
             "writes": 1, "draft": draft, "row": row}]


def reconcile_blocked(ev, rows, now):
    """`/blocked 对象或单号 ｜ 到期动作`（收敛稿 §4，第 3 步首件）：合法等待登记。

    等待挂在署名者本线程未 done 的行上（doing 优先，同态取最小行号）：
    行 blocked_by＋对象，到期动作记入计划文本，确认文本进该行 meta.note。
    到期动作的持久化：板行无到期动作列，到期动作只活在 /blocked 评论原文里，
    供行主本人回看（文员不代发到期提醒）。
    静默检出跳过 blocked_by 非空的行（合法等待不被当成沉默）。"""
    b = parse_blocked(ev["body"])
    n = ev["number"]
    if not b:
        return [noop("含 /blocked 但格式无法解析（须为 `/blocked 对象或单号 ｜ 到期动作`），不登记")]
    signer = parse_signer(ev["body"])
    if not signer:
        return [noop(f"/blocked 未署名 [代号]，身份缺失，无法确定署名者的行，不登记（#{n}）")]
    if not b["action"]:
        src = _needs_human_src(ev, "blocked-no-action", signer)
        if _src_already_built(rows, src):
            return [noop(f"/blocked 来源评论已建过补到期动作行（src={src}），不再建行")]
        draft = (f"@{signer} 登记合法等待请补到期动作：`/blocked {b['object']} ｜ 到期动作`，"
                 f"文员才能把等待记到行上（#{n}）。")
        return [needs_human(
            f"/blocked 未附到期动作，行不动（#{n}），建行请 {signer} 补到期动作",
            draft, signer, thread_ref(ev), src)]
    ref = thread_ref(ev)
    mine = [r for r in rows if r["ref"] == ref and r["state"] != "done"
            and r["owner"] == signer]
    if not mine:
        return [noop(f"本线程无 {signer} 未 done 的行，/blocked 无行可登记（#{n}）")]
    mine.sort(key=lambda r: (0 if r["state"] == "doing" else 1, r["id"]))
    row = mine[0]
    if any(str(x) == b["object"] for x in row["blocked_by"]):
        return [noop(f"行 #{row['id']} 已在等 {b['object']}，不再重复登记")]
    new_blocked = row["blocked_by"] + [b["object"]]
    draft = (f"@{signer} 已登记合法等待：行 #{row['id']} blocked_by={','.join(new_blocked)}，"
             f"到期动作：{b['action']}。静默检出将跳过此行直至等待解除。")
    # 硬依赖门控校验（ops#415 裁定）：等待对象是工作行而已有对应
    # 审查行/含硬依赖语义时，确认帖附提示改挂审查行（判据正本
    # teamlib.hard_dep_warnings，与 team add/gate 同口径）
    if str(b["object"]).isdigit():
        for w in teamlib.hard_dep_warnings(
                rows, row.get("title") or "", [int(b["object"])]):
            draft += "\n" + w
    # 标题门控一致性复核（by940528-sudo/muse-ops#379 方案 C
    # 板行 3834）：/blocked 改 blocked_by 后同判据复核，只提示
    # 不回滚文员已登记等待（避免文员链卡死，巡查
    # title_gate_mismatch 兜底）；判据单点
    # teamlib.title_gate_errors 与 team add/gate 同调。
    for err in teamlib.title_gate_errors(
            rows, row.get("title") or "", new_blocked,
            kind=row.get("kind") or "", meta=row.get("meta") or ""):
        draft += ("\n标题门控一致性提示（登记不回滚，请补齐）："
                  + err)
    return [{"kind": "blocked-row",
             "text": f"行 #{row['id']} 登记合法等待：blocked_by+={b['object']}（到期动作：{b['action']}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"], "set": {"blocked_by": new_blocked}}}]


def reconcile_hold(ev, rows, now, stamps=None):
    """/hold <原因>：暂停本线程署名者行的义务呈现（见上表）。"""
    reason = _cmd_rest(ev["body"], "/hold")
    n = ev["number"]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/hold 未署名 [代号]/Agent: 机读行，身份缺失，"
                     f"无法确定署名者的行，不暂停（#{n}）")]
    src_key = _cmd_src_key(ev)
    if _cmd_seen(rows, "hold_src", src_key):
        return [noop(f"/hold 来源评论已执行过（meta.hold_src={src_key}），"
                     f"不再暂停")]
    if not reason:
        src = _needs_human_src(ev, "hold-no-reason", signer)
        if _src_already_built(rows, src):
            return [noop(f"/hold 来源评论已建过补原因行（src={src}），"
                         f"不再建行")]
        draft = (f"@{signer} 暂停请附一句原因：`/hold 原因`，"
                 f"文员才能把暂停记到行上（#{n}）；恢复用 /ready。")
        return [needs_human(
            f"/hold 未附原因，行不动（#{n}），建行请 {signer} 补原因",
            draft, signer, thread_ref(ev), src)]
    mine = _signer_rows(ev, rows, signer)
    if not mine:
        return [noop(f"本线程无 {signer} 未 done 的行，/hold 无行可暂停（#{n}）")]
    row = mine[0]
    meta = teamlib.parse_meta(row.get("meta", ""))
    if meta.get("hold") == reason:
        return [noop(f"行 #{row['id']} 已在 hold（{reason}），不再重复登记")]
    meta["hold"] = reason
    meta["hold_by"] = signer
    meta["hold_at"] = str(now)
    # 全称 ref 供 derive 把 PR/合同义务与 held 行对齐挂起
    meta["hold_ref"] = (f"{ev['repo']}#{n}" if "/" in str(ev["repo"])
                        else f"by940528-sudo/{ev['repo']}#{n}")
    _with_cmd_src(meta, "hold_src", src_key)
    draft = (f"@{signer} 已暂停行 #{row['id']}：{reason}。"
             f"义务呈现挂起、回收跳过；恢复发 /ready。")
    return [{"kind": "hold-row",
             "text": f"行 #{row['id']} hold 暂停：{reason}（{signer}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"],
                        "set": {"meta": teamlib.fmt_meta(meta)}}}]


def reconcile_ready(ev, rows, now, stamps=None):
    """/ready：清除本线程署名者 held 行的 hold，义务恢复呈现。"""
    n = ev["number"]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/ready 未署名 [代号]/Agent: 机读行，身份缺失，"
                     f"无法确定署名者的行，不恢复（#{n}）")]
    src_key = _cmd_src_key(ev)
    if _cmd_seen(rows, "ready_src", src_key):
        return [noop(f"/ready 来源评论已执行过（meta.ready_src={src_key}），"
                     f"不再恢复")]
    mine = _signer_rows(ev, rows, signer)
    held = [r for r in mine if teamlib.is_held(r)]
    if not held:
        return [noop(f"本线程 {signer} 无 hold 中的行，/ready 无行可恢复（#{n}）")]
    row = held[0]
    meta = teamlib.parse_meta(row.get("meta", ""))
    reason = meta.pop("hold", "")
    meta.pop("hold_by", None)
    meta.pop("hold_at", None)
    meta.pop("hold_ref", None)
    meta["ready_by"] = signer
    meta["ready_at"] = str(now)
    _with_cmd_src(meta, "ready_src", src_key)
    draft = (f"@{signer} 已恢复行 #{row['id']}（原 hold：{reason}），"
             f"义务呈现恢复。")
    return [{"kind": "ready-row",
             "text": f"行 #{row['id']} /ready 恢复（原 hold：{reason}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"],
                        "set": {"meta": teamlib.fmt_meta(meta)}}}]


def reconcile_done_human(ev, rows, now, stamps=None):
    """/done human:<事项>：人工事项完成落痕（见上表）。"""
    rest = find_command(ev["body"], "/done")
    n = ev["number"]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/done 未署名 [代号]/Agent: 机读行，身份缺失，"
                     f"不落痕（#{n}）")]
    parsed = parse_done_human(rest, signer)
    if parsed is None:
        return [noop(f"含 /done 但格式无法解析（须为 `/done human:<事项>`），"
                     f"不落痕（#{n}）")]
    who, item = parsed
    if not item:
        return [noop(f"/done human: 未附事项，不落痕（#{n}）")]
    if not done_human_authorized(who, signer):
        return [noop(f"/done human:{who}:{item} 署名 {signer} 与事项"
                     f"当事人不符（user 事项由 bai0 转达），不落痕（#{n}）")]
    ref = thread_ref(ev)
    src_key = _cmd_src_key(ev)
    # 用户点名义务完成判据（设计 §2.4 第 5 点）：/done human:<评论id>:<目标>
    # 直接销对应 user-mention 行（src 尾缀即义务 id）；只认本线程、
    # 未 done、owner 为署名者或 pool（pool 行认领后 owner 即认领者）。
    if user_mention_item(item):
        for r in rows:
            if (r["ref"] == ref and r["state"] != "done"
                    and (r.get("src") or "").startswith("user-mention:")
                    and (r.get("src") or "").endswith(":" + item)
                    and r.get("owner") in (signer, "pool")):
                meta = dict(teamlib.parse_meta(r.get("meta", "")))
                meta["human_done_by"] = signer
                return [{"kind": "row-done",
                         "text": (f"用户点名义务 {item} 完成：行 #{r['id']} "
                                  f"置 done（{signer} /done human: 落痕）"),
                         "writes": 1, "draft": None, "done": r["id"],
                         "update": {"id": r["id"],
                                    "set": {"meta": teamlib.fmt_meta(meta)}}}]
    for r in rows:
        if r["ref"] != ref:
            continue
        for e in teamlib.human_done_entries_from_meta(teamlib.parse_meta(r.get("meta", ""))):
            if src_key and e.get("src") == src_key:
                return [noop(f"/done 来源评论已落痕（行 {r['id']} "
                             f"meta.human_done src={src_key}），不再落痕")]
            if e.get("who") == who and e.get("item") == item:
                return [noop(f"human({who}:{item}) 已落痕（行 {r['id']}），"
                             f"不再重复")]
    full_ref = (f"{ev['repo']}#{n}" if "/" in str(ev["repo"])
                else f"by940528-sudo/{ev['repo']}#{n}")
    entry = {"who": who, "item": item, "by": signer,
             "src": src_key or "", "at": now, "ref": full_ref}
    mine = _signer_rows(ev, rows, signer)
    draft = (f"@{signer} 已落痕 human({who}:{item})，"
             f"close_when 谓词可求值。")
    if mine:
        row = mine[0]
        meta = teamlib.parse_meta(row.get("meta", ""))
        entries = teamlib.human_done_entries_from_meta(meta) + [entry]
        meta["human_done"] = json.dumps(entries, ensure_ascii=False)
        return [{"kind": "done-human-row",
                 "text": f"行 #{row['id']} 落痕 human({who}:{item})（{signer}）",
                 "writes": 1, "draft": draft,
                 "update": {"id": row["id"],
                            "set": {"meta": teamlib.fmt_meta(meta)}}}]
    # 署名者本线程无行（如 bai0 转达 user 事项）：建 done 落痕行，
    # src 带来源评论去重，derive 读其 meta.human_done 求值。
    meta = {"human_done": json.dumps([entry], ensure_ascii=False)}
    return [{"kind": "done-human-row",
             "text": f"建落痕行 human({who}:{item})（{signer} 本线程无行）",
             "writes": 1, "draft": draft,
             "row": {"owner": signer, "state": "done", "ref": ref,
                     "kind": "check",
                     "src": f"slash-done-human:{ref}:{src_key or signer}",
                     "title": f"[human] {who}:{item} 已完成（{signer} 落痕）",
                     "meta": teamlib.fmt_meta(meta)}}]


def reconcile_handoff(ev, rows, now, stamps=None):
    """`/handoff @对象 一句交接`（收敛稿 §4）：交接本线程署名者未 done 的行
    （doing 优先、同态取最小行号，与 /blocked 同挂行规则），gen+1。
    来源评论 id 与交接同批落进行 meta.handoff_src：同一评论重扫
    （轮询扫描 3 小时窗内逐轮重扫）先查标记短路，署名者同 ref
    还有其他未 done 行也不逐轮级联交出。交接说明必填（接手人要
    知道断点在哪）——缺了建行请补（同 /blocked 口径）。"""
    h = parse_handoff(ev["body"])
    n = ev["number"]
    if not h:
        return [noop("含 /handoff 但格式无法解析（须为 `/handoff @对象 一句交接` 或 `/handoff 说明` 回池），不交接")]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/handoff 未署名 [代号]，身份缺失，无法确定署名者的行，不交接（#{n}）")]
    cid = ev.get("comment_id")
    src_key = f"c{cid}" if cid is not None else None
    if src_key and any(src_key in _handoff_srcs(
            teamlib.parse_meta(r.get("meta", ""))) for r in rows):
        return [noop(f"/handoff 来源评论已交接过（meta.handoff_src={src_key}），不再交接")]
    if h["target"] and h["target"] not in _members(rows, stamps):
        return [noop(f"/handoff 对象 {h['target']} 不在现算成员集合，不交接（#{n}）")]
    if h["target"] and not h["note"]:
        src = _needs_human_src(ev, "handoff-no-note", signer)
        if _src_already_built(rows, src):
            return [noop(f"/handoff 来源评论已建过补说明行（src={src}），不再建行")]
        draft = (f"@{signer} 交接请补一句说明（断点／下一步）：`/handoff @{h['target']} 说明`，"
                 f"文员才能把行交出去（#{n}）。")
        return [needs_human(
            f"/handoff 未附交接说明，行不动（#{n}），建行请 {signer} 补说明",
            draft, signer, thread_ref(ev), src)]
    if h["target"] and h["target"] == signer:
        return [noop(f"/handoff 对象即署名者本人（{signer}），不交接（#{n}）")]
    ref = thread_ref(ev)
    mine = [r for r in rows if r["ref"] == ref and r["state"] != "done"
            and r["owner"] == signer]
    if not mine:
        return [noop(f"本线程无 {signer} 未 done 的行，/handoff 无行可交（#{n}）")]
    mine.sort(key=lambda r: (0 if r["state"] == "doing" else 1, r["id"]))
    row = mine[0]
    target = h["target"] or "pool"
    note = h["note"] or "（无说明）"
    draft = (f"@{signer} 已把行 #{row['id']} "
             + (f"交接给 @{target}：{note}。请 @{target} 落戳接手。"
                if h["target"] else
                f"回池供认领：{note}。"))
    # 交接/回池同动作清租约、holder 与 hold：新 owner/池认领者
    # 从 ready 起算，不继承上一手会话锁与暂停态。
    upd = {"owner": target, "state": "ready", "lease_until": 0,
           "holder": "", "gen": int(row["gen"] or 0) + 1}
    meta = teamlib.parse_meta(row.get("meta", ""))
    for k in ("hold", "hold_by", "hold_at", "hold_ref"):
        meta.pop(k, None)
    meta["handoff_note"] = note
    meta["handoff_by"] = signer
    if src_key:
        # 只留最近 20 个来源，防 meta 无限膨胀（同 rounds_src 口径）
        meta["handoff_src"] = ",".join(
            (_handoff_srcs(meta) + [src_key])[-20:])
    upd["meta"] = teamlib.fmt_meta(meta)
    return [{"kind": "handoff-row",
             "text": (f"行 #{row['id']} "
                      + (f"交接：owner {signer}→{target}" if h["target"]
                         else f"回池：owner {signer}→pool")
                      + f"（gen {row['gen']}→{int(row['gen'] or 0) + 1}）：{note}"),
             "writes": 1, "draft": draft,
             "update": {"id": row["id"], "set": upd}}]


def reconcile_slash_scan(ev, rows, now, stamps=None):
    """斜杠命令轮询扫描（ops#209＋by940528-sudo/muse-ops#302）：
    文员只有定时轮询后，近期评论里的斜杠命令由 schedule 轮扫描
    执行（/verdict 后果已由跨仓对账落行，不在此重复处理，EXP-0008）。
    证据面复用对账快照已取评论、零新增 REST：muse-pings 开放
    PR/Issue 评论（现行四命令 /blocked /handoff /ask /round＋
    Phase 3 五命令）、muse-ops 开放单评论与全仓开放 PR 评论
    （只执行 Phase 3 五命令 /hold /ready /close /handoff /done，
    工单正本在 muse-ops，命令须在工单线程可用；现行四命令扫描面
    不扩，/round 跨仓已有 reconcile_xrepo_rounds）。

    回看窗 3 小时：覆盖 schedule 投递延迟/丢弃造成的轮次间隔；
    窗外旧命令不重放（文员停机超窗的命令须重发或直接落板行）。
    窗内每轮重扫，幂等靠各 handler 的板上判据：/blocked 已登记
    不重登、/handoff 与五命令按行 meta 的来源评论标记短路（署名者
    同 ref 多行不逐轮级联）、/ask 按来源评论 src 去重（含已 done
    行）、/round 按 meta.rounds_src 去重、needs-human 的 src 带
    来源评论 id、含已 done 行去重。一条评论只执行优先级最高的一
    个命令（同现行口径）。同轮多条命令按评论时刻顺序规划，动作
    投影回本地行副本，后一条看到前一条的效果。noop 不产出
    （重扫日志不刷屏）；格式错误同事件时代只留 noop，不执行。"""
    xrepo = ev.get("xrepo") or {}
    legacy = ("/blocked", "/handoff", "/ask", "/round")
    phase3 = ("/hold", "/ready", "/close", "/handoff", "/done")
    priority = ("/blocked", "/hold", "/ready", "/close", "/done",
                "/handoff", "/ask", "/round")
    surfaces = []  # (repo, is_pr, comments dict, 允许命令, pr 正文表)
    for repo in sorted(xrepo):
        snap = xrepo.get(repo) or {}
        if snap.get("error"):
            continue
        pr_bodies = {str(pr.get("number")): pr.get("body") or ""
                     for pr in snap.get("open_prs") or []}
        if repo == "muse-pings":
            surfaces.append((repo, True, snap.get("pr_comments") or {},
                             legacy + phase3, pr_bodies))
            surfaces.append((repo, False, snap.get("issue_comments") or {},
                             legacy + phase3, {}))
        else:
            surfaces.append((repo, True, snap.get("pr_comments") or {},
                             phase3, pr_bodies))
            if repo == "muse-ops":
                surfaces.append((repo, False,
                                 snap.get("issue_comments") or {},
                                 phase3, {}))
    found = []
    for repo, is_pr, comments_by_num, allowed, pr_bodies in surfaces:
        for num, comments in comments_by_num.items():
            if not comments:
                continue
            for c in comments:
                body = c.get("body") or ""
                cmds = [cmd for cmd in priority
                        if cmd in allowed and has_command(body, cmd)]
                if not cmds:
                    continue
                ts = _comment_epoch(c)
                if ts is None or not (now - policy.SLASH_SCAN_WINDOW_SEC
                                      <= ts <= now + 300):
                    continue
                if c.get("author_login") == "github-actions[bot]" \
                        or body.lstrip().startswith(PREFIX):
                    continue
                found.append((ts, c.get("id") or 0, repo, is_pr, num, c,
                              cmds, pr_bodies))
    found.sort(key=lambda x: (x[0], x[1]))
    projected = [dict(r) for r in rows]
    actions = []
    for _ts, _cid, repo, is_pr, num, c, cmds, pr_bodies in found:
        cev = {"repo": repo, "number": int(num),
               "body": c.get("body") or "",
               "comment_id": c.get("id"),
               "author_association": c.get("author_association"),
               "author_login": c.get("author_login"),
               "is_pr": is_pr,
               "thread_body": pr_bodies.get(str(num), "")}
        if not event_authorized(cev):
            continue
        cmd = cmds[0]
        if cmd == "/blocked":
            acts = reconcile_blocked(cev, projected, now)
        elif cmd == "/hold":
            acts = reconcile_hold(cev, projected, now, stamps)
        elif cmd == "/ready":
            acts = reconcile_ready(cev, projected, now, stamps)
        elif cmd == "/close":
            acts = _close_command_actions(cev, projected, now)
        elif cmd == "/done":
            acts = reconcile_done_human(cev, projected, now, stamps)
        elif cmd == "/handoff":
            acts = reconcile_handoff(cev, projected, now, stamps)
        elif cmd == "/ask":
            acts = reconcile_ask(cev, projected, now, stamps)
        else:
            acts = reconcile_round(cev, projected, now, stamps)
        for a in acts:
            if a.get("kind") == "noop":
                continue
            row = a.get("row") or {}
            if row.get("src") and any(
                    r.get("src") == row["src"]
                    and r.get("kind") == row.get("kind")
                    and r["state"] != "done" for r in projected):
                continue
            actions.append(a)
            upd = a.get("update") or {}
            if upd.get("id") is not None:
                for r in projected:
                    if r["id"] == upd["id"]:
                        r.update(upd.get("set") or {})
            if a.get("done") is not None:
                for r in projected:
                    if r["id"] == a["done"]:
                        r["state"] = "done"
            if row:
                projected.append({"id": -len(projected) - 1,
                                  "state": "ready", "gen": 1,
                                  "blocked_by": [], "meta": "",
                                  "title": "", "ref": "", "owner": "",
                                  **row})
    return actions
