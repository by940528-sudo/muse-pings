#!/usr/bin/env python3
"""reconciler 杂务类（ops#653 ⑤）：schedule 全量扫描编排、轻单抽查、复盘、记账、跨仓对账、覆盖/origin/升级/@扫描。"""

import json
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import teamlib  # noqa: E402
import bookkeep  # noqa: E402
import mech  # noqa: E402
import gh  # noqa: E402
import derive as _derive  # noqa: E402 唯一派生引擎
from schema import (  # noqa: E402
    clean_body, parse_signer,
)
from rules.predicates import (  # noqa: E402 判据单点
    MECH_RE, _members, src_issue_number, thread_ref, event_authorized, _branch_pushed_from_xrepo, BOOKKEEP_PER_RUN, XREPO_REPOS, _xrepo_linked, _clerk_review_src_pr, _clerk_esc_src_pr, OPS_ISSUE_COVERAGE_T0, _iso_epoch, COMMENT_ESCALATION_T0, _escalation_hit, _escalation_covered, USER_MENTION_T0, user_mention_targets, ORIGIN_CHECK_T0,
    ORIGIN_CHECK_GRACE_SEC, origin_missing,
)
from .close import (  # noqa: E402
    _close_scan_actions,
)
from .commands import (  # noqa: E402
    reconcile_slash_scan,
)
from .common import (  # noqa: E402
    needs_human, noop, status_block_action,
)
from .hygiene import (  # noqa: E402
    reconcile_aging, reconcile_archive, reconcile_reap, reconcile_silence, reconcile_transfer_cleanup,
)
from .review import reconcile_decide_default  # noqa: E402
from .xrepo import (  # noqa: E402
    reconcile_review_dedup, reconcile_xrepo_ci_rows, reconcile_xrepo_rounds, reconcile_xrepo_verdict_rows,
)
from .mergeaudit import reconcile_merged_verdict_audit  # noqa: E402


def _contract_deciders(ev):
    """文员快照面合同 decider 表 -> ({规范 ref: decider}, 快照缺失仓集)。

    decide 板行到期默认的合同回退判读（原 team reap 现查合同，
    ops#655 迁 Actions 后改读同轮 xrepo 快照，零新增 REST）：
    各仓 open_issues 解析合同 decider（只认合法 bai 代号，
    pool/user 记 ""）；仓快照 error/缺失进错误集，回收动作对
    该仓 decide 行 fail-safe 不翻转默认。快照整体缺失返回
    (None, 空集) 表示事实面未取到。"""
    snap = (ev or {}).get("xrepo")
    if not snap:
        return None, set()
    import inbox as _inbox
    import re as _re
    out, err_repos = {}, set()
    for repo_short, data in snap.items():
        repo = f"{gh.OWNER}/{repo_short}"
        if not data or data.get("error") \
                or not isinstance(data.get("open_issues"), list):
            err_repos.add(repo)
            continue
        issues = [dict(it, repo=repo, state="open")
                  for it in data["open_issues"]]
        for c in _inbox.parse_contracts(issues):
            d = c.get("decider") or ""
            out[teamlib.normalize_ref(
                f"{repo}#{c.get('number')}")] = (
                d if _re.fullmatch(teamlib.MEMBER_SHAPE, d) else "")
    return out, err_repos


def reconcile_scan(ev, rows, now, stamps):
    """定时扫描（每 30 分钟轮询）：斜杠命令扫描 -> 归档 -> 板行回收（reconcile_reap 唯一执行动作，ops#655）
    -> 老化 -> 静默检出 -> 跨仓对账（M7）-> 状态块维护（M11，含
    板况刷新）-> 轻单抽查判定 -> 复盘计数校验 -> transfer 过期清理
    （ops#87）-> 关单单函数（close_when A 级/B 级提议/板行全终结
    直关，ops#639 并一，置末段吃本轮已计划动作防撞：本轮新落
    实质行的单不关、直关抑制同轮提议、/close 已办同轮去重）。"""
    actions = []
    actions += reconcile_slash_scan(ev, rows, now, stamps)
    actions += reconcile_archive(rows, now)
    _deciders, _decider_err_repos = _contract_deciders(ev)
    actions += reconcile_reap(
        rows, now, stamps=stamps,
        branch_pushed=_branch_pushed_from_xrepo(ev),
        archived_ids=ev.get("archived_ids") or (),
        contract_deciders=_deciders,
        contract_error_repos=_decider_err_repos)
    actions += reconcile_aging(rows, now, stamps)
    actions += reconcile_silence(rows, now, stamps)
    actions += reconcile_xrepo(ev, rows, now, stamps)
    actions += reconcile_ops_issue_coverage(ev, rows, now)
    actions += reconcile_origin_check_scan(ev, rows, now)
    actions += reconcile_ops_comment_escalation(ev, rows, now, stamps)
    actions += reconcile_user_mention_scan(ev, rows, now, stamps)
    actions += reconcile_decide_default(ev, rows, now, stamps)
    actions += reconcile_bookkeep_scan(ev, rows, now)
    actions += reconcile_light_sample_scan(ev, rows, now, stamps)
    actions += reconcile_recap_scan(ev, rows, now, stamps)
    actions += reconcile_transfer_cleanup(ev.get("transfer_files"), now)
    actions += _close_scan_actions(ev, rows, now, planned=actions)
    return actions


def reconcile_light_sample_scan(ev, rows, now, stamps=None):
    """轻单 1/3 抽查哈希判定（by940528-sudo/muse-ops#211 之 2.5，
    板行 1187）：轮询扫 muse-ops 开放单评论，见「轻单交件」声明
    （mech.LIGHT_T0 后）即按单号哈希 mod 3 机械判定，回判定评论
    写明抽中与否；抽中同动作落池行请认领者核证据关单（交件人
    涉事排除，meta exclude），未抽中判定评论即自关留痕依据。幂等双键：
    判定评论 key（已判定不重发）与落行 src（板+归档双查）；评论
    已发而落行失败时下轮只补行、不重发评论。评论读不到（None）
    的单本轮跳过，degraded 已由快照侧披露。只扫 muse-ops：轻单
    是非 PR 记录单、单据正本在 muse-ops，其余仓无开放单评论
    快照面（gh.xrepo 只补 muse-ops），不新增 API 调用。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    actions = []
    for issue in data.get("open_issues") or []:
        n = issue.get("number")
        if n is None:
            continue
        comments = (data.get("issue_comments") or {}).get(str(n))
        if not comments:
            continue
        delivery = [c for c in comments
                    if mech.is_light_delivery(c.get("body") or "")
                    and (_iso_epoch(c.get("created_at")) or 0)
                    > mech.LIGHT_T0]
        if not delivery:
            continue
        sampled = mech.light_sampled("muse-ops", n)
        key = f"light-sample:muse-ops#{n}"
        judged = any(f"<!-- clerk:{key} -->" in (c.get("body") or "")
                     for c in comments)
        if not judged:
            actions.append({
                "kind": "light-sample-verdict",
                "text": (f"轻单抽查判定 by940528-sudo/muse-ops#{n}："
                         f"{'抽中，落池行请认领者核证据关单' if sampled else '未抽中，可自关留痕'}"),
                "writes": 1, "draft": None,
                "comment": {"repo": "muse-ops", "number": n, "key": key,
                            "body": mech.light_verdict_body(
                                "muse-ops", n, sampled)}})
        src = f"light-sample-check:muse-ops#{n}"
        if sampled and src not in known_srcs:
            signer = parse_signer(delivery[0].get("body") or "")
            actions.append({
                "kind": "light-sample-row",
                "text": ("轻单抽中落池行请认领者核证据关单："
                         f"by940528-sudo/muse-ops#{n} 核证据关单"),
                "writes": 1, "draft": None,
                "row": {"owner": "pool", "state": "ready",
                        "ref": teamlib.make_ref("muse-ops", n),
                        "kind": "check", "src": src,
                        "title": (f"[轻单抽查] by940528-sudo/muse-ops#{n} "
                                  "哈希抽中，请池内认领者核证据关单（交件人涉事除外）"
                                  "（by940528-sudo/muse-ops#211 之 2.5）"),
                        "meta": teamlib.fmt_meta(
                            {"exclude": signer} if signer else {})}})
            known_srcs.add(src)
    return actions


def reconcile_recap_scan(ev, rows, now, stamps=None):
    """复盘计数校验报告（by940528-sudo/muse-ops#212 之 3.5，
    板行 1187）：轮询扫 muse-ops 已关闭单快照（gh.xrepo 同一次
    closed 列表带出，零新增 API 调用）里的一档复盘结构化行，
    mech.recap_report 机械校验计数算术；每轮出报告一行（noop
    日志：校验数/异常数/按归口窗内累计），异常逐单落池行请认领者
    处置（src 幂等，板+归档双查），只看异常、不再每日全查。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    report = mech.recap_report(data.get("closed_issues") or [])
    if not report["checked"]:
        return []
    totals = "、".join(f"{k}＋{v}"
                       for k, v in sorted(report["totals"].items()))
    actions = [noop(
        f"复盘计数校验报告：校验 {report['checked']} 单，"
        f"异常 {len(report['anomalies'])} 单"
        + (f"，窗内累计 {totals}" if totals else ""))]
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    for an in report["anomalies"]:
        src = f"recap-check:muse-ops#{an['number']}"
        if src in known_srcs:
            continue
        problems = "；".join(an["problems"])
        actions.append({
            "kind": "recap-check-row",
            "text": ("复盘计数异常落池行请认领者处置："
                     f"by940528-sudo/muse-ops#{an['number']} {problems}"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready",
                    "ref": teamlib.make_ref("muse-ops", an["number"]),
                    "kind": "check", "src": src,
                    "title": (f"[复盘计数异常] by940528-sudo/muse-ops"
                              f"#{an['number']} {problems}，请池内认领者改账留痕"
                              "（by940528-sudo/muse-ops#212 之 3.5）"),
                    "meta": ""}})
        known_srcs.add(src)
    return actions


def reconcile_bookkeep_scan(ev, rows, now):
    """M11 定时对账维护：拿跨仓快照（全仓开放单/PR 正文，gh.xrepo 构建）
    与活板对账，状态块缺失/指针与活板不一致的产 patch-body 动作。
    只维护板上有对应行的线程（指针有所指）；单轮上限分轮消化。
    出声口径（B5）：全仓 error 已由对账段出声（main 2026-12-11
    起 muse-pings 本仓亦入对账），此处不重复报；任一仓 degraded
    （ops#94 起 truncated 改名逐项降级：列表超上限/非 list，后半截
    未维护）此处出声披露，不静默（旧 truncated 键兼容认）。
    轮次栏 live 优先（B5 防旧链覆盖）：有 live 审查行时只取其
    rounds（done 旧链不得覆盖 live 现值，返工/复审新行已继承
    链上计数）；无 live 审查行时才取同 ref 全部行最大值——跨
    仓计轮的计数可能只落在已 done 的承载行上，此时链最大值
    即现值，无 live 且全零时 used=None 保留块上原栏（live 行
    rounds=0 时 used=0，块上轮次栏随之抹除，B5 既有口径）。
    公平轮转（S3）：候选按轮次时刻旋转起点，持续失败的前排不
    永久堵住后排——每轮从不同位置开始消化上限。"""
    snap = ev.get("xrepo") or {}
    if not snap:
        return []
    by_ref = {}
    for r in rows:
        by_ref.setdefault(r["ref"], []).append(r)
    actions, candidates = [], []
    for repo in sorted(snap):
        data = snap.get(repo) or {}
        if data.get("error"):
            if repo not in XREPO_REPOS:
                actions.append(noop(
                    f"状态块对账：{repo} 快照读取失败（{data['error']}），"
                    f"本轮跳过该仓"))
            continue
        if data.get("truncated") or data.get("degraded"):
            deg = "；".join(data.get("degraded") or [])
            actions.append(noop(
                f"状态块对账：{repo} 列表命中上限被截断"
                + (f"／降级（{deg}）" if deg else "")
                + "，超出部分本轮未维护（下轮按 updated 序续扫）"))
        threads = [(it, False) for it in data.get("open_issues") or []]
        threads += [(it, True) for it in data.get("open_prs") or []]
        for it, is_pr in sorted(threads, key=lambda x: x[0].get("number") or 0):
            n = it.get("number")
            if n is None:
                continue
            ref = teamlib.make_ref(repo, n)
            mine = by_ref.get(ref) or []
            if not mine:
                continue
            used = None
            if is_pr:
                live_rev = [r for r in mine if teamlib.is_review_row(r)
                            and r["state"] != "done"]
                if live_rev:
                    used = bookkeep.rounds_of(
                        max(live_rev, key=lambda r: r["id"]))
                else:
                    chain_used = max(
                        (bookkeep.rounds_of(r) for r in mine),
                        default=0)
                    if chain_used:
                        used = chain_used
            sb = status_block_action(repo, n, it.get("body") or "",
                                     mine, used)
            if sb is not None:
                candidates.append((_iso_epoch(it.get("updated_at")), sb))
    if candidates:
        # 久未更新单优先：状态块是单面
        # 唯一机械回写，单面静默越久越先补，免得轮转+上限把已超
        # stale 阈值的单继续排在队尾、单面与活板脱节被误读停滞。
        # 无 stale 候选时保留原轮转（持续失败前排不堵后排，S3）；
        # updated_at 缺失/坏值不猜时刻，按非 stale 处理。
        stale = sorted((c for c in candidates if c[0]
                        and now - c[0] > teamlib.STALE_ENTITY_SEC),
                       key=lambda c: c[0])
        if stale:
            stale_ids = {id(c[1]) for c in stale}
            rest = [c for c in candidates if id(c[1]) not in stale_ids]
            rot = (now // 1800) % len(rest) if rest else 0
            candidates = stale + rest[rot:] + rest[:rot]
        else:
            rot = (now // 1800) % len(candidates)
            candidates = candidates[rot:] + candidates[:rot]
        candidates = [sb for _upd, sb in candidates]
    actions += candidates[:BOOKKEEP_PER_RUN]
    capped = len(candidates) - BOOKKEEP_PER_RUN
    if capped > 0:
        actions.append(noop(
            f"状态块对账维护本轮上限 {BOOKKEEP_PER_RUN} 项，"
            f"余 {capped} 项下轮续办（候选起点按轮轮转）"))
    return actions


def reconcile_xrepo(ev, rows, now, stamps=None):
    """跨仓对账（M7）：拿全仓快照（ev["xrepo"]，gh.xrepo 构建或夹具注入）
    与活板对账，只补有真实消费者的缺，不新造动作类型。评审链
    派生单轨（by940528-sudo/muse-ops#300 子单 2D-A）：待审补建
    ①、审催升级 ④、verdict 建行 ⑤、CI 建行 ⑥ 已删，义务由
    derive 派生；以下只保留收尾/销重/计数/关单职责：
    ② 其余仓已合入 PR 以 Closes／机读行关联到同仓单据、单据仍 open 且
       正文声明机械关闭条件 -> 走 M1 的关单＋回执评论载荷（comment key
       带仓名防跨仓撞键；同轮多 PR 关同一单只产一组动作）。幂等：
       第一道是快照里的单据状态（已关即跳过），第二道是 reconciler.apply 的
       评论标记查存；审查行幂等靠板上 ref＋kind 判据与 reconciler.apply 的
       (kind, src) 去重，src 带仓名与 PR 号（xrepo-pr-<仓>-<号>）。
    ③ 收尾（ops#195，板行 1713 扩围）：文员自造审查行
       （src=pr-<号> 事件路点名行／xrepo-pr-<仓>-<号> 池行／
       xrepo-rereview-<仓>-<号>-c<评论>-<头7> 复审行）对应 PR
       已不在 open（在 closed_prs 窗口内，含未合入关闭）、行仍
       ready 未认领（owner=pool 或点名审查者）-> 自动置 done
       留据。审催行（src=clerk-review-esc-<仓>-<号>）ready 且
       对应 PR 已关闭（窗口内）或其 meta.review_row 审查行已
       done -> 同销（活例板行 1671 催已 done 的 1627；后一判据
       不受 closed 窗口限）。doing 行一律不碰（已被接手，留本人
       按 claim 简报读回收尾）。窗口外的关闭 PR 快照看不见，
       属已知边界（与 ② 同窗同源），靠 claim 简报读回兜底。
    ⑤ verdict 对账收尾（ops#197）：交件门销存量自动复审行、
       同头复审销重、池待审行收尾（新头无活保留行不销）。
       判据正本 reconcile_xrepo_verdict_rows。
    ⑦ 跨仓轮次计数（C5 T1，板行 1729）：开放 PR 的 /verdict
       changes 与 /round 按评论全集机械计轮落账，判据正本
       reconcile_xrepo_rounds。
    ⑥ CI 存量行收尾：CI 下架义务消灭，活 clerk-ci 行一律销。
       判据正本 reconcile_xrepo_ci_rows。
    ⑧ 一审行去重（板行 2299）：同 ref 两张活一审行（手工行与
       文员自动行竞态双建）保留依赖门目标/已认领/手工行，冗余
       文员自动行未认领自动销、已认领出声待让路。判据正本
       reconcile_review_dedup。
    ⑨ 已合入 PR verdict 链对账（板行 3555）：裁定后合入者核
       合入头 verdict 链＋merge-trace，违规落 decide 行进池。
       判据正本 reconcile_merged_verdict_audit。
    muse-pings 本仓只做 ③⑤⑥⑦⑧：②不适用于本仓——本仓合入关单
    有事件链第 1 步的核行流程，不由对账代关。
    快照缺失（未接 gh 源的干跑）-> 整段跳过；单仓 error -> 出声跳过；
    degraded（截断/非 list）逐项出声披露，不静默当对账齐全。"""
    snap = ev.get("xrepo") or {}
    if not snap:
        return []
    actions = []
    closed_once = set()
    for repo in XREPO_REPOS:
        data = snap.get(repo)
        if not data:
            continue
        if data.get("error"):
            actions.append(noop(
                f"跨仓对账：{repo} 快照读取失败（{data['error']}），本轮跳过该仓"))
            continue
        for deg in data.get("degraded") or []:
            actions.append(noop(
                f"跨仓对账降级披露：{repo} {deg}，本轮对账可能不全"))
        # ③ 收尾（ops#195，板行 1713 扩围）：文员自造审查行对应
        # PR 已关闭（含未合入关闭）且行 ready 未认领（pool 或点名
        # 审查者）-> 自动置 done；审催行对应 PR 已关闭/审查行已
        # done 同销。open 名单内的不动（关闭又重开以 open 为准，
        # 义务由 derive 重新派生）；doing 行不碰。
        open_nums = {p.get("number") for p in data.get("open_prs") or []}
        closed_map = {p.get("number"): (p.get("merged_at") or "")
                      for p in data.get("closed_prs") or []}
        rows_by_id = {r["id"]: r for r in rows}
        for r in rows:
            if r["state"] != "ready":
                continue
            src = r.get("src") or ""
            n = _clerk_review_src_pr(src, repo)
            if n is not None and teamlib.is_review_row(r):
                if n in open_nums or n not in closed_map:
                    continue
                if teamlib.make_ref(repo, n) != r["ref"]:
                    continue  # src 与 ref 对不上：判不准，不动
                how = "已合入" if closed_map[n] else "已关闭（未合入）"
                actions.append({
                    "kind": "row-done",
                    "text": (f"跨仓对账收尾：{repo} PR #{n} {how}，文员"
                             f"审查行 #{r['id']}（owner={r['owner']} "
                             f"ready 未认领，src={src}）自动置 done"),
                    "writes": 1, "draft": None, "done": r["id"]})
                continue
            n = _clerk_esc_src_pr(src, repo)
            if n is None or teamlib.make_ref(repo, n) != r["ref"]:
                continue
            rr_id = teamlib.parse_meta(
                r.get("meta", "")).get("review_row") or ""
            review_row = (rows_by_id.get(int(rr_id))
                          if rr_id.isdigit() else None)
            if n not in open_nums and n in closed_map:
                how = "已合入" if closed_map[n] else "已关闭（未合入）"
                why = f"{repo} PR #{n} {how}"
            elif review_row is not None and review_row["state"] == "done":
                why = f"审查行 #{review_row['id']} 已 done"
            else:
                continue
            actions.append({
                "kind": "row-done",
                "text": (f"跨仓对账收尾：{why}，审催行 #{r['id']}"
                         f"（owner={r['owner']} ready，src={src}）"
                         f"自动置 done"),
                "writes": 1, "draft": None, "done": r["id"]})
        # ⑤ verdict 对账收尾（ops#197）：全仓同跑。
        actions += reconcile_xrepo_verdict_rows(repo, data, rows, stamps)
        # ⑦ 跨仓轮次计数（C5 T1）：全仓同跑，本仓事件路已计的
        # 靠 rounds_src 来源键去重，不双计。
        actions += reconcile_xrepo_rounds(
            repo, data, rows, stamps,
            archived_srcs=ev.get("archived_srcs") or (),
            archived_rows=ev.get("archived_rows") or ())
        # ⑥ CI 存量行收尾：全仓同跑，判据正本 reconcile_xrepo_ci_rows。
        actions += reconcile_xrepo_ci_rows(repo, data, rows, now)
        # ⑨ 已合入 PR verdict 链对账（板行 3555）：全仓同跑
        # （含本仓），违规自动落 decide 行进池。
        actions += reconcile_merged_verdict_audit(repo, data, rows, ev)
        if repo == "muse-pings":
            continue  # 本仓合入关单走事件链第 1 步，不代关
        bodies = data.get("issue_bodies") or {}
        states = data.get("issue_states") or {}
        for pr in data.get("merged_prs") or []:
            pn = pr.get("number")
            for no in _xrepo_linked(pr.get("body")):
                if (repo, no) in closed_once:
                    continue
                if states.get(str(no)) != "open":
                    continue  # 已关／状态读不到：不代关（幂等第一道）
                body = bodies.get(str(no), "")
                if not body or not MECH_RE.search(body):
                    continue  # 无机械声明走人工，与本仓 pr-merged 同口径
                # 时间门（ops#467）：PR 建于关联单之前不作关单证据，
                # 不代关并出声（留人工核关闭条件）。
                if not _derive.pr_evidence_admissible(
                        pr.get("created_at"),
                        (data.get("issue_created_ats") or {}).get(
                            str(no))):
                    actions.append(noop(
                        f"跨仓对账不代关 {repo}#{no}：PR #{pn} 创建"
                        "不晚于本单创建时间，时间门不采信（ops#467）"))
                    continue
                closed_once.add((repo, no))
                actions.append({
                    "kind": "close-issue",
                    "text": (f"跨仓对账关单 {repo}#{no}（关闭条件：机械，"
                             f"PR #{pn} 已合入关联）"),
                    "writes": 1, "draft": None,
                    "close_issue": {"repo": repo, "number": no},
                    "comment": {
                        "repo": repo, "number": no,
                        "key": f"close-{repo}-{no}-pr-{pn}",
                        "body": (f"[clerk] 文员回执：{repo} PR #{pn} 已合入，"
                                 f"本单正文声明机械关闭条件（关闭条件：机械／"
                                 f"auto-close: yes），文员跨仓对账已自动关单。")}})
    # ⑧ 一审行同 ref 事后销重（板行 2299）：竞态双建的冗余文员
    # 自动行未认领时自动销，已认领/手工行出声待让路。判据正本
    # reconcile_review_dedup；本轮已产 row-done 的行不重复销。
    done_so_far = {a["done"] for a in actions if a.get("done")}
    actions += [a for a in reconcile_review_dedup(rows)
                if not a.get("done") or a["done"] not in done_so_far]
    return actions


def reconcile_ops_issue_coverage(ev, rows, now):
    """开放 Issue 无板行检出（ops#84 B；2h 宽限已删＋自销，
    by940528-sudo/muse-ops#526 板行 3780）：消费 xrepo 快照里
    muse-ops 的 open_issues，与活板＋归档行 ref 对账，只补缺。
    新单无板行检出即落 check 行，不设宽限窗。幂等三道：已有
    任一状态 ref 行（含本检出建的 check 行本身）即覆盖；src
    板＋归档双查，同单至多一行，done/归档后不复活（认领者判
    误报销行是合法出口，不与之拉锯，照 origin 检查口径）；
    reconciler.apply 按 (kind, src) 去重。自销（照搬 origin 检查模式）：
    真行出现（同 ref 其它非 check 行或非 check 归档行 ref；
    check 行不算真行——双生 norow/异机制 check 互销会把无行
    盲区钉死，PR #195 审查 F2）/单已关闭/标题改
    「总单」「档案」豁免后，未认领（ready）的 check 行自动
    done，已认领（doing）行留认领者自行 done。快照缺失或
    muse-ops 读取失败时整段跳过（失败已由跨仓对账段出声）；
    单据缺席销行只认快照完整（无 degraded）或 closed_issues
    正证据，截断快照的缺席不算已关。now 保留入参兼容调用面
    （宽限删除后判据不再用时刻）。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    if not isinstance(data.get("open_issues"), list):
        return []  # 快照形态不全：不落行不销行，degraded 已由快照侧披露
    issues = {it.get("number"): it for it in data["open_issues"]
              if it.get("number") is not None}
    closed_nums = {it.get("number")
                   for it in data.get("closed_issues") or []
                   if isinstance(it, dict)}
    snapshot_complete = not data.get("degraded")
    # 归一比对（by940528-sudo/muse-ops#520 审计同类）：判读侧
    # ref 由 make_ref 归一，覆盖集同走 normalize_ref，不靠板行
    # 解析恰好已归一（含回放夹具注入的 archived_refs 原文）。
    archived_refs = {teamlib.normalize_ref(x)
                     for x in ev.get("archived_refs") or []}
    covered = {teamlib.normalize_ref(r.get("ref") or "") for r in rows}
    covered.update(archived_refs)
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    # 归档真行 ref 集（F2）：archived_refs 不分 kind，归档的
    # check 行 ref 不能冒充「真行已落」触发自销。live 由
    # reconciler.entry 按归档行 kind 现算 archived_real_refs
    # （kind!=check）；缺该字段的回放夹具退 archived_srcs
    # 对照——同单 check 类 src 在归档集时不认该归档 ref 为
    # 真行（宁可留行等关单/豁免自销，不误销出盲区）。
    if ev.get("archived_real_refs") is not None:
        archived_real_refs = {teamlib.normalize_ref(x)
                              for x in ev["archived_real_refs"]}
    else:
        archived_real_refs = None  # 逐单按 archived_srcs 对照判
    archived_srcs = set(ev.get("archived_srcs") or [])
    actions = []
    # 自销：只销本机制未认领行，src 与 ref 双对齐才动。
    for r in rows:
        n = src_issue_number(r.get("src"), "ops-issue-norow-")
        if n is None or r.get("state") != "ready" or r.get("kind") != "check":
            continue
        ref = teamlib.make_ref("muse-ops", n)
        if teamlib.normalize_ref(r.get("ref") or "") != \
                teamlib.normalize_ref(ref):
            continue  # src 与 ref 对不上：判不准，不动
        # 真行＝同 ref 其它非 check 行（F2 从严：任意机制的
        # check 行都不算真行，不只同 src 双生）。
        others = [x for x in rows
                  if x.get("id") != r.get("id")
                  and x.get("kind") != "check"
                  and teamlib.normalize_ref(x.get("ref") or "")
                  == teamlib.normalize_ref(ref)]
        if archived_real_refs is not None:
            archived_real = (teamlib.normalize_ref(ref)
                             in archived_real_refs)
        else:
            check_srcs = {f"ops-issue-norow-{n}",
                          f"origin-check:muse-ops#{n}",
                          f"{teamlib.B_PROPOSAL_SRC_PREFIX}{n}"}
            archived_real = (
                teamlib.normalize_ref(ref) in archived_refs
                and not check_srcs & archived_srcs)
        issue = issues.get(n)
        if others or archived_real:
            why = f"by940528-sudo/muse-ops#{n} 真行已落（同 ref 板行在册）"
        elif issue is None:
            if n not in closed_nums and not snapshot_complete:
                continue  # 截断/降级快照的缺席不证明已关闭，不误销
            why = f"by940528-sudo/muse-ops#{n} 已关闭（不在开放单快照）"
        elif teamlib.is_standing_title(issue.get("title") or ""):
            why = (f"by940528-sudo/muse-ops#{n} 标题已改总单/档案"
                   "豁免类")
        else:
            continue
        actions.append({
            "kind": "row-done",
            "text": f"无板行 check 自销：{why}，文员 check 行 "
                    f"#{r['id']} 自动置 done",
            "writes": 1, "draft": None, "done": r["id"]})
    # 无行检出即落行（无宽限窗）。
    for n, issue in sorted(issues.items()):
        title = (issue.get("title") or "").strip()
        if teamlib.is_standing_title(title):
            continue
        created = _iso_epoch(issue.get("created_at"))
        if not created or created <= OPS_ISSUE_COVERAGE_T0:
            continue  # T0 前存量不回扫；建单时刻读不到不误报
        ref = teamlib.make_ref("muse-ops", n)
        if teamlib.normalize_ref(ref) in covered:
            continue
        src = f"ops-issue-norow-{n}"
        if src in known_srcs:
            continue
        actions.append({
            "kind": "check-row",
            "text": (f"无板行检出建 check 行（池）：ref={ref}，"
                     f"muse-ops#{n}「{title[:60]}」无对应板行"
                     "（检出即落，无宽限）"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready", "ref": ref,
                    "kind": "check", "src": src,
                    "title": (f"[检] muse-ops#{n}「{title[:40]}」"
                              "无对应板行：请落行或关单，真行落下后"
                              "本行文员自动销（ops#84 B，"
                              "by940528-sudo/muse-ops#526 板行 3780）")}})
        known_srcs.add(src)
    return actions


def reconcile_origin_check_scan(ev, rows, now):
    """二档-B5 机械承载（板行 3500）：muse-ops 开放单中 T0 后新建、
    标题属拆分/派生/续办类且机读头 origin 缺失/不合规者，文员自动
    落 pool check 行催开单人补齐（不硬拦，合同 lint 提示之外补机械
    催办面）；origin 补齐或单已关闭后，未认领（ready）的 check 行
    自动销行，已认领（doing）行留认领者核补齐后自行 done。
    判据正本 rules.predicates.origin_missing（与 wo-contract-lint
    同组词/同形态）；消费 xrepo 快照 open_issues（标题+正文已在
    快照内，零新增 API）。幂等：src=origin-check:muse-ops#<n> 板+
    归档双查，同单至多一行；done/归档后不复活（认领者判非派生单
    而销行是合法出口，不与之拉锯；origin 补齐后又被删的残余靠
    lint 提示，见 PR 未决点；T0 前建单事后改标题成派生类/重开亦
    不回扫，同存量口径）。快照缺失/读取失败整段跳过、不销行
    （读不到不等于已补齐/已关）；单据缺席销行只认快照完整（无
    degraded）或 closed_issues 正证据，截断快照的缺席不算已关。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    if not isinstance(data.get("open_issues"), list):
        return []  # 快照形态不全：不落行不销行，degraded 已由快照侧披露
    issues = {it.get("number"): it for it in data["open_issues"]
              if it.get("number") is not None}
    closed_nums = {it.get("number")
                   for it in data.get("closed_issues") or []
                   if isinstance(it, dict)}
    snapshot_complete = not data.get("degraded")
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    actions = []
    # 补齐/关单销行：只销本机制未认领行，src 与 ref 双对齐才动。
    for r in rows:
        src = r.get("src") or ""
        n = src_issue_number(src, "origin-check:muse-ops#")
        if n is None or r.get("state") != "ready" or r.get("kind") != "check":
            continue
        if teamlib.make_ref("muse-ops", n) != r.get("ref"):
            continue  # src 与 ref 对不上：判不准，不动
        issue = issues.get(n)
        if issue is None:
            if n not in closed_nums and not snapshot_complete:
                continue  # 截断/降级快照的缺席不证明已关闭，不误销
            why = f"by940528-sudo/muse-ops#{n} 已关闭（不在开放单快照）"
        elif not origin_missing(issue.get("title"), issue.get("body")):
            why = f"by940528-sudo/muse-ops#{n} origin 已补齐"
        else:
            continue
        actions.append({
            "kind": "row-done",
            "text": f"origin check 销行：{why}，文员 check 行 #{r['id']} 自动置 done",
            "writes": 1, "draft": None, "done": r["id"]})
    # 缺 origin 落行。
    for n, issue in sorted(issues.items()):
        src = f"origin-check:muse-ops#{n}"
        if src in known_srcs:
            continue
        created = _iso_epoch(issue.get("created_at"))
        if not created or created <= ORIGIN_CHECK_T0:
            continue  # T0 前存量不回扫；建单时刻读不到不误报
        if now - created < ORIGIN_CHECK_GRACE_SEC:
            continue  # 宽限窗内给开单人自改与 lint 提示留窗口
        title = (issue.get("title") or "").strip()
        mark = origin_missing(title, issue.get("body"))
        if not mark:
            continue
        signer = parse_signer(issue.get("body") or "")
        who = f"开单人 {signer} " if signer else "开单人"
        ref = teamlib.make_ref("muse-ops", n)
        actions.append({
            "kind": "origin-check-row",
            "text": (f"缺 origin 检出建 check 行（池）：ref={ref}，"
                     f"标题含「{mark}」属拆分/派生/续办类，机读头 origin 缺失/不合规"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready", "ref": ref,
                    "kind": "check", "src": src,
                    "title": (f"[检] by940528-sudo/muse-ops#{n}「{title[:40]}」"
                              f"标题含「{mark}」属拆分/派生/续办类但机读头 origin "
                              f"缺失/不合规：请{who}补 origin 出处"
                              f"（by940528-sudo/<仓>#N 或出处 URL），补齐后文员"
                              f"自动销本行；判非派生单请在单内说明后 done 本行"
                              f"（二档-B5，by940528-sudo/muse-ops#505 裁定）"),
                    "meta": ""}})
        known_srcs.add(src)
    return actions


def reconcile_comment_escalation(ev, rows, stamps=None):
    """本仓评论事件一路：无斜杠命令的评论含请裁/需落行且无覆盖，
    建 check 行给署名者。与斜杠命令同过 event_authorized 授权门：
    本仓为 public，署名只是正文文本，未过门不建行。"""
    body = ev.get("body") or ""
    hit = _escalation_hit(body)
    if not hit:
        return []
    comment_id = ev.get("comment_id")
    if not event_authorized(ev):
        assoc = ev.get("author_association") or "未报"
        login = ev.get("author_login") or ev.get("author") or "?"
        return [noop(f"评论含请裁/需落行但未通过授权校验"
                     f"（author_association={assoc}，登录名 {login} "
                     f"不在白名单），捕手不建行（评论 {comment_id}）")]
    archived_ids = ev.get("archived_ids") or []
    archived_srcs = ev.get("archived_srcs") or []
    if _escalation_covered(body, comment_id, rows, archived_ids,
                           archived_srcs, signer=parse_signer(body)):
        return [noop(f"评论含请裁/需落行但已有覆盖板行（评论 {comment_id}），"
                     f"捕手不重复建行")]
    src = f"comment-escalation:{thread_ref(ev)}:{comment_id}"
    if any((r.get("src") or "") == src for r in rows) \
            or src in archived_srcs:
        return []
    return [_escalation_action(thread_ref(ev), comment_id, hit,
                                parse_signer(body), rows, stamps)]


def reconcile_ops_comment_escalation(ev, rows, now, stamps=None):
    """定时扫描一路：ops 开放单 T0 后评论含请裁/需落行且无覆盖，
    建 check 行给署名者/pool。评论读不到（None）跳过该单，
    degraded 已由快照侧披露。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    archived_ids = ev.get("archived_ids") or []
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    actions = []
    for issue in data.get("open_issues") or []:
        n = issue.get("number")
        if n is None:
            continue
        comments = (data.get("issue_comments") or {}).get(str(n))
        if not comments:
            continue
        ref = teamlib.make_ref("muse-ops", n)
        for c in comments:
            created = _iso_epoch(c.get("created_at"))
            if not created or created <= COMMENT_ESCALATION_T0:
                continue
            body = c.get("body") or ""
            hit = _escalation_hit(body)
            if not hit:
                continue
            # muse-ops 为 private，快照缺 author_association（旧夹具）
            # 按仓内口径放行；带该字段时与事件路同门，未过不建行。
            if c.get("author_association") and not event_authorized(c):
                continue
            comment_id = c.get("id") or (c.get("html_url") or "").rsplit(
                "-", 1)[-1]
            src = f"comment-escalation:{ref}:{comment_id}"
            if src in known_srcs:
                continue
            if _escalation_covered(body, comment_id, rows, archived_ids,
                                   ev.get("archived_srcs") or [],
                                   signer=parse_signer(body)):
                continue
            actions.append(_escalation_action(
                ref, comment_id, hit, parse_signer(body), rows, stamps))
            known_srcs.add(src)
    return actions


def reconcile_user_mention_event(ev, rows, stamps=None):
    """本仓评论事件一路：无署名评论 @ 点名即时落行。与斜杠命令同过
    event_authorized 授权门（本仓 public，未过门不建行）。"""
    body = ev.get("body") or ""
    members = _members(rows, stamps)
    targets = user_mention_targets(body, members)
    if not targets:
        return []
    comment_id = ev.get("comment_id")
    if not event_authorized(ev):
        assoc = ev.get("author_association") or "未报"
        login = ev.get("author_login") or ev.get("author") or "?"
        return [noop(f"评论含 @ 点名但未通过授权校验"
                     f"（author_association={assoc}，登录名 {login} "
                     f"不在白名单），不落行（评论 {comment_id}）")]
    ref = thread_ref(ev)
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    actions = []
    for target in targets:
        src = f"user-mention:{ref}:{comment_id}:{target}"
        if src in known_srcs:
            continue
        actions.append(_user_mention_action(
            ref, comment_id, target, body, ev.get("html_url") or "",
            members))
        known_srcs.add(src)
    return actions


def reconcile_user_mention_scan(ev, rows, now, stamps=None):
    """定时扫描一路：复用 xrepo 已取评论面（全仓开放 PR 评论＋
    muse-ops/muse-pings 开放单评论，零新增读取），T0 后创建或
    编辑的无署名评论 @ 点名逐目标落行，src 板＋归档双查幂等。"""
    xrepo = ev.get("xrepo") or {}
    if not xrepo:
        return []
    members = _members(rows, stamps)
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    actions = []
    for repo in sorted(xrepo):
        snap = xrepo.get(repo) or {}
        if snap.get("error"):
            continue
        surfaces = [snap.get("pr_comments") or {}]
        if repo in ("muse-ops", "muse-pings"):
            surfaces.append(snap.get("issue_comments") or {})
        for comments_by_num in surfaces:
            for num, comments in comments_by_num.items():
                if not comments:
                    continue
                ref = teamlib.make_ref(repo, int(num))
                for c in comments:
                    created = _iso_epoch(c.get("created_at")) or 0
                    updated = _iso_epoch(c.get("updated_at")) or 0
                    if max(created, updated) <= USER_MENTION_T0:
                        continue
                    if c.get("author_login") == "github-actions[bot]":
                        continue
                    if c.get("author_association") \
                            and not event_authorized(c):
                        continue
                    body = c.get("body") or ""
                    targets = user_mention_targets(body, members)
                    if not targets:
                        continue
                    comment_id = c.get("id") or (
                        c.get("html_url") or "").rsplit("-", 1)[-1]
                    for target in targets:
                        src = (f"user-mention:{ref}:{comment_id}"
                               f":{target}")
                        if src in known_srcs:
                            continue
                        actions.append(_user_mention_action(
                            ref, comment_id, target, body,
                            c.get("html_url") or "", members))
                        known_srcs.add(src)
    return actions


def _escalation_action(ref, comment_id, hit, signer, rows, stamps):
    members = _members(rows, stamps)
    owner = signer if signer and teamlib.valid_owner(signer, members) \
        else "pool"
    src = f"comment-escalation:{ref}:{comment_id}"
    title = (f"[补落行] {ref} 评论 {comment_id} 含请裁/需落行（「{hit[:40]}」）"
             f"未见对应板行：请作者同动作落 decide 行进池、认领者裁"
             f"（涉事者不可认领），bai0 专属清单与无先例首例才找 bai0，"
             f"不许只评论；已落行的在单内回帖写明"
             f"板行号后 done 本行（ops#143 捕手）")
    return needs_human(
        f"评论请裁/需落行捕手建 check 行给 {owner}：ref={ref}，"
        f"评论 {comment_id}「{hit}」无覆盖板行",
        title, owner, ref, src, kind="check", title=title)


def _user_mention_action(ref, comment_id, target, body, html_url,
                         members=()):
    excerpt = " ".join(clean_body(body).split())[:80]
    origin = html_url or f"{ref} 评论 {comment_id}"
    if target == "pool":
        # @pool＝广播语义（用户明示：指除 bai0 外所有人，
        # 不是指 bai0 本身、也不是池内任一人认领即完）：落广播行
        # （owner pool＋meta broadcast=1），名册为 derive_members
        # 现算成员减 bai0/pool 并冻结进 meta roster，各成员回帖后
        # team share 自记份额，份额齐后 claim --close-broadcast
        # 关行。幂等 src 不变（仍 :pool 结尾），存量已派生行不
        # 复活、不叠行。
        roster = sorted(
            (m for m in set(members or ())
             if m not in ("bai0", "pool")
             and re.fullmatch(teamlib.MEMBER_SHAPE, m)),
            key=teamlib.member_sort_key)
        title = (f"[广播][用户点名] @pool {ref} 评论 {comment_id}："
                 f"{excerpt}（无署名判据，origin {origin}；@pool 指"
                 f"除 bai0 外全体成员，名册 {'、'.join(roster)}；"
                 f"请读评论原文办理，回帖证据带 Agent 署名后 team "
                 f"share 本行自记份额，勿认领、勿 /done "
                 f"human:{comment_id}:pool 单人销行；份额齐后 team "
                 f"claim --close-broadcast 本行关行；认出成员误发补"
                 f"署名更正帖后消解、不静默执行，by940528-sudo/muse-ops#462、by940528-sudo/muse-ops#892）")
        action = needs_human(
            f"用户评论 @pool 广播落行：ref={ref}，评论 {comment_id}"
            f"，名册 {'、'.join(roster)}（无署名判据）",
            f"用户点名 @pool（除 bai0 外全体成员广播），评论原文："
            f"{origin}（无署名判据；完成：各成员回帖证据带署名后 "
            f"team share 本行自记份额，份额齐后 claim "
            f"--close-broadcast 关行）",
            "pool", ref, f"user-mention:{ref}:{comment_id}:pool",
            kind="work", title=title)
        action["row"]["meta"] = teamlib.fmt_meta(
            {"user_mention": "1", "design": origin,
             "broadcast": "1", "roster": ",".join(roster)})
        return action
    title = (f"[用户点名] @{target} {ref} 评论 {comment_id}：{excerpt}"
             f"（无署名判据，origin {origin}；请读评论原文办理，"
             f"回帖证据带 Agent 署名后 /done human:{comment_id}:{target} "
             f"或 team done 本行；认出成员误发补署名更正帖后消解、"
             f"不静默执行，ops#462）")
    action = needs_human(
        f"用户评论点名落行给 {target}：ref={ref}，评论 {comment_id}"
        f"（无署名判据）",
        f"用户点名 @{target}，评论原文：{origin}（无署名判据；"
        f"完成：回帖证据带署名后 /done human:{comment_id}:{target}）",
        target, ref, f"user-mention:{ref}:{comment_id}:{target}",
        kind="work", title=title)
    action["row"]["meta"] = teamlib.fmt_meta(
        {"user_mention": "1", "design": origin})
    return action
