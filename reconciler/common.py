#!/usr/bin/env python3
"""reconciler 公共动作件（ops#653）：noop/needs-human/板视图/状态块/emit 与 REST 计数捎带，各类 reconciler 共用。"""

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import teamlib  # noqa: E402
import bookkeep  # noqa: E402
import store  # noqa: E402
from rules.predicates import (  # noqa: E402 判据单点
    log, jst, _round_src_key,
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
    在 gh.transport 收口纯本地完成，本函数读进程内快照，
    另以 clerk-pat 凭据直读一次 /rate_limit 作单桶读数
    （ops#807，该端点不计 core 额度）。每轮打结构化日志行 REST_COUNTS；schedule live 轮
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
    # 文档读数单桶契约（ops#807）：readings 只许 clerk-pat 凭据
    # 直读 /rate_limit 的单条 core 读数；快照包络混有 actions-
    # token、graphql 与同池不同端点族子桶，整包入档曾拼出假
    # 曲线，禁止发射。探针失败发空 readings 并披露状态，
    # last_* 同源探针，无探针为 None，不留无池别裸标量冒充。
    # 探针先行，其自身调用进随后快照分桶，计数不漏。
    try:
        from gh import transport
        probe = None
        if os.environ.get("CLERK_GH_TOKEN"):
            probe = transport.probe_core_reading(
                "clerk-pat", "clerk", auth="env:CLERK_GH_TOKEN",
                auth_label="clerk-pat")
        snap = transport.snapshot_counts()
    except Exception as e:
        log(f"REST 打点快照读取失败（{type(e).__name__}: {e}），本轮不捎带")
        return None
    readings, probe_status = transport.single_doc_readings(
        probe, "clerk-pat", "clerk")
    only = readings[0] if readings else {}
    doc = {"generated_at": now, "source": "clerk", "event": ev_type,
           "mode": mode, "buckets": snap["buckets"],
           "total": snap["total"],
           "pool": "clerk-pat",
           "last_used": only.get("used"),
           "last_remaining": only.get("remaining"),
           # GraphQL 池单列（by940528-sudo/muse-ops#452 挪池），不进 REST total/分桶
           "graphql_total": snap.get("graphql_total", 0),
           # 增量区间（ops#488 板行 3679）：对账按区间分摊归窗，
           # 同一 generated_at 快照重复读入由对账侧幂等去重。
           "interval_start": snap.get("interval_start"),
           "interval_end": snap.get("interval_end"),
           "last_reset": only.get("reset"),
           "readings": readings,
           "readings_probe": probe_status,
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
            repo = os.environ.get("GITHUB_REPOSITORY",
                                  "by940528-sudo/muse-pings")
            store.Store(store.RestBackend(), repo=repo).write_file(
                "metrics/rest-clerk.json", text,
                "[clerk] rest counts schedule (ops#437)",
                branch="main", retries=1,
                on_retry=lambda *a: None)
        except Exception as e:
            log(f"REST 打点写回仓异常（{type(e).__name__}: {e}），"
                "本轮只留日志行")
    if write_clock:
        # 事件轮计数随冷却时钟文件同批落仓（ops#679）：此前
        # 事件轮只进 Actions 日志、采集侧读不到，是 clerk-pat
        # 残差未归因大头之一；时钟文件本就要写，不新增提交。
        # 采集侧读 last-full-scan.json 的 rest_counts 入账，
        # 与 rest-clerk.json 同形、幂等键去重防重复读入。
        clock_text = json.dumps(
            {"last_full_scan_at": now, "rest_counts": doc},
            sort_keys=True) + "\n"
        try:
            path = os.path.join(repo_root, "metrics",
                                "last-full-scan.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(clock_text)
        except OSError as e:
            log(f"冷却时钟文件写入失败（{e}），本轮只留日志行")
        try:
            repo = os.environ.get("GITHUB_REPOSITORY",
                                  "by940528-sudo/muse-pings")
            store.Store(store.RestBackend(), repo=repo).write_file(
                "metrics/last-full-scan.json", clock_text,
                "[clerk] full scan clock (ops#563)",
                branch="main", retries=1,
                on_retry=lambda *a: None)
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

    返回单个动作同时带 row 与 comment 载荷，reconciler.apply 执行先落行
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
    """needs-human 真投递（ops#94）：带 row 载荷，live 经
    ActionApplier 真建板行给 owner（draft 进新行 meta.note），同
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
    """板视图动作（M1）：草稿即给人看的回执评论载荷——live 经 reconciler.apply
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
    写）。动作只带目标指针，reconciler.apply 写入前重读正文再拼（防覆盖人工
    同期改帖）；body 快照仅作 planner 侧判据。"""
    ids = bookkeep.pointer_ids(rows_for_ref)
    if not ids:
        return None  # 板上无行则指针无所指，不编造（建行归其他机制）
    # blocked_by/next 与呈现所需 meta 子集一并入快照：板况段要显
    # 等谁、预期等待、进度与下一步，apply 重拼只吃快照，漏带则单面
    # 永远只有 owner/state；不带整段 meta。
    rows_snap = []
    for r in rows_for_ref:
        meta = teamlib.parse_meta(r.get("meta") or "")
        slim = {k: meta[k] for k in (
            "expected_wait_until", "progress_stage", "progress_done",
            "progress_total") if meta.get(k)}
        rows_snap.append({"id": r["id"], "owner": r.get("owner"),
                          "state": r.get("state"),
                          "blocked_by": list(r.get("blocked_by") or []),
                          "next": r.get("next") or "",
                          "meta": teamlib.fmt_meta(slim)})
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
    gid = (f"rounds-{ev['repo']}-{ev['number']}-"
           f"{ev.get('idem_key') or _round_src_key(ev)}")
    for a in actions:
        if a.get("writes"):
            a["group"] = gid
    return actions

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
    reconciler.apply 写入边界形状回退仍作最后一道闸拒写进 failed。"""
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
