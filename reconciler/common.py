#!/usr/bin/env python3
"""reconciler 公共动作件（ops#653）：noop/needs-human/板视图/状态块/emit 与 REST 计数捎带，各类 reconciler 共用。"""

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import boardactivity  # noqa: E402 派生收口行落点判据单点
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


def _gm_counts(value):
    """gm 段计数表清洗：只认 {str: 非负 int}，其余丢弃不猜。"""
    out = {}
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str) and isinstance(v, int) \
                    and not isinstance(v, bool) and v > 0:
                out[k] = v
    return out


def _gm_legs(value):
    """legs_present 表清洗：只认 {actor: 正 int 时刻}，其余
    丢弃不猜（与 _gm_counts 同口径，但零花费腿的 present
    登记本身不是计数，不因计数为零被丢弃）。"""
    out = {}
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str) and k and isinstance(v, int) \
                    and not isinstance(v, bool) and v > 0:
                out[k] = v
    return out


def _gm_registered(counts):
    """发射边界过滤（未登记桶停发裁定）：文员文档只发已登记桶
    segments。登记表正本是监控侧 DEFAULT_POOL_BY_LABEL
    （member/clerk-pat 同归单池 account；tssl-org 已退出计数、
    不在登记表）；actions-token 等未登记桶
    无权威 readings、建不了池，停发其 segments，免采集侧
    逐轮隔离噪音。本地账本的标签绑定与计数不在此动（审计
    切分保留），监控侧未登记隔离逻辑亦保留不动——本过滤
    只收窄发射面，不放行任何未登记桶入池。键形
    <reset>|<label>|<category>，label 不在登记表（含键形
    残缺）一律不发。"""
    from gitmonitor.collector import DEFAULT_POOL_BY_LABEL
    out = {}
    for k, v in counts.items():
        parts = k.split("|")
        if len(parts) > 1 and parts[1] in DEFAULT_POOL_BY_LABEL:
            out[k] = v
    return out


def _gm_cumulative(repo_root, snap):
    """本轮账本快照 -> 真累计 segments/quarantine。

    Actions 每轮 fresh checkout、.gm-ledger.json 不跨轮保留，
    snap 只是本轮计数；workflow 已 restore 上一份
    metrics/rest-clerk.json 到工作区，以其 gm 段为基数累加，
    采集侧累计差分才不丢数。旧 schema（无 gm 段）/cutover 首轮
    基数 0，历史不迁移。发射 doc 另记 ledger_segments/
    ledger_quarantine/ledger_interval_start（本轮账本自身量）：
    同一账本重复发射（账本跨轮保留或同轮重发）时基数=
    上一份累计-上一份账本量，不重复累加；fresh 账本则整份
    上一累计作基数。无 ledger_* 的旧新-schema doc：账本
    interval_start 不晚于其 generated_at 视为同一账本已入账、
    基数 0，否则按 fresh 累加。

    发射边界过滤（未登记桶停发裁定）在此一并落：上一份
    segments/ledger_segments 与本轮 snap 三处同过
    _gm_registered，未登记键不进累计、不进 ledger_segments，
    旧文档里残留的未登记键 restore 后不复活；clerk-pat
    基数扣账逻辑只在已登记键上算，不双计、不回退。"""
    prev_doc, prev_gm = {}, {}
    try:
        with open(os.path.join(repo_root, "metrics",
                               "rest-clerk.json"),
                  encoding="utf-8") as f:
            prev_doc = json.load(f)
        if isinstance(prev_doc, dict) \
                and isinstance(prev_doc.get("gm"), dict):
            prev_gm = prev_doc["gm"]
    except Exception:
        prev_doc, prev_gm = {}, {}
    prev_segments = _gm_registered(_gm_counts(prev_gm.get("segments")))
    prev_ledger = _gm_registered(
        _gm_counts(prev_gm.get("ledger_segments")))
    prev_quarantine = prev_gm.get("quarantine")
    prev_quarantine = prev_quarantine if isinstance(
        prev_quarantine, int) and not isinstance(
        prev_quarantine, bool) and prev_quarantine > 0 else 0
    prev_ledger_q = prev_gm.get("ledger_quarantine")
    prev_ledger_q = prev_ledger_q if isinstance(
        prev_ledger_q, int) and not isinstance(
        prev_ledger_q, bool) and prev_ledger_q > 0 else 0
    snap_segments = _gm_registered(_gm_counts(snap.get("segments")))
    snap_quarantine = snap.get("quarantine")
    snap_quarantine = snap_quarantine if isinstance(
        snap_quarantine, int) and not isinstance(
        snap_quarantine, bool) and snap_quarantine > 0 else 0
    same_ledger = (
        bool(prev_gm.get("ledger_id"))
        and prev_gm.get("ledger_id") == snap.get("ledger_id")
        and all(snap_segments.get(k, 0) >= v
                for k, v in prev_ledger.items())
        and snap_quarantine >= prev_ledger_q)
    if same_ledger:
        base = {k: v - prev_ledger.get(k, 0)
                for k, v in prev_segments.items()
                if v > prev_ledger.get(k, 0)}
        base_q = max(0, prev_quarantine - prev_ledger_q)
    elif prev_segments and "ledger_segments" not in prev_gm \
            and snap.get("interval_start") is not None \
            and isinstance(prev_doc.get("generated_at"), int) \
            and snap["interval_start"] <= prev_doc["generated_at"]:
        base, base_q = {}, 0
    else:
        base, base_q = prev_segments, prev_quarantine
    segments = dict(base)
    for k, v in snap_segments.items():
        segments[k] = segments.get(k, 0) + v
    # legs_present 跨发射携带：上一份 doc 的登记时刻与本账本登记取较新者，
    # 任一腿零花费也持续 present 且时刻可判新旧（接线断裂
    # 后时刻停滞可查，不冒充新鲜）；只带 present 事实，
    # 不进 segments/cum，总量与未归因不变。
    legs_present = _gm_legs(prev_gm.get("legs_present"))
    for k, v in _gm_legs(snap.get("legs_present")).items():
        legs_present[k] = max(legs_present.get(k, 0), v)
    interval_start = prev_gm.get("interval_start") \
        if prev_segments else None
    return {"segments": dict(sorted(segments.items())),
            "quarantine": base_q + snap_quarantine,
            "interval_start": interval_start
            if interval_start is not None
            else snap.get("interval_start"),
            "ledger_segments": snap_segments,
            "ledger_quarantine": snap_quarantine,
            "legs_present": dict(sorted(legs_present.items())),
            "ledger_id": snap.get("ledger_id")}


def emit_gm(repo_root, ev_type, mode, now, full_scan=True):
    """文员 gm 发射（Git 监控切换裁定一/二过渡态）：同形状聚合计数
    （clerk-pat 池内按 segment 键 actor 段分 clerk/patrol/world
    三进程，三进程共用账本文件，workflow 末尾统一
    发射一轮才齐；segments 只含已登记标签、现为 clerk-pat，
    actions-token 等未登记桶按停发裁定不发——本地账本
    计数保留、采集侧隔离逻辑保留）写入 metrics/rest-clerk.json
    新 schema 的 gm 段，带区间与累计；事件轮与 schedule 轮同写。
    累计以 restore 的上一份 gm 段为基数（_gm_cumulative），
    Actions fresh 账本下亦为真累计。过渡态 clerk 读数同文件
    运输（clerk_reading，probe 直读）。last-full-scan.json 只
    保留冷却时钟键。失败只记日志。"""
    try:
        from gh import transport
        probe = None
        probe_b = None
        if os.environ.get("CLERK_GH_TOKEN"):
            probe = transport.probe_core_reading(
                "clerk-pat", "clerk", auth="env:CLERK_GH_TOKEN",
                auth_label="clerk-pat")
            # 第二计数器读数：/rate_limit 只报一个
            # 计数器，另一计数器的总量靠 issues 探针响应头。
            probe_b = transport.probe_counter_b_reading(
                "clerk-pat", "clerk", auth="env:CLERK_GH_TOKEN",
                auth_label="clerk-pat")
        snap = transport.gm_snapshot()
    except Exception as e:
        log(f"gm 快照读取失败（{type(e).__name__}: {e}），本轮不发射")
        return None
    try:
        cumulative = _gm_cumulative(repo_root, snap)
    except Exception as e:
        log(f"gm 累计失败（{type(e).__name__}: {e}），本轮不发射")
        return None
    segments = cumulative["segments"]
    clerk_cum = sum(v for k, v in segments.items()
                    if k.split("|")[1:2] == ["clerk-pat"])
    doc = {"generated_at": now, "source": "clerk", "event": ev_type,
           "mode": mode,
           "last_full_scan_at": now if full_scan
           else _prev_full_scan_at(repo_root),
           "gm": {"actor": "clerk",
                  # actors = 有计数段的 actor ∪ legs_present
                  # 登记腿：零花费腿（如 patrol）也显式
                  # present，不靠凑计数段（不改 cum/总量）。
                  "actors": sorted({
                      (k.split("|")[2]
                       if len(k.split("|")) == 4 else "clerk")
                      for k in segments
                      if k.split("|")[1:2] == ["clerk-pat"]}
                      | set(cumulative["legs_present"])),
                  "legs_present": cumulative["legs_present"],
                  "segments": segments,
                  "cum": clerk_cum,
                  "quarantine": cumulative["quarantine"],
                  "interval_start": cumulative["interval_start"],
                  "interval_end": snap["interval_end"],
                  "ledger_segments": cumulative["ledger_segments"],
                  # 未归因定位面：本 job 账本全标签段
                  # （含停发的 actions-token）与每计数器 used
                  # 跨度。segments 发射口径不变（只发已登记桶）；
                  # 这两项只作逐 job 对账证据：used 跨度减同
                  # reset|标签段合计 = job 内同令牌未入账量，
                  # 全标签段则判未入账是否只是标签过滤所致。
                  "ledger_segments_all": dict(sorted(
                      (snap.get("segments") or {}).items())),
                  "ledger_used_range": snap.get("used_range") or {},
                  "ledger_quarantine":
                      cumulative["ledger_quarantine"],
                  "ledger_id": cumulative["ledger_id"]},
           "clerk_reading": probe,
           "clerk_reading_b": probe_b}
    if mode != "live":
        log("GM_EMIT " + json.dumps(doc, ensure_ascii=False,
                                     sort_keys=True))
        return doc
    repo = os.environ.get("GITHUB_REPOSITORY",
                          "by940528-sudo/muse-pings")
    text = json.dumps(doc, ensure_ascii=False, sort_keys=True) + "\n"
    try:
        path = os.path.join(repo_root, "metrics", "rest-clerk.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        store.Store(store.RestBackend(), repo=repo).write_file(
            "metrics/rest-clerk.json", text,
            "[clerk] gm segments (ops#810)", branch="main",
            retries=1, on_retry=lambda *a: None)
    except Exception as e:
        log(f"gm 写回仓异常（{type(e).__name__}: {e}），本轮只留日志行")
    if full_scan and ev_type != "schedule":
        clock_text = json.dumps({"last_full_scan_at": now},
                                sort_keys=True) + "\n"
        try:
            path = os.path.join(repo_root, "metrics",
                                "last-full-scan.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(clock_text)
            store.Store(store.RestBackend(), repo=repo).write_file(
                "metrics/last-full-scan.json", clock_text,
                "[clerk] full scan clock (ops#563)", branch="main",
                retries=1, on_retry=lambda *a: None)
        except Exception as e:
            log(f"冷却时钟写回仓异常（{type(e).__name__}: {e}），"
                "下一轮可能重复全量")
    log("GM_EMIT " + json.dumps(doc, ensure_ascii=False,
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
    reconciler.apply 写入边界形状回退仍作最后一道闸拒写进 failed。
    派生收口核查行落点同走 boardactivity.derived_closure_owner
    单点兜底：生成端漏改或新增派生面时，落盘前仍改落 pool。"""
    fixed = []
    for a in actions:
        row = a.get("row")
        if row is not None and a.get("kind") == "check-closure-row":
            routed = boardactivity.derived_closure_owner(
                row.get("owner", ""))
            if routed != row.get("owner", ""):
                a = dict(a, row=dict(row, owner=routed),
                         text=a["text"] + "（emit 兜底：收口核查"
                         "不落 bai0、改落 pool）")
                row = a["row"]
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
