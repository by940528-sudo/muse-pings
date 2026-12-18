#!/usr/bin/env python3
"""clerk 动作执行（by940528-sudo/muse-ops#313，设计 §9 Phase 5 任务 2）。

plan_* 动作规划（事件+板行快照 -> 计划动作）与 emit/apply_shadow
执行输出。判读只调 clerk_predicates 谓词库，不在此另写解析口径；
事件分发在 clerk_routing。
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamlib  # noqa: E402
import bookkeep  # noqa: E402
import mech  # noqa: E402
import iolive  # noqa: E402
import xrepos  # noqa: E402
import derive as _derive  # noqa: E402 仓根纯函数核心（sys.path 已含仓根）
import worldbuild as _worldbuild  # noqa: E402 合同解析唯一实现
from clerk_predicates import (  # noqa: E402
    PREFIX, MECH_RE, clean_body, find_command,
    has_command, parse_verdict, log, jst,
    B_PROPOSAL_SRC_PREFIX, is_b_proposal_row, is_norow_check_row,
    _members, parse_machine_line,
    parse_signer, fmt_duration, parse_ask, parse_blocked,
    thread_ref, _round_src_key, event_authorized, is_review_row,
    _needs_human_src, _src_already_built, _handoff_srcs, parse_command_signer,
    _cmd_src_key, _cmd_seen, _with_cmd_src, _signer_rows,
    _cmd_rest, _human_done_entries, _epoch, parse_ask_row,
    SCAN_CYCLE_SEC, _is_silence_row, _silence_ask_row, _silence_esc_row,
    SILENCE_REF, _silence_threshold, _branch_pushed_from_xrepo, TRANSFER_DIR,
    TRANSFER_TTL_SEC, TRANSFER_KEEP, parse_transfer_name, SLASH_SCAN_WINDOW_SEC,
    _comment_epoch, BOOKKEEP_PER_RUN, XREPO_REPOS,
    _xrepo_linked, _xrepo_expected_reviewer, _xrepo_verdicts, _xrepo_row_covers,
    _open_rework_rows, _author_rereview_request, _rework_submitted, _rounds_skip_set,
    _pool_review_covers_head, _rounds_carrier, _xrepo_round_cmds,
    _clerk_review_src_pr, _clerk_esc_src_pr, _is_clerk_auto_review_src, OPS_ISSUE_COVERAGE_T0,
    _iso_epoch, COMMENT_ESCALATION_T0,
    ORIGIN_CHECK_T0, ORIGIN_CHECK_GRACE_SEC, origin_missing,
    _escalation_hit, _escalation_covered, USER_MENTION_T0, user_mention_targets,
    _close_facts, _proposal_records, parse_handoff,
)


def full_scan_succeeded(snap):
    """全量扫描是否真拿到至少一仓事实（ops#563 跟进）：六仓
    全 error 时不算成功，冷却时钟不推进、下一轮立即重试，
    不被冷却窗顺延；空快照（冷却跳过/构建失败）同样不算。"""
    return any(entry and not entry.get("error")
               for entry in (snap or {}).values())


def _prev_full_scan_at(repo_root):
    """读冷却时钟：metrics/rest-clerk.json 的 last_full_scan_at
    （无则退 generated_at）与事件轮时钟文件
    metrics/last-full-scan.json 取较新者；都读不到返回 None
    （冷却不成立、照常全量）。"""
    vals = []
    for name, keys in (("rest-clerk.json",
                        ("last_full_scan_at", "generated_at")),
                       ("last-full-scan.json",
                        ("last_full_scan_at",))):
        try:
            with open(os.path.join(repo_root, "metrics", name),
                      encoding="utf-8") as f:
                d = json.load(f)
            for k in keys:
                if d.get(k):
                    vals.append(int(d[k]))
                    break
        except Exception:
            continue
    return max(vals) if vals else None


def emit_rest_counts(repo_root, ev_type, mode, now, full_scan=True):
    """REST 打点计数捎带（by940528-sudo/muse-ops#437 行 A）：计数
    在 team_transport 收口纯本地完成（零新增 REST），本函数只读
    进程内快照。每轮打结构化日志行 REST_COUNTS；schedule live 轮
    另把 metrics/rest-clerk.json 随轮写回仓（Contents API，凭据
    走写板同路 github.token 不占共享池；事件轮不落文件防提交
    刷屏，其计数只进日志、汇总侧记残差，PR 未决点已披露）。
    写回自身的 GET sha＋PUT 两次调用预记进桶（actions-token
    身份），计数不漏报。凭据身份已在桶键前缀区分（clerk-pat
    在共享池、actions-token 不在）。任何失败只记日志，不拖垮
    文员轮次。事件轮（PR/issues）真跑全量时另写独立时钟文件
    metrics/last-full-scan.json 推进冷却时钟（ops#563 跟进）：
    不覆盖 rest-clerk.json 的 schedule 区间账，下一 schedule
    轮据 _prev_full_scan_at 取较新者跳过重复全量；事件轮未跑
    全量（冷却跳过/全 error）不写。"""
    try:
        import team_transport
        snap = team_transport.snapshot_counts()
    except Exception as e:
        log(f"REST 打点快照读取失败（{type(e).__name__}: {e}），本轮不捎带")
        return None
    doc = {"generated_at": now, "source": "clerk", "event": ev_type,
           "mode": mode, "buckets": snap["buckets"],
           "total": snap["total"], "last_used": snap["last_used"],
           "last_remaining": snap["last_remaining"],
           # GraphQL 池单列（by940528-sudo/muse-ops#452 挪池），不进 REST total/分桶
           "graphql_total": snap.get("graphql_total", 0),
           # 增量区间（ops#488 板行 3679）：对账按区间分摊归窗，
           # 同一 generated_at 快照重复读入由对账侧幂等去重。
           "interval_start": snap.get("interval_start"),
           "interval_end": snap.get("interval_end"),
           # 上次全量跨仓扫描时刻（ops#563 冷却去重时钟）：本轮
           # 真跑了全量才推进；冷却跳过轮沿用旧值，防常驻 push
           # 把全量扫描无限顺延。旧文件无此键时读侧退 generated_at。
           "last_full_scan_at": now if full_scan else _prev_full_scan_at(repo_root)}
    write_counts = ev_type == "schedule" and mode == "live"
    write_clock = (mode == "live" and full_scan
                   and ev_type != "schedule")
    if write_counts or write_clock:
        # 预记写回自身调用（每文件 GET sha＋PUT，actions-token 身份）
        for key in ("actions-token|GET contents/{path}@muse-pings",
                    "actions-token|PUT contents/{path}@muse-pings"):
            doc["buckets"][key] = doc["buckets"].get(key, 0) + \
                int(write_counts) + int(write_clock)
        doc["total"] += 2 * (int(write_counts) + int(write_clock))
    if write_counts:
        text = json.dumps(doc, ensure_ascii=False, sort_keys=True) + "\n"
        try:
            path = os.path.join(repo_root, "metrics", "rest-clerk.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as e:
            log(f"REST 打点文件写入失败（{e}），本轮只留日志行")
        try:
            import team_transport
            repo = os.environ.get("GITHUB_REPOSITORY",
                                  "by940528-sudo/muse-pings")
            _st, sha = team_transport.get_sha(repo, "metrics/rest-clerk.json")
            status, _data = team_transport.put_contents(
                repo, "metrics/rest-clerk.json", text,
                "[clerk] rest counts schedule (ops#437)", sha)
            if status not in (200, 201):
                log(f"REST 打点写回仓失败 status={status}，本轮只留日志行")
        except Exception as e:
            log(f"REST 打点写回仓异常（{type(e).__name__}: {e}），"
                "本轮只留日志行")
    if write_clock:
        clock_text = json.dumps(
            {"last_full_scan_at": now}, sort_keys=True) + "\n"
        try:
            path = os.path.join(repo_root, "metrics",
                                "last-full-scan.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(clock_text)
        except OSError as e:
            log(f"冷却时钟文件写入失败（{e}），本轮只留日志行")
        try:
            import team_transport
            repo = os.environ.get("GITHUB_REPOSITORY",
                                  "by940528-sudo/muse-pings")
            _st, sha = team_transport.get_sha(
                repo, "metrics/last-full-scan.json")
            status, _data = team_transport.put_contents(
                repo, "metrics/last-full-scan.json", clock_text,
                "[clerk] full scan clock (ops#563)", sha)
            if status not in (200, 201):
                log(f"冷却时钟写回仓失败 status={status}，"
                    "下一轮可能重复全量")
        except Exception as e:
            log(f"冷却时钟写回仓异常（{type(e).__name__}: {e}），"
                "下一轮可能重复全量")
    log("REST_COUNTS " + json.dumps(doc, ensure_ascii=False,
                                    sort_keys=True))
    return doc


def noop(text):
    return {"kind": "noop", "text": text, "writes": 0, "draft": None}


def double_write_action(kind, text, row, comment, draft=None):
    """评论＋落行一个动作双写入口（ops#592 §3-D④，形态定版）。

    返回单个动作同时带 row 与 comment 载荷，iolive 执行先落行
    后发帖：行失败帖不发（不留半截），帖失败重跑只补帖（行
    义务键/src 去重、帖 key 幂等标记）。row 须含 owner/title，
    comment 须含 repo/number/body/key，缺一头在此响亮抛错，
    不产半截动作。B 的发评论命令落地后 comment 载荷与之对齐。"""
    if not (row or {}).get("owner") or not (row or {}).get("title"):
        raise ValueError("double_write_action: row 缺 owner/title")
    for field in ("repo", "number", "body", "key"):
        if not (comment or {}).get(field):
            raise ValueError(
                f"double_write_action: comment 缺 {field}")
    return {"kind": kind, "text": text, "writes": 1,
            "draft": draft, "row": row, "comment": comment}


def needs_human(text, draft, owner, ref, src, kind="ask", title=None,
                meta=""):
    """needs-human 真投递（ops#94）：带 row 载荷，live/shadow 经
    BoardWriter 真建板行给 owner（draft 进新行 meta.note），同
    (kind, src) 未 done 行在板则 skipped_dup 不重建；写失败进
    failed/failed_detail 并参与退出码分级。不许再产 writes:0
    只打日志的草稿动作——收件人永远收不到即假执行。"""
    return {"kind": "needs-human", "text": text, "writes": 1,
            "draft": draft,
            "row": {"owner": owner, "state": "ready", "ref": ref,
                    "kind": kind, "src": src,
                    # 自动行自带点名推进义务（ops#509）：生成端
                    # 机械写入，不靠落行人手写。
                    "title": teamlib.with_advance_duty(
                        title or f"[问] {text[:60]}"), "meta": meta}}


def board_view(issue_no, rows, note, now):
    """板视图首行草稿：球在谁、等什么、行号、时刻（收敛稿 §2 第 3 条）。"""
    live = [r for r in rows if r["state"] != "done"]
    done = [r for r in rows if r["state"] == "done"]
    if live:
        who, what = live[0]["owner"], f"行 #{live[0]['id']}（{live[0]['state']}）"
    elif done:
        who, what = done[0]["owner"], f"行 #{done[0]['id']} 已 done"
    else:
        who, what = "无人", "板上无行"
    head = f"【板视图｜{jst(now)}】球在 {who} · {what} · {note} · 单 #{issue_no}"
    if len(live) > 1:
        rest = "；".join(f"#{r['id']}（{r['state']}，{r['owner']}）{r['title'][:30]}"
                         for r in live[1:])
        head += f"\n  另有未完行 {len(live) - 1} 行：{rest}"
    return head


def board_view_action(no, projected, note, now, ev, key_suffix):
    """板视图动作（M1）：草稿即给人看的回执评论载荷——live 经 iolive
    POST 到单据线程（带 clerk 幂等标记，发前查同 key 跳过）；干跑/影子
    只出草稿与影子文件。提示/催办类不走这里（走板行 meta.note）。"""
    draft = board_view(no, projected, note, now)
    return {"kind": "board-view", "text": f"单 #{no} 首行草稿",
            "writes": 1, "draft": draft,
            "comment": {"repo": ev["repo"], "number": no,
                        "key": f"board-view-{no}-{key_suffix}",
                        "body": draft}}


# ---------- 第 5 步：机械记账（M10 轮次计数＋M11 状态块，ops#83） ----------

def status_block_action(repo, number, body, rows_for_ref, used=None):
    """M11：正文状态块与活板不一致（缺块/指针旧/轮次栏旧）时产
    patch-body 动作；已一致返回 None（幂等，schedule 每轮重扫不重复
    写）。动作只带目标指针，iolive 写入前重读正文再拼（防覆盖人工
    同期改帖）；body 快照仅作 planner 侧判据。"""
    ids = bookkeep.pointer_ids(rows_for_ref)
    if not ids:
        return None  # 板上无行则指针无所指，不编造（建行归其他机制）
    rows_snap = [{"id": r["id"], "owner": r.get("owner"),
                  "state": r.get("state")} for r in rows_for_ref]
    try:
        if bookkeep.splice_status_block(body, ids, used,
                                        rows=rows_snap) is None:
            return None
    except bookkeep.AmbiguousStatusBlock as e:
        # B1：形似块认不准宁可不出 patch 并出声，不盲插双块。
        return noop(f"状态块维护跳过 {repo}#{number}：{e}，请人工核正文首部")
    return {"kind": "status-block",
            "text": (f"维护状态块 {repo}#{number}：板行指针 -> "
                     f"{'、'.join(str(i) for i in ids)}"
                     + (f"，轮次 {used}/{bookkeep.ROUND_LIMIT}" if used else "")),
            "writes": 1, "draft": None,
            "patch_body": {"repo": repo, "number": number,
                           "row_ids": ids, "used": used,
                           "rows": rows_snap}}


def _tag_round_group(actions, ev):
    """计轮动作组标记（B2）：计数/账/耗尽池行/状态块同组标记。
    熔断已删（2026-12-11，main）：不再有超额丢弃，整组动作全数
    执行，B2「不拆散」由不设写入上限直接满足；group 标记保留
    作同组识别（日志/排障）。"""
    gid = f"rounds-{ev['repo']}-{ev['number']}-{_round_src_key(ev)}"
    for a in actions:
        if a.get("writes"):
            a["group"] = gid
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
        if not is_review_row(r):
            continue
        owner = r.get("owner") or ""
        if owner and owner != "pool" \
                and teamlib.valid_owner(owner) and owner not in out:
            out.append(owner)
    return out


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


def plan_round(ev, rows, now, stamps=None):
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
                and is_review_row(r)), None)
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


def plan_verdict(ev, rows, now, stamps):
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
                and is_review_row(r)), None)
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


def plan_ask(ev, rows, now, stamps=None):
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


def plan_blocked(ev, rows, now):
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


def plan_hold(ev, rows, now, stamps=None):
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


def plan_ready(ev, rows, now, stamps=None):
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


def plan_close_cmd(ev, rows, now, stamps=None):
    """/close [理由]：销署名者本线程行；无他人未 done 行时关单。

    关单动作与行销账分两写：行先 done（close_src 同批落痕），关单
    PATCH 后置；关单失败时下轮重扫见 close_src 且无未 done 行，
    只重发关单动作（回执评论带幂等标记不重复发），不重复销行。"""
    reason = _cmd_rest(ev["body"], "/close") or ""
    n = ev["number"]
    if ev.get("is_pr"):
        return [noop(f"/close 只在工单线程有效（#{n} 是 PR），"
                     f"PR 合入/关闭走审查链，不执行")]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/close 未署名 [代号]/Agent: 机读行，身份缺失，"
                     f"不关单（#{n}）")]
    ref = thread_ref(ev)
    live = [r for r in rows if r["ref"] == ref and r["state"] != "done"]
    mine = [r for r in live if r["owner"] == signer]
    others = [r for r in live if r["owner"] != signer]
    src_key = _cmd_src_key(ev)
    seen = _cmd_seen(rows, "close_src", src_key)
    if seen and mine:
        return [noop(f"/close 来源评论已执行过（meta.close_src={src_key}），"
                     f"新行不凭旧命令销账")]
    if not mine and not seen:
        return [noop(f"本线程无 {signer} 未 done 的行，/close 无行可销、"
                     f"不代关（#{n}）")]
    actions = []
    for row in sorted(mine, key=lambda r: r["id"]):
        meta = teamlib.parse_meta(row.get("meta", ""))
        for k in ("hold", "hold_by", "hold_at", "hold_ref"):
            meta.pop(k, None)
        meta["close_by"] = signer
        meta["close_at"] = str(now)
        # 销行 meta 必记理由（板行 2671）：未附理由也落明示缺省，
        # 不留无理由销账。
        meta["close_reason"] = reason or "（/close 未附理由）"
        _with_cmd_src(meta, "close_src", src_key)
        actions.append({
            "kind": "close-row",
            "text": f"行 #{row['id']} /close 销账 done（{signer}"
                    f"{'：' + reason if reason else ''}）",
            "writes": 1,
            "draft": f"@{signer} 已销行 #{row['id']}（/close）。",
            "update": {"id": row["id"],
                       "set": {"state": "done", "lease_until": 0,
                               "holder": "",
                               "meta": teamlib.fmt_meta(meta)}}})
    if others:
        ids = "、".join(f"行 {r['id']}（{r['owner']}）" for r in others)
        actions.append(noop(
            f"/close 已销 {signer} 的行，本单仍有未 done 行 {ids}，"
            f"等其行主各自 /close 后最后一手关单（#{n}）"))
        return actions
    done_ids = "、".join(str(r["id"]) for r in sorted(mine, key=lambda r: r["id"]))
    body = (f"[clerk] /close 回执：{signer} 已销本单板行"
            f"{(' ' + done_ids) if done_ids else ''}"
            f"{'，理由：' + reason if reason else ''}，"
            f"本单无未 done 行，文员关单。")
    actions.append({
        "kind": "close-issue",
        "text": f"关单 #{n}（/close，{signer}）",
        "writes": 1, "draft": None,
        "close_issue": {"repo": ev["repo"], "number": n},
        "comment": {"repo": ev["repo"], "number": n,
                    "key": f"slash-close-{ev['repo']}-{n}-{src_key or 'nosrc'}",
                    "body": body}})
    return actions


def plan_done_human(ev, rows, now, stamps=None):
    """/done human:<事项>：人工事项完成落痕（见上表）。"""
    rest = find_command(ev["body"], "/done")
    n = ev["number"]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/done 未署名 [代号]/Agent: 机读行，身份缺失，"
                     f"不落痕（#{n}）")]
    m = re.match(r"^human\s*[:：]\s*(.+)$", (rest or "").strip(), re.S)
    if not m:
        return [noop(f"含 /done 但格式无法解析（须为 `/done human:<事项>`），"
                     f"不落痕（#{n}）")]
    item_part = re.split(r"[｜|]", m.group(1))[0].strip()
    who, item = signer, " ".join(item_part.split())
    wm = re.match(r"^(user|bai\d+)\s*[:：]\s*(.+)$", item)
    if wm:
        who, item = wm.group(1), wm.group(2).strip()
    if not item:
        return [noop(f"/done human: 未附事项，不落痕（#{n}）")]
    if who != signer and not (who == "user" and signer == "bai0"):
        return [noop(f"/done human:{who}:{item} 署名 {signer} 与事项"
                     f"当事人不符（user 事项由 bai0 转达），不落痕（#{n}）")]
    ref = thread_ref(ev)
    src_key = _cmd_src_key(ev)
    # 用户点名义务完成判据（设计 §2.4 第 5 点）：/done human:<评论id>:<目标>
    # 直接销对应 user-mention 行（src 尾缀即义务 id）；只认本线程、
    # 未 done、owner 为署名者或 pool（pool 行认领后 owner 即认领者）。
    if re.fullmatch(r"\d+:(?:bai\d+|pool)", item):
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
        for e in _human_done_entries(teamlib.parse_meta(r.get("meta", ""))):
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
        entries = _human_done_entries(meta) + [entry]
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


def plan_aging(rows, now, stamps=None):
    """老化（收敛稿 §5 第 3 步）：/ask 到期默认生效翻转；
    到期无默认则只置 due_alerted 标记并留行内提示，不自动生效。"""
    actions = []
    for r in sorted(rows, key=lambda r: r["id"]):
        if r["state"] == "done":
            continue
        a = parse_ask_row(r)
        if a is not None:
            if a["defaulted"]:
                continue
            if a["deadline"] and now >= a["deadline"]:
                if a["default"]:
                    veto_until = a["deadline"] + 24 * 3600
                    draft = (f"@{r['owner']} 行 #{r['id']} 的请求已到期未复，默认生效：{a['default']}"
                             f"（原期限至 {jst(a['deadline'])}；bai0 24 小时否决窗至 {jst(veto_until)}）。")
                    meta_r = teamlib.parse_meta(r.get("meta", ""))
                    meta_r["defaulted"] = "1"
                    upd = {"meta": teamlib.fmt_meta(meta_r)}
                    suffix = ""
                    if a["src"] in _members(rows, stamps) and a["src"] != r["owner"]:
                        upd["owner"] = a["src"]  # 到期默认生效：行转请求人（P1-6）
                        suffix = f"，行转请求人 {a['src']}"
                    actions.append({
                        "kind": "ask-defaulted",
                        "text": (f"行 #{r['id']} /ask 到期翻转：默认「{a['default']}」生效"
                                 f"（owner={r['owner']}，期限 {jst(a['deadline'])} 已过，"
                                 f"bai0 否决窗至 {jst(veto_until)}）{suffix}"),
                        "writes": 1, "draft": draft,
                        "update": {"id": r["id"], "set": upd}})
                    actions.append({
                        "kind": "veto-row",
                        "text": (f"建 24 小时否决行给 bai0：行 #{r['id']} 默认生效"
                                 f"（否决窗至 {jst(veto_until)}，src=ask-{r['id']} 幂等）"),
                        "writes": 1, "draft": None,
                        "row": {"owner": "bai0", "state": "ready",
                                "ref": r["ref"], "kind": "veto",
                                "src": f"ask-{r['id']}",
                                "due": str(veto_until),
                                "title": f"[否决窗] 行 #{r['id']} 默认已生效：{a['default'][:40]}",
                                "meta": teamlib.fmt_meta({"ask_row": str(r["id"])})}})
                else:
                    meta_r = teamlib.parse_meta(r.get("meta", ""))
                    if meta_r.get("due_alerted") == "1":
                        continue
                    meta_r["due_alerted"] = "1"
                    actions.append({
                        "kind": "ask-due-alert",
                        "text": (f"行 #{r['id']} /ask 到期无默认：不翻转，升级告警"
                                 f"（owner={r['owner']}，期限 {jst(a['deadline'])} 已过）"),
                        "writes": 1,
                        "draft": (f"@by940528-sudo /ask 行 #{r['id']} 已到期且未写"
                                  f"默认值，文员不自动生效，请裁断：{a['request']}"),
                        "update": {"id": r["id"],
                                   "set": {"meta": teamlib.fmt_meta(meta_r)}}})
    return actions


def plan_silence(rows, now, stamps):
    """静默检出（收敛稿 §5 第 3 步＋外部评审 P1-1/P1-2/P1-4，ops#198）。

    阈值＝期望间隔＋15 分钟宽限（旧戳沿用 next_interval_min
    存量字段，新戳按身份常量：其余恒 15 -> 30 分钟，bai0 恒 45
    放宽 120 分钟；板行 3384 裁定）。戳龄超阈值
    即落问行给当事人走 /ask 升级链（两轮无应答升级落池行，涉事成员除外），不以
    名下有未阻塞活行为前提：无未完行、全行合法等待同样落行，文案
    注明行况——断戳本身即须有人处置，不等用户发现。戳整体缺失 =
    无从核实，本轮跳过只留注记。跨轮抑制：已问未满两轮不重复
    /ask、升级行已建未关闭不重复升级；判据走 kind/meta 列（旧行
    回退标题）。问行/升级行 src 按人分键（clerk-silence-<代号>／
    clerk-silence-esc-<代号>）：iolive 以 src+kind 判重，全队共用
    一键会把第二人的问行与本人的升级行当重复吞掉。"""
    if not stamps:
        return [noop("静默检出跳过：戳源数据整体缺失（stamps 为空），"
                     "无法核实成员新鲜度，本轮不点名、不建行")]
    live = [r for r in rows if r["state"] != "done"]
    actions = []
    for name in sorted(stamps, key=teamlib.member_sort_key):
        st = stamps[name]
        if st is None:
            continue
        age = now - st["epoch"]
        thr_sec, thr_src = _silence_threshold(st, name)
        if age <= thr_sec:
            continue
        mine = [r for r in live if r["owner"] == name]
        work = [r for r in mine if not r["blocked_by"]
                and not _is_silence_row(r)]
        if work:
            row_state = ("有未阻塞行 " + "、".join(f"#{r['id']}" for r in work)
                         + " 在办")
        elif mine:
            row_state = "名下行全在合法等待"
        else:
            row_state = "名下无未完行"
        ref = (work[0]["ref"] if work
               else mine[0]["ref"] if mine else SILENCE_REF)
        ask = _silence_ask_row(mine)
        if ask is not None:
            asked_at = _epoch(ask["updated"])
            if now - asked_at >= 2 * SCAN_CYCLE_SEC:
                esc = _silence_esc_row(live, name)
                if esc is not None:
                    actions.append(noop(
                        f"L1 静默已升级：{name} 的升级行 #{esc['id']} 已建"
                        f"（{jst(_epoch(esc['updated']))}）且未关闭，跨轮抑制"
                        f"不重复升级；池内认领者处置前文员不再动作"))
                    continue
                actions.append({
                    "kind": "silence-escalate",
                    "text": (f"L1 升级：{name} 静默 {age // 60} 分钟（{thr_src}），"
                             f"文员 /ask 已两轮（>=60 分钟）无应答 -> 升级行进池"
                             f"（涉事成员 {name} 除外，有量者认领处置）；行况：{row_state}；"
                             f"升级行标题须含「静默升级 {name}」"
                             f"（跨轮去重键：未关闭的同键升级行在板则不再升级）"),
                    "writes": 1,
                    "draft": (f"@by940528-sudo 静默升级：{name} 静默超 {age // 60} 分钟"
                              f"且两轮未应答，已升级落池行；行况：{row_state}。"),
                    "row": {"owner": "pool", "state": "ready",
                            "ref": ref, "kind": "silence",
                            "src": f"clerk-silence-esc-{name}",
                            "title": f"[静默升级] {name} 静默两轮无应答，请池内认领者判读／改派（涉事 {name} 除外）",
                            "meta": teamlib.fmt_meta({"member": name, "esc": "1",
                                                              "exclude": name})}})
                continue
            actions.append(noop(
                f"L1 静默等待：{name} 已于 {jst(asked_at)} 被 /ask（行 #{ask['id']}），"
                f"未满两轮（已问 {(now - asked_at) // 60} 分钟 <60 分钟），"
                f"本轮不重复 /ask；下轮判读 {jst(asked_at + 2 * SCAN_CYCLE_SEC)}"
                f"（届时仍无应答则升级）"))
            continue
        actions.append({
            "kind": "silence-ask",
            "text": (f"L1 静默检出：{name} 戳龄 {age // 60} 分钟（>{thr_src}），"
                     f"{row_state} -> 文员 /ask 本人确认，两轮无应答升级"),
            "writes": 1,
            "draft": (f"@{name} 文员静默检出：你的戳已 {age // 60} 分钟未更新"
                      f"（{thr_src}），{row_state}。请回岗落戳；退避/限流只停从 pool "
                      f"认领新活，不得停跑 team next 落戳，已分配活照常推进。"),
            "row": {"owner": name, "state": "ready", "ref": ref,
                    "kind": "silence", "src": f"clerk-silence-{name}",
                    "title": f"[问] 静默确认：{name} 请回岗落戳",
                    "meta": teamlib.fmt_meta({"member": name})}})
    return actions


def plan_archive(rows, now):
    """done 即归档（by940528-sudo/muse-ops#526，板行 3720）：全部
    done 行本轮移 board-archive/，无 24h 门、无攒批等待；候选判据
    单点 teamlib.archive_candidates，执行层整批一次 tree/commit
    并入文员当轮提交。"""
    return [{"kind": "archive-row",
             "text": f"归档行 #{r['id']}（done 即归档，移 board-archive/）",
             "writes": 1, "draft": None, "archive": r["id"]}
            for r in teamlib.archive_candidates(rows)]


def plan_lease_expired(rows, now, branch_pushed=None, stale_auto=None):
    """doing 租约判读回收（by940528-sudo/muse-ops#309，判据正本
    teamlib.lease_verdict）：分支推送续期中不回收；双条件 stale
    时影子期回 ready（owner 不变、meta stale_shadow 留痕），自动
    期送回 pool（meta returned_from/stale_lease 留痕）；分支事实
    unknown 只回 ready owner 不变、不送池。stale_auto 缺省读
    开关判读 teamlib.stale_lease_auto_resolve（env 紧急 override
    > 仓内文件 clerk/stale-lease-auto 正本 > 影子满一周门）。"""
    if stale_auto is None:
        stale_auto = teamlib.stale_lease_auto_from_env("CLERK", now)
    branch_pushed = branch_pushed or {}
    out = []
    for r in rows:
        if teamlib.is_held(r):
            continue  # /hold 暂停行不回收租约（ops#302，同 team reap）
        if r["state"] != "doing" or not r.get("lease_until") \
                or r["lease_until"] >= now:
            continue
        branch = r.get("branch") or ""
        pushed = branch_pushed.get(branch) if branch else None
        verdict = teamlib.lease_verdict(
            r, now, branch_pushed_at=pushed,
            branch_fact_known=bool(pushed))
        if not verdict["stale"] and not verdict["unknown"]:
            continue  # 推送续期/派单保护：零写保行
        meta = teamlib.parse_meta(r.get("meta") or "")
        meta.pop("dispatched", None)
        gen = int(r["gen"] or 0) + 1
        if verdict["stale"] and stale_auto:
            meta.update({"returned_from": r["owner"],
                         "returned_at": str(now),
                         "stale_lease": "returned"})
            out.append({"kind": "stale-lease-return",
                        "text": f"行 #{r['id']} stale-lease（租约过期且分支无新推送）→ 送回 pool（原 owner {r['owner']}，gen {r['gen']}→{gen}，meta returned_from 留痕）",
                        "writes": 1, "draft": None,
                        "update": {"id": r["id"],
                                   "set": {"owner": "pool",
                                           "state": "ready",
                                           "lease_until": 0,
                                           "holder": "", "gen": gen,
                                           "meta": teamlib.fmt_meta(meta)}}})
        else:
            if verdict["stale"]:
                meta.update({"stale_shadow_from": r["owner"],
                             "stale_shadow_at": str(now)})
            why = ("影子期 would-return 留痕" if verdict["stale"]
                   else "分支事实 unknown 不送池")
            out.append({"kind": "lease-expired",
                        "text": f"行 #{r['id']} doing 租约过期 → ready（owner {r['owner']} 不变，gen {r['gen']}→{gen}；{why}）",
                        "writes": 1, "draft": None,
                        "update": {"id": r["id"],
                                   "set": {"state": "ready",
                                           "lease_until": 0,
                                           "holder": "", "gen": gen,
                                           "meta": teamlib.fmt_meta(meta)}}})
    return out


def plan_transfer_cleanup(files, now):
    """transfer/ 过期清理（ops#87）：files 为 [{name, sha}] 或文件名列表，
    None 表示清单未取到（计划层跳过并出声，不当空目录；入口层
    main() 在 transfer_files 为 None 时回退读本地 transfer/ 目录
    清单、删除 sha 由 tree 快照补，故 gh 清单取失败实际走本地回退
    而非跳过——本地 checkout 即仓内现状，sha 校验兜底）。过期（放置时刻
    +48h <= now）-> transfer-expired 删除动作（iolive 走 Contents API
    DELETE 带 sha，提交信息留痕）；README 与未过期不动；命名不合规或
    时间戳在未来 1 小时以上 -> 不删、needs-human 真建行请处置
    （ops#94：带 row 载荷投递，owner 取可解析的放置者、解析不出
    落 pool，src 带文件名去重，同文件未 done 行在板不重建；无对应
    单据 ref 为空，与 emit 非法 owner 行同口径），直到放文件的人
    改名或自删后关行。"""
    if files is None:
        return [noop("transfer 清理跳过：暂存区文件清单未取到"
                     "（transfer_files 缺失），本轮不判过期")]
    actions = []
    for f in files:
        name = f.get("name") if isinstance(f, dict) else f
        sha = f.get("sha") if isinstance(f, dict) else None
        if not name or name in TRANSFER_KEEP:
            continue
        info = parse_transfer_name(name)
        if info is None or info["placed"] > now + 3600:
            why = ("命名不合规" if info is None
                   else f"时间戳 {jst(info['placed'])} 在未来")
            actions.append(needs_human(
                f"transfer/{name} {why}，文员不删；"
                f"请放文件的人按 transfer/README.md 命名改名或自删",
                f"transfer/{name} {why}，文员不会自动清理。"
                f"合规命名：<from>-to-<to>-<YYYYMMDDHHMM JST>"
                f"-<slug>.<ext>，48 小时过期即删。"
                f"改名或自删后关本行。",
                info["from"] if info else "pool", "",
                f"needs-human:transfer:"
                f"{'future' if info else 'badname'}:{name}",
                title=f"[问] transfer/{name} {why}，请改名或自删"))
            continue
        expires = info["placed"] + TRANSFER_TTL_SEC
        if now >= expires:
            actions.append({
                "kind": "transfer-expired",
                "text": (f"清 transfer/{name}（{info['from']}->{info['to']}，"
                         f"放置 {jst(info['placed'])}，48 小时已过期于 "
                         f"{jst(expires)}，过期即删不留档）"),
                "writes": 1, "draft": None,
                "delete_file": {"path": f"{TRANSFER_DIR}/{name}",
                                "sha": sha}})
    return actions


def plan_slash_scan(ev, rows, now, stamps=None):
    """斜杠命令轮询扫描（ops#209＋by940528-sudo/muse-ops#302）：
    文员只有定时轮询后，近期评论里的斜杠命令由 schedule 轮扫描
    执行（/verdict 后果已由跨仓对账落行，不在此重复处理，EXP-0008）。
    证据面复用对账快照已取评论、零新增 REST：muse-pings 开放
    PR/Issue 评论（现行四命令 /blocked /handoff /ask /round＋
    Phase 3 五命令）、muse-ops 开放单评论与全仓开放 PR 评论
    （只执行 Phase 3 五命令 /hold /ready /close /handoff /done，
    工单正本在 muse-ops，命令须在工单线程可用；现行四命令扫描面
    不扩，/round 跨仓已有 plan_xrepo_rounds）。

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
                if ts is None or not (now - SLASH_SCAN_WINDOW_SEC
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
            acts = plan_blocked(cev, projected, now)
        elif cmd == "/hold":
            acts = plan_hold(cev, projected, now, stamps)
        elif cmd == "/ready":
            acts = plan_ready(cev, projected, now, stamps)
        elif cmd == "/close":
            acts = plan_close_cmd(cev, projected, now, stamps)
        elif cmd == "/done":
            acts = plan_done_human(cev, projected, now, stamps)
        elif cmd == "/handoff":
            acts = plan_handoff(cev, projected, now, stamps)
        elif cmd == "/ask":
            acts = plan_ask(cev, projected, now, stamps)
        else:
            acts = plan_round(cev, projected, now, stamps)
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


def plan_scan(ev, rows, now, stamps):
    """定时扫描（每 30 分钟轮询）：斜杠命令扫描 -> 归档 -> 租约回收
    -> 老化 -> 静默检出 -> 跨仓对账（M7）-> 状态块维护（M11，含
    板况刷新）-> 轻单抽查判定 -> 复盘计数校验 -> transfer 过期清理
    （ops#87）-> close_when 自动关单/B 级提议（ops#303/#305）
    -> 板行全终结直关（ops#559，置末段吃本轮已计划动作防撞：
    本轮新落实质行的单不关）。"""
    actions = []
    actions += plan_slash_scan(ev, rows, now, stamps)
    actions += plan_archive(rows, now)
    actions += plan_lease_expired(
        rows, now, branch_pushed=_branch_pushed_from_xrepo(ev))
    actions += plan_aging(rows, now, stamps)
    actions += plan_silence(rows, now, stamps)
    actions += plan_xrepo_reconcile(ev, rows, now, stamps)
    actions += plan_ops_issue_coverage(ev, rows, now)
    actions += plan_origin_check_scan(ev, rows, now)
    actions += plan_ops_comment_escalation(ev, rows, now, stamps)
    actions += plan_user_mention_scan(ev, rows, now, stamps)
    actions += plan_close_when(ev, rows, now, stamps)
    actions += plan_decide_default(ev, rows, now, stamps)
    actions += plan_bookkeep_scan(ev, rows, now)
    actions += plan_light_sample_scan(ev, rows, now, stamps)
    actions += plan_recap_scan(ev, rows, now, stamps)
    actions += plan_transfer_cleanup(ev.get("transfer_files"), now)
    actions += plan_board_done_close(ev, rows, now, planned=actions)
    # 直关抑制提议（PR #208 一审必改）：plan_close_when 先于直关
    # 判读，无合同旧单＋关联 PR 已合入＋名下行全终结时同轮既产
    # B 级提议评论/pool 行又直关（A 级 mode=B 降提议同形）——提议
    # 邀人对已关单回 /close//hold、pool 行可被认领白耗人力，与
    # ops#559「识别即关、不落池行」冲突。本轮被直关的单，其
    # b-proposal/b-proposal-row/b-proposal-row-note 一律抑制；
    # 存量提议行下轮由 plan_close_when 自收口（单已关）done。
    direct_closed_refs = {
        teamlib.make_ref(a["close_issue"]["repo"],
                         a["close_issue"]["number"])
        for a in actions
        if a.get("kind") == "close-issue" and a.get("close_issue")
        and str((a.get("comment") or {}).get("key") or "")
        .startswith("board-done-close-")}
    if direct_closed_refs:
        rows_by_id = {r.get("id"): r for r in rows or ()}

        def _proposal_ref(a):
            comment = a.get("comment") or {}
            if comment.get("repo") and comment.get("number"):
                return teamlib.make_ref(comment["repo"],
                                        comment["number"])
            new_row = a.get("row") or {}
            if new_row.get("ref"):
                return teamlib.normalize_ref(new_row["ref"])
            target = rows_by_id.get((a.get("update") or {}).get("id"))
            if target:
                return teamlib.normalize_ref(target.get("ref") or "")
            return None

        actions = [a for a in actions if not (
            a.get("kind") in ("b-proposal", "b-proposal-row",
                              "b-proposal-row-note")
            and _proposal_ref(a) in direct_closed_refs)]
    # 同轮去重（ops#438）：认领者 /close 时斜杠路径已销提议行＋关单，
    # B 级采纳/自收口不重复发关单与 row-done（二者不重复）。
    slash_closed = {(a.get("close_issue") or {}).get("number")
                    for a in actions
                    if str((a.get("comment") or {}).get("key") or "")
                    .startswith("slash-close-")}
    slash_done = {(a.get("update") or {}).get("id") for a in actions
                  if ((a.get("update") or {}).get("set") or {})
                  .get("state") == "done"}
    actions = [a for a in actions if not (
        (a.get("kind") == "row-done" and a.get("done") in slash_done)
        or (str((a.get("comment") or {}).get("key") or "")
            .startswith("b-proposal-accept-")
            and (a.get("close_issue") or {}).get("number")
            in slash_closed))]
    return actions


def plan_light_sample_scan(ev, rows, now, stamps=None):
    """轻单 1/3 抽查哈希判定（by940528-sudo/muse-ops#211 之 2.5，
    板行 1187）：轮询扫 muse-ops 开放单评论，见「轻单交件」声明
    （mech.LIGHT_T0 后）即按单号哈希 mod 3 机械判定，回判定评论
    写明抽中与否；抽中同动作落池行请认领者核证据关单（交件人
    涉事排除，meta exclude），未抽中判定评论即自关留痕依据。幂等双键：
    判定评论 key（已判定不重发）与落行 src（板+归档双查）；评论
    已发而落行失败时下轮只补行、不重发评论。评论读不到（None）
    的单本轮跳过，degraded 已由快照侧披露。只扫 muse-ops：轻单
    是非 PR 记录单、单据正本在 muse-ops，其余仓无开放单评论
    快照面（xrepos 只补 muse-ops），不新增 API 调用。"""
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


def plan_recap_scan(ev, rows, now, stamps=None):
    """复盘计数校验报告（by940528-sudo/muse-ops#212 之 3.5，
    板行 1187）：轮询扫 muse-ops 已关闭单快照（xrepos 同一次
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



def plan_bookkeep_scan(ev, rows, now):
    """M11 定时对账维护：拿跨仓快照（全仓开放单/PR 正文，xrepos 构建）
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
                live_rev = [r for r in mine if is_review_row(r)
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
                candidates.append(sb)
    if candidates:
        rot = (now // 1800) % len(candidates)
        candidates = candidates[rot:] + candidates[:rot]
    actions += candidates[:BOOKKEEP_PER_RUN]
    capped = len(candidates) - BOOKKEEP_PER_RUN
    if capped > 0:
        actions.append(noop(
            f"状态块对账维护本轮上限 {BOOKKEEP_PER_RUN} 项，"
            f"余 {capped} 项下轮续办（候选起点按轮轮转）"))
    return actions


def plan_xrepo_verdict_rows(repo, data, rows, stamps=None):
    """⑤ verdict 对账收尾（ops#197；建行段 by940528-sudo/muse-ops#300
    子单 2D-A 删除，派生单轨）：rework/re-review 义务由 derive 据
    verdict 事实与当前头派生，文员不再建返工/复审行。本段只保留
    存量行收尾职责：按开放 PR 最新有效 verdict 与当前头判读——
    返工交件门（ops#401：作者返工行未 done 且未明确请复审时新头
    是在途提交，存量文员自动复审行指当前头同门自动销、手工行不
    销只出声）；同 PR 同头复审行销重（保留指名/最早行，池覆盖
    当前头的未认领行本身即保留行，板行 2671）；义务已由 derive
    承接后未认领池待审行收尾（与 ③ 同口径只动 pool/ready），但
    新头无活保留行时不销存量池行（替代义务在派生面、未落板，
    销行即孤儿销行，muse-pings#121 板行 2658/2670）；头未变
    （当前头已有 verdict）池收尾照常。最新 verdict 为 approve
    时不动；当前头未知/新头判不准时出声跳过。轮次计数由
    plan_xrepo_rounds 同轮扫描计账（C5 T1），不在本段。"""
    actions = []
    members = _members(rows, stamps)
    pr_comments = data.get("pr_comments") or {}
    pr_heads = data.get("pr_heads") or {}
    for pr in data.get("open_prs") or []:
        n = pr.get("number")
        if n is None:
            continue
        comments = pr_comments.get(str(n))
        if not comments:
            continue  # 无评论/读取失败（降级已披露）：无 verdict 可判
        if not any("/verdict" in (c.get("body") or "")
                   for c in comments):
            continue
        ref = teamlib.make_ref(repo, n)
        ref_rows = [r for r in rows
                    if teamlib.normalize_ref(r.get("ref") or "")
                    == ref]  # ref 异写法同判（板行 2671）
        ml = parse_machine_line(pr.get("body") or "", members)
        author = ml.get("author")
        if not author and (pr.get("title") or "").startswith("["):
            author = parse_signer(pr.get("title") or "")
        expected = _xrepo_expected_reviewer(ref_rows, author)
        verdicts = _xrepo_verdicts(comments, author, members, expected)
        if not verdicts:
            continue
        v = verdicts[-1]
        if v["action"] != "changes":
            continue
        signer, cid = v["signer"], v["cid"]
        head = pr_heads.get(str(n)) or {}
        head_sha = head.get("sha") or ""
        if not head_sha:
            actions.append(noop(
                f"verdict 对账：{repo} PR #{n} 已打回（评论 {cid}）"
                f"但当前头未知，本轮不落行"))
            continue
        head7 = head_sha[:7]
        head_ts = _iso_epoch(head.get("ts"))
        if v["sha"]:
            new_head = not head_sha.startswith(v["sha"])
        elif head_ts and v["ts"]:
            new_head = head_ts > v["ts"]
        else:
            actions.append(noop(
                f"verdict 对账：{repo} PR #{n} 打回未绑头且头时刻"
                f"未知，判不准是否已有返工新头，本轮不落行"))
            continue
        keep_ids = set()  # 本轮判定保留、池收尾不得销的行
        if not new_head:
            if not author:
                actions.append(noop(
                    f"verdict 对账：{repo} PR #{n} 已打回（评论 "
                    f"{cid}）但作者代号认不出，返工行无处落"))
                continue
            src = f"xrepo-verdict-{repo}-{n}-c{cid}"
            cover = _xrepo_row_covers(
                ref_rows, author, "[返工]", src, cid,
                [v["sha"][:7] if v["sha"] else head7], v["ts"])
            if not cover:
                # 本仓事件路已把审查行转移给作者（meta.rounds_src
                # 记来源评论）：义务已落，不另建返工行。
                cover = next(
                    (r for r in ref_rows
                     if r["owner"] == author and is_review_row(r)
                     and f"c{cid}" in bookkeep.rounds_srcs(
                         teamlib.parse_meta(r.get("meta", "")))),
                    None)
        else:
            src = f"xrepo-rereview-{repo}-{n}-c{cid}-{head7}"
            open_rework = _open_rework_rows(ref_rows, author)
            requested = _author_rereview_request(
                comments, author, since_ts=v["ts"], head7=head7,
                head_ts=head_ts)
            if open_rework and not requested:
                # ops#401 交件门：在途新头不落可认领复审行；存量
                # 文员自动复审行指当前头且未认领的同门销掉，免
                # 审查者认领审在途头并机械计轮。手工行与已认领
                # 行不自动销，出声提示（其 verdict 不计轮，见
                # plan_xrepo_rounds 交件门）。
                ids = "、".join(f"#{r['id']}" for r in open_rework)
                actions.append(noop(
                    f"verdict 对账：{repo} PR #{n} 新头 {head7} "
                    f"为返工在途提交（返工行 {ids} 未 done、作者"
                    f"未请复审），不落复审行、不计轮"
                    f"（by940528-sudo/muse-ops#401）"))
                for r in ref_rows:
                    if (r["state"] != "done"
                            and "[复审]" in (r.get("title") or "")
                            and head7 in (r.get("title") or "")):
                        if ((r.get("src") or "").startswith(
                                "xrepo-rereview-")
                                and r["state"] == "ready"):
                            actions.append({
                                "kind": "row-done",
                                "text": (f"verdict 对账收尾：{repo} "
                                         f"PR #{n} 在途新头 {head7} "
                                         f"的自动复审行 #{r['id']} "
                                         f"被返工交件门销掉"
                                         f"（by940528-sudo/"
                                         f"muse-ops#401）"),
                                "writes": 1, "draft": None,
                                "done": r["id"]})
                        else:
                            keep_ids.add(r["id"])
                            actions.append(noop(
                                f"verdict 对账：{repo} PR #{n} "
                                f"复审行 #{r['id']} 指在途新头 "
                                f"{head7}（手工行或已认领），不"
                                f"自动销；该头 verdict 不计轮"
                                f"（by940528-sudo/muse-ops#401）"))
                cover = True  # 本轮不建行（交件门已处置）
            else:
                cover = _xrepo_row_covers(
                    ref_rows, signer, "[复审]", src, cid, [head7],
                    head_ts)
            if not cover:
                # 原审查人已持有指向当前头的活审查行：义务已在
                # 其名下，不另建复审行。
                cover = next(
                    (r for r in ref_rows
                     if r["owner"] == signer
                     and r["state"] != "done" and is_review_row(r)
                     and teamlib.parse_meta(
                         r.get("meta", "")).get("head") == head7),
                    None)
            if not cover:
                # 板行 2671：未认领池审查行已覆盖当前头（作者
                # 返工交件手工落池请复审）即保留行，不另建指名
                # 行、不被池收尾取代销；多张覆盖池行留最早、
                # 余者销重（保留行在板，销重不孤儿）。
                pool_covers = sorted(
                    (r for r in ref_rows
                     if _pool_review_covers_head(
                         r, head7, head_ts, v["ts"])),
                    key=lambda r: r["id"])
                if pool_covers:
                    cover = pool_covers[0]
                    for dup in pool_covers[1:]:
                        actions.append({
                            "kind": "row-done",
                            "text": (f"verdict 对账销重：{repo} "
                                     f"PR #{n} 同头 {head7} 池复审"
                                     f"行重复，保留 "
                                     f"#{cover['id']}、销 "
                                     f"#{dup['id']}（板行 2671）"),
                            "writes": 1, "draft": None,
                            "done": dup["id"]})
            if not cover:
                # ops#401 去重：同 PR 同头已有活复审行（手工行/
                # 他人行/已认领池行）即覆盖，不再建第二行；
                # 多张 ready 重复行保留指名行、余者销重。未认领
                # 池行覆盖当前头已在上段作保留行，不进此段。
                live_rr = sorted(
                    (r for r in ref_rows
                     if r["state"] != "done"
                     and not (r["owner"] == "pool"
                              and r["state"] == "ready")
                     and "[复审]" in (r.get("title") or "")
                     and head7 in (r.get("title") or "")),
                    # 指名行优先于已认领池行保留
                    key=lambda r: (r["owner"] == "pool", r["id"]))
                if live_rr:
                    cover = live_rr[0]
                    for dup in live_rr[1:]:
                        if dup["state"] == "ready":
                            actions.append({
                                "kind": "row-done",
                                "text": (f"verdict 对账销重：{repo} "
                                         f"PR #{n} 同头 {head7} "
                                         f"复审行重复，保留 "
                                         f"#{live_rr[0]['id']}、销 "
                                         f"#{dup['id']}"
                                         f"（by940528-sudo/"
                                         f"muse-ops#401）"),
                                "writes": 1, "draft": None,
                                "done": dup["id"]})
        # 义务由 derive 承接（头未变 rework 进作者收件箱、新头
        # re-review 进池）：未认领池待审行收尾，免他人再认领审
        # 旧头。本轮判定保留的行（覆盖行、交件门明示不销的手工
        # 行）不在收尾之列。新头无活保留行时不销存量池行——
        # 替代义务只在派生面、未落板，销行即孤儿销行（板行
        # 2671）；已有活保留行时收尾属销重、照常执行；头未变
        # （当前头已有 verdict）收尾照常执行。
        if isinstance(cover, dict):
            keep_ids.add(cover["id"])
        keeper_live = (isinstance(cover, dict)
                       and cover.get("state") != "done")
        if new_head and not keeper_live:
            continue
        already_done = {a["done"] for a in actions
                        if a["kind"] == "row-done"}
        for r in ref_rows:
            if (r["state"] == "ready" and r["owner"] == "pool"
                    and is_review_row(r)
                    and r["id"] not in already_done
                    and r["id"] not in keep_ids):
                actions.append({
                    "kind": "row-done",
                    "text": (f"verdict 对账收尾：{repo} PR #{n} 已"
                             f"打回，池待审行 #{r['id']} 被派生"
                             f"返工/复审义务取代，自动置 done"),
                    "writes": 1, "draft": None, "done": r["id"]})
    return actions


def plan_xrepo_rounds(repo, data, rows, stamps=None,
                      archived_srcs=(), archived_rows=()):
    """⑦ 跨仓轮次机械计数（C5 T1，板行 1729）：跨仓 PR 评论不
    进本仓事件面，/verdict changes 与 /round 此前不计轮、靠人
    工对账。对账扫描按开放 PR 评论全集重演计轮事件（打回＋
    异议往返＋改派重开，判读与本仓事件路同口径），以来源评论
    id 幂等：已记入链上任一行 meta.rounds_src 的事件不重复
    +1，新事件逐条累加并落轮次账评论（落关联单，key 幂等）、
    已用=2 落池行调和、>=3 落 decide 行进池（rounds_actions
    同组动作，行 src 板+归档双查去重）。计数写回承载行 meta
    （_rounds_carrier），状态块轮次栏由 plan_bookkeep_scan 自动
    对账呈现（live 审查行优先、无 live 时取链最大值），两处不
    再人工对。无承载行（板上无
    该 PR 任何行）本轮跳过，认领落租约行后下轮再计。返工交件
    门（ops#401）：首轮打回照计；其后打回须在上一打回之后有
    返工交件信号（作者请复审帖，或返工行窗口内 done），或其间
    有 approve 开新周期，才计轮；无信号＝审的是在途新头，流程
    账不计轮，来源键落 meta.rounds_skip 留痕防后来重计。已计
    过轮的存量事件（rounds_src 在册）不回头改账，纠正走裁决。
    同头同结论去重（板行 2244）：同一审查人对同一头（绑头 sha
    前 7 位）重提同一打回结论（理由，理由已空白归一）只计
    一轮——机读行补提等机械重提不是新一轮审查，期间哪怕有返工
    交件信号也不计（头没变即无新代码可审）；重复来源落
    rounds_skip 留痕。未绑头的 verdict 判不准是否同头，不去重，
    仍走交件门。同头不同结论（理由不同）照常按新事件判读。
    去重键只登记真正计过轮的事件（本轮新计，或已在 rounds_src
    的存量已计）：in_transit skip（首提审在途新头、根本没计过）
    与 rounds_skip 存量 skip 都不登记——否则作者交件后审查人
    同头同结论重提会被误当重复吞掉、该头这一轮永不计数
    （板行 2286，bai4 打回 7672551759）。approve 开新周期后
    同头同结论再打回是新周期的新判读，同样不去重、照交件门
    计轮（approve 本身即开新周期信号）；该次计轮后无新 approve
    的同头同结论重提仍去重。"""
    actions = []
    members = _members(rows, stamps)
    pr_comments = data.get("pr_comments") or {}
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(archived_srcs or ())
    for pr in data.get("open_prs") or []:
        n = pr.get("number")
        if n is None:
            continue
        comments = pr_comments.get(str(n))
        if not comments:
            continue
        if not any(("/verdict" in (c.get("body") or "")
                    or "/round" in (c.get("body") or ""))
                   for c in comments):
            continue
        ref = teamlib.make_ref(repo, n)
        ref_rows = [r for r in rows
                    if teamlib.normalize_ref(r.get("ref") or "")
                    == ref]  # ref 异写法同判（板行 2671）
        carrier = _rounds_carrier(ref_rows)
        if carrier is None:
            continue
        ml = parse_machine_line(pr.get("body") or "", members)
        author = ml.get("author")
        if not author and (pr.get("title") or "").startswith("["):
            author = parse_signer(pr.get("title") or "")
        expected = _xrepo_expected_reviewer(ref_rows, author)
        parties = {x for x in (author, expected) if x}
        all_verdicts = _xrepo_verdicts(comments, author,
                                       members, expected)
        events = [{"event": "打回", "signer": v["signer"],
                   "cid": v["cid"], "ts": v["ts"],
                   "sha": v.get("sha"), "reason": v.get("reason") or ""}
                  for v in all_verdicts if v["action"] == "changes"]
        events += _xrepo_round_cmds(comments, author, members,
                                    parties)
        if not events:
            continue
        events.sort(key=lambda v: (v["ts"] or 0, v["cid"] or 0))
        seen = {}
        for r in ref_rows:
            seen.update(bookkeep.rounds_srcs(
                teamlib.parse_meta(r.get("meta", ""))))
        used = max((bookkeep.rounds_of(r) for r in ref_rows),
                   default=0)
        meta = teamlib.parse_meta(carrier.get("meta", ""))
        skip = _rounds_skip_set(ref_rows)
        new_events, new_skips = [], []
        prev_changes_ts = None
        # 同头同结论去重键 -> 该键真正计轮的时刻（板行 2244/2286）
        verdict_keys = {}
        approve_ts = [v["ts"] for v in all_verdicts
                      if v["action"] != "changes" and v["ts"]]
        for e in events:
            src_key = f"c{e['cid']}"
            if e["event"] != "打回":
                # /round 不走交件门（经手人声明照计）
                if src_key not in seen:
                    used += 1
                    seen[src_key] = used
                    bookkeep.with_round_src(meta, src_key, used)
                    new_events.append((e, used))
                continue
            dedup_key = None
            if e.get("sha"):
                dedup_key = (e["signer"], e["sha"][:7],
                             e.get("reason") or "")
            if dedup_key is not None and dedup_key in verdict_keys \
                    and not any(
                        verdict_keys[dedup_key] is not None
                        and verdict_keys[dedup_key] < t
                        <= (e["ts"] or 0) for t in approve_ts):
                # 同头同结论重提（机读行补提等）：不计轮、不更新
                # 上一打回时刻（同一事件），来源落 rounds_skip。
                # 已在 rounds_src 的存量重复不回头改账，只跳过。
                # 计轮后有 approve 开新周期则不走这里：新周期
                # 同头同结论再打回是新判读，照交件门计轮。
                if src_key not in seen and src_key not in skip:
                    skip.add(src_key)
                    new_skips.append({**e, "skip_why": "dup"})
                continue
            in_transit = (
                prev_changes_ts is not None
                and not any(prev_changes_ts < t <= (e["ts"] or 0)
                            for t in approve_ts)
                and not _rework_submitted(
                    ref_rows, comments, author,
                    prev_changes_ts, e["ts"]))
            prev_changes_ts = e["ts"] or prev_changes_ts
            if src_key in seen:
                # 存量已计事件：登记去重键（其后同头同结论
                # 重提才判得准重复），不重复计轮。
                if dedup_key is not None:
                    verdict_keys[dedup_key] = e["ts"]
                continue
            if src_key in skip:
                # rounds_skip 存量（在途 skip／重复 skip）没计过
                # 轮，不登记去重键：交件后同头同结论重提须能
                # 计新轮；重复 skip 的原计轮事件在全集重演中
                # 先到、已登记，不靠本条登记。
                continue
            if in_transit:
                # 在途 skip 不登记去重键（板行 2286）：首提没
                # 计过，交件后同头同结论重提照交件门计轮。
                skip.add(src_key)
                new_skips.append(e)
                continue
            used += 1
            seen[src_key] = used
            bookkeep.with_round_src(meta, src_key, used)
            new_events.append((e, used))
            if dedup_key is not None:
                verdict_keys[dedup_key] = e["ts"]
        if new_skips:
            meta["rounds_skip"] = ",".join(sorted(skip)[-20:])
            for e in new_skips:
                why = ("与先前同头同结论打回重复（重提不重复计轮，"
                       "板行 2244）"
                       if e.get("skip_why") == "dup" else
                       "审的是返工未交件的在途新头，不计轮"
                       "（by940528-sudo/muse-ops#401）")
                actions.append(noop(
                    f"跨仓计轮 {repo} PR #{n}：打回评论 {e['cid']} "
                    f"{why}"))
            if not new_events:
                actions.append({
                    "kind": "rounds-skip",
                    "text": (f"跨仓计轮 {repo} PR #{n}：不计轮"
                             f"来源落承载行 #{carrier['id']} "
                             f"meta.rounds_skip"),
                    "writes": 1, "draft": None,
                    "update": {"id": carrier["id"],
                               "set": {"meta":
                                       teamlib.fmt_meta(meta)}}})
        if new_events:
            meta["rounds"] = str(used)
            actions.append({
                "kind": "rounds-count",
                "text": (f"跨仓计轮 {repo} PR #{n}：新计 "
                         f"{len(new_events)} 轮，已用 {used}/"
                         f"{bookkeep.ROUND_LIMIT}（承载行 "
                         f"#{carrier['id']}）"),
                "writes": 1, "draft": None,
                "update": {"id": carrier["id"],
                           "set": {"meta": teamlib.fmt_meta(meta)}}})
        # 落账动作组：新计事件逐条出账（评论 key 幂等）。无新计
        # 时不重发账评论（防每轮扫描重复查评论面；计数正本在
        # meta＋状态块轮次栏，账评论失败由下一计轮事件的累计
        # 账呈现），只在两段升级行缺失时补产行动作（src 双查）。
        emit = list(new_events)
        if not emit and used >= bookkeep.ROUND_LIMIT - 1:
            counted = [e for e in events
                       if f"c{e['cid']}" in seen]
            if counted:
                emit = [(counted[-1], used)]
        for e, e_used in emit:
            if not e_used:
                continue
            syn_ev = {"repo": repo, "number": n,
                      "thread_body": pr.get("body") or "",
                      "body": "", "comment_id": e["cid"]}
            for a in rounds_actions(
                    syn_ev, carrier, e_used, e["event"],
                    e["signer"],
                    parties=pr_decide_parties(
                        ref, rows, archived_rows,
                        extra=tuple(
                            [author, expected]
                            + [v["signer"] for v in all_verdicts]
                            + [x["signer"] for x in events]))):
                if not new_events and a.get("comment"):
                    continue
                if a.get("row") and a["row"].get("src") in known_srcs:
                    continue
                actions.append(a)
                if a.get("row"):
                    known_srcs.add(a["row"].get("src"))
    return actions


def plan_xrepo_ci_rows(repo, data, rows, now):
    """⑥ CI 存量行收尾（CI 下架，by940528-sudo/muse-ops#473
    用户裁定、by940528-sudo/muse-ops#489 通知）：CI 红不再是
    处理事项，derive 不再派生 rework(ci-red)、文员不建 CI
    返工行；存量 clerk-ci 行的义务已消灭，不等回绿/PR 关闭，
    本仓全部活 clerk-ci 行（ready/doing）一律自动置 done。
    手工行（src 非 clerk-ci- 前缀）不碰。"""
    actions = []
    src_prefix = f"clerk-ci-{repo}-"
    for r in rows:
        if r["state"] == "done":
            continue
        if not (r.get("src") or "").startswith(src_prefix):
            continue
        actions.append({
            "kind": "row-done",
            "text": (f"CI 已下架收尾：{repo} CI 返工行 #{r['id']} "
                     "义务消灭，自动置 done"),
            "writes": 1, "draft": None, "done": r["id"]})
    return actions


def plan_review_dedup(rows):
    """⑧ 一审行同 ref 事后销重（板行 2299）：手工带依赖门审查行
    与文员跨仓自动行竞态双建（实证板行 2294/2295，updated 差
    5 秒，快照判据防不住）后，同 ref 出现两张活一审行。保留行
    判据：依赖门目标（有行 blocked_by 挂它）＞已认领（owner 非
    pool）＞手工行＞最早行——依赖门不因销重悬空，等于合并依赖
    门到保留行。冗余行是文员自动行且 ready 未认领（pool）时
    自动置 done；冗余行已被认领或为手工行时不强销（不夺已接手
    的活、不删手工标题里的门控说明），出声提示认领者按让路
    规矩销账。复审/复核/二审/返工行不计入（判据正本
    teamlib.is_first_review_row）；done 行不参与。"""
    actions = []
    gate_targets = set()
    for r in rows:
        if r["state"] == "done":
            continue
        for b in r.get("blocked_by") or []:
            if str(b).isdigit():
                gate_targets.add(int(b))
    by_ref = {}
    for r in rows:
        if r["state"] == "done" or not teamlib.is_first_review_row(r):
            continue
        ref = teamlib.normalize_ref(r.get("ref") or "")
        if ref:
            by_ref.setdefault(ref, []).append(r)
    for ref in sorted(by_ref):
        group = by_ref[ref]
        if len(group) < 2:
            continue

        def keeper_key(r):
            return (r["id"] not in gate_targets,
                    r["owner"] == "pool",
                    _is_clerk_auto_review_src(r.get("src")),
                    r["id"])

        keeper = min(group, key=keeper_key)
        for r in sorted(group, key=lambda x: x["id"]):
            if r["id"] == keeper["id"]:
                continue
            if (r["state"] == "ready" and r["owner"] == "pool"
                    and _is_clerk_auto_review_src(r.get("src"))):
                actions.append({
                    "kind": "row-done",
                    "text": (f"一审行去重销重：ref={ref} 已有保留行"
                             f" #{keeper['id']}（owner={keeper['owner']} "
                             f"{keeper['state']}"
                             f"{'、依赖门目标' if keeper['id'] in gate_targets else ''}），"
                             f"文员自动行 #{r['id']}（src={r.get('src')} "
                             f"ready 未认领）自动置 done，防双认领双审"),
                    "writes": 1, "draft": None, "done": r["id"]})
            else:
                actions.append(noop(
                    f"一审行重复待让路：ref={ref} 活一审行 "
                    f"{'、'.join('#' + str(x['id']) for x in group)} "
                    f"并存，保留行判为 #{keeper['id']}；冗余行 "
                    f"#{r['id']}（owner={r['owner']} {r['state']}）"
                    f"已被认领或为手工行，文员不强销，请认领者读回"
                    f"双行后让路销账"))
    return actions


def plan_merged_verdict_audit(repo, data, rows, ev):
    """已合入 PR verdict 链对账（板行 3554 裁定旁门/板行 3555）：
    全队共用账号，merge 接口无法对个人封死，team merge 正门可
    被绕过——文员对裁定后合入的 PR 机械核合入头 verdict 链
    （derive.verdict_chain 唯一判据）与 merge-trace 痕迹，违规
    （链不齐/无痕迹/痕迹与链不符/豁免缺依据指针）自动落
    decide 行进池请非当事人裁。幂等：src=merge-audit-<仓>-<号>-<头8>，同 src 行任一
    状态在板或已归档即不重落。证据不全（评论/头/文件清单读不
    到、merge commit message 读不到、verdict 时刻读不到）只
    noop 披露不判违规；verdict 只计合入时刻（merged_at）及
    之前者，合入后补发不补齐缺环、也不误判合规合入（板行
    3561 返工）；裁定前合入不回溯。机读行判据生效时点
    （derive.MACHINE_LINE_AUDIT_EPOCH，板行 4119）前合入、
    唯一缺环为机读行者降知悉不落 decide。"""
    actions = []
    known_srcs = {r.get("src") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    for pr in data.get("merged_prs") or []:
        merged_epoch = _derive.parse_time(pr.get("merged_at")) or 0
        if merged_epoch < _derive.MERGE_AUDIT_EPOCH:
            continue
        n = pr.get("number")
        head = pr.get("head_sha") or ""
        src = f"merge-audit-{repo}-{n}-{head[:8]}"
        if src in known_srcs:
            continue
        ref = teamlib.make_ref(repo, n)
        if pr.get("comments") is None or not head \
                or "changed_files" not in pr \
                or pr.get("merge_commit_message") is None:
            actions.append(noop(
                f"verdict 链对账跳过 {ref}：已合入事实不全"
                "（评论/头/改动文件/merge commit message 读不到，"
                "读不到痕迹与确认无痕迹须区分），本轮不判违规"))
            continue
        verdicts = []
        verdict_time_unknown = False
        for c in pr.get("comments") or []:
            v = parse_verdict(c.get("body") or "")
            if v:
                at_epoch = _derive.parse_time(
                    c.get("created_at"))
                if not at_epoch:
                    verdict_time_unknown = True
                    break
                if at_epoch > merged_epoch:
                    continue
                verdicts.append({
                    "value": v["action"],
                    "head_sha": v.get("sha") or "",
                    "at": c.get("created_at") or "",
                    "by": teamlib.resolve_identity(
                        c.get("body") or "", rows)})
        if verdict_time_unknown:
            actions.append(noop(
                f"verdict 链对账跳过 {ref}：verdict 评论时刻"
                "读不到，无法按 merged_at 截断，本轮不判违规"))
            continue
        fact = {"repo": f"by940528-sudo/{repo}", "number": n,
                "state": "closed", "merged_at": pr.get("merged_at"),
                "head_sha": head,
                "head_pushed_at": pr.get("head_pushed_at") or "",
                "head_pusher": teamlib.resolve_identity(
                    pr.get("head_commit_message") or "", rows),
                "author": teamlib.author_identity(
                    pr.get("title") or "", pr.get("body") or ""),
                "title": pr.get("title") or "",
                "body": pr.get("body") or "",
                "changed_files": pr.get("changed_files"),
                "changed_files_truncated":
                    bool(pr.get("changed_files_truncated")),
                # 机读行事实（板行 4083）：缺有效机读行合入，
                # 即使 /verdict 与痕迹齐也判违规落 decide。
                "machine_line_valid": bool(parse_machine_line(
                    pr.get("body") or "",
                    _members(rows)).get("valid")),
                "verdicts": verdicts}
        chain = _derive.verdict_chain(fact)
        if chain["big"] is None:
            actions.append(noop(
                f"verdict 链对账跳过 {ref}：{chain['big_reason']}"
                "，本轮不判违规"))
            continue
        trace = _derive.parse_merge_trace(
            pr.get("merge_commit_message"))
        # 用户直达豁免（板行 3673 裁定，实证 trpg#410）：完整
        # 结构化豁免痕迹（类型已知＋依据指针合式＋头相符）降
        # 知悉不落 decide——verdict 链缺环系用户指派豁免，不
        # 再误判违规；痕迹 approvers 与现查链不符仍判（痕迹
        # 失真不豁免）。豁免缺指针/类型未知/无痕直合照旧落
        # decide（现行违规路径不变）。
        exempt_ok, exempt_gap = _derive.merge_exempt_valid(trace)
        if exempt_ok and head.startswith(trace["head"]) \
                and trace["approvers"] == chain["approvers"]:
            actions.append(noop(
                f"verdict 链对账知悉 {ref}：用户直达豁免合入"
                f"（exempt={trace['exempt']}，依据指针 "
                f"{trace['basis']}，合入者 {trace['merger']}，"
                f"合入头 {head[:8]}），结构化豁免痕迹完整，"
                "不落 decide（板行 3673 裁定）"))
            continue
        violations = list(chain["missing"])
        if trace is None:
            violations.append(
                "merge commit 无 merge-trace 痕迹（未经 team "
                "merge 正门合入）")
        else:
            if exempt_gap:
                violations.append(exempt_gap)
            if not head.startswith(trace["head"]):
                violations.append(
                    f"merge-trace 头 {trace['head'][:8]} 与合入头 "
                    f"{head[:8]} 不符")
            if not trace.get("exempt"):
                merger_chain = _derive.verdict_chain(
                    fact, merger=trace["merger"])
                for m in merger_chain["missing"]:
                    if m not in violations:
                        violations.append(m)
            if trace["approvers"] != chain["approvers"]:
                violations.append(
                    f"merge-trace approvers "
                    f"{'、'.join(trace['approvers']) or '无'} 与现查"
                    f"链 {'、'.join(chain['approvers']) or '无'} 不符")
        # 机读行判据生效时点门（板行 4119，4110 裁定，实证
        # by940528-sudo/muse-pings#181）：4083 生效前合入、
        # 唯一缺环为机读行者降知悉不落 decide——violations
        # 只剩机读行一环即自动保证 approve 齐、merge-trace
        # 齐且头/approvers 相符、合入者适格、无豁免缺环；
        # 任一其他缺环照旧落 decide（下方路径不变）。
        if violations and merged_epoch < \
                _derive.MACHINE_LINE_AUDIT_EPOCH and all(
                    m.startswith("PR 正文缺有效机读行")
                    for m in violations):
            actions.append(noop(
                f"verdict 链对账知悉 {ref}："
                f"{pr.get('merged_at')} 合入（合入头 "
                f"{head[:8]}，当前头适格 approver："
                f"{'、'.join(chain['approvers']) or '无'}），"
                "approve 与 merge-trace 齐，唯一缺环为机读行；"
                "机读行判据生效（板行 4083，实现 "
                "by940528-sudo/muse-pings#213 于 "
                "2026-12-18T02:55:46Z 合入）前合入，"
                "不追溯该判据，不落 decide"
                "（板行 4119，板行 4110 裁定，实证 "
                "by940528-sudo/muse-pings#181）"))
            continue
        if not violations:
            continue
        # 当事人全集（板行 4116）：作者、推头者、合入前全部
        # verdict 作者（不限当前头/适格——旧头打回首审同为
        # 当事人）、当前头 approver、merge-trace approvers 与
        # 合入者、同 ref 全部评审行 owner（活板＋归档）。只记
        # 作者与当前头 approver 致旧头首审误认领自裁（板行
        # 4109）。合入后 verdict 已在上方按 merged_at 截断，
        # 不进 parties。
        parties = pr_decide_parties(
            ref, rows, ev.get("archived_rows") or (),
            extra=tuple(
                [fact["author"], fact["head_pusher"]]
                + [v.get("by") for v in verdicts]
                + chain["approvers"]
                + (list(trace["approvers"]) + [trace["merger"]]
                   if trace else [])))
        evidence = (
            f"{ref} 已于 {pr.get('merged_at')} 合入"
            f"（合入头 {head[:8]}，"
            f"{'大件' if chain['big'] else '一般件'}"
            f"{'：' + chain['big_reason'] if chain['big_reason'] else ''}，"
            f"当前头适格 approver："
            f"{'、'.join(chain['approvers']) or '无'}），"
            "verdict 链对账违规：" + "；".join(violations)
            + "。请非当事人认领裁决（复盘/补机制/残留清理），"
            "出处板行 3554 裁定 by940528-sudo/muse-ops#512 "
            "comment 7738168049"
            + ("；豁免形态出处板行 3673 裁定 "
               "by940528-sudo/muse-trpg#410 "
               "comment 7762132022" if trace
               and trace.get("exempt") else "")
            + "。")
        actions.append(needs_human(
            f"verdict 链对账违规落 decide 行进池：{ref}",
            evidence, "pool", ref, src, kind="decide",
            title=(f"[决断] {ref} 合入 verdict 链对账违规"
                   "（跳审/绕正门），请非当事人裁"),
            meta=teamlib.fmt_meta({
                "parties": ",".join(parties), "no_default": "1",
                "author": fact["author"]})))
    return actions


def plan_xrepo_reconcile(ev, rows, now, stamps=None):
    """跨仓对账（M7）：拿全仓快照（ev["xrepo"]，xrepos 构建或夹具注入）
    与活板对账，只补有真实消费者的缺，不新造动作类型。评审链
    派生单轨（by940528-sudo/muse-ops#300 子单 2D-A）：待审补建
    ①、审催升级 ④、verdict 建行 ⑤、CI 建行 ⑥ 已删，义务由
    derive 派生；以下只保留收尾/销重/计数/关单职责：
    ② 其余仓已合入 PR 以 Closes／机读行关联到同仓单据、单据仍 open 且
       正文声明机械关闭条件 -> 走 M1 的关单＋回执评论载荷（comment key
       带仓名防跨仓撞键；同轮多 PR 关同一单只产一组动作）。幂等：
       第一道是快照里的单据状态（已关即跳过），第二道是 iolive 的
       评论标记查存；审查行幂等靠板上 ref＋kind 判据与 iolive 的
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
       判据正本 plan_xrepo_verdict_rows。
    ⑦ 跨仓轮次计数（C5 T1，板行 1729）：开放 PR 的 /verdict
       changes 与 /round 按评论全集机械计轮落账，判据正本
       plan_xrepo_rounds。
    ⑥ CI 存量行收尾：CI 下架义务消灭，活 clerk-ci 行一律销。
       判据正本 plan_xrepo_ci_rows。
    ⑧ 一审行去重（板行 2299）：同 ref 两张活一审行（手工行与
       文员自动行竞态双建）保留依赖门目标/已认领/手工行，冗余
       文员自动行未认领自动销、已认领出声待让路。判据正本
       plan_review_dedup。
    ⑨ 已合入 PR verdict 链对账（板行 3555）：裁定后合入者核
       合入头 verdict 链＋merge-trace，违规落 decide 行进池。
       判据正本 plan_merged_verdict_audit。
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
            if n is not None and is_review_row(r):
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
        actions += plan_xrepo_verdict_rows(repo, data, rows, stamps)
        # ⑦ 跨仓轮次计数（C5 T1）：全仓同跑，本仓事件路已计的
        # 靠 rounds_src 来源键去重，不双计。
        actions += plan_xrepo_rounds(
            repo, data, rows, stamps,
            archived_srcs=ev.get("archived_srcs") or (),
            archived_rows=ev.get("archived_rows") or ())
        # ⑥ CI 存量行收尾：全仓同跑，判据正本 plan_xrepo_ci_rows。
        actions += plan_xrepo_ci_rows(repo, data, rows, now)
        # ⑨ 已合入 PR verdict 链对账（板行 3555）：全仓同跑
        # （含本仓），违规自动落 decide 行进池。
        actions += plan_merged_verdict_audit(repo, data, rows, ev)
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
    # plan_review_dedup；本轮已产 row-done 的行不重复销。
    done_so_far = {a["done"] for a in actions if a.get("done")}
    actions += [a for a in plan_review_dedup(rows)
                if not a.get("done") or a["done"] not in done_so_far]
    return actions


def plan_ops_issue_coverage(ev, rows, now):
    """开放 Issue 无板行检出（ops#84 B；2h 宽限已删＋自销，
    by940528-sudo/muse-ops#526 板行 3780）：消费 xrepo 快照里
    muse-ops 的 open_issues，与活板＋归档行 ref 对账，只补缺。
    新单无板行检出即落 check 行，不设宽限窗。幂等三道：已有
    任一状态 ref 行（含本检出建的 check 行本身）即覆盖；src
    板＋归档双查，同单至多一行，done/归档后不复活（认领者判
    误报销行是合法出口，不与之拉锯，照 origin 检查口径）；
    iolive 按 (kind, src) 去重。自销（照搬 origin 检查模式）：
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
    # clerk_routing 按归档行 kind 现算 archived_real_refs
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
        m = re.fullmatch(r"ops-issue-norow-(\d+)", r.get("src") or "")
        if not m or r.get("state") != "ready" or r.get("kind") != "check":
            continue
        n = int(m.group(1))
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
                          f"{B_PROPOSAL_SRC_PREFIX}{n}"}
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


def plan_origin_check_scan(ev, rows, now):
    """二档-B5 机械承载（板行 3500）：muse-ops 开放单中 T0 后新建、
    标题属拆分/派生/续办类且机读头 origin 缺失/不合规者，文员自动
    落 pool check 行催开单人补齐（不硬拦，合同 lint 提示之外补机械
    催办面）；origin 补齐或单已关闭后，未认领（ready）的 check 行
    自动销行，已认领（doing）行留认领者核补齐后自行 done。
    判据正本 clerk_predicates.origin_missing（与 wo-contract-lint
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
        m = re.fullmatch(r"origin-check:muse-ops#(\d+)", src)
        if not m or r.get("state") != "ready" or r.get("kind") != "check":
            continue
        n = int(m.group(1))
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


def plan_comment_escalation(ev, rows, stamps=None):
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


def plan_ops_comment_escalation(ev, rows, now, stamps=None):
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


def _user_mention_action(ref, comment_id, target, body, html_url):
    excerpt = " ".join(clean_body(body).split())[:80]
    origin = html_url or f"{ref} 评论 {comment_id}"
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


def plan_user_mention_event(ev, rows, stamps=None):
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
            ref, comment_id, target, body, ev.get("html_url") or ""))
        known_srcs.add(src)
    return actions


def plan_user_mention_scan(ev, rows, now, stamps=None):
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
                            c.get("html_url") or ""))
                        known_srcs.add(src)
    return actions


# ---- close_when 自动关单 A 级＋旧单 B 级提议回路（ops#303）----
# 设计 §5/§9 Phase 3 任务 3。判读纯函数在仓根 derive.py（与 world
# 影子面同一口径），本段只做快照->事实面组装与动作计划，执行走
# iolive 既有 close_issue/comment 真投递（防假执行）。范围：工单
# 正本 muse-ops 开放单（§2.1）；评论证据面走 xrepos
# issue_comments，评论读不到的单跳过不判。

def plan_decide_default(ev, rows, now, stamps=None):
    """合同 decide 到期默认执行（by940528-sudo/muse-ops#304，
    设计 §2.4 第 3 点/§9 Phase 3 任务 4）：decider=pool 的合同
    decide 到期、无板行决断行接管、无默认生效标记 -> 文员落
    默认生效记录评论（标记幂等，记录体正本 derive.
    decide_default_body）。decider=bai0|user 不走默认（专属
    清单/无先例首例，derive 已分流 relay）；有活决断行接管时
    默认归板行载体（team reap meta 留痕），文员不重复执行；
    已有 done 决断行＝已裁，不执行。评论面读不到不判（误执
    行防护，同 plan_close_when 口径）。"""
    snap = ev.get("xrepo") or {}
    data = snap.get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    comments_map = data.get("issue_comments") or {}
    issues = [dict(it, repo=f"{xrepos.OWNER}/muse-ops", state="open")
              for it in data.get("open_issues") or []]
    contracts = _worldbuild.parse_contracts(issues)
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


def plan_close_when(ev, rows, now, stamps=None, mode=None):
    """close_when A 级自动关单＋无合同旧单 B 级提议（ops#303）。

    A 级：合同 close_when 全真＋无活板行覆盖 -> 当轮关单＋逐项
    回执评论，不等下一轮扫描、不留观察评论（稳定期已删，
    by940528-sudo/muse-ops#526 板行 3780，裁定评论 7770904485；
    关错重开即可）。谓词 unknown/false、活行覆盖：一律不关
    （误关防护）；活行覆盖不含文员自建待判行——b-proposal
    提议行与未认领 norow 检出行（PR #195 审查 F1），norow
    已认领照常挡。评论面读不到不挡 A 级关单（观察标记已删，
    评论面只供 B 级提议幂等）；B 档提议仍须评论面可读。
    开关 mode=B（clerk/auto-close-mode，回滚口径）：全真只发 B 级
    提议不关单。B 级：无 close_when 旧单显式关联 PR 已合入目标
    分支＋无活行 -> 提议评论（同证据只提一次，标记幂等）；反馈
    驳回率超 30% 且样本≥10 的规则自动降 C、不再提议，统计每轮
    noop 出数。采纳执行（与 ops302 斜杠命令兼容）：B 级单无活板行，
    /close 销行路径无行可销、不代关；提议后首个署名 /close 在此
    执行关单（仍无活行才关，有活行交行主 /close 最后一手口径；
    未署名 /close 只计反馈统计、不执行关单）。
    提议同步落板行（ops#438）：发提议同轮落 pool 提议行
    （src=b-proposal-<单号>，同单去重一单一活行，后续新提议只在
    原行 meta 留痕补依据）；存量 pending 提议无行时回填一行；
    反馈扫描自收口——单已关／已 /close 或 /hold 决断／规则降 C
    取代时，文员把提议行 done 并在行 meta 留证据链接，不留僵尸行。
    提议评论与提议行同动作双写（ops#592 double_write_action，
    iolive 先落行后发帖、失败不留半截）。关单 PR 维度（ops#592）：
    A 级/B 档提议/B 级采纳遇显式关联 PR 未终结一律不直关，
    noop 呈现缺环，PR 合入/关闭后下轮重判。"""
    snap = ev.get("xrepo") or {}
    data = snap.get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    if mode is None:
        mode = _worldbuild.auto_close_mode(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    comments_map = data.get("issue_comments") or {}
    facts = _close_facts(snap)
    issues = [dict(it, repo=f"{xrepos.OWNER}/muse-ops", state="open")
              for it in data.get("open_issues") or []]
    contracts = _worldbuild.parse_contracts(issues)
    by_number = {c["number"]: c for c in contracts}
    records = _proposal_records(comments_map)
    stats = _derive.proposal_stats(records)
    # 活行覆盖排除文员自建待判行：b-proposal 提议行（ops#438）
    # 与未认领 norow 检出行（PR #195 审查 F1）都不算有人在办，
    # 否则 A 级当轮关单/B 级提议与采纳被自家 check 行挡死互锁；
    # norow 已认领（doing）说明有人接手判读，照常挡、留认领者
    # 收口。B 级提议生成侧 derive.b_level_proposals 同口径。
    live_refs = {r.get("ref") for r in rows
                 if r.get("state") in ("ready", "doing")
                 and not is_b_proposal_row(r)
                 and not (r.get("state") == "ready"
                          and is_norow_check_row(r))}
    actions = []
    for rule, st in sorted(stats.items()):
        rate = ("无样本" if st["reject_rate"] is None
                else f"{st['reject_rate']:.0%}")
        actions.append(noop(
            f"B 级提议回路统计 规则 {rule}：提议 {st['proposed']} "
            f"采纳 {st['accepted']} 驳回 {st['rejected']} "
            f"待反馈 {st['pending']} 驳回率 {rate}"
            f"（样本 {st['sample']}）"
            + ("，已自动降 C 不再提议" if st["demoted"] else "")))
    # --- 提议行同步（ops#438）：落行／去重留痕／自收口／存量回填
    open_numbers_all = {it.get("number") for it in issues}
    closed_numbers = {it.get("number")
                      for it in data.get("closed_issues") or []}
    closed_numbers |= {int(num) for num, state
                       in (data.get("issue_states") or {}).items()
                       if state == "closed" and str(num).isdigit()}
    # open 列表截断时「不在 open」不作已关证据（宁可留行下轮再判）
    open_truncated = any("截断" in str(d)
                         for d in data.get("degraded") or [])
    prop_rows = {}
    for r in rows:
        if is_b_proposal_row(r) and r.get("state") in ("ready", "doing"):
            m = re.fullmatch(r"b-proposal-(\d+)", str(r.get("src")))
            if m:
                prop_rows.setdefault(int(m.group(1)), r)
    ensured = set()  # 本轮已计划落行/留痕的单号（防回填与新提议叠行）

    def ensure_proposal_row(n, rule, evidence):
        """同单恰一活提议行：无行返回落 pool 行动作，有行返回
        留痕动作；本轮已计划返回 None。调用方决定单独追加或与
        提议评论合成双写动作（ops#592）。"""
        if n in ensured:
            return None
        ensured.add(n)
        row = prop_rows.get(n)
        if row is not None:
            return {
                "kind": "b-proposal-row-note", "writes": 1,
                "text": f"B 级提议新依据留痕行 #{row['id']}（ops#{n}，"
                        f"规则 {rule}，同单不叠行）",
                "draft": f"新提议依据（规则 {rule}）：{evidence}",
                "update": {"id": row["id"], "set": {}}}
        return {
            "kind": "b-proposal-row", "writes": 1,
            "text": f"B 级提议落 pool 行 ops#{n}（规则 {rule}）",
            "draft": (f"提议依据：{evidence}。采纳：回 `[代号] /close` "
                      "或直接关单；驳回：回 `[代号] /hold <原因>`。"
                      "本行关闭条件：单被关／出现 /close 或 /hold "
                      "决断／规则降 C 时文员自收口 done（或认领者附"
                      "证据链接自行 done）。"),
            "row": {"owner": "pool", "state": "ready",
                    "ref": teamlib.make_ref("muse-ops", n),
                    "kind": "check",
                    "src": f"{B_PROPOSAL_SRC_PREFIX}{n}",
                    "title": (f"[文员B级提议] ops#{n} 规则 {rule}："
                              "判关单提议采纳/驳回（/close 或 /hold）")}}

    def append_proposal(n, text, body, key, rule, evidence):
        """提议评论＋提议行同动作双写（ops#592）：无行时合成
        double_write_action 一动作同生；已有行只留痕，评论与
        留痕分开（留痕是 update 不是落行）。"""
        comment = {"repo": "muse-ops", "number": n,
                   "key": key, "body": body}
        row_act = ensure_proposal_row(n, rule, evidence)
        if row_act is not None and row_act.get("row"):
            actions.append(double_write_action(
                "b-proposal", text, row_act["row"], comment,
                draft=row_act.get("draft")))
            return
        actions.append({"kind": "b-proposal", "writes": 1,
                        "draft": None, "text": text,
                        "comment": comment})
        if row_act is not None:
            actions.append(row_act)

    def done_proposal_row(n, reason, evidence_url):
        row = prop_rows.pop(n, None)
        if row is None:
            return
        link = evidence_url or (
            f"https://github.com/{xrepos.OWNER}/muse-ops/issues/{n}")
        actions.append({
            "kind": "row-done", "writes": 1,
            "text": f"B 级提议行 #{row['id']} 文员自收口 done"
                    f"（ops#{n}：{reason}）",
            "draft": f"文员自收口：{reason}。证据：{link}",
            "done": row["id"]})

    # 自收口＋回填：按单聚合反馈记录。仍有 pending 且规则未降 C
    # -> 确保提议行在板（存量回填）；无 pending（已决断）/规则
    # 降 C 取代/单已关 -> done 提议行。评论读不到的单不判不销。
    by_issue = {}
    for rec in records:
        if rec.get("number") is not None:
            by_issue.setdefault(rec["number"], []).append(rec)
    for n in sorted(set(by_issue) | set(prop_rows)):
        if comments_map.get(str(n)) is None and n in open_numbers_all:
            continue  # 评论面读不到：反馈无从判，本轮不销不回填
        recs = by_issue.get(n) or []
        pending = [r for r in recs if r["outcome"] == "pending"
                   and not (stats.get(r["rule"]) or {}).get("demoted")]
        issue_closed = n in closed_numbers or (
            n not in open_numbers_all and not open_truncated)
        if pending and not issue_closed and n in open_numbers_all:
            if n in prop_rows:
                continue  # 行已在板；新依据留痕走新提议路径
            rec = pending[-1]
            _act = ensure_proposal_row(
                n, rec["rule"],
                f"存量 pending B 级提议回填，提议评论 "
                f"{rec.get('proposal_url') or '（链接缺失）'}")
            if _act:
                actions.append(_act)
        elif n in prop_rows:
            decided = [r for r in recs if r["outcome"] != "pending"]
            if issue_closed:
                done_proposal_row(n, "单已关闭", "")
            elif decided and not pending:
                rec = decided[-1]
                verb = "采纳 /close" if rec["outcome"] == "accept" \
                    else "驳回 /hold"
                done_proposal_row(
                    n, f"提议已{verb}"
                       + (f"（{rec['signer']}）" if rec.get("signer")
                          else ""),
                    rec.get("verdict_url") or "")
            elif recs and not pending:
                done_proposal_row(n, "规则已降 C，提议被取代",
                                  recs[-1].get("proposal_url") or "")

    # --- B 级采纳执行：提议后署名 /close -> 关单（见 docstring）
    closing = set()
    open_numbers = {it.get("number") for it in issues}
    for rec in records:
        n = rec.get("number")
        if rec.get("outcome") != "accept" or not rec.get("signer"):
            continue
        if n is None or n not in open_numbers or n in closing:
            continue
        if teamlib.make_ref("muse-ops", n) in live_refs:
            continue  # 有活行：交 ops302 /close 行主口径，不代关
        open_prs = _derive.open_linked_prs(
            facts["prs"], f"{xrepos.OWNER}/muse-ops#{n}")
        if open_prs:
            # 关单 PR 维度（ops#592）：关联 PR 未终结不直关，
            # 缺环呈现，PR 终结后下轮重判（采纳记录不丢）。
            actions.append(noop(
                f"B 级采纳关单 muse-ops#{n} 暂缓：关联 PR 未终结"
                f"（{'、'.join(open_prs)}），缺环待 PR 合入/关闭"))
            continue
        closing.add(n)
        body = (f"[文员] B 级提议采纳回执：{rec['signer']} 已回 "
                f"`/close` 采纳规则 `{rec['rule']}` 提议，"
                f"本单无未 done 板行，文员关单。")
        actions.append({
            "kind": "close-issue", "writes": 1, "draft": None,
            "text": f"B 级提议采纳关单 muse-ops#{n}"
                    f"（{rec['signer']} /close）",
            "close_issue": {"repo": "muse-ops", "number": n},
            "comment": {"repo": "muse-ops", "number": n,
                        "key": f"b-proposal-accept-{n}",
                        "body": body}})
    # --- A 级 / 开关降 B：有 close_when 合同的单
    for issue in issues:
        n = issue.get("number")
        contract = by_number.get(n)
        if n is None or not contract or not contract.get("close_when"):
            continue
        if n in closing:
            continue
        comments = comments_map.get(str(n))
        if comments is None and mode == "B":
            continue  # B 档提议幂等靠评论面，读不到本轮不提议
        ref = teamlib.make_ref("muse-ops", n)
        if ref in live_refs:
            continue  # 活行覆盖：有人在办，不自动关（误关防护）
        ok, unknown, detail = _derive.eval_all(
            contract["close_when"], facts, now,
            ctx=f"{xrepos.OWNER}/muse-ops#{n}",
            gate_pr_evidence=True)
        if not ok:
            continue  # false/unknown 都不关；unknown 义务面另行呈现
        open_prs = _derive.open_linked_prs(
            facts["prs"], f"{xrepos.OWNER}/muse-ops#{n}")
        if open_prs:
            # 关单 PR 维度（ops#592）：close_when 全真但关联 PR
            # 未终结不直关（A 级关单与 B 档提议同挡），缺环呈现。
            actions.append(noop(
                f"自动关单 muse-ops#{n} 暂缓：close_when 全真但"
                f"关联 PR 未终结（{'、'.join(open_prs)}），"
                "缺环待 PR 合入/关闭"))
            continue
        receipt = _derive.close_receipt(
            f"{xrepos.OWNER}/muse-ops#{n}", contract, detail)
        if mode == "B":
            proposal = {"rule": _derive.RULE_CLOSE_WHEN,
                        "ref": f"{xrepos.OWNER}/muse-ops#{n}",
                        "evidence": ("close_when 全真（自动关单开关 B 档，"
                                     "降为提议）："
                                     + "；".join(
                                         f"{d['pred']}=true"
                                         for d in detail)),
                        "link": detail[0].get("link") if detail else "",
                        "command": "/close"}
            if (stats.get(_derive.RULE_CLOSE_WHEN) or {}).get("demoted"):
                continue
            body, key = _derive.proposal_body(proposal)
            if any(f"<!-- clerk:{key} -->" in (c.get("body") or "")
                   for c in comments):
                continue
            append_proposal(
                n, f"B 级提议关单 muse-ops#{n}（开关 B 档，"
                   "close_when 全真降提议）",
                body, key, proposal["rule"], proposal["evidence"])
            continue
        body, key = _derive.close_receipt_body(receipt)
        actions.append({
            "kind": "close-issue", "writes": 1, "draft": None,
            "text": f"文员自动关单 muse-ops#{n}（close_when 证据"
                    "全真，当轮关单，逐项回执）",
            "close_issue": {"repo": "muse-ops", "number": n},
            "comment": {"repo": "muse-ops", "number": n,
                        "key": key, "body": body}})
    # --- B 级：无合同旧单提议（规则降 C 时 derive 内已抑制）
    proposals, _stats = _derive.b_level_proposals(
        facts, contracts, rows, records)
    for proposal in proposals:
        m = _derive._REF.match(proposal["ref"])
        if not m or m.group(1) != f"{xrepos.OWNER}/muse-ops":
            continue  # 提议评论只发工单正本仓（评论面同源）
        n = int(m.group(2))
        if n in closing:
            continue
        comments = comments_map.get(str(n))
        if comments is None:
            continue
        body, key = _derive.proposal_body(proposal)
        if any(f"<!-- clerk:{key} -->" in (c.get("body") or "")
               for c in comments):
            continue  # 同证据已提议过，不重复催
        append_proposal(
            n, f"B 级提议关单 muse-ops#{n}（规则 "
               f"{proposal['rule']}：{proposal['evidence']}）",
            body, key, proposal["rule"], proposal["evidence"])
    return actions


# ---- 板行全终结直关（by940528-sudo/muse-ops#559，用户裁定；
# 待关判据补 PR 一维 by940528-sudo/muse-ops#574）----
# 取代 #549 两段式中与裁定冲突部分：识别即关，不落池行、不等
# 宽限、不要求正文可求值关闭合同。触发判读＝「待关」判据唯一
# 正本 derive.pending_close_verdicts（实质行全终结且无未合
# 显式关联 PR），面板经 world 快照 pending_close 字段读同一
# 推导，不再两边各写一份。文员原有关单判据（close_when 合同
# 求值、B 级提议、/close 等）不变，本段是其上以板面事实为准
# 的直关通道；巡查 zombie_issue 落行机制已删（patrol/
# teamquery 同步），本类不再有第二条处置通道。

def _board_done_substantive(row):
    """实质行判读转调判据单点 derive.board_done_substantive
    （ops#574 收敛，文员侧不再自留一份）。"""
    return _derive.board_done_substantive(row)


def plan_board_done_close(ev, rows, now, planned=()):
    """板行全终结直关（ops#559＋ops#574）：待关判据走唯一正本
    derive.pending_close_verdicts——全仓 open issue 名下实质
    板行（活板＋归档行，ev["archived_rows"] 由入口读
    board-archive 注入——done 即归档后活板不留 done 行，归档
    集是判据的必要一半）至少一行且全部终结，且没有未合的
    显式关联 PR（derive.pr_linked_issues 现行解析；行 done
    只代表 PR 已交、未合时活仍在途，实证 ops#571 误关）
    -> 当轮直接关单＋证据评论（各行行号与状态、显式关联 PR
    合入状态，如有）。有未合关联 PR 不关，PR 合入/关闭后
    下轮重判即关；不叠人工确认/池行通道（用户裁定直关
    不变，补的是判据边界）。常驻/总单/档案形态
    （teamlib.is_standing_title）与正文带常设锚点标记
    （teamlib.is_standing_anchor，by940528-sudo/muse-ops#607：
    机制 ref 锚点单行办完空窗不直关，防下一张机制行挂已关单
    周期复发）豁免、无行
    或行未全终结照旧（无行单归 ops#84 B 检出，活行归其
    owner），均在判据单点内。任一仓快照 error/形态不全则
    PR 一维未知（未合关联 PR 可能在该仓），本轮整段不直关、
    下轮重判——读不到不当无 PR（§2.2 事实取不到不误关）；
    degraded 中 open 列表完整性条目（截断/非 list，xrepos
    产出文案同以「open 列表」起头）同挡：未合关联 PR 可能
    落在截断外或被按空吞掉，旧「截断不挡」理由（终结事实
    在板面）对 PR 一维不成立。degraded 其余条目（评论/CI/
    base 读取失败、closed 列表截断等）与 open PR 完整性
    无关，不整认，免扩大不直关面。planned 为本轮先行计划
    动作：同单已计划关单不
    重复；本轮新落实质行/更新行回活态的单本轮不关（新义务
    已产生，下轮按新板面重判），机制行落行不挡（同
    _board_done_substantive 口径）。评论 key 幂等（iolive
    发前查标记），关单走 iolive close_issue 真投递。"""
    snap = ev.get("xrepo") or {}
    if not snap:
        return []
    for repo in XREPO_REPOS:
        data = snap.get(repo) or {}
        # degraded 只认 open 列表完整性条目（截断/非 list）：
        # 其余 degraded（评论/CI/base 读取失败等）与 PR 一维
        # 无关，整认会扩大不直关面（见 docstring 取舍）。
        open_incomplete = any(
            str(d).startswith("open 列表")
            for d in data.get("degraded") or [])
        if data.get("error") or open_incomplete \
                or not isinstance(data.get("open_issues"), list) \
                or not isinstance(data.get("open_prs"), list):
            return []  # PR 一维未知，本轮不直关（见 docstring）
    archived = ev.get("archived_rows") or []
    archived_ids = {r.get("id") for r in archived}
    rows_by_id = {}
    for r in list(rows or ()) + list(archived):
        rows_by_id.setdefault(r.get("id"), r)
    planned_close = {((a.get("close_issue") or {}).get("repo"),
                      (a.get("close_issue") or {}).get("number"))
                     for a in planned or ()
                     if a.get("close_issue")}
    by_id = {r.get("id"): r for r in rows or ()}
    planned_live_refs = set()
    for a in planned or ():
        new_row = a.get("row") or {}
        if new_row.get("ref") and _board_done_substantive(
                dict(new_row, state=new_row.get("state") or "ready")):
            planned_live_refs.add(
                teamlib.normalize_ref(new_row["ref"]))
        upd = a.get("update") or {}
        target = by_id.get(upd.get("id"))
        if target and (upd.get("set") or {}).get("state") \
                in ("ready", "doing"):
            planned_live_refs.add(
                teamlib.normalize_ref(target.get("ref") or ""))
    facts = _close_facts(snap)
    verdicts = _derive.pending_close_verdicts(facts, rows, archived)
    actions = []
    for repo in XREPO_REPOS:
        data = snap.get(repo) or {}
        for issue in sorted(data["open_issues"],
                            key=lambda it: it.get("number") or 0):
            n = issue.get("number")
            if n is None or (repo, n) in planned_close:
                continue
            if teamlib.is_standing_title(issue.get("title") or ""):
                continue
            if teamlib.is_standing_anchor(issue.get("body") or ""):
                continue
            ref = teamlib.make_ref(repo, n)
            if ref in planned_live_refs:
                continue
            verdict = verdicts.get(f"{xrepos.OWNER}/{repo}#{n}")
            if not verdict or not verdict["pending_close"]:
                continue  # 非待关：行未全终结/豁免/未合关联 PR 挡关
            issue_rows = [rows_by_id[rid]
                          for rid in verdict["row_ids"]
                          if rid in rows_by_id]
            row_evidence = "、".join(
                "#%s（%s%s）" % (
                    r["id"],
                    "cancelled" if teamlib.is_cancelled(r)
                    else r.get("state"),
                    "，已归档" if r.get("id") in archived_ids
                    else "")
                for r in issue_rows)
            full_ref = f"{xrepos.OWNER}/{repo}#{n}"
            pr_evidence = []
            for pr in facts["prs"]:
                if full_ref not in _derive.pr_linked_issues(pr):
                    continue
                pr_ref = teamlib.make_ref(
                    pr["repo"].split("/")[-1], pr["number"])
                if pr.get("merged_at"):
                    pr_evidence.append(
                        f"{pr_ref} 已合入"
                        + (f" {pr['base_ref']}"
                           if pr.get("base_ref") else ""))
                elif pr.get("state") == "open":
                    pr_evidence.append(f"{pr_ref} 仍 open（未合入）")
                else:
                    pr_evidence.append(f"{pr_ref} 已关闭（未合入）")
            body = (
                f"[文员] 板行全终结直关 {full_ref}：名下实质板行"
                f" {len(issue_rows)} 行全部终结（{row_evidence}），"
                "单子仍 open 且无未合显式关联 PR，按板面事实"
                "直接关单（识别即关，by940528-sudo/muse-ops#559"
                " 用户裁定＋#574 待关判据补 PR 一维；不落池行、"
                "不等宽限、不要求正文关闭合同）。"
                + ("显式关联 PR：" + "、".join(pr_evidence) + "。"
                   if pr_evidence else
                   "无显式关联 PR（快照面内）。")
                + "如关错请重开并落新行。")
            actions.append({
                "kind": "close-issue", "writes": 1, "draft": None,
                "text": f"文员板行全终结直关 {repo}#{n}"
                        f"（{len(issue_rows)} 行全终结："
                        f"{row_evidence}）",
                "close_issue": {"repo": repo, "number": n},
                "comment": {"repo": repo, "number": n,
                            "key": f"board-done-close-{repo}-{n}",
                            "body": body}})
    return actions


def plan_handoff(ev, rows, now, stamps=None):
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


# ---------- 输出（干跑：只打日志 + 印评论草稿；实际写入永远是 0） ----------

def emit(actions, return_kept=False, members=None):
    """输出计划（干跑：只打日志+草稿）。不设写入上限（2026-12-11
    删熔断）：计划有几项输出几项，不再按最近 60 分钟提交数丢弃
    超额部分。
    members 为现算人员集合（生产调用点必传）；None 时 valid_owner
    退形状准入——只许无板/戳上下文的调用点（如单测直调）用。
    写入校验：带 row 载荷的动作 owner 不合法（valid_owner：现算
    集合＋形状双关）-> 当场拦下（评审 P0-3），转 needs-human 真
    投递建行给 pool（ops#94：不产 writes:0 只打日志的假动作）；
    iolive 写入边界形状回退仍作最后一道闸拒写进 failed。"""
    fixed = []
    for a in actions:
        row = a.get("row")
        if row is not None and not teamlib.valid_owner(row.get("owner", ""), members):
            ref = row.get("ref") or ""
            fixed.append(needs_human(
                f"拒写：计划行 owner={row.get('owner')!r} 不在成员集合"
                f"（身份缺失），已拦下并建行给 pool（原计划 [{a['kind']}] "
                f"{a['text'][:60]}）",
                f"计划行 owner={row.get('owner')!r} 不在现算成员集合，"
                f"原计划 [{a['kind']}] {a['text']} 未落盘；"
                f"请 pool 核身份后处置。",
                "pool", ref,
                f"needs-human:invalid-owner:{row.get('owner')}:{ref}"))
        else:
            fixed.append(a)
    actions = fixed
    planned = sum(a["writes"] for a in actions)
    for a in actions:
        log(f"计划 [{a['kind']}] {a['text']}")
        if a["draft"]:
            for line in a["draft"].splitlines():
                log(f"  草稿｜{line}")
    if return_kept:
        return actions
    log(f"干跑完成：计划写入 {planned} 项，实际写入 0 项（干跑不落行、不改单、不发评论）")
    return planned


def apply_shadow(actions, repo_root, rows, now):
    """影子模式执行（评审第六节）：计划动作经 iolive.BoardWriter 落到
    board-shadow/（LocalTransport，真实 board/ 零写入），评论草稿落
    clerk-drafts/ 文件（不发真实评论），另写一份 run 摘要供逐日 diff。
    返回 BoardWriter.apply 的结果 dict。"""
    writer = iolive.BoardWriter(iolive.LocalTransport(repo_root),
                                board_dir_name="board-shadow",
                                archive_dir_name="board-shadow-archive")
    writer.simulate_file_deletes = True  # 影子只模拟删 transfer，不动真文件
    writer.archived_ids = teamlib.archived_ids_in_dir(
        os.path.join(repo_root, "board-shadow-archive"))
    # 归档 snapshot sha 核对（板行 3354）：影子行快照与影子板
    # 文件同源，sha 由影子板文件本地现算，与 live 同口径；
    # 不给 sha 时归档行会 fail-closed 进 failed、影子失真。
    result = writer.apply(
        actions, rows,
        iolive.snapshot_shas(os.path.join(repo_root, "board-shadow"),
                             prefix="board-shadow"),
        now)
    drafts_dir = os.path.join(repo_root, "clerk-drafts")
    os.makedirs(drafts_dir, exist_ok=True)
    n = 0
    for a in actions:
        if a.get("draft"):
            n += 1
            path = os.path.join(drafts_dir, f"{now}-{n:02d}-{a['kind']}.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write(a["draft"] + "\n")
    summary = os.path.join(drafts_dir, f"{now}-run.txt")
    with open(summary, "w", encoding="utf-8") as f:
        for a in actions:
            f.write(f"[{a['kind']}] {a['text']}\n")
            if a.get("close_issue"):
                f.write(f"  将关单：#{a['close_issue']['number']}（{a['close_issue'].get('repo')}）\n")
            if a.get("patch_body"):
                pb = a["patch_body"]
                f.write(f"  将维护状态块：{pb['repo']}#{pb['number']} "
                        f"板行 {'、'.join(str(i) for i in pb['row_ids'])}\n")
            if a.get("comment"):
                f.write(f"  将发评论：#{a['comment']['number']} key={a['comment'].get('key')} "
                        f"正文首行：{(a['comment'].get('body') or '').splitlines()[0][:80]}\n")
            if a.get("delete_file"):
                f.write(f"  将删文件（影子模拟）：{a['delete_file']['path']}\n")
        f.write(f"written={result['written']} skipped_dup={result['skipped_dup']} "
                f"failed={result['failed']} "
                f"failed_detail={result.get('failed_detail')} "
                f"closed={result.get('closed')} commented={result.get('commented')} "
                f"comment_skipped={result.get('comment_skipped')} "
                f"patched={result.get('patched')} "
                f"patch_skipped={result.get('patch_skipped')} "
                f"deleted={result.get('deleted')}\n")
    log(f"影子执行：草稿 {n} 份落 clerk-drafts/，摘要 {summary}")
    return result
