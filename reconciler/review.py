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
import xrepos  # noqa: E402
import derive as _derive  # noqa: E402 唯一派生引擎
from facts import (  # noqa: E402
    find_command, parse_machine_line, parse_signer, parse_verdict,
)
from rules.predicates import (  # noqa: E402 判据单点
    _members, thread_ref, _round_src_key, _xrepo_expected_reviewer, _xrepo_verdicts, _xrepo_row_covers, _open_rework_rows, _author_rereview_request, _rework_submitted, _rounds_skip_set, _pool_review_covers_head, _rounds_carrier, _xrepo_round_cmds, _is_clerk_auto_review_src, _iso_epoch,
)
from rules.close import close_rule  # noqa: E402
from .common import (  # noqa: E402
    _tag_round_group, needs_human, noop, status_block_action,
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
    # 解析单点 teamlib（ops#574 板行 4175）：与 derive/ghsource 同判，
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


def reconcile_round(ev, rows, now, stamps=None):
    """`/round 异议往返|改派重开 [｜理由]`（M10）：两类非机械可观测
    计轮事件由经手人声明，计数（meta.rounds+1）与轮次账由工具做。
    打回不走这里（/verdict changes 自动计，防双计）。
    校验（B3）：署名须为当事人（审查行 owner 或机读行作者），
    stage=merge（终审已通过）拒绝；无关署名不得灌轮次。
    幂等（B2）：来源评论已记 meta.rounds_src 时不再 +1，只重产
    账/耗尽池行动作组供补缺失（账 key 与池行 src 去重，已落的
    自动跳过）。"""
    rest = find_command(ev["body"], "/round") or ""
    event = next((e for e in ("异议往返", "改派重开")
                  if rest.startswith(e)), None)
    n = ev["number"]
    if event is None:
        return [noop(f"/round 格式无法解析（须为 `/round 异议往返|改派重开`；"
                     f"打回由 /verdict 自动计、不走 /round），不执行（#{n}）")]
    if not ev.get("is_pr"):
        return [noop(f"/round 只在 PR 线程有效（#{n} 不是 PR），不执行")]
    signer = parse_signer(ev["body"])
    if not signer:
        return [noop(f"/round 未署名 [代号]，无法记经手，不执行（#{n}）")]
    ref = thread_ref(ev)
    row = next((r for r in rows if r["ref"] == ref and r["state"] != "done"
                and teamlib.is_review_row(r)), None)
    if row is None:
        return [noop(f"板上无 PR #{n} 的待审行，/round 无计数器可加")]
    meta = teamlib.parse_meta(row.get("meta", ""))
    if "[合入]" in row["title"] or meta.get("stage") == "merge":
        return [noop(f"PR #{n} 已终审通过、待合入（行 #{row['id']}），"
                     f"/round 不再受理")]
    author = parse_machine_line(ev.get("thread_body") or "",
                                _members(rows, stamps)).get("author")
    if signer not in (row["owner"], author):
        return [noop(f"/round 署名 {signer} 非当事人（审查行 #{row['id']} "
                     f"owner={row['owner']}、作者={author or '未知'}），不执行")]
    src_key = _round_src_key(ev)
    seen_used = bookkeep.rounds_srcs(meta).get(src_key)
    if seen_used is not None:
        used = seen_used or bookkeep.rounds_of(row)
        actions = [noop(f"/round 来源评论已计过轮（行 #{row['id']} "
                        f"已用 {used}），不重复计数；仅补缺失账/池行")]
        actions += rounds_actions(
            ev, row, used, event, signer,
            parties=pr_decide_parties(
                ref, rows, ev.get("archived_rows") or (),
                extra=(author, signer)))
        return _tag_round_group(actions, ev)
    used = bookkeep.rounds_of(row) + 1
    meta["rounds"] = str(used)
    bookkeep.with_round_src(meta, src_key, used)
    actions = [{"kind": "rounds-count",
                "text": (f"行 #{row['id']} 轮次计数 {used - 1}->{used}"
                         f"（{event}，经手 {signer}）"),
                "writes": 1, "draft": None,
                "update": {"id": row["id"],
                           "set": {"meta": teamlib.fmt_meta(meta)}}}]
    actions += rounds_actions(
        ev, row, used, event, signer,
        parties=pr_decide_parties(
            ref, rows, ev.get("archived_rows") or (),
            extra=(author, signer)))
    sb = status_block_action(ev["repo"], n, ev.get("thread_body") or "",
                             [r for r in rows if r["ref"] == ref], used)
    if sb:
        actions.append(sb)
    return _tag_round_group(actions, ev)


def reconcile_verdict(ev, rows, now, stamps):
    """`/verdict approve[@头sha]｜理由`（收敛稿 §4＋外部评审 P1-7/P1-8；
    2026-12-11 用户新规改一审制）。

    一审制：审查链恒一环，approve 与 approve-final 同义，通过即终审
    （审查者本人合入目标分支：目标分支以仓注册表 base 为准），不再自动指派二审、不再有链位推进。
    派生单轨（by940528-sudo/muse-ops#300 子单 2D-A）：verdict 只作
    事实，认领行收口 done，rework/merge-ready 由 derive 派生，
    文员不转返工/合入行。
    verdict 可绑头：approve@abc1234，与 PR 当前头（GhSource 补的
    pr_head）不一致即拒绝（新头一出旧审作废，机械执行）；审查行被
    synchronize 标 stale 后只由审查者绑头 verdict 自证清除（板行
    3099 裁定）：绑头与现查当前头一致且署名即行 owner 才受理并清
    stale，未绑头／绑旧头／当前头未读到一律拒绝并明示绑头正法；
    作者编辑 PR、接审评论与 team claim 都不清 stale。
    理由对 approve 与 changes 都有（v2 §4 格式）。"""
    v = parse_verdict(ev["body"])
    n = ev["number"]
    if v is None:
        return [noop("含 /verdict 但格式无法解析（须为 `/verdict approve|approve-final|changes[@头sha] ｜ 理由`），不执行")]
    action, reason = v["action"], v["reason"]
    signer = parse_signer(ev["body"])
    if not ev.get("is_pr"):
        return [noop(f"/verdict 只在 PR 线程有效（#{n} 不是 PR），不执行")]
    if not signer:
        return [noop(f"/verdict 未署名 [代号]，无法核对审查者身份，不执行（#{n}）")]
    ref = thread_ref(ev)
    row = next((r for r in rows if r["ref"] == ref and r["state"] != "done"
                and teamlib.is_review_row(r)), None)
    if row is None:
        # 派生单轨：verdict 评论本身即事实，derive 据头绑定派生
        # rework（打回进作者收件箱）/merge-ready（通过进审查者
        # 收件箱），文员不落返工/复审行（by940528-sudo/muse-ops#297）。
        return [noop(f"派生驱动：PR #{n} /verdict 已记为事实，"
                     "rework/re-review 由 derive 派生呈现，文员不落行")]
    # B2 重放补账：本评论的打回已计过轮（meta.rounds_src 有来源键）
    # 时 owner 已转作者、正常路径会 noop，账/耗尽池行若上次部分
    # 失败便永远补不上——此处只重产账组（key/src 去重），不重复
    # 计数、不再转行。仅 changes 计轮，approve 无此路径。
    if action == "changes":
        seen_used = bookkeep.rounds_srcs(
            teamlib.parse_meta(row.get("meta", ""))).get(_round_src_key(ev))
        if seen_used is not None:
            used = seen_used or bookkeep.rounds_of(row)
            actions = [noop(f"/verdict 来源评论已计过轮（行 #{row['id']} "
                            f"已用 {used}），不重复计数；仅补缺失账/池行")]
            actions += rounds_actions(
                ev, row, used, "打回", signer,
                parties=pr_decide_parties(
                    ref, rows, ev.get("archived_rows") or (),
                    extra=(signer,)))
            return _tag_round_group(actions, ev)
    if signer != row["owner"]:
        return [noop(f"/verdict 署名 {signer} 非当前审查者（行 #{row['id']} owner={row['owner']}），不执行")]
    meta = teamlib.parse_meta(row.get("meta", ""))
    if "[合入]" in row["title"] or meta.get("stage") == "merge":
        return [noop(f"PR #{n} 已终审通过、待合入（行 #{row['id']}），/verdict 不再受理")]
    stale = meta.get("stale") == "1"
    if stale:
        # 板行 3099 裁定：stale 只由绑头 verdict 自证清除。署名=
        # 行 owner 已在上方核过；此处再核绑头 == 现查当前头，
        # 三者齐才受理（收口 meta 清 stale），否则拒绝并明示正法。
        head = ev.get("pr_head") or ""
        if not v["sha"] or not head or not head.startswith(v["sha"]):
            if not v["sha"]:
                why = "verdict 未绑头"
            elif not head:
                why = f"文员未读到 PR #{n} 当前头（需 --source gh 补齐）"
            else:
                why = (f"verdict 绑头 {v['sha']} 与 PR #{n} 当前头 "
                       f"{head[:7]} 不一致，旧审作废")
            return [noop(
                f"审查行 #{row['id']} 已因 PR 新头标 stale，{why}，"
                f"/verdict 不受理；请按当前头重审后发绑头 verdict"
                f"（`/verdict {action}@<当前头> ｜ 理由`），绑头即清 "
                f"stale，无需作者编辑 PR")]
    elif v["sha"]:
        head = ev.get("pr_head") or ""
        if not head:
            return [noop(f"/verdict 标注头 {v['sha']}，但文员未读到 PR #{n} 当前头"
                         f"（需 --source gh 补齐），不执行")]
        if not head.startswith(v["sha"]):
            return [noop(f"/verdict 标注头 {v['sha']} 与 PR #{n} 当前头 {head[:7]} "
                         f"不一致，旧审作废，不执行；请按新头重审")]
    if not reason:
        verb = "打回" if action == "changes" else "通过"
        draft = (f"@{signer} {verb}请附一句理由：`/verdict {action} ｜ 理由`，"
                 f"文员才能把行 #{row['id']} 落到下一步。")
        return [needs_human(
            f"/verdict {action} 未附理由，行 #{row['id']} 不动，建行请 {signer} 补理由",
            draft, signer, ref, f"needs-human:verdict-no-reason:{ref}:{row['id']}")]
    # 认领租约行收口：verdict 已成事实，行 done 撤下；下一步
    # 义务（rework 进作者收件箱 / merge-ready 进审查者收件箱）
    # 由 derive 派生，不转行给作者、不标 merge 阶段。
    meta = dict(teamlib.parse_meta(row.get("meta", "")))
    meta.pop("stale", None)  # 绑头自证受理即清 stale（板行 3099）
    meta["verdict"] = action
    meta["verdict_by"] = signer
    cleared = "（绑头自证清 stale）" if stale else ""
    return [{"kind": "row-done",
             "text": (f"派生驱动：认领行 #{row['id']} /verdict "
                      f"{action} 收口 done{cleared}，下一步义务由 derive 派生"),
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
    默认归板行载体（team reap meta 留痕），文员不重复执行；
    已有 done 决断行＝已裁，不执行。评论面读不到不判（误执
    行防护，同关单单函数口径）。"""
    snap = ev.get("xrepo") or {}
    data = snap.get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    comments_map = data.get("issue_comments") or {}
    issues = [dict(it, repo=f"{xrepos.OWNER}/muse-ops", state="open")
              for it in data.get("open_issues") or []]
    contracts = inbox.parse_contracts(issues)
    live, done = _derive._decide_coverage(rows)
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
        ref = f"{xrepos.OWNER}/muse-ops#{n}"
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
