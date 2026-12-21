#!/usr/bin/env python3
"""reconciler 命令类（终稿第 13 条，by940528-sudo/muse-ops#657）：
命令评论与 team CLI 共用同一套 guard（rules.command.guard_command）、
同一条 apply 路径（command_actions 规划动作、apply_command 经
ActionApplier 落盘）、按评论 id 幂等入队（idem_key 标记与主体
变更同批落进行 meta/src，EXP-0013）。本模块只组装动作，不再
自带门禁判读；verdict/round/close 的动作组装在 review/close，
同样只经 command_actions 分发。"""

import json
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import teamlib  # noqa: E402
from schema import has_command  # noqa: E402
from rules import policy # noqa: E402 阈值单点
from rules.command import (  # noqa: E402 共用 guard 单点
    command_from_comment, guard_command,
)
from rules.predicates import (  # noqa: E402
    PREFIX, jst, fmt_duration, _handoff_srcs, _with_cmd_src,
    _comment_epoch,
)
from .close import _close_command_actions  # noqa: E402
from .common import needs_human, noop  # noqa: E402
from .review import reconcile_round, reconcile_verdict  # noqa: E402


def _build_ask(cmd, verdict, rows, now):
    a, ref, src = cmd["args"], cmd["ref"], verdict.get("src")
    deadline = now + a["deadline_sec"]
    default_txt = a["default"] or "无"
    dur = fmt_duration(a["deadline_sec"])
    title = (f"[问] {a['request']} ｜ 默认：{default_txt} ｜ "
             f"期限：{dur}（至 {jst(deadline)}）")
    signer = cmd["actor"]
    addr = signer or "bai0"
    miss = ("" if signer else
            "（提问者身份缺失：评论未署名 [代号]，src 记来源评论 id）")
    draft = (f"@{addr} 已建行 #{{row_id}} 给 @{a['target']}："
             f"{a['request']}。{miss}\n"
             f"默认：{default_txt}；期限 {dur}（至 {jst(deadline)}，"
             f"到期未复则默认生效，bai0 有 24 小时否决窗）。")
    meta = {"default": a["default"]} if a["default"] else {}
    if not signer:
        meta["identity"] = "missing"
    row = {"owner": a["target"], "state": "ready", "ref": ref,
           "title": title, "kind": "ask",
           "src": src or signer or "comment-None",
           "due": deadline, "meta": teamlib.fmt_meta(meta)}
    return [{"kind": "ask-row",
             "text": f"建行给 {a['target']}（行号以落盘实号为准）："
                     f"ref={ref}，标题「{title}」",
             "writes": 1, "draft": draft, "row": row}]


def _build_blocked(cmd, verdict, rows, now):
    b, signer, row = cmd["args"], cmd["actor"], verdict["row"]
    new_blocked = row["blocked_by"] + [b["object"]]
    draft = (f"@{signer} 已登记合法等待：行 #{row['id']} "
             f"blocked_by={','.join(new_blocked)}，"
             f"到期动作：{b['action']}。静默检出将跳过此行直至等待解除。")
    # 硬依赖/标题门控提示判据单点 teamlib（与 team add/gate 同口径）
    if str(b["object"]).isdigit():
        for w in teamlib.hard_dep_warnings(
                rows, row.get("title") or "", [int(b["object"])]):
            draft += "\n" + w
    for err in teamlib.title_gate_errors(
            rows, row.get("title") or "", new_blocked,
            kind=row.get("kind") or "", meta=row.get("meta") or ""):
        draft += "\n标题门控一致性提示（登记不回滚，请补齐）：" + err
    return [{"kind": "blocked-row",
             "text": f"行 #{row['id']} 登记合法等待："
                     f"blocked_by+={b['object']}"
                     f"（到期动作：{b['action']}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"],
                        "set": {"blocked_by": new_blocked}}}]


def _build_hold(cmd, verdict, rows, now):
    reason, signer, row = cmd["args"]["reason"], cmd["actor"], \
        verdict["row"]
    meta = teamlib.parse_meta(row.get("meta", ""))
    meta["hold"] = reason
    meta["hold_by"] = signer
    meta["hold_at"] = str(now)
    meta["hold_ref"] = (f"{cmd['repo']}#{cmd['number']}"
                        if "/" in str(cmd["repo"])
                        else f"by940528-sudo/{cmd['repo']}"
                             f"#{cmd['number']}")
    _with_cmd_src(meta, "hold_src", cmd["idem_key"])
    draft = (f"@{signer} 已暂停行 #{row['id']}：{reason}。"
             f"义务呈现挂起、回收跳过；恢复发 /ready。")
    return [{"kind": "hold-row",
             "text": f"行 #{row['id']} hold 暂停：{reason}（{signer}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"],
                        "set": {"meta": teamlib.fmt_meta(meta)}}}]


def _build_ready(cmd, verdict, rows, now):
    signer, row = cmd["actor"], verdict["row"]
    meta = teamlib.parse_meta(row.get("meta", ""))
    reason = meta.pop("hold", "")
    meta.pop("hold_by", None)
    meta.pop("hold_at", None)
    meta.pop("hold_ref", None)
    meta.pop("expected_wait_until", None)
    meta.pop("expected_wait_evidence", None)
    meta["ready_by"] = signer
    meta["ready_at"] = str(now)
    _with_cmd_src(meta, "ready_src", cmd["idem_key"])
    draft = (f"@{signer} 已恢复行 #{row['id']}（原 hold：{reason}），"
             f"义务呈现恢复。")
    return [{"kind": "ready-row",
             "text": f"行 #{row['id']} /ready 恢复（原 hold：{reason}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"],
                        "set": {"meta": teamlib.fmt_meta(meta)}}}]


def _build_done(cmd, verdict, rows, now):
    signer = cmd["actor"]
    who, item = cmd["args"]["who"], cmd["args"]["item"]
    if verdict.get("mode") == "user-mention":
        r = verdict["row"]
        meta = dict(teamlib.parse_meta(r.get("meta", "")))
        meta["human_done_by"] = signer
        return [{"kind": "row-done",
                 "text": (f"用户点名义务 {item} 完成：行 #{r['id']} "
                          f"置 done（{signer} /done human: 落痕）"),
                 "writes": 1, "draft": None, "done": r["id"],
                 "update": {"id": r["id"],
                            "set": {"meta": teamlib.fmt_meta(meta)}}}]
    ref, n = cmd["ref"], cmd["number"]
    full_ref = (f"{cmd['repo']}#{n}" if "/" in str(cmd["repo"])
                else f"by940528-sudo/{cmd['repo']}#{n}")
    entry = {"who": who, "item": item, "by": signer,
             "src": cmd["idem_key"] or "", "at": now, "ref": full_ref}
    draft = f"@{signer} 已落痕 human({who}:{item})，close_when 谓词可求值。"
    row = verdict["row"]
    if row:
        meta = teamlib.parse_meta(row.get("meta", ""))
        entries = teamlib.human_done_entries_from_meta(meta) + [entry]
        meta["human_done"] = json.dumps(entries, ensure_ascii=False)
        return [{"kind": "done-human-row",
                 "text": f"行 #{row['id']} 落痕 human({who}:{item})"
                         f"（{signer}）",
                 "writes": 1, "draft": draft,
                 "update": {"id": row["id"],
                            "set": {"meta": teamlib.fmt_meta(meta)}}}]
    meta = {"human_done": json.dumps([entry], ensure_ascii=False)}
    return [{"kind": "done-human-row",
             "text": f"建落痕行 human({who}:{item})"
                     f"（{signer} 本线程无行）",
             "writes": 1, "draft": draft,
             "row": {"owner": signer, "state": "done", "ref": ref,
                     "kind": "check",
                     "src": f"slash-done-human:{ref}:"
                            f"{cmd['idem_key'] or signer}",
                     "title": f"[human] {who}:{item} 已完成"
                              f"（{signer} 落痕）",
                     "meta": teamlib.fmt_meta(meta)}}]


def _build_handoff(cmd, verdict, rows, now):
    h, signer, row = cmd["args"], cmd["actor"], verdict["row"]
    target = h["target"] or "pool"
    note = h["note"] or "（无说明）"
    draft = (f"@{signer} 已把行 #{row['id']} "
             + (f"交接给 @{target}：{note}。请 @{target} 落戳接手。"
                if h["target"] else f"回池供认领：{note}。"))
    upd = {"owner": target, "state": "ready", "lease_until": 0,
           "holder": "", "gen": int(row["gen"] or 0) + 1}
    meta = teamlib.parse_meta(row.get("meta", ""))
    for k in ("hold", "hold_by", "hold_at", "hold_ref",
                  "expected_wait_until",
                  "expected_wait_evidence"):
        meta.pop(k, None)
    meta["handoff_note"] = note
    meta["handoff_by"] = signer
    if cmd["idem_key"]:
        meta["handoff_src"] = ",".join(
            (_handoff_srcs(meta) + [cmd["idem_key"]])[-20:])
    upd["meta"] = teamlib.fmt_meta(meta)
    return [{"kind": "handoff-row",
             "text": (f"行 #{row['id']} "
                      + (f"交接：owner {signer}→{target}"
                         if h["target"]
                         else f"回池：owner {signer}→pool")
                      + f"（gen {row['gen']}→"
                        f"{int(row['gen'] or 0) + 1}）：{note}"),
             "writes": 1, "draft": draft,
             "update": {"id": row["id"], "set": upd}}]


_BUILDERS = {"ask": _build_ask, "blocked": _build_blocked,
             "hold": _build_hold, "ready": _build_ready,
             "done": _build_done, "handoff": _build_handoff}


def command_actions(cmd, rows, now, stamps=None):
    """单条 apply 路径的规划段：guard 判读 -> 动作列表。
    评论入口、斜杠扫描、team CLI 三处都只调这里。"""
    verdict = guard_command(cmd, rows, now, stamps)
    if verdict["decision"] == "noop":
        return [noop(verdict["reason"])]
    if verdict["decision"] == "needs-human":
        nh = verdict["needs_human"]
        return [needs_human(nh["text"], nh["draft"], nh["target"],
                            nh["ref"], nh["src"])]
    name = cmd["name"]
    if name in _BUILDERS:
        return _BUILDERS[name](cmd, verdict, rows, now)
    if name == "verdict":
        return reconcile_verdict(cmd, verdict, rows, now, stamps)
    if name == "round":
        return reconcile_round(cmd, verdict, rows, now, stamps)
    if name == "close":
        return _close_command_actions(cmd, verdict, rows, now)
    return [noop(f"未知命令 {name!r}，不执行")]


def apply_command(cmd, rows, shas, now, stamps=None, applier=None):
    """单条 apply 路径的落盘段：command_actions 动作经
    ActionApplier（store 单点）落盘，与文员整轮 apply 同一执行器。
    返回 (actions, apply_result)。"""
    actions = command_actions(cmd, rows, now, stamps)
    result = applier.apply(actions, rows, shas, now)
    return actions, result


def _from_event(name, ev, rows, now, stamps=None):
    return command_actions(command_from_comment(ev, name), rows, now,
                        stamps)


def reconcile_ask(ev, rows, now, stamps=None):
    return _from_event("ask", ev, rows, now, stamps)


def reconcile_blocked(ev, rows, now):
    return _from_event("blocked", ev, rows, now)


def reconcile_hold(ev, rows, now, stamps=None):
    return _from_event("hold", ev, rows, now, stamps)


def reconcile_ready(ev, rows, now, stamps=None):
    return _from_event("ready", ev, rows, now, stamps)


def reconcile_done_human(ev, rows, now, stamps=None):
    return _from_event("done", ev, rows, now, stamps)


def reconcile_handoff(ev, rows, now, stamps=None):
    return _from_event("handoff", ev, rows, now, stamps)


def reconcile_slash_scan(ev, rows, now, stamps=None):
    """斜杠命令轮询扫描（ops#209＋by940528-sudo/muse-ops#302）：
    近期评论里的斜杠命令由 schedule 轮扫描执行（/verdict 后果已由
    跨仓对账落行，不在此重复处理，EXP-0008）。证据面复用对账快照
    已取评论、零新增 REST；回看窗 3 小时，窗内每轮重扫，幂等靠
    guard 的板上判据（来源评论 id 标记短路，同一评论只生效
    一次）。一条评论只执行优先级最高的一个命令；同轮多条命令按
    评论时刻顺序规划，动作投影回本地行副本。noop 不产出。"""
    xrepo = ev.get("xrepo") or {}
    legacy = ("blocked", "handoff", "ask", "round")
    phase3 = ("hold", "ready", "close", "handoff", "done")
    priority = ("blocked", "hold", "ready", "close", "done",
                "handoff", "ask", "round")
    surfaces = []
    for repo in sorted(xrepo):
        snap = xrepo.get(repo) or {}
        if snap.get("error"):
            continue
        pr_bodies = {str(pr.get("number")): pr.get("body") or ""
                     for pr in snap.get("open_prs") or []}
        if repo == "muse-pings":
            surfaces.append((repo, True, snap.get("pr_comments") or {},
                             legacy + phase3, pr_bodies))
            surfaces.append((repo, False,
                             snap.get("issue_comments") or {},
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
                        if cmd in allowed
                        and has_command(body, "/" + cmd)]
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
        cmd = command_from_comment(cev, cmds[0])
        if guard_command(cmd, projected, now, stamps)["code"] \
                == "unauthorized":
            continue  # 扫描面未授权评论静默跳过（同现行口径）
        acts = command_actions(cmd, projected, now, stamps)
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


def cli_command(me, argv, vals, is_pr, read_state, store_obj,
                archived_ids, now_ts, board_target=None):
    """team command CLI 入口：命令评论九命令的 CLI 入口（终稿第 13 条）。
    与评论入口共用 rules.command.guard_command 同一套 guard、
    reconciler.commands.apply_command 同一条 apply 路径；--idem
    给定键与评论 id 同一幂等标记空间，重复投递只生效一次。"""
    from rules.command import command_from_cli
    from .apply import ActionApplier
    positional, i = [], 2
    while i < len(argv):
        if argv[i] in vals and i + 1 < len(argv):
            vals[argv[i]], i = argv[i + 1], i + 2
        elif argv[i] == "--pr":
            i += 1
        else:
            positional.append(argv[i])
            i += 1
    name = argv[1] if len(argv) > 1 else ""
    if not name or not vals["--ref"]:
        print("usage: team command <命令> --ref <仓#号> [--idem <键>] "
              "[--pr] [参数...]", file=sys.stderr)
        return 2
    text = " ".join(positional).strip()
    if name == "ask":
        args = ({"target": vals["--target"].lstrip("@"),
                 "request": vals["--request"],
                 "default": vals["--default"] or None,
                 "deadline_sec": int(vals["--deadline-sec"] or 14400)}
                if vals["--target"] and vals["--request"] else None)
    elif name == "blocked":
        args = ({"object": vals["--object"].lstrip("@"),
                 "action": vals["--action"] or None}
                if vals["--object"] else None)
    elif name == "hold":
        args = {"reason": text}
    elif name == "ready":
        args = {}
    elif name == "close":
        args = {"reason": text}
    elif name == "done":
        args = ({"who": vals["--who"] or me, "item": text}
                if text else None)
    elif name == "handoff":
        args = {"target": vals["--target"].lstrip("@") or None,
                "note": text or None}
    elif name == "verdict":
        m = re.fullmatch(r"(approve|approve-final|changes)"
                         r"(?:@([0-9a-f]+))?", text)
        args = ({"action": m.group(1), "sha": m.group(2),
                 "reason": vals["--reason"]} if m else None)
        is_pr = True
    elif name == "round":
        args = {"event": text} if text in ("异议往返", "改派重开") \
            else None
        is_pr = True
    else:
        print(f"error: team command 不认命令 {name!r}（ask/blocked/"
              f"hold/ready/close/done/handoff/verdict/round）",
              file=sys.stderr)
        return 2
    cmd = command_from_cli(name, me, vals["--ref"], args,
                           idem_key=vals["--idem"] or None,
                           is_pr=is_pr, pr_head=vals["--pr-head"])
    rows, stamps, shas, _meta = read_state()
    branch, main_shas, main_won = board_target() if board_target else ("unknown", {}, set())
    if branch not in ("main", "board"):
        print("error: 活板孤儿分支在/缺席未明，拒绝写板防双写；稍后重试",
              file=sys.stderr)
        return 1
    applier = ActionApplier(store_obj, board_branch=branch)
    applier.archived_ids = set(archived_ids)
    applier.main_only_ids = {r["id"] for r in rows if branch == "board"
                             and f"board/{r['id']}.tsv" not in shas}
    applier.main_won_ids, applier.main_shas = set(main_won), dict(main_shas)
    applier.main_copy_shas = dict(main_shas)  # schema 面 main_shas 为全量（5981）
    actions, result = apply_command(cmd, rows, shas, now_ts, stamps,
                                    applier=applier)
    for a in actions:
        print(a.get("text") or a.get("kind"))
    if result["failed"]:
        print(f"error: 落盘失败 {result['failed_detail']}",
              file=sys.stderr)
        return 1
    if all(a.get("kind") == "noop" for a in actions):
        return 1
    return 0
