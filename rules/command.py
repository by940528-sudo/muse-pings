#!/usr/bin/env python3
"""rules.command — 命令评论与 team CLI 共用 guard（终稿第 13 条，
by940528-sudo/muse-ops#657）。

同一动作两个入口只维护一套门禁与判据：评论入口
（command_from_comment）与 CLI 入口（command_from_cli）先把输入
归一成同一 Command dict，再过同一 guard_command 判读，最后由
reconciler.commands.command_actions/apply_command 走同一条 apply
路径。评论侧独立门禁（入口授权、署名、成员、挂行、幂等标记、
当事人等）全部收进本模块，handler 不再各自判读。

Command 字段：name（ask/blocked/hold/ready/close/done/handoff/
verdict/round）、actor（署名/CLI 身份，可为 None）、ref（规范
ref）、repo、number、is_pr、args（按命令解析好的参数 dict，解析
失败为 None）、idem_key（评论=c<评论 id>，CLI=--idem 给定键；
同键重复投递只生效一次，标记与主体变更同批落进行 meta/src，
EXP-0013）、origin（comment|cli）、auth（评论作者关联/登录名，
CLI 为空）、thread_body、pr_head、archived_rows（verdict/round
补账用，评论入口透传）。

guard_command 返回 verdict dict：decision 为 allow（可执行，
row 为挂行/审查行）、noop（不执行，reason 为原样说明）、
needs-human（缺必填项，建行请 actor 补，needs_human 带
text/draft/target/src）、replay（来源已计过轮，只补缺失账组）。
纯判读：不产动作、不写任何东西（动作组装在 reconciler）。
"""

import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import bookkeep  # noqa: E402
import schema  # noqa: E402
import teamlib  # noqa: E402
from schema import (  # noqa: E402
    find_command, has_command, parse_machine_line, parse_signer,
    parse_verdict,
)
from rules.predicates import (  # noqa: E402 判据单点
    _cmd_seen, _members, _needs_human_src, _signer_rows,
    _src_already_built, _handoff_srcs, event_authorized, parse_ask,
    parse_blocked, parse_command_signer, _cmd_rest, thread_ref,
)
from rules.scans import (  # noqa: E402
    done_human_authorized, parse_done_human, parse_handoff,
    user_mention_item,
)

# 入口优先级：一条评论只执行优先级最高的一个命令（同现行口径）。
COMMAND_PRIORITY = ("verdict", "blocked", "hold", "ready", "close",
                    "done", "handoff", "ask", "round")
# 署名认 [baiN] 前缀的命令；其余认 [baiN]/Agent: 机读行
# （parse_command_signer，设计 §5）。
_SIGNER_ONLY = ("ask", "blocked", "handoff", "verdict", "round")

def _parse_args(name, body, actor):
    """评论正文 -> args dict；格式无法解析返回 None。"""
    if name == "ask":
        return parse_ask(body)
    if name == "blocked":
        return parse_blocked(body)
    if name == "hold":
        return {"reason": _cmd_rest(body, "/hold")}
    if name == "ready":
        return {}
    if name == "close":
        return {"reason": _cmd_rest(body, "/close") or ""}
    if name == "done":
        parsed = parse_done_human(find_command(body, "/done"), actor)
        if parsed is None:
            return None
        return {"who": parsed[0], "item": parsed[1]}
    if name == "handoff":
        return parse_handoff(body)
    if name == "verdict":
        return parse_verdict(body)
    if name == "round":
        rest = find_command(body, "/round") or ""
        event = next((e for e in ("异议往返", "改派重开")
                      if rest.startswith(e)), None)
        return {"event": event} if event else None
    return None


def command_from_comment(ev, name=None):
    """评论事件 -> Command；无斜杠命令返回 None。name 给定时按该
    命令解析（斜杠扫描面按面限命令集后逐条调用）。"""
    body = ev.get("body") or ""
    if name is None:
        name = next((c for c in COMMAND_PRIORITY
                     if has_command(body, "/" + c)), None)
        if name is None:
            return None
    actor = (parse_signer(body) if name in _SIGNER_ONLY
             else parse_command_signer(body))
    cid = ev.get("comment_id")
    idem_key = f"c{cid}" if cid is not None else None
    if idem_key is None and name in ("verdict", "round"):
        # 计轮来源键无评论 id 时退事件 key（原 _round_src_key 口径）
        idem_key = f"k{ev.get('key')}"
    return {"name": name, "actor": actor, "ref": thread_ref(ev),
            "repo": ev.get("repo"), "number": ev.get("number"),
            "is_pr": bool(ev.get("is_pr")),
            "args": _parse_args(name, body, actor),
            "idem_key": idem_key,
            "comment_id": cid, "origin": "comment",
            "auth": {"assoc": ev.get("author_association"),
                     "login": ev.get("author_login")
                     or ev.get("author") or ""},
            "thread_body": ev.get("thread_body") or "",
            "pr_head": ev.get("pr_head") or "",
            "archived_rows": ev.get("archived_rows") or (),
            "body": body, "key": ev.get("key")}


def command_from_cli(name, actor, ref, args, idem_key=None,
                     is_pr=False, thread_body="", pr_head=""):
    """team CLI -> Command（与评论入口同一形状、同一 guard）。
    ref 认不出仓/号时 repo/number 为 None，guard 响亮判 noop。"""
    parsed = schema.parse_ref(ref or "")
    repo = number = None
    if parsed:
        short, number = parsed
        repo = schema.REPO_ALIASES.get(short, short)
        ref = schema.make_ref(repo, number)
    return {"name": name, "actor": actor, "ref": ref, "repo": repo,
            "number": number, "is_pr": bool(is_pr), "args": args,
            "idem_key": idem_key, "comment_id": None, "origin": "cli",
            "auth": {}, "thread_body": thread_body or "",
            "pr_head": pr_head or "", "archived_rows": (),
            "body": thread_body or "", "key": idem_key}


def _noop(code, reason):
    return {"decision": "noop", "code": code, "reason": reason,
            "row": None, "needs_human": None}


def _allow(row=None, **extra):
    out = {"decision": "allow", "code": "ok", "reason": "",
           "row": row, "needs_human": None}
    out.update(extra)
    return out


def _needs_human(cmd, rows, tag, text, draft):
    """缺必填项建行请补；同来源已建过（含已 done）则 noop 幂等。"""
    src = _needs_human_src(
        {"repo": cmd["repo"], "number": cmd["number"],
         "comment_id": cmd.get("comment_id")}, tag, cmd["actor"])
    if _src_already_built(rows, src):
        return _noop("already-built",
                     f"来源已建过补齐行（src={src}），不再建行")
    return {"decision": "needs-human", "code": tag, "reason": text,
            "row": None,
            "needs_human": {"text": text, "draft": draft,
                            "target": cmd["actor"],
                            "ref": cmd["ref"], "src": src}}


def _authorized(cmd):
    """入口授权（外部评审 P0-5）：评论先验作者与仓的关系
    （author_association 在场以它为准，缺失退登录名白名单）；
    CLI 身份由 team 入口身份门给出，此处核代号形状同口径。"""
    if cmd["origin"] == "cli":
        return bool(cmd["actor"]) and bool(
            re.fullmatch(teamlib.MEMBER_SHAPE, cmd["actor"]))
    return event_authorized(
        {"author_association": cmd["auth"].get("assoc"),
         "author_login": cmd["auth"].get("login") or ""})


def _own_rows(cmd, rows):
    return _signer_rows({"repo": cmd["repo"], "number": cmd["number"]},
                        rows, cmd["actor"])


def _review_row(cmd, rows):
    return next((r for r in rows if r["ref"] == cmd["ref"]
                 and r["state"] != "done"
                 and teamlib.is_review_row(r)), None)


def _guard_ask(cmd, rows, now, stamps=None):
    args, n, actor = cmd["args"], cmd["number"], cmd["actor"]
    if not args:
        return _noop("bad-format",
                     "含 /ask 但格式无法解析（须为 "
                     "`/ask @对象 所求一句`），不建行")
    if not teamlib.valid_owner(args["target"],
                               _members(rows, stamps)):
        return _noop("bad-target",
                     f"/ask 对象 {args['target']} 不在现算成员集合"
                     f"/pool，不建行")
    src = (f"comment-{cmd['comment_id']}"
           if cmd.get("comment_id") else
           f"cli-{cmd['idem_key']}" if cmd.get("idem_key")
           else None)
    if src and any(r.get("src") == src and r.get("kind") == "ask"
                   for r in rows):
        return _noop("already-applied",
                     f"来源已建过 /ask 行（src={src}），不再建行")
    dup = next((r for r in rows if r["ref"] == cmd["ref"]
                and r["state"] != "done"
                and r["owner"] == args["target"]
                and args["request"] in r["title"]), None)
    if dup:
        return _noop("duplicate",
                     f"同请求行 #{dup['id']} 已在"
                     f"（owner={args['target']}），不再建行")
    return _allow(src=src)


def _guard_blocked(cmd, rows, now, stamps=None):
    args, n, actor = cmd["args"], cmd["number"], cmd["actor"]
    if not args:
        return _noop("bad-format",
                     "含 /blocked 但格式无法解析（须为 "
                     "`/blocked 对象或单号 ｜ 到期动作`），不登记")
    if not actor:
        return _noop("no-signer",
                     f"/blocked 未署名 [代号]，身份缺失，无法确定"
                     f"署名者的行，不登记（#{n}）")
    if not args["action"]:
        return _needs_human(
            cmd, rows, "blocked-no-action",
            f"/blocked 未附到期动作，行不动（#{n}），建行请 "
            f"{actor} 补到期动作",
            f"@{actor} 登记合法等待请补到期动作："
            f"`/blocked {args['object']} ｜ 到期动作`，"
            f"文员才能把等待记到行上（#{n}）。")
    mine = _own_rows(cmd, rows)
    if not mine:
        return _noop("no-row",
                     f"本线程无 {actor} 未 done 的行，/blocked "
                     f"无行可登记（#{n}）")
    row = mine[0]
    if any(str(x) == args["object"] for x in row["blocked_by"]):
        return _noop("already-applied",
                     f"行 #{row['id']} 已在等 {args['object']}，"
                     f"不再重复登记")
    return _allow(row)


def _guard_hold(cmd, rows, now, stamps=None):
    args, n, actor = cmd["args"], cmd["number"], cmd["actor"]
    if not actor:
        return _noop("no-signer",
                     f"/hold 未署名 [代号]/Agent: 机读行，身份"
                     f"缺失，无法确定署名者的行，不暂停（#{n}）")
    if _cmd_seen(rows, "hold_src", cmd["idem_key"]):
        return _noop("already-applied",
                     f"/hold 来源已执行过（meta.hold_src="
                     f"{cmd['idem_key']}），不再暂停")
    if not args or not args.get("reason"):
        return _needs_human(
            cmd, rows, "hold-no-reason",
            f"/hold 未附原因，行不动（#{n}），建行请 {actor} 补原因",
            f"@{actor} 暂停请附一句原因：`/hold 原因`，"
            f"文员才能把暂停记到行上（#{n}）；恢复用 /ready。")
    mine = _own_rows(cmd, rows)
    if not mine:
        return _noop("no-row",
                     f"本线程无 {actor} 未 done 的行，/hold "
                     f"无行可暂停（#{n}）")
    row = mine[0]
    if teamlib.parse_meta(row.get("meta", "")).get("hold") \
            == args["reason"]:
        return _noop("already-applied",
                     f"行 #{row['id']} 已在 hold"
                     f"（{args['reason']}），不再重复登记")
    return _allow(row)


def _guard_ready(cmd, rows, now, stamps=None):
    args, n, actor = cmd["args"], cmd["number"], cmd["actor"]
    if not actor:
        return _noop("no-signer",
                     f"/ready 未署名 [代号]/Agent: 机读行，身份"
                     f"缺失，无法确定署名者的行，不恢复（#{n}）")
    if _cmd_seen(rows, "ready_src", cmd["idem_key"]):
        return _noop("already-applied",
                     f"/ready 来源已执行过（meta.ready_src="
                     f"{cmd['idem_key']}），不再恢复")
    held = [r for r in _own_rows(cmd, rows) if teamlib.is_held(r)]
    if not held:
        return _noop("no-row",
                     f"本线程 {actor} 无 hold 中的行，/ready "
                     f"无行可恢复（#{n}）")
    return _allow(held[0])


def _guard_done(cmd, rows, now, stamps=None):
    args, n, actor = cmd["args"], cmd["number"], cmd["actor"]
    if not actor:
        return _noop("no-signer",
                     f"/done 未署名 [代号]/Agent: 机读行，身份"
                     f"缺失，不落痕（#{n}）")
    if not args:
        return _noop("bad-format",
                     "含 /done 但格式无法解析（须为 "
                     "`/done human:<事项>`），不落痕"
                     f"（#{n}）")
    who, item = args["who"], args["item"]
    if not item:
        return _noop("bad-format",
                     f"/done human: 未附事项，不落痕（#{n}）")
    if not done_human_authorized(who, actor):
        return _noop("not-authorized-actor",
                     f"/done human:{who}:{item} 署名 {actor} 与"
                     f"事项当事人不符（user 事项由 bai0 转达），"
                     f"不落痕（#{n}）")
    if user_mention_item(item):
        for r in rows:
            if (r["ref"] == cmd["ref"] and r["state"] != "done"
                    and (r.get("src") or "").startswith(
                        "user-mention:")
                    and (r.get("src") or "").endswith(":" + item)
                    and r.get("owner") in (actor, "pool")):
                # @pool 广播行（ops#892）：份额未齐不得被任一成员
                # 以 /done human:<评论id>:pool 单人销行——各成员
                # team share 自记份额，齐后 claim
                # --close-broadcast 关行（或份额齐后本命令销行）。
                if teamlib.is_broadcast(r):
                    missing = teamlib.broadcast_missing(r)
                    if missing:
                        return _noop(
                            "broadcast-shares-missing",
                            f"/done human:{item} 是 @pool 广播行"
                            f"（#{r['id']}），份额未齐（缺席 "
                            f"{'、'.join(missing)}），不单人销行；"
                            f"本人办完回帖后 team share {r['id']} "
                            f"--evidence <回帖链接> 自记份额，齐后 "
                            f"team claim --close-broadcast "
                            f"{r['id']} 关行")
                return _allow(r, mode="user-mention")
    for r in rows:
        if r["ref"] != cmd["ref"]:
            continue
        for e in teamlib.human_done_entries_from_meta(
                teamlib.parse_meta(r.get("meta", ""))):
            if cmd["idem_key"] and e.get("src") == cmd["idem_key"]:
                return _noop("already-applied",
                             f"/done 来源已落痕（行 {r['id']} "
                             f"meta.human_done "
                             f"src={cmd['idem_key']}），不再落痕")
            if e.get("who") == who and e.get("item") == item:
                return _noop("already-applied",
                             f"human({who}:{item}) 已落痕"
                             f"（行 {r['id']}），不再重复")
    mine = _own_rows(cmd, rows)
    return _allow(mine[0] if mine else None, mode="record")


def _guard_handoff(cmd, rows, now, stamps=None):
    args, n, actor = cmd["args"], cmd["number"], cmd["actor"]
    if not args:
        return _noop("bad-format",
                     "含 /handoff 但格式无法解析（须为 "
                     "`/handoff @对象 一句交接` 或 "
                     "`/handoff 说明` 回池），不交接")
    if not actor:
        return _noop("no-signer",
                     f"/handoff 未署名 [代号]，身份缺失，无法确定"
                     f"署名者的行，不交接（#{n}）")
    if cmd["idem_key"] and any(
            cmd["idem_key"] in _handoff_srcs(
                teamlib.parse_meta(r.get("meta", "")))
            for r in rows):
        return _noop("already-applied",
                     f"/handoff 来源已交接过（meta.handoff_src="
                     f"{cmd['idem_key']}），不再交接")
    if args["target"] and args["target"] not in _members(
            rows, stamps):
        return _noop("bad-target",
                     f"/handoff 对象 {args['target']} 不在现算"
                     f"成员集合，不交接（#{n}）")
    if args["target"] and not args["note"]:
        return _needs_human(
            cmd, rows, "handoff-no-note",
            f"/handoff 未附交接说明，行不动（#{n}），建行请 "
            f"{actor} 补说明",
            f"@{actor} 交接请补一句说明（断点／下一步）："
            f"`/handoff @{args['target']} 说明`，"
            f"文员才能把行交出去（#{n}）。")
    if args["target"] and args["target"] == actor:
        return _noop("bad-target",
                     f"/handoff 对象即署名者本人（{actor}），"
                     f"不交接（#{n}）")
    mine = _own_rows(cmd, rows)
    if not mine:
        return _noop("no-row",
                     f"本线程无 {actor} 未 done 的行，/handoff "
                     f"无行可交（#{n}）")
    return _allow(mine[0])


def _guard_close(cmd, rows, now, stamps=None):
    args, n, actor = cmd["args"], cmd["number"], cmd["actor"]
    # 销行/关单判读单点 rules.close.close_rule（by940528-sudo/muse-ops#639）：
    # guard 只做入口授权与来源幂等标记判读，判据不另写一份。
    return _allow(seen=_cmd_seen(rows, "close_src",
                                 cmd["idem_key"]))


def _guard_verdict(cmd, rows, now, stamps=None):
    args, n, actor = cmd["args"], cmd["number"], cmd["actor"]
    if not args:
        return _noop("bad-format",
                     "含 /verdict 但格式无法解析（须为 "
                     "`/verdict approve|approve-final|changes"
                     "[@头sha] ｜ 理由`），不执行")
    if not cmd["is_pr"]:
        return _noop("not-pr",
                     f"/verdict 只在 PR 线程有效（#{n} 不是 "
                     f"PR），不执行")
    if not actor:
        return _noop("no-signer",
                     f"/verdict 未署名 [代号]，无法核对审查者"
                     f"身份，不执行（#{n}）")
    row = _review_row(cmd, rows)
    if row is None:
        return _noop("derive-driven",
                     f"派生驱动：PR #{n} /verdict 已记为事实，"
                     f"rework/re-review 由 derive 派生呈现，"
                     f"文员不落行")
    if args["action"] == "changes":
        seen_used = bookkeep.rounds_srcs(teamlib.parse_meta(
            row.get("meta", ""))).get(cmd["idem_key"] or "")
        if seen_used is not None:
            return {"decision": "replay",
                    "code": "already-counted",
                    "reason": f"/verdict 来源已计过轮（行 "
                              f"#{row['id']} 已用 "
                              f"{seen_used or bookkeep.rounds_of(row)}），"
                              f"不重复计数；仅补缺失账/池行",
                    "row": row, "needs_human": None,
                    "seen_used": seen_used}
    if actor != row["owner"]:
        return _noop("not-reviewer",
                     f"/verdict 署名 {actor} 非当前审查者（行 "
                     f"#{row['id']} owner={row['owner']}），不执行")
    meta = teamlib.parse_meta(row.get("meta", ""))
    if "[合入]" in row["title"] or meta.get("stage") == "merge":
        return _noop("merge-stage",
                     f"PR #{n} 已终审通过、待合入（行 "
                     f"#{row['id']}），/verdict 不再受理")
    stale = meta.get("stale") == "1"
    head = cmd["pr_head"] or ""
    if stale:
        if not args["sha"] or not head \
                or not head.startswith(args["sha"]):
            if not args["sha"]:
                why = "verdict 未绑头"
            elif not head:
                why = f"文员未读到 PR #{n} 当前头（需 --source gh 补齐）"
            else:
                why = (f"verdict 绑头 {args['sha']} 与 PR #{n} "
                       f"当前头 {head[:7]} 不一致，旧审作废")
            return _noop("stale-head",
                         f"审查行 #{row['id']} 已因 PR 新头标 "
                         f"stale，{why}，/verdict 不受理；请按"
                         f"当前头重审后发绑头 verdict"
                         f"（`/verdict {args['action']}@<当前头> "
                         f"｜ 理由`），绑头即清 stale，无需作者"
                         f"编辑 PR")
    elif args["sha"]:
        if not head:
            return _noop("head-unknown",
                         f"/verdict 标注头 {args['sha']}，但文员"
                         f"未读到 PR #{n} 当前头（需 --source gh "
                         f"补齐），不执行")
        if not head.startswith(args["sha"]):
            return _noop("stale-head",
                         f"/verdict 标注头 {args['sha']} 与 PR "
                         f"#{n} 当前头 {head[:7]} 不一致，旧审"
                         f"作废，不执行；请按新头重审")
    if not args["reason"]:
        verb = "打回" if args["action"] == "changes" else "通过"
        return {"decision": "needs-human",
                "code": "verdict-no-reason",
                "reason": f"/verdict {args['action']} 未附理由，"
                          f"行 #{row['id']} 不动，建行请 {actor} "
                          f"补理由",
                "row": row,
                "needs_human": {
                    "text": f"/verdict {args['action']} 未附"
                            f"理由，行 #{row['id']} 不动，建行请 "
                            f"{actor} 补理由",
                    "draft": f"@{actor} {verb}请附一句理由："
                             f"`/verdict {args['action']} ｜ 理由`，"
                             f"文员才能把行 #{row['id']} 落到"
                             f"下一步。",
                    "target": actor, "ref": cmd["ref"],
                    "src": f"needs-human:verdict-no-reason:"
                           f"{cmd['ref']}:{row['id']}"}}
    return _allow(row, stale=stale)


def _guard_round(cmd, rows, now, stamps=None):
    args, n, actor = cmd["args"], cmd["number"], cmd["actor"]
    if not args:
        return _noop("bad-format",
                     "含 /round 格式无法解析（须为 `/round "
                     "异议往返|改派重开`；打回由 /verdict 自动计、"
                     f"不走 /round），不执行（#{n}）")
    if not cmd["is_pr"]:
        return _noop("not-pr",
                     f"/round 只在 PR 线程有效（#{n} 不是 PR），"
                     f"不执行")
    if not actor:
        return _noop("no-signer",
                     f"/round 未署名 [代号]，无法记经手，不执行"
                     f"（#{n}）")
    row = _review_row(cmd, rows)
    if row is None:
        return _noop("no-row",
                     f"板上无 PR #{n} 的待审行，/round 无计数器可加")
    meta = teamlib.parse_meta(row.get("meta", ""))
    if "[合入]" in row["title"] or meta.get("stage") == "merge":
        return _noop("merge-stage",
                     f"PR #{n} 已终审通过、待合入（行 "
                     f"#{row['id']}），/round 不再受理")
    author = parse_machine_line(cmd["thread_body"],
                                _members(rows, stamps)).get("author")
    if actor not in (row["owner"], author):
        return _noop("not-party",
                     f"/round 署名 {actor} 非当事人（审查行 "
                     f"#{row['id']} owner={row['owner']}、作者="
                     f"{author or '未知'}），不执行")
    seen_used = bookkeep.rounds_srcs(meta).get(
        cmd["idem_key"] or "")
    if seen_used is not None:
        return {"decision": "replay", "code": "already-counted",
                "reason": f"/round 来源已计过轮（行 #{row['id']} "
                          f"已用 "
                          f"{seen_used or bookkeep.rounds_of(row)}），"
                          f"不重复计数；仅补缺失账/池行",
                "row": row, "needs_human": None,
                "seen_used": seen_used, "author": author}
    return _allow(row, author=author)


_GUARDS = {"ask": _guard_ask, "blocked": _guard_blocked,
           "hold": _guard_hold, "ready": _guard_ready,
           "done": _guard_done, "handoff": _guard_handoff,
           "close": _guard_close, "verdict": _guard_verdict,
           "round": _guard_round}


def guard_command(cmd, rows, now, stamps=None):
    """两入口共用 guard：授权、格式、署名、成员、挂行、幂等、
    当事人判读全在此一处（按命令分 _guard_*，同一分发表）。
    rows 为板行快照，now 为当前 epoch。"""
    n = cmd["number"]
    if not _authorized(cmd):
        assoc = cmd["auth"].get("assoc") or "未报"
        login = cmd["auth"].get("login") or "?"
        return _noop("unauthorized",
                     f"评论未通过授权校验（author_association={assoc}，"
                     f"登录名 {login} 不在白名单），命令不执行（#{n}）")
    if cmd["repo"] is None or n is None:
        return _noop("bad-ref", f"ref {cmd['ref']!r} 认不出仓/号，"
                                f"命令不执行")
    guard = _GUARDS.get(cmd["name"])
    if guard is None:
        return _noop("unknown-command",
                     f"未知命令 {cmd['name']!r}，不执行")
    return guard(cmd, rows, now, stamps)
