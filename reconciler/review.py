#!/usr/bin/env python3
"""reconciler 审查链类（ops#653 ①）：verdict/round/跨仓审查行/销重/合入审计/decide 默认。审查义务只由 derive 派生（唯一派生引擎），本模块只执行命令与存量收尾，落行去重在 apply 侧。"""

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import teamlib  # noqa: E402
import inbox  # noqa: E402
import bookkeep  # noqa: E402
import gh  # noqa: E402
import derive as _derive  # noqa: E402 唯一派生引擎
from schema import parse_machine_line  # noqa: E402
from rules.predicates import (  # noqa: E402 判据单点
    thread_ref, _xrepo_expected_reviewer, _xrepo_verdicts, _xrepo_row_covers, _open_rework_rows, _author_rereview_request, _rework_submitted, _rounds_skip_set, _pool_review_covers_head, _rounds_carrier, _xrepo_round_cmds, _is_clerk_auto_review_src, _iso_epoch,
)
from rules.close import close_rule  # noqa: E402
from .common import (  # noqa: E402
    _tag_round_group, noop, status_block_action,
)


def rounds_actions(ev, row, used, event, signer, parties=None):
    """M10 计轮后的落账动作组：轮次账评论（落关联单，无关联落 PR
    线程；幂等 key 带来源评论 id）＋两段升级落行（已用=2 落池
    check 行请认领者调和，已用>=上限落 decide 行进池裁，当事人
    全集写入 meta.parties 走当事人门——parties 由调用方按
    pr_decide_parties 口径传全集，缺省退作者＋经手人＋承载
    审查行 owner）。计数本身由调用方写进审查行 meta.rounds
    （活板正本）。"""
    body = ev.get("thread_body") or ev.get("body") or ""
    # 关联单（B4）：只认首部区（bookkeep.head_lines）行首/字段锚定
    # 的「单：<仓>#N」跨仓写法或「单：#N」同仓写法；正文深处提及、
    # 「清单：…」子串、示例引用一律不认，防账被劫持到无关单据。
    target_repo, target_no = ev["repo"], ev["number"]
    # 解析单点 teamlib（ops#574 板行 4175）：与 derive/gh.source 同判，
    # 仓短名写法（单：ops#N）一并认，落点仓取仓全名段。
    decl = teamlib.parse_head_single_declaration(body)
    if decl:
        if decl[0]:
            target_repo = decl[0].rsplit("/", 1)[-1]
        target_no = decl[1]
    repo_full = teamlib.REPO_FULL.get(
        teamlib.parse_ref(thread_ref(ev))[0], ev["repo"]) \
        if teamlib.parse_ref(thread_ref(ev)) else ev["repo"]
    actions = [{"kind": "rounds-ledger",
                "text": (f"轮次账 {used}/{bookkeep.ROUND_LIMIT}（{event}，"
                         f"经手 {signer}）落 {target_repo}#{target_no}，"
                         f"PR 链 by940528-sudo/{repo_full}#{ev['number']}"),
                "writes": 1, "draft": None,
                "comment": {"repo": target_repo, "number": target_no,
                            "key": (f"rounds-{ev['repo']}-{ev['number']}-"
                                    f"{ev.get('comment_id')}"),
                            "body": bookkeep.ledger_body(
                                used, event, signer, repo_full,
                                ev["number"])}}]
    if used == bookkeep.ROUND_LIMIT - 1:
        actions.append({
            "kind": "rounds-warning-row",
            "text": (f"轮次预警（{used}/{bookkeep.ROUND_LIMIT}），"
                     f"落池行请认领者调和：ref={thread_ref(ev)}"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready",
                    "ref": thread_ref(ev), "kind": "check",
                    "src": f"rounds-warning-{thread_ref(ev)}",
                    "title": (f"[轮次预警] by940528-sudo/{repo_full}"
                              f"#{ev['number']} 已用 {used} 轮，"
                              f"请认领者介入调和（两段升级第一段）"),
                    "meta": teamlib.fmt_meta({"rounds": str(used)})}})
    if used >= bookkeep.ROUND_LIMIT:
        author = parse_machine_line(body).get("author")
        if parties is None:
            parties = pr_decide_parties(
                thread_ref(ev), [row] if row else (),
                extra=(author, signer))
        else:
            parties = pr_decide_parties(
                thread_ref(ev), [row] if row else (),
                extra=tuple(parties) + (author, signer))
        actions.append({
            "kind": "rounds-exhausted-row",
            "text": (f"轮次预算耗尽（{used}/{bookkeep.ROUND_LIMIT}），"
                     f"落 decide 行进池裁：ref={thread_ref(ev)}"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready",
                    "ref": thread_ref(ev), "kind": "decide",
                    "src": f"rounds-exhausted-{thread_ref(ev)}",
                    "title": (f"[轮次耗尽] by940528-sudo/{repo_full}"
                              f"#{ev['number']} 已用 {used} 轮，"
                              f"不再打回，请非当事人认领裁决"),
                    "meta": teamlib.fmt_meta(
                        {"rounds": str(used),
                         "parties": ",".join(dict.fromkeys(parties)),
                         "author": author or ""})}})
    return actions


def pr_decide_parties(ref, rows, archived_rows=(), extra=()):
    """PR 派生 decide 行当事人全集（板行 4116）：extra（作者、
    推头者、全部 verdict 作者、合入者等调用方已知的事实面）
    ＋同 ref 全部评审行 owner（活板＋归档行，done 即归档后
    旧审行只在归档集）。只记作者与当前头 approver 会漏旧头
    首审/历任 verdict 作者，致当事人误认领自裁（板行 4109
    首审 bai1 漏记、存量先例板行 2719）。pool 不是人、不记；
    非代号形状不记。保序去重。"""
    out = []
    for x in extra or ():
        if x and x != "pool" and teamlib.valid_owner(x) \
                and x not in out:
            out.append(x)
    for r in list(rows or []) + list(archived_rows or []):
        if teamlib.normalize_ref(r.get("ref") or "") != ref:
            continue
        if not teamlib.is_review_row(r):
            continue
        owner = r.get("owner") or ""
        if owner and owner != "pool" \
                and teamlib.valid_owner(owner) and owner not in out:
            out.append(owner)
    return out


def reconcile_round(cmd, verdict, rows, now, stamps=None):
    """`/round 异议往返|改派重开 [｜理由]`（M10）动作组装：门禁
    （格式/PR 线程/署名/当事人/终审阶段/来源幂等）全在
    rules.command.guard_command，本函数只在 guard 放行或 replay
    （已计过轮、只补缺失账组）时组装计数与轮次账动作。"""
    row, signer, event = verdict["row"], cmd["actor"], \
        cmd["args"]["event"]
    if verdict["decision"] == "replay":
        used = verdict["seen_used"] or bookkeep.rounds_of(row)
        actions = [noop(verdict["reason"])]
        actions += rounds_actions(
            cmd, row, used, event, signer,
            parties=pr_decide_parties(
                cmd["ref"], rows, cmd.get("archived_rows") or (),
                extra=(verdict.get("author"), signer)))
        return _tag_round_group(actions, cmd)
    meta = teamlib.parse_meta(row.get("meta", ""))
    used = bookkeep.rounds_of(row) + 1
    meta["rounds"] = str(used)
    bookkeep.with_round_src(meta, cmd["idem_key"], used)
    actions = [{"kind": "rounds-count",
                "text": (f"行 #{row['id']} 轮次计数 {used - 1}->{used}"
                         f"（{event}，经手 {signer}）"),
                "writes": 1, "draft": None,
                "update": {"id": row["id"],
                           "set": {"meta": teamlib.fmt_meta(meta)}}}]
    actions += rounds_actions(
        cmd, row, used, event, signer,
        parties=pr_decide_parties(
            cmd["ref"], rows, cmd.get("archived_rows") or (),
            extra=(verdict.get("author"), signer)))
    sb = status_block_action(cmd["repo"], cmd["number"],
                             cmd["thread_body"],
                             [r for r in rows
                              if r["ref"] == cmd["ref"]], used)
    if sb:
        actions.append(sb)
    return _tag_round_group(actions, cmd)


def verdict_actions(cmd, verdict, rows, now, stamps=None):
    """`/verdict approve[@头sha]｜理由` 动作组装：一审制、派生
    单轨（verdict 只作事实，认领行收口 done，下一步义务由 derive
    派生）。门禁（格式/PR 线程/署名=审查者/终审阶段/stale 绑头/
    理由必填/打回计轮幂等）全在 rules.command.guard_command。"""
    row, signer = verdict["row"], cmd["actor"]
    action = cmd["args"]["action"]
    if verdict["decision"] == "replay":
        used = verdict["seen_used"] or bookkeep.rounds_of(row)
        actions = [noop(verdict["reason"])]
        actions += rounds_actions(
            cmd, row, used, "打回", signer,
            parties=pr_decide_parties(
                cmd["ref"], rows, cmd.get("archived_rows") or (),
                extra=(signer,)))
        return _tag_round_group(actions, cmd)
    meta = dict(teamlib.parse_meta(row.get("meta", "")))
    meta.pop("stale", None)  # 绑头自证受理即清 stale（板行 3099）
    meta["verdict"] = action
    meta["verdict_by"] = signer
    cleared = "（绑头自证清 stale）" if verdict.get("stale") else ""
    return [{"kind": "row-done",
             "text": (f"派生驱动：认领行 #{row['id']} /verdict "
                      f"{action} 收口 done{cleared}，下一步义务由 "
                      f"derive 派生"),
             "writes": 1, "draft": None, "done": row["id"],
             "update": {"id": row["id"],
                        "set": {"meta": teamlib.fmt_meta(meta)}}}]



def reconcile_decide_default(ev, rows, now, stamps=None):
    """合同 decide 到期默认执行（by940528-sudo/muse-ops#304，
    设计 §2.4 第 3 点/§9 Phase 3 任务 4）：decider=pool 的合同
    decide 到期、无板行决断行接管、无默认生效标记 -> 文员落
    默认生效记录评论（标记幂等，记录体正本 derive.
    decide_default_body）。decider=bai0|user 不走默认（专属
    清单/无先例首例，derive 已分流 relay）；有活决断行接管时
    默认归板行载体（回收动作 meta 留痕），文员不重复执行；
    已有 done 决断行＝已裁，不执行。评论面读不到不判（误执
    行防护，同关单单函数口径）。"""
    snap = ev.get("xrepo") or {}
    data = snap.get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    comments_map = data.get("issue_comments") or {}
    issues = [dict(it, repo=f"{gh.OWNER}/muse-ops", state="open")
              for it in data.get("open_issues") or []]
    contracts = inbox.parse_contracts(issues)
    # 已裁判读含归档行（done 即归档，活板面不留 done 行；
    # by940528-sudo/muse-ops#1086 板行 10060）：只看活板面会把
    # 已裁当未裁、到期默认重演。ev archived_rows 由入口无条件载入。
    live, done = _derive._decide_coverage(
        rows, ev.get("archived_rows") or ())
    actions = []
    for contract in contracts:
        decide = contract.get("decide") or {}
        if not decide.get("default"):
            continue
        if (contract.get("decider") or "pool") != "pool":
            continue
        due = _derive.parse_time(decide.get("due"))
        if due is None or now < due:
            continue
        n = contract.get("number")
        ref = f"{gh.OWNER}/muse-ops#{n}"
        nref = teamlib.normalize_ref(ref)
        if nref in live or nref in done:
            continue
        comments = comments_map.get(str(n))
        if comments is None:
            continue
        body, key = _derive.decide_default_body(contract, now)
        if any(f"<!-- clerk:{key} -->" in (c.get("body") or "")
               for c in comments):
            continue
        actions.append({
            "kind": "decide-default", "writes": 1, "draft": None,
            "text": f"decide 到期默认生效 muse-ops#{n}"
                    f"（默认「{decide['default']}」，记录留痕）",
            "comment": {"repo": "muse-ops", "number": n,
                        "key": key, "body": body}})
    return actions
