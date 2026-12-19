#!/usr/bin/env python3
"""reconciler 关单类（ops#653 ②）：判据只调 rules.close.close_rule（ops#639 单函数），本模块只组装关单动作。"""

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import schema  # noqa: E402
import inbox  # noqa: E402
import xrepos  # noqa: E402
import derive as _derive  # noqa: E402 唯一派生引擎
from rules.predicates import (  # noqa: E402 判据单点
    thread_ref, parse_command_signer, _cmd_src_key, _cmd_seen, _cmd_rest, XREPO_REPOS, _close_facts, _proposal_records,
)
from rules.close import close_rule  # noqa: E402



def _close_command_actions(ev, rows, now):
    """/close 命令事实组装＋关单单函数（ops#639）：署名/理由/
    来源键/已执行标记在此解析（文本解析单点 rules.predicates），
    销行/关单判读全在 rules.close.close_rule。"""
    src_key = _cmd_src_key(ev)
    command = {"repo": ev["repo"], "number": ev["number"],
               "is_pr": bool(ev.get("is_pr")),
               "signer": parse_command_signer(ev["body"]),
               "reason": _cmd_rest(ev["body"], "/close") or "",
               "ref": thread_ref(ev), "src_key": src_key,
               "seen": _cmd_seen(rows, "close_src", src_key)}
    return close_rule(board=rows, now=now,
                      command=command)["actions"]


def _close_scan_inputs(ev, now):
    """关单扫描输入组装：xrepo 快照 -> close_rule 单函数
    （ops#639 关单四套并一）。本函数只组装事实面（快照完整性
    旗、合同解析、提议反馈记录、谓词求值注入），关单判读与
    动作规划全在 rules.close，不在此另写口径。完整性口径：
    工单正本仓快照缺失/error 时 A/B 段不判；任一仓 error 或
    open 列表不完整（截断/非 list，degraded 以「open 列表」
    起头）时 PR 一维未知、直关段不判——读不到不当无 PR；
    degraded 其余条目与 open PR 完整性无关，不整认。"""
    snap = ev.get("xrepo") or {}
    ops_data = snap.get("muse-ops") or {}
    ops_ok = bool(ops_data) and not ops_data.get("error")
    board_done_ok = bool(snap)
    for repo in XREPO_REPOS:
        data = snap.get(repo) or {}
        open_incomplete = any(
            str(d).startswith("open 列表")
            for d in data.get("degraded") or [])
        if data.get("error") or open_incomplete \
                or not isinstance(data.get("open_issues"), list) \
                or not isinstance(data.get("open_prs"), list):
            board_done_ok = False
            break
    comments_map = ops_data.get("issue_comments") or {}
    closed_numbers = {it.get("number")
                      for it in ops_data.get("closed_issues")
                      or []}
    closed_numbers |= {int(num) for num, state
                       in (ops_data.get("issue_states")
                           or {}).items()
                       if state == "closed" and str(num).isdigit()}
    board_done_issues = []
    if board_done_ok:
        for repo in XREPO_REPOS:
            for issue in sorted(
                    snap[repo]["open_issues"],
                    key=lambda it: it.get("number") or 0):
                board_done_issues.append({
                    "repo": repo, "number": issue.get("number"),
                    "title": issue.get("title") or "",
                    "body": issue.get("body") or ""})
    scan = {
        "owner": xrepos.OWNER, "ops_repo": "muse-ops",
        "ops_ok": ops_ok, "board_done_ok": board_done_ok,
        "ops_open_numbers": [it.get("number") for it in
                             ops_data.get("open_issues") or []],
        "closed_numbers": closed_numbers,
        "open_truncated": any(
            "截断" in str(d)
            for d in ops_data.get("degraded") or []),
        "comments_map": comments_map,
        "records": _proposal_records(comments_map),
        "board_done_issues": board_done_issues,
    }
    facts = _close_facts(snap)
    contracts = []
    if ops_ok:
        issues = [dict(it, repo=f"{xrepos.OWNER}/muse-ops",
                       state="open")
                  for it in ops_data.get("open_issues") or []]
        contracts = inbox.parse_contracts(issues)
    return {
        "facts": facts, "contracts": contracts, "now": now,
        "archived_rows": ev.get("archived_rows") or [],
        "scan": scan,
        "evaluate": lambda preds, ctx: _derive.eval_all(
            preds, facts, now, ctx=ctx, gate_pr_evidence=True)}


def _close_scan_actions(ev, rows, now, planned):
    return close_rule(
        board=rows, planned=planned,
        **_close_scan_inputs(ev, now))["actions"]
