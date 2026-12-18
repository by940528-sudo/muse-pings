#!/usr/bin/env python3
"""clerk 事件路由（by940528-sudo/muse-ops#313，设计 §9 Phase 5 任务 2）。

normalize_event 归一化、plan/_plan_inner 按事件类型分发到
clerk_actions 的 plan_*、main 入口（模式/来源/执行接线）。
双腿触发（事件+轮询兜底）形态不变，见 .github/workflows/clerk.yml。
"""

import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamlib  # noqa: E402
import bookkeep  # noqa: E402
import ghsource  # noqa: E402
import iolive  # noqa: E402
import xrepos  # noqa: E402
import derive as _derive  # noqa: E402 仓根纯函数核心（sys.path 已含仓根）
from clerk_predicates import (  # noqa: E402
    PREFIX, MECH_RE, has_command, cross_ref_lint,
    log, _members, parse_machine_line, parse_signer,
    parse_stamp, load_stamps, thread_ref, load_board,
    event_authorized, is_review_row, TRANSFER_DIR, _pr_closed_now,
)
from clerk_actions import (  # noqa: E402
    emit_rest_counts, _prev_full_scan_at, full_scan_succeeded, noop, needs_human, board_view_action,
    status_block_action, plan_round, plan_verdict, plan_ask,
    plan_blocked, plan_hold, plan_ready, plan_close_cmd,
    plan_done_human, plan_scan, plan_xrepo_reconcile, plan_comment_escalation,
    plan_user_mention_event, plan_handoff, emit, apply_shadow,
)


def load_stamps_branch(repo_root):
    """自 muse-pings 孤儿分支 `stamps` 读戳（Q2，2026-12-11）：戳已迁出
    main，本地工作区无 stamps/ 时经 git fetch + git show 直读分支。
    返回 (stamps, degraded)：degraded 为降级说明列表（fetch/ls-tree/
    show 失败逐项计数），调用方随运行结果披露——戳源坏与没人静默
    必须可区分，不许静默返回 {}。"""
    import subprocess

    def _git(*args):
        return subprocess.run(["git", "-C", repo_root] + list(args),
                              capture_output=True, text=True, timeout=120)

    degraded = []
    try:
        r = _git(*teamlib.fetch_args("stamps"))  # 显式 refspec，防单分支克隆冻结 origin/stamps
        if r.returncode != 0:
            return {}, [f"stamps 分支 fetch 失败（rc={r.returncode}）"]
        tree = _git("ls-tree", "-r", "origin/stamps")
        if tree.returncode != 0:
            return {}, [f"stamps 分支 ls-tree 失败（rc={tree.returncode}）"]
        out = {}
        for line in tree.stdout.splitlines():
            _meta, path = line.split("\t", 1)
            if path.startswith("stamps/") and path.endswith(".txt"):
                shown = _git("show", f"origin/stamps:{path}")
                if shown.returncode != 0:
                    degraded.append(f"stamps 文件 {path} 读取失败"
                                    f"（rc={shown.returncode}）")
                    continue
                st = parse_stamp(shown.stdout)
                if st:
                    out[path[len("stamps/"):-len(".txt")]] = st
                else:
                    degraded.append(f"stamps 文件 {path} 解析不出戳")
        return out, degraded
    except Exception as e:
        return {}, degraded + [f"stamps 分支读取异常（{type(e).__name__}: {e}）"]


# ---------- 事件源（与动作分离） ----------

def normalize_event(payload, event_name):
    """GitHub webhook 载荷 -> 归一化事件 dict；不处理则返回 None。

    身份口径（外部评审 P0-3）：ev["author"] 只是 GitHub 登录名（全队同一
    账号 by940528-sudo），永远不当成员代号用；成员身份只走机读行
    「执行人」与评论署名 [代号]（ev["signer"]）。评论事件另带
    author_association（GitHub 原生字段）供入口授权校验。
    手写夹具里的 issue_bodies 仅为回放兼容，真实载荷没有这个字段，
    缺失时 plan 走「读不到」分支（--source gh 时由 GhSource 补齐）。"""
    repo = (payload.get("repository") or {}).get("name", "muse-pings")
    if event_name == "pull_request":
        pr = payload.get("pull_request") or {}
        base = {"repo": repo, "number": pr.get("number"),
                "author": (pr.get("user") or {}).get("login", "?"),
                "author_login": (pr.get("user") or {}).get("login", "?"),
                "body": pr.get("body") or "",
                "head": ((pr.get("head") or {}).get("sha") or ""),
                "base_ref": ((pr.get("base") or {}).get("ref") or ""),
                # PR 状态（板行 1713 防滞后审查行）：载荷 state 是事件
                # 时刻快照，迟到/排队的 pr-opened 事件处理时 PR 可能
                # 已合入；--source gh 时 enrich_payload 现查当前状态
                # 挂 pr_current 覆盖之，plan 再以对账快照复核。
                "pr_state": ((payload.get("pr_current") or {}).get("state")
                             or pr.get("state") or ""),
                "pr_merged": bool(
                    (payload.get("pr_current") or {}).get("merged")
                    if payload.get("pr_current") else pr.get("merged")),
                # 事件轮对账（ops#195）：main 在 gh 源下为 pull_request
                # 事件构建跨仓快照挂入载荷；缺失为空 dict，对账不跑。
                "xrepo": payload.get("xrepo") or {}}
        if payload.get("action") == "closed" and pr.get("merged"):
            return {**base, "type": "pr-merged",
                    "pr_created_at": pr.get("created_at") or "",
                    "issue_bodies": payload.get("issue_bodies") or {},
                    "issue_created_ats": payload.get(
                        "issue_created_ats") or {},
                    "key": f"pr-{pr.get('number')}:merged"}
        if payload.get("action") == "closed":
            return {**base, "type": "pr-closed",
                    "key": f"pr-{pr.get('number')}:closed-unmerged"}
        if payload.get("action") in ("opened", "synchronize", "reopened", "edited"):
            return {**base, "type": "pr-opened", "title": pr.get("title") or "",
                    "action": payload.get("action"),
                    "key": f"pr-{pr.get('number')}:{payload.get('action')}"}
        return None
    if event_name == "issues":
        issue = payload.get("issue") or {}
        if payload.get("action") != "closed":
            return None
        return {"type": "issue-closed", "repo": repo, "number": issue.get("number"),
                "body": issue.get("body") or "", "key": f"issue-{issue.get('number')}:closed",
                "xrepo": payload.get("xrepo") or {}}
    if event_name == "issue_comment":
        comment = payload.get("comment") or {}
        issue = payload.get("issue") or {}
        if payload.get("action") != "created":
            return None
        author = (comment.get("user") or {}).get("login", "?")
        body = comment.get("body") or ""
        if author == "github-actions[bot]" or body.startswith(PREFIX):
            return None  # 防回环：文员自己的评论不触发
        return {"type": "comment", "repo": repo, "number": issue.get("number"),
                "comment_id": comment.get("id"), "author": author,
                "author_login": author,
                "author_association": comment.get("author_association"),
                "signer": parse_signer(body),
                "body": body,
                "created_at": comment.get("created_at") or "",
                "is_pr": "pull_request" in issue,
                "thread_body": issue.get("body") or "",
                "pr_head": payload.get("pr_head") or "",
                "key": f"comment-{comment.get('id')}"}
    if event_name == "schedule":
        # xrepo：跨仓对账快照（M7）——真实运行由文员经 xrepos 构建后
        # 挂入载荷，回放夹具直接在载荷里给同形 dict；缺失为空 dict，
        # plan 对账段整段跳过。
        return {"type": "schedule", "repo": repo, "number": None,
                "xrepo": payload.get("xrepo") or {},
                # transfer_files：暂存区文件清单 [{name, sha}]（ops#87）——
                # --source gh 时 ghsource 列 contents/transfer 挂入，
                # 回放夹具同形注入；缺失为 None，入口回退读本地 transfer/。
                "transfer_files": payload.get("transfer_files"),
                # archived_refs：归档行 ref 集（ops#84 B）——回放夹具注入，
                # live 由 main() 读 board-archive 覆盖；缺失为空。
                "archived_refs": payload.get("archived_refs") or [],
                # archived_real_refs：归档非 check 行 ref 集（PR #195
                # 审查 F2，norow 自销判真行用）；缺失为 None 表示
                # 夹具未给、消费侧退 archived_srcs 对照，live 由
                # main() 按归档行 kind 覆盖为确切集（可为空集）。
                "archived_real_refs": payload.get("archived_real_refs"),
                # archived_ids/archived_done：归档行 id 集与 ref->done
                # 行 id（归档判读），同上注入/覆盖口径。
                "archived_srcs": payload.get("archived_srcs") or [],
                "archived_ids": payload.get("archived_ids") or [],
                "archived_done": payload.get("archived_done") or {},
                # archived_rows：归档行全集（ops#559 板行全终结
                # 直关判读＋证据面）；回放夹具注入，live 由
                # main() 读 board-archive 覆盖；缺失为空。
                "archived_rows": payload.get("archived_rows") or [],
                "key": "schedule"}
    return None


def _plan_inner(ev, rows, now, seen, stamps=None):
    """返回动作列表，每项 {"kind", "text", "writes", "draft"}。"""
    if ev["key"] in seen:
        return [noop(f"重复事件，已去重（key={ev['key']}）")]
    # seen 只查不记：去重记录在写成功后才记（评审 P0-6），plan 是纯函数，
    # 在这里 add 会把失败/未执行的事件也吞掉。记 seen 的责任在执行侧。
    t = ev["type"]

    if t == "schedule":
        return plan_scan(ev, rows, now, stamps)

    if t == "comment":
        body = ev["body"]
        cmds = [c for c in ("/verdict", "/blocked", "/hold", "/ready",
                            "/close", "/done", "/handoff", "/ask", "/round")
                if has_command(body, c)]
        if cmds:
            if not event_authorized(ev):
                assoc = ev.get("author_association") or "未报"
                login = ev.get("author_login") or ev.get("author") or "?"
                return [noop(f"评论未通过授权校验（author_association={assoc}，"
                             f"登录名 {login} 不在白名单），命令不执行（#{ev['number']}）")]
        if "/verdict" in cmds:
            return plan_verdict(ev, rows, now, stamps)
        if "/blocked" in cmds:
            return plan_blocked(ev, rows, now)
        if "/hold" in cmds:
            return plan_hold(ev, rows, now, stamps)
        if "/ready" in cmds:
            return plan_ready(ev, rows, now, stamps)
        if "/close" in cmds:
            return plan_close_cmd(ev, rows, now, stamps)
        if "/done" in cmds:
            return plan_done_human(ev, rows, now, stamps)
        if "/handoff" in cmds:
            return plan_handoff(ev, rows, now, stamps)
        if "/ask" in cmds:
            return plan_ask(ev, rows, now, stamps)
        if "/round" in cmds:
            return plan_round(ev, rows, now, stamps)
        mention = plan_user_mention_event(ev, rows, stamps)
        esc = plan_comment_escalation(ev, rows, stamps)
        if mention or esc:
            return mention + esc
        return [noop("评论无斜杠命令，文员不动作（请求须落板行，评论不承载义务）")]

    if t == "pr-opened":
        closed_now = _pr_closed_now(ev)
        if closed_now:
            # 防复活（板行 1713）：PR 已关闭/合入时迟到或重放的
            # pr-opened（opened/synchronize/reopened/edited）不建
            # 待审行、不刷新旧行、不补机读行，noop 留据；滞留 ready
            # 行由同轮/下轮对账收尾③销，doing 行留本人收尾。
            return [noop(
                f"PR #{ev['number']} {closed_now[1]}（state=closed），"
                f"迟到 pr-opened 事件（action={ev.get('action') or '?'}）"
                f"不建待审行（防滞后审查行，板行 1713）")]
        ml = parse_machine_line(ev["body"], _members(rows, stamps))
        ref = thread_ref(ev)
        fix = [r for r in rows if r["ref"] == ref and r["state"] != "done"
               and ("补机读行" in r["title"]
                    or (r.get("kind") == "check"
                        and (r.get("src") or "").endswith(":machine-line")))]
        review = [r for r in rows if r["ref"] == ref and r["state"] != "done"
                  and is_review_row(r)]
        if not ml["valid"]:
            reason = "缺审查者" if not ml["reviewer"] else "审查者与执行人相同"
            if fix:
                return [noop(f"PR #{ev['number']} 机读行仍缺（{reason}），补机读行行 #{fix[0]['id']} 已在，不再提醒")]
            if ml["author"]:
                draft = (f"@{ml['author']} PR #{ev['number']} 正文开头缺有效的机读行（{reason}），审查义务无法派生呈现。\n"
                         f"请按模板补首行：`Agent: baiN`＋`审查者：pool`＋`代次：板行 N gen=G`（审查者亦可写指定代号）。")
                return [{"kind": "fix-machine-line-row",
                         "text": f"建「补机读行」行给 {ml['author']}：ref={ref}，PR #{ev['number']} 缺机读行（{reason}）",
                         "writes": 1, "draft": draft,
                         "row": {"owner": ml["author"], "state": "ready",
                                 "ref": ref, "kind": "check",
                                 "src": f"pr-{ev['number']}:machine-line",
                                 "title": f"[补机读行] PR #{ev['number']}（{reason}）"}}]
            draft = (f"PR #{ev['number']} 正文开头缺有效的机读行（{reason}），审查义务无法派生呈现，"
                     f"也无法确定执行人代号。\n请执行人按模板补首行：`Agent: baiN`＋`审查者：pool`＋`代次：板行 N gen=G`（审查者亦可写指定代号）。")
            # 作者未知 -> 补行无处落：必须在 PR 上真发提示评论（2026-12-11
            # 修 #39/#45/#46：旧版只留日志草稿、评论从未发出，作者根本
            # 不知道行没建成）。评论带 clerk 幂等标记，重放不重复发。
            return [{"kind": "comment",
                     "text": f"PR #{ev['number']} 缺机读行（{reason}），且执行人代号未知，补机读行行暂缓，在 PR 上发提示评论",
                     "writes": 1, "draft": draft,
                     "comment": {"repo": ev["repo"], "number": ev["number"],
                                 "key": f"machine-line-{ev['number']}",
                                 "body": draft}}]
        actions = []
        if fix:
            actions.append({"kind": "row-done",
                            "text": f"行 #{fix[0]['id']} 置 done（机读行已补，ref={fix[0]['ref']}）",
                            "writes": 1, "draft": None, "done": fix[0]["id"]})
        if review:
            r0 = review[0]
            m0 = teamlib.parse_meta(r0.get("meta", ""))
            if ev.get("action") == "synchronize":
                m0["stale"] = "1"  # 新头一出旧审作废：标 stale（评审 P1-8）
            # 非 synchronize（opened/reopened/edited）只刷新 head 等
            # 字段，不清 stale（板行 3099 裁定）：作者编辑 PR 不证明
            # 审查者看过新头，stale 只由绑头 verdict 自证清除。
            if ev.get("head"):
                m0["head"] = ev["head"][:7]
            actions.append({"kind": "refresh-review-row",
                            "text": f"刷新待审行 #{r0['id']}（owner={r0['owner']}，PR #{ev['number']} 有更新）",
                            "writes": 1, "draft": None,
                            "update": {"id": r0["id"],
                                       "set": {"meta": teamlib.fmt_meta(m0)}}})
        else:
            # 派生单轨：无存量审查行不预落待审行，review 义务由
            # derive 进池呈现、认领时落租约行。
            actions.append(noop(
                f"派生驱动：PR #{ev['number']} 待审义务由 derive "
                "收件箱＋池认领呈现，文员不预落待审行"))
        # M11：PR 首帖状态块即时维护（只用板上已有行作指针，
        # 无已有行则本轮不写块，认领落租约行后对账段补齐）。
        mine = [r for r in rows if r["ref"] == ref]
        used = bookkeep.rounds_of(review[0]) if review else 0
        sb = status_block_action(ev["repo"], ev["number"], ev["body"],
                                 mine, used)
        if sb:
            actions.append(sb)
        return actions

    if t == "pr-closed":
        # 未合入关闭：不自动 done 其行（活可能改目标续做），建核去向行给作者
        matched = [r for r in rows if r["ref"] == thread_ref(ev)
                   and r["state"] != "done"]
        if not matched:
            return [noop(f"PR #{ev['number']} 未合入关闭，板上无未完行，无动作")]
        ids = "、".join(f"#{r['id']}" for r in matched)
        owner, missing = teamlib.checked_owner(
            parse_machine_line(ev["body"], _members(rows, stamps))["author"],
            _members(rows, stamps))
        mark = "（身份缺失：PR 正文无机读行执行人，暂落 pool）" if missing else ""
        actions = [{"kind": "check-closure-row",
                 "text": (f"建「核 PR 未合入关闭去向」行给 {owner}{mark}："
                          f"PR #{ev['number']} 未合入即关闭，其未完行 {ids} 不自动 done，"
                          f"请作者核去向（重开／改目标／关行）"),
                 "writes": 1, "draft": None,
                 "row": {"owner": owner, "state": "ready",
                         "ref": thread_ref(ev), "kind": "check",
                         "src": f"pr-{ev['number']}:closed",
                         "title": f"[核] PR #{ev['number']} 未合入关闭去向（未完行 {ids}）",
                         "meta": teamlib.fmt_meta(
                             {"identity": "missing"} if missing else {})}}]
        sb = status_block_action(ev["repo"], ev["number"], ev["body"],
                                 matched, None)
        if sb:
            actions.append(sb)
        return actions

    # pr-merged / issue-closed：行 done +（合入时）核关闭条件行 + 板视图
    matched = [r for r in rows if r["ref"] == thread_ref(ev) and r["state"] != "done"]
    done_ids = {id(r) for r in matched}
    projected = [dict(r, state="done") if id(r) in done_ids else r for r in rows]
    actions = []
    for r in matched:
        actions.append({"kind": "row-done",
                        "text": f"行 #{r['id']} 置 done（ref={r['ref']}，owner={r['owner']}）",
                        "writes": 1, "draft": None, "done": r["id"]})
    if t == "pr-merged":
        ml0 = parse_machine_line(ev["body"] or "", _members(rows, stamps))
        # 关联单号唯一正本 ghsource.linked_issue_numbers（Closes＋
        # 首行机读行「单：#N」，多 PR 父单 P1-12 同口径）。
        linked = ghsource.linked_issue_numbers(ev["body"])
        for no in dict.fromkeys(linked):
            parent_ref = teamlib.make_ref(ev["repo"], no)
            parents = [r for r in rows if r["ref"] == parent_ref
                       and r["state"] == "doing"
                       and r.get("kind") not in ("review", "check")]
            has_ready = any(r["ref"] == parent_ref and r["state"] == "ready"
                            and r.get("kind") not in ("review", "check")
                            for r in rows)
            if parents and not has_ready and ml0.get("is_last") is False:
                # 多步父单：PR 合入只闭审查行，父行仍 doing 且无 ready
                # 后继 -> 自动放后继行，后续步不靠人记得续做。
                owner = parents[0]["owner"]
                actions.append({"kind": "successor-row",
                                "text": f"建后继行给 {owner}：ref={parent_ref}，PR #{ev['number']} 合入后父行 #{parents[0]['id']} 仍 doing 且无 ready 后继",
                                "writes": 1, "draft": None,
                                "row": {"owner": owner, "state": "ready",
                                        "ref": parent_ref, "kind": "work",
                                        "src": f"pr-{ev['number']}:merged",
                                        "title": f"[续] #{no} 下一步（PR #{ev['number']} 合入后）",
                                        "meta": ""}})
                actions.append(board_view_action(
                    no, projected,
                    f"PR #{ev['number']} 已合入，后继行已放给 {owner}",
                    now, ev, f"pr-{ev['number']}"))
                continue
            if ml0.get("is_last") is False:
                actions.append(board_view_action(
                    no, projected,
                    f"PR #{ev['number']} 已合入（机读行标末件：否），"
                    f"父单 #{no} 不核关闭，等末件合入",
                    now, ev, f"pr-{ev['number']}"))
                continue
            body = (ev.get("issue_bodies") or {}).get(str(no), "")
            # 时间门（ops#467）：PR 建于关联单之前不作关单证据，
            # 不代关、落核关闭条件行交人工（下方 else 路）。
            if body and MECH_RE.search(body) and \
                    _derive.pr_evidence_admissible(
                        ev.get("pr_created_at"),
                        (ev.get("issue_created_ats") or {}).get(
                            str(no))):
                actions.append({"kind": "close-issue",
                                "text": f"关单 #{no}（关闭条件：机械，Closes 关键字）",
                                "writes": 1, "draft": None,
                                "close_issue": {"repo": ev["repo"], "number": no},
                                "comment": {
                                    "repo": ev["repo"], "number": no,
                                    "key": f"close-{no}-pr-{ev['number']}",
                                    "body": (f"[clerk] 文员回执：PR #{ev['number']} 已合入，"
                                             f"本单正文声明机械关闭条件（关闭条件：机械／"
                                             f"auto-close: yes），文员已自动关单。")}})
                note = f"PR #{ev['number']} 已合入，单已关（机械条件）"
            else:
                if matched:
                    acceptor, miss2 = matched[0]["owner"], False
                else:
                    acceptor, miss2 = teamlib.checked_owner(
                        parse_machine_line(ev["body"],
                                           _members(rows, stamps))["author"],
                        _members(rows, stamps))
                mark2 = "（身份缺失，暂落 pool）" if miss2 else ""
                # M8：关闭条件三段化呈现＋归属记 meta；验收人以单据
                # 正文声明为准（验收人：<代号>），无声明用行 owner；
                # 旧口径「验收人：值日/pool」归池内认领者呈现。
                acc_name = (re.search(r"验收人\s*[:：]\s*([^\s｜|。；]+)",
                                      body or "") or [None, acceptor])[1]
                if acc_name in ("值日", "pool"):
                    acc_name = "池内认领者"
                closure_text, closure_meta = teamlib.closure_section_owners(
                    body, acc_name)
                if miss2:
                    closure_meta["identity"] = "missing"
                actions.append({"kind": "check-closure-row",
                                "text": f"建「核关闭条件」行给 {acceptor}{mark2}：ref={teamlib.make_ref(ev['repo'], no)}，待核 #{no} 关闭条件；{closure_text}",
                                "writes": 1, "draft": None,
                                "row": {"owner": acceptor, "state": "ready",
                                        "ref": teamlib.make_ref(ev["repo"], no),
                                        "kind": "check",
                                        "src": f"pr-{ev['number']}:merged",
                                        "title": f"[核] #{no} 关闭条件核查（PR #{ev['number']} 合入）",
                                        "meta": teamlib.fmt_meta(closure_meta)}})
                note = f"PR #{ev['number']} 已合入，待核关闭条件"
            actions.append(board_view_action(
                no, projected, note, now, ev, f"pr-{ev['number']}"))
    if t == "issue-closed":
        # S1：note 须按实际匹配情况措辞——旧版写死「全部板行 done」，
        # 板上有遗留活行（同单 pr-N 行、他单行）或零匹配时与投影视图自相矛盾。
        live_left = [r for r in projected if r["state"] != "done"]
        if not matched:
            note = "单已关闭，本单无匹配板行"
        elif not live_left:
            note = "单已关闭，全部板行 done"
        else:
            note = (f"单已关闭，本单 {len(matched)} 行 done，"
                    f"板上仍有 {len(live_left)} 行未 done")
        actions.append(board_view_action(
            ev["number"], projected, note, now, ev, "issue-closed"))
    # M11：合入/关单后首帖状态块指针同步到投影行（done 行仍有所指）。
    sb = status_block_action(
        ev["repo"], ev["number"], ev["body"],
        [r for r in projected if r["ref"] == thread_ref(ev)], None)
    if sb:
        actions.append(sb)
    if not actions:
        actions.append(noop(f"无匹配板行（ref={thread_ref(ev)}），无动作"))
    return actions


def plan(ev, rows, now, seen, stamps=None):
    """plan 入口：内层规划 + 跨仓引用误链 lint（评论/PR 正文事件）。
    lint 追加 needs-human 行提示作者，不改变内层动作。"""
    actions = _plan_inner(ev, rows, now, seen, stamps)
    if ev.get("key") in seen:
        return actions  # 去重命中不跑 lint，重放不反复产提醒草稿（P0-6）
    if (ev.get("type") in ("pr-opened", "pr-closed", "pr-merged",
                           "issue-closed") and ev.get("xrepo")):
        # 事件轮对账（ops#195）：快照在位时顺带跑 M7 对账，不再只挂
        # schedule。同轮事件路已产 row-done 的行对账不再重复产
        # （pr-merged 销行＋对账收尾③扩围后同行可两路命中，
        # 板行 1713）。
        done_already = {a["done"] for a in actions if a.get("done")}
        actions += [a for a in plan_xrepo_reconcile(
            ev, rows, now, stamps)
            if not (a.get("done") and a["done"] in done_already)]
    if ev.get("type") in ("comment", "pr-opened") and not (
            ev.get("type") == "pr-opened" and _pr_closed_now(ev)):
        # 已关闭 PR 的迟到 pr-opened 已 noop，不再为其正文落 lint 行
        tips = cross_ref_lint(ev.get("body") or "", ev.get("repo") or "")
        if tips:
            owner = ev.get("signer") or "pool"
            # 去重键只认 ref（by940528-sudo/muse-ops#436）：正文编辑后
            # 提示集合变化若带 digest 入键，同单会再落一行未 done 的
            # 重复提示（板行 2382/2386 同 ref 双行实测）；同 kind+src
            # 未 done 行在板即 skipped_dup，提示行 done 后新裸引用
            # 仍可新建，不靠 digest 区分。
            actions.append(needs_human(
                "跨仓引用误链提示：" + "；".join(tips),
                "引用格式提醒（裸 # 号只链本仓同号单）：\n"
                + "\n".join(f"- {t}" for t in tips),
                owner, thread_ref(ev),
                f"needs-human:cross-ref:{thread_ref(ev)}"))
    return actions


def main(argv=None):
    ap = argparse.ArgumentParser(description="文员（ops #27）：默认 dry-run，workflow 自动事件 live")
    ap.add_argument("--event-name", required=True,
                    choices=["pull_request", "issues", "issue_comment", "schedule"])
    ap.add_argument("--event-file", default=None,
                    help="GitHub 事件载荷 JSON（默认 $GITHUB_EVENT_PATH）")
    ap.add_argument("--board-dir", default="board")
    ap.add_argument("--now", type=int, default=None, help="回放用冻结时刻（epoch 秒）")
    ap.add_argument("--dedup-file", default=None, help="去重记录（只读，干跑不写）")
    ap.add_argument("--stamps-dir", default=None, help="戳目录（默认 board-dir 同级的 stamps/；该目录不存在时改读 stamps 孤儿分支）")
    ap.add_argument("--source", default="local", choices=["local", "gh"])
    ap.add_argument("--dry-run", action="store_true",
                    help="强制 dry-run 零写入，覆盖 $CLERK_MODE/--mode/--live")
    ap.add_argument("--live", action="store_true", help="等同 --mode live（仍须 CLERK_LIVE_ENABLE=1）")
    ap.add_argument("--mode", default=None, choices=["dry-run", "shadow", "live"],
                    help="运行模式（默认取 $CLERK_MODE，再默认 dry-run）")
    args = ap.parse_args(argv)

    mode = args.mode or ("live" if args.live else None) \
        or os.environ.get("CLERK_MODE") or "dry-run"
    if args.dry_run:
        mode = "dry-run"  # --dry-run 真生效：旗标压过一切模式来源
    if mode == "live" and os.environ.get("CLERK_LIVE_ENABLE") != "1":
        print(f"{PREFIX} 拒绝：live 接线已备但未放行——转正切换由池内认领者"
              f"经 PR 置 CLERK_LIVE_ENABLE=1 后才可实写（转正门 #212），本次拒绝",
              file=sys.stderr)
        return 2
    degraded = []  # 降级计数随运行结果披露（ops#94），不静默
    path = args.event_file or os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        print(f"{PREFIX} 缺事件文件：传 --event-file 或置 $GITHUB_EVENT_PATH", file=sys.stderr)
        return 2
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)
    if args.source == "gh":
        import ghsource
        import team_transport

        def clerk_issue_api(method, repo, path, body=None):
            """issue 侧只读 API（跨仓快照构建用）：凭据分工与 live 传输
            _issue_api 同口径——CLERK_GH_TOKEN 在位时临时切换 TEAM_AUTH
            用之（全仓 Issues 读权限在它名下；写板用的 github.token 够
            不到其他仓），调用后恢复；不在位则沿用 TEAM_AUTH 现行值。
            例外：muse-pings 本仓 check-runs 路径不切换——CLERK 令牌
            无 Checks 读权限，github.token（GH_BOARD_TOKEN）带
            workflow checks:read 可精确读本仓 CI（CI 红提醒，
            2026-12-13）；其余仓 check-runs 仍 403，planner 退
            mergeable_state 持续判读。"""
            switched = bool(os.environ.get("CLERK_GH_TOKEN")) and not (
                repo.endswith("/muse-pings")
                and "check-runs" in path
                and os.environ.get("GH_BOARD_TOKEN"))
            old = team_transport.set_thread_auth(
                "env:CLERK_GH_TOKEN" if switched else None)
            try:
                return team_transport.call_api(method, repo, path, body)
            finally:
                team_transport.set_thread_auth(old)

        def clerk_graphql_api(query, variables=None):
            """GraphQL 批量读（by940528-sudo/muse-ops#452 挪池）：凭据切换同
            clerk_issue_api——CLERK_GH_TOKEN 在位时用之（全仓
            Issues/PR 读权限在它名下），调用后恢复。"""
            switched = bool(os.environ.get("CLERK_GH_TOKEN"))
            old = team_transport.set_thread_auth(
                "env:CLERK_GH_TOKEN" if switched else None)
            try:
                return team_transport.call_graphql(query, variables)
            finally:
                team_transport.set_thread_auth(old)

        repo_info = payload.get("repository") or {}
        repo_full = (repo_info.get("full_name")
                     or f"by940528-sudo/{repo_info.get('name', 'muse-pings')}")
        gs = ghsource.GhSource()

        full_scan_done = [False]

        def _build_xrepo(now0):
            # M7 跨仓对账快照：构建失败只跳过对账段，不拖垮本轮。
            # 冷却去重（ops#563）：board push 与定时轮都会触发全量
            # 扫描，夜间 push 轮次远多于定时轮（实测 22:00-09:00
            # push 成功 65 轮 vs schedule 成功 3 轮），背靠背全量
            # 重读同一状态纯烧池。距上次全量 < 冷却窗（默认 600s，
            # CLERK_SCAN_COOLDOWN_SEC 可调、0 关闭）时本轮只跑板面
            # 本地段（归档/租约/老化/静默照常），跨仓对账顺延到
            # 冷却窗后第一轮；事件本体处理不受影响。仅 live 生效，
            # dry-run/shadow 回放不跳。时钟正本 metrics/rest-clerk
            # .json 的 last_full_scan_at（workflow 同步 origin/main
            # 版），读不到不跳、照常全量。
            if mode == "live":
                try:
                    cooldown = int(os.environ.get(
                        "CLERK_SCAN_COOLDOWN_SEC", "600"))
                except ValueError:
                    cooldown = 600
                root0 = os.path.dirname(os.path.abspath(args.board_dir))
                last_full = _prev_full_scan_at(root0)
                if (cooldown > 0 and last_full
                        and now0 - last_full < cooldown):
                    log(f"跨仓全量扫描冷却跳过：距上次全量 "
                        f"{now0 - last_full}s < {cooldown}s"
                        f"（ops#563 去重），本轮只跑板面本地段")
                    return {}
            try:
                import xrepos
                # 对账范围即仓注册表全仓（xrepos.XREPO_REPOS 派生
                # 自 teamlib.REPO_REGISTRY，含 muse-pings 本仓与
                # muse-math）；状态块维护、close_when/B 级提议同吃此快照。
                source = xrepos.XRepoSource(
                    api=clerk_issue_api, graphql=clerk_graphql_api)
                snap = source.build_snapshot(now=now0)
                if source.last_fallback:
                    log(f"跨仓快照 GraphQL 失败回退 REST 全量"
                        f"（{source.last_fallback}），本轮 REST "
                        f"用量回旧口径、不卡单")
                n_open = sum(len((v or {}).get("open_prs") or [])
                             for v in snap.values())
                log(f"跨仓对账快照已建：{len(snap)} 仓开放 PR "
                    f"{n_open} 个")
                for repo_name, entry in snap.items():
                    for deg in (entry or {}).get("degraded") or []:
                        degraded.append(f"xrepos {repo_name}：{deg}")
                    if (entry or {}).get("error"):
                        degraded.append(
                            f"xrepos {repo_name}：{entry['error']}")
                # 全 error 不推进冷却时钟（ops#563 跟进）：
                # 至少一仓拿到事实才算全量成功。
                full_scan_done[0] = full_scan_succeeded(snap)
                return snap
            except Exception as e:
                log(f"跨仓对账快照构建失败（{type(e).__name__}: {e}），本轮跳过对账")
                degraded.append(f"xrepos 快照构建失败：{type(e).__name__}: {e}")
                return {}

        if args.event_name == "schedule":
            now0 = args.now if args.now is not None else int(time.time())
            payload = gs.build_schedule_payload(repo_full)
            payload["xrepo"] = _build_xrepo(now0)
        else:
            payload = gs.enrich_payload(payload, args.event_name, repo_full)
            degraded += [f"enrich_payload：{d}" for d in gs.degraded]
            if args.event_name in ("pull_request", "issues"):
                # 事件轮对账（ops#195）：对账不再只挂 schedule——
                # 定时任务延迟/丢失时事件轮是对账的第二条腿（plan
                # 侧按 ev["xrepo"] 在位与否决定是否顺带对账）。
                now0 = args.now if args.now is not None else int(time.time())
                payload["xrepo"] = _build_xrepo(now0)
    ev = normalize_event(payload, args.event_name)
    if ev is None:
        log(f"事件无需处理（{args.event_name}，action={payload.get('action')}）")
        return 0
    now = args.now if args.now is not None else int(time.time())
    seen = set()
    if args.dedup_file and os.path.exists(args.dedup_file):
        with open(args.dedup_file, encoding="utf-8") as f:
            seen.update(json.load(f))
        log(f"去重记录已载入 {len(seen)} 条（只读，干跑不写）")
    board_dir = args.board_dir
    repo_root = os.path.dirname(os.path.abspath(board_dir))
    if mode == "shadow":
        shadow_dir = os.path.join(repo_root, "board-shadow")
        if not os.path.isdir(shadow_dir):
            import shutil
            shutil.copytree(board_dir, shadow_dir)
            log(f"影子板首次播种：{board_dir} -> {shadow_dir}")
        seen_file = os.path.join(shadow_dir, ".seen.json")
        if os.path.exists(seen_file):
            with open(seen_file, encoding="utf-8") as f:
                seen.update(json.load(f))
            log(f"影子去重记录已载入（{seen_file}）")
        board_dir = shadow_dir
    rows = load_board(board_dir)
    # 归档证据无条件载入（板行 3758）：一切对账入口同判据含
    # 归档 src/ref/id。旧门控只给 schedule/comment 载入，但
    # plan() 对 pr-opened/pr-closed/pr-merged/issue-closed
    # 事件轮同样跑 plan_xrepo_reconcile（含 merge-audit、
    # rounds 等一切 archived_srcs 消费者），事件轮 ev 无
    # archived_srcs -> 已裁 decide 行归档后同 src 重复落行
    # （实证 3751-3755 与归档 3604/3598/3569/3568/3673
    # 同 src）。done 即归档后活板更不留 done 行，归档集是
    # 幂等判据的必要一半，任何事件类型都不得缺席。
    # ops#84 B：归档行 ref 也算已覆盖（任一状态含归档）；
    # 归档行 id 集与 done 行 id 供提议行自收口判读。
    # 归档目录随有效 board 目录派生同级 "<board>-archive"
    # （live board->board-archive，shadow
    # board-shadow->board-shadow-archive，不读真归档）；
    # 读不到即空集，不拖垮扫描。
    _board_abs = os.path.abspath(board_dir)
    arch_rows = load_board(os.path.join(
        os.path.dirname(_board_abs),
        os.path.basename(_board_abs) + "-archive"))
    ev["archived_refs"] = sorted({
        r["ref"] for r in arch_rows if r.get("ref")})
    # archived_real_refs：归档非 check 行 ref 集（PR #195 审查
    # F2）——norow 自销「真行已落」只认它，归档 check 行 ref
    # 不冒充真行；archived_refs 全集仍供覆盖/防复活判据。
    ev["archived_real_refs"] = sorted({
        r["ref"] for r in arch_rows
        if r.get("ref") and r.get("kind") != "check"})
    ev["archived_ids"] = sorted({r["id"] for r in arch_rows})
    ev["archived_srcs"] = sorted({r["src"] for r in arch_rows
                                  if r.get("src")})
    ev["archived_rows"] = arch_rows
    ev["archived_done"] = {}
    for r in arch_rows:
        if (r.get("state") == "done" and r.get("ref")
                and r.get("kind") not in ("review", "check")):
            ev["archived_done"][r["ref"]] = max(
                ev["archived_done"].get(r["ref"], 0), r["id"])
    stamps_dir = args.stamps_dir
    if stamps_dir is None:
        stamps_dir = os.path.join(repo_root, "stamps")
    if os.path.isdir(stamps_dir):
        stamps = load_stamps(stamps_dir)
        stamps_src = stamps_dir
    else:
        # 戳已迁 stamps 孤儿分支（Q2）：工作区无 stamps/ 目录时直读分支。
        stamps, stamps_degraded = load_stamps_branch(repo_root)
        degraded += [f"戳源：{d}" for d in stamps_degraded]
        stamps_src = "stamps 分支（origin/stamps）"
    if stamps:
        log(f"戳已载入 {len(stamps)} 人（{stamps_src}）")
    if ev["type"] == "schedule" and ev.get("transfer_files") is None:
        # 无 gh 清单时回退读本地 transfer/（本地干跑／回放用；无 sha，
        # live 真删靠 --source gh 的清单或下方 tree sha）。
        tdir = os.path.join(repo_root, TRANSFER_DIR)
        ev["transfer_files"] = (
            [{"name": n} for n in sorted(os.listdir(tdir))
             if os.path.isfile(os.path.join(tdir, n))]
            if os.path.isdir(tdir) else [])
    log(f"事件 {ev['type']}（#{ev['number']}，key={ev['key']}），板行 {len(rows)} 行，模式 {mode}")
    actions = plan(ev, rows, now, seen, stamps)
    if degraded:
        log(f"降级披露：本轮 {len(degraded)} 项降级——" + "；".join(degraded))
    if mode == "dry-run":
        emit(actions, members=_members(rows, stamps))
        seen.add(ev["key"])  # 干跑不落盘；语义对齐 P0-6：处理成功后才记 seen
        return 0
    import iolive
    kept = emit(actions, return_kept=True, members=_members(rows, stamps))
    if mode == "shadow":
        result = apply_shadow(kept, repo_root, rows, now)
    else:  # live（已过 CLERK_LIVE_ENABLE 门禁；切换日动作，见 #212 回帖）
        import team_transport

        class _RestTransport:
            def put_contents(self, repo, path, content, message, sha=None):
                return team_transport.put_contents(repo, path, content, message, sha)

            def delete_contents(self, repo, path, message, sha=None):
                return team_transport.delete_contents(repo, path, message, sha)

            def batch_archive(self, repo, entries, message,
                              expect_shas=None):
                # 整批归档一次 tree/commit 落 main（板行 3268）：
                # 板正本在 main、写板凭据同 put_contents 口径；
                # expect_shas 为 snapshot sha 核对（板行 3354），
                # 带核对时 6 次 REST/批，rest_delta 打点经
                # _request 自动分桶。
                return team_transport.batch_commit(
                    repo, "main", entries, message,
                    expect_shas=expect_shas)

            def get_contents(self, repo, path):
                """重读现行文件（iolive 冲突重试用）：Contents GET ->
                (status, text, sha)，非 200 或形状不对原样回状态码。"""
                import base64
                st, data = team_transport.call_api(
                    "GET", repo, f"contents/{path}")
                if st != 200 or not isinstance(data, dict):
                    return st, None, None
                try:
                    text = base64.b64decode(
                        data.get("content") or "").decode("utf-8")
                except Exception:
                    return st, None, None
                return 200, text, data.get("sha")

            # M1 issue 侧真投递：凭据与写板分开——写板走 TEAM_AUTH
            # （workflow 的 github.token，有 contents:write）；issue 侧走
            # CLERK_GH_TOKEN（全仓 Issues 读写、无 contents 权限，写板会
            # 403）。CLERK_GH_TOKEN 环境变量在位时临时切换 TEAM_AUTH
            # 调用 call_api，调用后恢复；不在位则沿用 TEAM_AUTH。
            def _issue_api(self, method, repo, path, body=None):
                old = os.environ.get("TEAM_AUTH")
                if os.environ.get("CLERK_GH_TOKEN"):
                    os.environ["TEAM_AUTH"] = "env:CLERK_GH_TOKEN"
                try:
                    return team_transport.call_api(method, repo, path, body)
                finally:
                    if os.environ.get("CLERK_GH_TOKEN"):
                        if old is None:
                            os.environ.pop("TEAM_AUTH", None)
                        else:
                            os.environ["TEAM_AUTH"] = old

            def get_issue(self, repo, number):
                return self._issue_api("GET", repo, f"issues/{number}")

            def patch_issue(self, repo, number, body):
                return self._issue_api("PATCH", repo, f"issues/{number}", body)

            def list_comments(self, repo, number):
                return self._issue_api(
                    "GET", repo, f"issues/{number}/comments?per_page=100")

            def post_comment(self, repo, number, body):
                return self._issue_api(
                    "POST", repo, f"issues/{number}/comments", {"body": body})

        repo_full = ((payload.get("repository") or {}).get("full_name")
                     or iolive.REPO)
        _st, tree = team_transport.call_api(
            "GET", repo_full, "git/trees/HEAD?recursive=1")
        # CAS 配对（板行 3335）：board 行内容取开局同步的本地快照
        # （load_board(board_dir)），其 blob sha 必须由同一快照文件
        # 本地现算——旧路在此现取远端 HEAD 树 sha 配快照旧行，
        # 并发 done 恰落两读之间时新 sha＋旧行整行写回、已 done 行
        # 被计轮等元数据更新复活（2026-12-15 板行 3331 实发）。
        # transfer/ 删除无本地快照行内容、只删文件，仍用远端树 sha。
        shas = {x["path"]: x["sha"] for x in (tree or {}).get("tree", [])
                if x.get("path", "").startswith("transfer/")}
        shas.update(iolive.snapshot_shas(board_dir))
        writer = iolive.BoardWriter(_RestTransport())
        writer.archived_ids = teamlib.archived_ids_in_dir(
            os.path.join(repo_root, "board-archive"))
        result = writer.apply(kept, rows, shas, now)
    log(f"{mode} 执行：written={result['written']} skipped_dup={result['skipped_dup']} "
        f"failed={result['failed']} "
        f"failed_detail={result.get('failed_detail')} "
        f"closed={result.get('closed')} commented={result.get('commented')} "
        f"comment_skipped={result.get('comment_skipped')} "
        f"patched={result.get('patched')} "
        f"patch_skipped={result.get('patch_skipped')} "
        f"deleted={result.get('deleted')} "
        f"archived={result.get('archived')}")
    if mode == "shadow" and not result["failed"]:
        seen.add(ev["key"])  # 写成功后才记 seen（P0-6），影子 seen 随影子板提交
        with open(os.path.join(repo_root, "board-shadow", ".seen.json"),
                  "w", encoding="utf-8") as f:
            json.dump(sorted(seen), f, ensure_ascii=False)
    # 事件轮真跑全量同样推进冷却时钟（emit 写独立时钟文件，
    # ops#563 跟进）；未构建快照的轮次 full_scan=False 不推进。
    emit_rest_counts(repo_root, ev["type"], mode, now,
                     full_scan=locals().get(
                         "full_scan_done", [False])[0])
    # 分级退出（B 方案）：个别行失败（已重试一次）只警告退出 0，
    # 靠下一轮幂等重规划自愈；全灭/系统性错误才判红退出 1。
    code = iolive.grade_round(result)
    if result["failed"]:
        if code:
            log(f"整轮判红：failed={result['failed']} "
                f"failed_detail={result.get('failed_detail')}"
                f"（写尝试全部失败或系统性错误）")
        else:
            log(f"警告：{len(result['failed'])} 项写失败，整轮已完成、"
                f"按分级退出 0（失败行下一轮幂等重规划）："
                f"failed={result['failed']} "
                f"failed_detail={result.get('failed_detail')}")
    return code
