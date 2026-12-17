#!/usr/bin/env python3
"""teamquery — 查询面用例层：把 boardsnap 快照＋boardhist 历史＋
ghread 状态拼成结构化结果 dict，文本与 --json 由同一 dict 格式化
（EXP-0012，禁止两条拼装路径）。本层不做 I/O：快照、版本、GitHub
状态都由调用方（team CLI）备好传入，判读口径全在 teamgraph。

结果 dict 通用字段：schema（teamlib.QUERY_SCHEMA_VER）、kind、
generated_at（epoch）、disclosures（坏行/读不到/缺省项计数披露，
工程原则 18：被丢弃的数据必须计数）。
"""
import teamgraph
import teamlib

# --json 口径自 QUERY_SCHEMA_VER=1 定版（第 4 步）：五命令
# （find/show/chain/stuck/load）的结果 dict 字段只增不改义，
# 口径变更必须递增 teamlib.QUERY_SCHEMA_VER 并在此注明。
# QUERY_SCHEMA_VER=15（by940528-sudo/muse-ops#549 板行 3973）：zombie_issue finding 增 entity_title，patrol 按单落 pool 收尾行（src=patrol-zombie-issue:<ref>）不再只进聚合巡查行；档案豁免改标题形态判读（teamlib.is_archive_title），子串「档案」误豁免整类修复；行全终结含 cancelled 残留态。
# QUERY_SCHEMA_VER=14（by940528-sudo/muse-ops#379 板行 3834 方案 C）：stuck findings 新增 title_gate_mismatch 类（存量未 done 行标题门控声明与 blocked_by/hold 机读门控不一致，判据单点 teamlib.title_gate_errors 与 add/gate 落行校验同调；引号段/已终结前置/decide·check 描述性弱触发/广播行豁免同落行端口径）（原 12 号与 main 的 by940528-sudo/muse-ops#537 板行 3830 撞号顺延 13，又与 main 的 by940528-sudo/muse-pings#201 板行 3832 的 13 撞号，顺延 14）
# QUERY_SCHEMA_VER=13（by940528-sudo/muse-ops#379 板行 3832）：stuck 时延预算降级，disclosures 新增 unknown_segments（预算耗尽/在途超时未读段清单，含本地 ages 段）/budget_sec/elapsed_sec/xrepo_degraded；逐 ref 查询面走 teamlib.stuck_gh_query_refs 全 kind（不打掉反向僵尸）；字段只增。
# QUERY_SCHEMA_VER=12（by940528-sudo/muse-ops#537 板行 3830）：stuck findings 新增 closed_issue_open_rows 类（反向僵尸：issue 已 closed 名下仍有 ready/doing 实质行，patrol 按单落 pool 收尾行）；stale_unblocked 接 patrol 按行自动落检查行（不再只进聚合巡查行）；板侧 finding 增 ref 字段。
# QUERY_SCHEMA_VER=11（by940528-sudo/muse-ops#526 板行 3780）：广播行 24h 预期等待窗删除，落行后下一轮即报 ready_unclaimed，expected_waiting 恒空（字段保留）、broadcast_deadline 撤。
# QUERY_SCHEMA_VER=10（by940528-sudo/muse-ops#526 板行 3707）：等待期功能删除，stuck 撤 long_pure_wait 类、expected_waiting 只剩广播行项（无 not_before 字段）。
# QUERY_SCHEMA_VER=9（by940528-sudo/muse-ops#499 板行 3417）：stuck
# findings 新增 stale_entity 类（非阻塞单/PR 最后更新超 3 小时，
# 单/PR 级含无行单；patrol 按对象落 pool 检查行）。
# QUERY_SCHEMA_VER=8（by940528-sudo/muse-ops#300 板行 3053）：stuck 撤
# pr_no_review_row/pr_changes_no_rework/pr_head_no_review 三类与
# pr_facts_unknown 披露，derive 义务替代呈现。
# QUERY_SCHEMA_VER=7（by940528-sudo/muse-ops#379 板行 2365）：stuck findings 新增 zombie_issue 类（板行全 done 但 issue 仍 open，巡检读单范围补僵尸单）；旧 done 行 board_gh_conflict 逐行判据（只认 work/review kind、24h-30d 窗）由本类整类取代，disclosures 撤 gh_done_window_days。
# QUERY_SCHEMA_VER=6（by940528-sudo/muse-ops#379 板行 2330）：stuck findings 新增 long_pure_wait/stale_unblocked 两类，expected_waiting 只收 3 小时内或带批准出处的 not_before 并增 not_before_approved 字段
# QUERY_SCHEMA_VER=5（by940528-sudo/muse-ops#286 板行 1912/1924）：expected_waiting 增
#   广播行项（kind=broadcast、broadcast_deadline，超 24h 再报）
# QUERY_SCHEMA_VER=4（ops#286 板行 1808）：stuck 增 expected_waiting
# 单列段（预期等待，不计 count）；dangling_block 跳过 done 行。
# QUERY_SCHEMA_VER=3（ops#261 Phase 0）：stuck findings 新增
# blocker_idle 类别，row_view 增 branch/next/wo，字段只增不改义。


def _fmt_dur(sec):
    """秒 -> 人类可读时长（2h13m / 3d4h / 45m / 30s）。"""
    if sec is None:
        return "unknown"
    sec = int(sec)
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}m"
    if sec < 86400:
        return f"{sec // 3600}h{(sec % 3600) // 60:02d}m"
    return f"{sec // 86400}d{(sec % 86400) // 3600}h"


def _fmt_ts(epoch):
    if not epoch:
        return "unknown"
    import time
    return time.strftime("%m-%d %H:%M", time.gmtime(int(epoch) + 9 * 3600))


def row_view(index, row, now):
    """行 -> 展示用结构化 dict（find/show/load 明细共用）。"""
    by_id = index["by_id"]
    blocked = []
    for b in row.get("blocked_by") or ():
        if isinstance(b, int):
            tgt = by_id.get(b)
            if tgt is not None:
                status = ("resolved" if teamlib.blocked_resolved(
                    [b], by_id, index.get("archived_ids") or ())
                    else "open")
            elif b in index["archived_ids"]:
                status = "resolved"
            else:
                status = "dangling"
            blocked.append({"id": b, "status": status,
                            "owner": (tgt or {}).get("owner"),
                            "state": (tgt or {}).get("state")})
        else:
            blocked.append({"text": str(b), "status": "external"})
    dts = teamgraph.dispatched_ts(row)
    return {
        "id": row["id"], "owner": row["owner"], "state": row["state"],
        "gen": row.get("gen"), "kind": row.get("kind") or "",
        "ref": row.get("ref") or "", "title": row.get("title") or "",
        "archived": bool(row.get("archived")),
        "lease_until": row.get("lease_until") or 0,
        "lease_left_sec": (max(0, row["lease_until"] - now)
                           if row.get("lease_until") else None),
        "dispatched_ts": dts or None,
        "blocked": blocked,
        "due": row.get("due") or 0,
        "updated": row.get("updated") or 0,
        "branch": row.get("branch") or "",
        "next": row.get("next") or "",
        "wo": row.get("wo") or "",
    }


def _base(kind, snap, now):
    return {"schema": teamlib.QUERY_SCHEMA_VER, "kind": kind,
            "generated_at": now,
            "disclosures": {"bad_board_files": len(snap["bad_files"]),
                            "bad_files": list(snap["bad_files"])}}


# ---------- find ----------

import re as _re

_URL_RE = _re.compile(r"github\.com/[^/]+/([^/]+)/(?:issues|pull)/(\d+)")


def resolve_query(snap, query):
    """查询消歧（设计稿四节 1，按序）：URL -> ref；规范 ref -> 该 ref
    全部行＋实体；裸数字 -> 先行号、无此行再按 ref 号跨仓；其余 ->
    关键词（标题子串 ∪ ref 子串）。返回 {mode, row_ids, refs}。"""
    q = (query or "").strip()
    m = _URL_RE.search(q)
    if m and m.group(1) in teamlib.REPO_FULL.values():
        ref = teamlib.make_ref(m.group(1), int(m.group(2)))
        return {"mode": "url", "refs": [ref],
                "row_ids": [r["id"] for r in snap["all_rows"]
                            if r.get("ref") == ref]}
    pr = teamlib.parse_ref(q)
    if pr is not None:
        ref = f"{pr[0]}#{pr[1]}"
        return {"mode": "ref", "refs": [ref],
                "row_ids": [r["id"] for r in snap["all_rows"]
                            if r.get("ref") == ref]}
    if q.isdigit():
        rid = int(q)
        if rid in snap["index"]["by_id"]:
            return {"mode": "row", "refs": [], "row_ids": [rid]}
        refs = sorted({r["ref"] for r in snap["all_rows"]
                       if r.get("ref")
                       and (teamlib.parse_ref(r["ref"]) or (None, None))[1]
                       == rid})
        return {"mode": "number_refs", "refs": refs,
                "row_ids": [r["id"] for r in snap["all_rows"]
                            if r.get("ref") in refs]}
    ids = [r["id"] for r in snap["all_rows"]
           if q and (q in (r.get("title") or "") or q in (r.get("ref") or ""))]
    refs = sorted({snap["index"]["by_id"][i].get("ref")
                   for i in ids if snap["index"]["by_id"][i].get("ref")})
    return {"mode": "keyword", "refs": refs, "row_ids": ids}


def find_result(snap, query, now, gh_by_ref=None, plan=None):
    """gh_by_ref 为 {ref: {"status": ghread.ref_status|None,
    "verdicts": [...]|None}}，由 CLI 经 ghread 备好传入。"""
    index = snap["index"]
    plan = plan or resolve_query(snap, query)
    out = _base("find", snap, now)
    out["query"] = query
    out["mode"] = plan["mode"]
    out["rows"] = [row_view(index, index["by_id"][i], now)
                   for i in plan["row_ids"]
                   if i in index["by_id"] and not index["by_id"][i].get("virtual")]
    entities = []
    gh_unknown = 0
    for ref in plan["refs"]:
        gh = (gh_by_ref or {}).get(ref) or {}
        status = gh.get("status")
        if status is None:
            gh_unknown += 1
        review_rows = [r["id"] for r in snap["all_rows"]
                       if r.get("ref") == ref and snap["is_review_row"](r)]
        entities.append({
            "ref": ref, "status": status,
            "verdicts": gh.get("verdicts"),
            "has_verdict": (bool(gh.get("verdicts"))
                            if gh.get("verdicts") is not None else None),
            "review_rows": review_rows})
    out["entities"] = entities
    if gh_unknown:
        out["disclosures"]["gh_unknown_refs"] = gh_unknown
    return out


def fmt_find(res):
    lines = []
    for e in res["entities"]:
        st = e["status"]
        if st is None:
            lines.append(f"{e['ref']}：gh unknown（读不到，不代表无问题）")
        else:
            kind = "PR" if st["is_pr"] else "issue"
            extra = "、已合入" if st.get("merged") else ""
            lines.append(f"{e['ref']}（{kind}）{st['state']}{extra}："
                         f"{st['title']}")
            if st["is_pr"]:
                hv = e["has_verdict"]
                lines.append("  审查结论（/verdict）："
                             + ("有" if hv else
                                "无" if hv is False else "unknown"))
                if e["verdicts"]:
                    v = e["verdicts"][-1]
                    lines.append(f"  最近一条：{v['action']}"
                                 + (f"@{v['sha']}" if v.get("sha") else "")
                                 + (f"｜{v['reason']}" if v.get("reason")
                                    else ""))
            if e["review_rows"]:
                lines.append(f"  板上待审行：{e['review_rows']}")
    if res["rows"]:
        lines.append(f"-- 关联板行 {len(res['rows'])} --")
        for r in res["rows"]:
            lines.append(f"#{r['id']} [{r['state']}] {r['title']}"
                         f"（owner {r['owner']}"
                         + (f"，{r['ref']}" if r["ref"] else "") + ")"
                         + ("（已归档）" if r["archived"] else ""))
    if not res["rows"] and not res["entities"]:
        lines.append("无命中（行号、ref、关键词都没对上）")
    d = res["disclosures"]
    if d.get("gh_unknown_refs"):
        lines.append(f"⚠ {d['gh_unknown_refs']} 个 ref 的 GitHub 状态读不到")
    return lines


# ---------- chain ----------

def chain_result(snap, target, now):
    """target 为行号（int）或 ref（str，取主行：未 done 最小行号，
    全 done 取最小行号）。行不存在返回 None。"""
    index = snap["index"]
    rid = None
    if isinstance(target, int):
        rid = target
    else:
        rows = [r for r in snap["all_rows"] if r.get("ref") == target]
        if not rows:
            return None
        live = [r for r in rows if r["state"] != "done"]
        rid = min(live or rows, key=lambda r: r["id"])["id"]
    m = teamgraph.chain_metrics(index, rid)
    if m is None or index["by_id"].get(rid, {}).get("virtual"):
        return None
    out = _base("chain", snap, now)
    out["row"] = row_view(index, index["by_id"][rid], now)
    out["chain"] = m
    out["ancestors"] = [row_view(index, index["by_id"][i], now)
                        for i in m["ancestors"]]
    out["descendants"] = [row_view(index, index["by_id"][i], now)
                          for i in m["descendants"]]
    return out


def fmt_chain(res):
    r, c = res["row"], res["chain"]
    lines = [f"#{r['id']} [{r['state']}] {r['title']}"
             + (f"（{r['ref']}）" if r["ref"] else ""),
             f"  前链：深度 {c['fwd_depth']}、未完 {c['fwd_open']}/共 "
             f"{c['fwd_total']}（真正还在等的量）",
             f"  后链：深度 {c['back_depth']}、未完 {c['back_open']}/共 "
             f"{c['back_total']}（一动解锁/影响的量）"]
    if c["in_cycle"]:
        lines.append("  ⚠ 本行在依赖环内，深度按环压缩一步计，先拆环")
    if c["dangling"]:
        lines.append(f"  ⚠ 悬空门控：{c['dangling']}（指向不存在的行）")
    for label, key in (("前链", "ancestors"), ("后链", "descendants")):
        if res[key]:
            lines.append(f"  -- {label} --")
            for s in res[key]:
                lines.append(f"  #{s['id']} [{s['state']}] {s['title']}"
                             f"（owner {s['owner']}）")
    return lines


# ---------- load ----------

def load_result(snap, now, ages=None, who=None):
    """全员负载表（who 给出时附该人逐行明细）。人员集合＝快照的
    现算成员集（derive_members），pool 单列不算人。"""
    rows = snap["rows"]
    people = [m for m in snap["members"] if m != "pool"]
    entries = {}
    for name in people:
        entries[name] = teamgraph.load_breakdown(
            rows, name, snap["stamps"].get(name), now, ages)
    totals = sorted(e["total"] for e in entries.values())
    median = totals[len(totals) // 2] if totals else 0
    for name, e in entries.items():
        reasons = []
        if not e["stamp_fresh"]:
            reasons.append("戳不新鲜")
        if e["quota"]["state"] != "ok":
            reasons.append(f"额度{e['quota']['state']}")
        if e["total"] > median:
            reasons.append(f"负载 {e['total']} 高于全员中位 {median}")
        e["assignable"] = not reasons
        e["assignable_reasons"] = reasons
    pool_rows = [r for r in rows if r["owner"] == "pool"
                 and r["state"] in ("ready", "doing")]
    out = _base("load", snap, now)
    out["people"] = entries
    out["median_total"] = median
    out["pool"] = {"total": len(pool_rows),
                   "review_open": sum(1 for r in pool_rows
                                      if snap["is_review_row"](r)),
                   "rows": [row_view(snap["index"], r, now)
                            for r in pool_rows]}
    if who is not None:
        mine = [r for r in rows if r["owner"] == who
                and r["state"] != "done"]
        out["detail"] = {
            "who": who,
            "rows": [row_view(snap["index"], r, now)
                     for r in sorted(mine, key=lambda x: x["id"])]}
    return out


def fmt_load(res):
    lines = [f"全员负载（中位 {res['median_total']}；标量口径＝ready＋doing）"]
    for name in sorted(res["people"], key=teamlib.member_sort_key):
        e = res["people"][name]
        bs = e["by_state"]
        age = (f"，最老在办 {_fmt_dur(e['doing_age']['oldest'])}"
               if e["doing_age"] else "")
        flag = "可派" if e["assignable"] else \
            "不可派（" + "、".join(e["assignable_reasons"]) + "）"
        lines.append(
            f"{name}：共 {e['total']}（doing {bs['doing']}／ready可开工 "
            f"{bs['ready_free']}／ready被卡 {bs['ready_gated']}）"
            f"，待审 {e['review_open']}，到期 {e['due_open']}{age}｜{flag}")
    p = res["pool"]
    lines.append(f"池子：共 {p['total']}，其中待审 {p['review_open']}"
                 "（池待审单列，不摊个人）")
    if res.get("detail"):
        lines.append(f"-- {res['detail']['who']} 明细 --")
        for r in res["detail"]["rows"]:
            lines.append(f"#{r['id']} [{r['state']}] {r['title']}"
                         f"（{r['kind'] or '-'}"
                         + (f"，{r['ref']}" if r["ref"] else "") + "）")
    return lines


# ---------- stuck ----------

# 僵尸单宽限：末行 done 后留给关单动作的窗口。与用户 2026-12-13
# 23:45 亲令「无阻塞 3 小时未更新即异常」同值（by940528-sudo/
# muse-ops#379 评论 7675149609 登记、板行 2365 实施）：板行全
# done 即无阻塞，超 3 小时 issue 仍 open 即异常，不再沿用旧
# board_gh_conflict 的 24h 窗（那是逐行判据的关单链宽限，僵尸单
# 三例 ops#407/#417/#382 均在 24h 内被用户点名，24h 窗等于不报）。
ZOMBIE_GRACE_SEC = 3 * 3600
# 档案单按设计常驻豁免（标题形态判读 teamlib.is_archive_title，
# 与 clerk 无板行检出同正本；子串含「档案」不豁免，ops#549）；
# 总单不豁免——spec「禁长流程总单」明示拆分达成即关，总单板行
# 全 done 仍 open 正是要报的僵尸形态。

# 巡查自动落行 src 前缀（机读标记单一正本在 teamlib，patrol
# 转引落行、采集器按前缀＋meta.detected_at 按小时复算本检测
# 丢进 pool 的件数；stale_entity by940528-sudo/muse-ops#499，
# closed_issue/stale_row by940528-sudo/muse-ops#537 板行 3830）。
STALE_ENTITY_SRC_PREFIX = teamlib.STALE_ENTITY_SRC_PREFIX
CLOSED_ISSUE_SRC_PREFIX = teamlib.CLOSED_ISSUE_SRC_PREFIX
STALE_ROW_SRC_PREFIX = teamlib.STALE_ROW_SRC_PREFIX
ZOMBIE_ISSUE_SRC_PREFIX = teamlib.ZOMBIE_ISSUE_SRC_PREFIX
# 巡查检查行人工 done 后冷却窗（与 stale_entity 同口径）：处置
# 不更新对象状态，无冷却则检查行一 done 下一巡查即叠新行；
# done 后静默再满窗仍未消解则再报（新一段）。patrol 自动收尾
# （meta.patrol_closed）不启动冷却。
PATROL_COOLDOWN_SEC = 3 * 3600


def _patrol_cooled(rows, src, now, basis_epoch=None):
    """同 src 巡查检查行已人工 done 且在冷却窗内 -> True。
    basis_epoch 为对象本段静默/关闭的基准时刻：基准晚于检出
    时刻说明是新一段（行又动过/单重开再关），不冷却。"""
    for r in rows:
        if r["state"] != "done" or (r.get("src") or "") != src:
            continue
        meta = teamlib.parse_meta(r.get("meta") or "")
        if meta.get("patrol_closed"):
            continue
        det = meta.get("detected_at", "")
        if not det.isdigit():
            continue
        if basis_epoch and basis_epoch > int(det):
            continue
        if now - max(int(det), r.get("updated") or 0) \
                <= PATROL_COOLDOWN_SEC:
            return True
    return False


def _zombie_findings(snap, now, xrepo, gh_by_ref):
    """僵尸单（by940528-sudo/muse-ops#379 板行 2365，收尾行
    by940528-sudo/muse-ops#549 板行 3973）：issue 仍 open、ref
    它的实质板行存在且全部终结（done/cancelled，残留态 cancelled
    同列终结）、末行终结超宽限 -> 一单一条 zombie_issue
    finding，交 patrol 按单落池收尾行（src 机读标记见
    ZOMBIE_ISSUE_SRC_PREFIX，一事一报不重复落行）、认领者点开
    核关闭条件（齐了当场关、未齐落行给责任人）。收尾行人工
    done 后冷却窗内不重报（_patrol_cooled，与反向僵尸同口径：
    判未齐已落行补齐者 done 收尾行后不被下一巡查叠新行，
    窗满仍 open 再报）。

    覆盖整类而非三例：判据按 ref 聚合（不逐行重复报）、不限
    kind（旧判据只认 work/review，ops#407 十六行 kind 为空/
    silence、ops#382 三十六行 kind 为空/check/ask，旧判据对两例
    结构性永不触发）、不限 done 年龄上限（旧 30d 窗外老僵尸
    不可见）。open issue 全集取 xrepo 快照已有的 open_issues
    列表（与 open PR 同一次列表读），零新增 REST——旧判据要为
    每条 done 行 ref 逐个查状态，是 stuck 超时（ops#379 登记）
    的 REST 大头，本类顺带撤掉那批查询。xrepo 缺省（None）时
    退 gh_by_ref 的 open 非 PR 实体判读，单测/离线调用同口径；
    xrepo 某仓 error 时该仓不判（disclosures 已报
    xrepo_error_repos，读不到不当干净）。无板行 open issue 不
    在本类：muse-ops 一仓已由 clerk ops#84 B 无板行检出建 check
    行覆盖，本类只补「有行且全 done」这一此前无人负责的形态。
    """
    rows_by_ref = {}
    for r in snap["all_rows"]:
        ref = r.get("ref")
        # 巡查机制行不算实质行：只有机制行 done 的单不是
        # 僵尸形态（ops#499/ops#537，teamlib.is_patrol_row）。
        if ref and not r.get("virtual") \
                and not teamlib.is_patrol_row(r):
            rows_by_ref.setdefault(ref, []).append(r)
    open_issues = {}  # ref -> title
    if xrepo is not None:
        for repo_full, entry in xrepo.items():
            if "error" in entry:
                continue
            for issue in entry.get("open_issues") or ():
                if issue.get("number") is None:
                    continue
                ref = teamlib.make_ref(repo_full, issue["number"])
                open_issues[ref] = (issue.get("title") or "").strip()
    elif gh_by_ref:
        for ref, st in gh_by_ref.items():
            if st and st.get("state") == "open" \
                    and not st.get("is_pr"):
                open_issues[ref] = (st.get("title") or "").strip()
    findings = []
    for ref in sorted(open_issues):
        rows = rows_by_ref.get(ref)
        if not rows or any(not teamlib.dependency_terminal(r)
                           for r in rows):
            continue
        title = open_issues[ref]
        if teamlib.is_archive_title(title):
            continue
        last_done = max(r.get("updated") or now for r in rows)
        if now - last_done <= ZOMBIE_GRACE_SEC:
            continue  # 关单动作宽限内，不报
        if _patrol_cooled(snap["all_rows"],
                          ZOMBIE_ISSUE_SRC_PREFIX + ref, now,
                          basis_epoch=last_done):
            continue  # 收尾行已人工处置，冷却内不重报
        findings.append({
            "category": "zombie_issue",
            "row_id": max(r["id"] for r in rows),
            "row_ids": sorted(r["id"] for r in rows),
            "owner": "pool", "ref": ref,
            "entity_title": title,
            "waiting_on": f"{ref} 板行全 done（{len(rows)} 行）"
                          f"但 issue 仍 open"
                          + (f"「{title[:40]}」" if title else ""),
            "since": last_done,
            "action": "点开核关闭条件：证据齐当场关单并回帖引证据；"
                      "未齐落行给责任人补齐（评论不承载义务），"
                      "不许只催验收人或留待以后"})
    return findings




def _iso_epoch(s):
    """GitHub ISO8601（...Z）-> epoch；坏值/缺失返回 None。"""
    if not s:
        return None
    from datetime import datetime, timezone
    try:
        return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=timezone.utc).timestamp())
    except (ValueError, TypeError):
        return None


def _closed_issue_findings(snap, now, xrepo, gh_by_ref):
    """反向僵尸（by940528-sudo/muse-ops#537 板行 3830，bai0
    裁定）：issue 已 closed、名下仍有 open 实质行（ready/doing
    均算，不限 kind）-> 一单一一条 closed_issue_open_rows
    finding，交 patrol 按单落 pool 收尾行（src 机读标记见
    CLOSED_ISSUE_SRC_PREFIX），收尾义务＝逐行判 done/cancel
    并回帖关单单据。实例：muse-ops#310 关单时名下 7 行还
    open，收口行又拖住下游验收行数日无人出声——正向
    zombie_issue（行全 done 单未关）结构性看不见这一形态。

    已关证据只认正证据，不靠缺席推断（缺席分不清已关单/
    已关 PR/写错的 ref）：xrepo 快照 closed_issues（近窗
    已关单，与 open 列表同一次读，零新增 REST）＋gh_by_ref
    逐 ref 状态（cmd_stuck 对 open 实质行 ref 全量查，不限
    kind，覆盖窗外老关单）。xrepo 某仓 error 时该仓只靠
    gh_by_ref（disclosures 已报 xrepo_error_repos）。
    实质行排除巡查机制行（收尾行 ref 正是已关单，算进去
    永不消解；其余巡查行有自动收尾生命周期）、cancelled
    行（已终结，ops#534）与文员静默行（ref 借挂：无活行
    回退 SILENCE_REF 正本单 ops#198 已关单、借挂活行单也
    可能随后关闭，静默行生命周期归文员检出不归关单收尾，
    算进去即巡查收尾行循环再生，by940528-sudo/muse-ops
    #557 板行 4014；同单另有实质行时照常报、row_ids 只列
    实质行）；虚拟行不算。收尾行人工 done 后
    冷却窗内不重报（_patrol_cooled），窗满行仍 open 再报。
    """
    closed = {}  # ref -> {title, closed_at(epoch|None)}
    if xrepo is not None:
        for repo_full, entry in xrepo.items():
            if not entry or "error" in entry:
                continue
            for issue in entry.get("closed_issues") or ():
                if issue.get("number") is None:
                    continue
                ref = teamlib.make_ref(repo_full, issue["number"])
                closed[ref] = {
                    "title": (issue.get("title") or "").strip(),
                    "closed_at": _iso_epoch(issue.get("closed_at"))}
    if gh_by_ref:
        for ref, st in gh_by_ref.items():
            if st and st.get("state") == "closed" \
                    and not st.get("is_pr"):
                ref = teamlib.normalize_ref(ref)
                cur = closed.setdefault(ref, {"title": "",
                                              "closed_at": None})
                cur["title"] = cur["title"] or \
                    (st.get("title") or "").strip()
                cur["closed_at"] = cur["closed_at"] or \
                    _iso_epoch(st.get("closed_at"))
    if not closed:
        return []
    open_by_ref = {}
    for r in snap["all_rows"]:
        if r.get("virtual") or r["state"] not in ("ready", "doing"):
            continue
        if (teamlib.is_patrol_row(r) or teamlib.is_cancelled(r)
                or teamlib.is_silence_row(r)):
            continue
        ref = teamlib.normalize_ref(r.get("ref") or "")
        if ref in closed:
            open_by_ref.setdefault(ref, []).append(r)
    findings = []
    for ref in sorted(open_by_ref):
        rows = sorted(open_by_ref[ref], key=lambda r: r["id"])
        info = closed[ref]
        if _patrol_cooled(snap["all_rows"],
                          CLOSED_ISSUE_SRC_PREFIX + ref, now,
                          basis_epoch=info["closed_at"]):
            continue
        ids = [r["id"] for r in rows]
        findings.append({
            "category": "closed_issue_open_rows",
            "row_id": ids[0], "row_ids": ids,
            "owner": "pool", "ref": ref,
            "entity_title": info["title"],
            "closed_at": info["closed_at"],
            "waiting_on": f"{ref} 已 closed 但名下仍有 "
                          f"{len(rows)} 行 open"
                          f"（{'、'.join('#' + str(i) for i in ids)}）"
                          + (f"「{info['title'][:40]}」"
                             if info["title"] else ""),
            "since": info["closed_at"],
            "action": "认领收尾：逐行判 done/cancel（活已完/"
                      "已转手落新行改指/作废 cancel），并回帖"
                      "关单单据写明每行去向；确需续办则重开单"
                      "或落新单改指，不许留 open 行挂已关单"
                      "（by940528-sudo/muse-ops#537）"})
    return findings


def _stale_entity_findings(snap, now, xrepo, prior_findings):
    """单/PR 级久未更新（by940528-sudo/muse-ops#499 板行 3417，
    用户 2026-12-15 亲示）：非阻塞 open 单/PR 的 updated_at 距今
    超 teamlib.STALE_ENTITY_SEC（3h）-> 一对象一条 stale_entity
    finding，交 patrol 按对象落 pool 检查行（src 机读标记见
    STALE_ENTITY_SRC_PREFIX）。对象取 xrepo 快照 open_issues＋
    open_prs 全仓列表（updated_at 列表响应自带，零新增 REST，
    沿 zombie_issue 同一快照路径）；xrepo 缺省/某仓 error 时该仓
    不判（disclosures 已报 xrepo_error_repos，读不到不当干净）。

    覆盖 stale_unblocked（行级 ready）与 zombie_issue（行全
    done 单未关）漏的形态：无行单、doing 态久未动、PR 久未动。
    去重（硬要求）：同 ref 已有 stale_unblocked/zombie_issue
    finding 不重复报（同一对象同一时刻只许一张
    活检查行，patrol 落行层再按 src 幂等）；行全 done 的 issue
    在 zombie 宽限内亦不报（关单窗口，超宽限由 zombie 报）；
    已有活的无板行检出行（src=ops-issue-norow-*，ops#84 B）
    覆盖同一单时不叠第二张检查行。冷却：同对象久未更新检查行
    已 done（人工处置，非 patrol 自动收尾）且冷却基准
    max(meta.detected_at, 检查行 updated 即 done 时刻）在本轮
    静默段内、距今未超 3 小时不再报——板上处置不更新单/PR
    的 updated_at，无冷却则检查行一 done 下一巡查即叠新行，
    检查耗时超 3 小时时只按检出时刻算亦然（by940528-sudo/
    muse-pings#166 审查必改 2）；done 后静默再满 3 小时仍未
    更新则再报（新一段）。patrol 自动收尾（meta.patrol_closed，
    对象已更新/转阻塞）不启动冷却：对象更新后新一段静默本就
    照报，转阻塞后解除阻塞亦不该被收尾时刻压住。活的检查行
    不抑制 finding（与其它 finding 同口径呈现，patrol 落行层
    按 src 幂等、对象更新/转阻塞后 patrol 自动收尾未认领
    检查行——转阻塞收尾靠非阻塞判定排除检查行本身，见下）。

    非阻塞口径只看实质活行（排除本检测检查行，审查必改 1：
    检查行 ready 无 blocked_by，若算进活行则实质行全转阻塞后
    finding 仍报、ready 检查行永不自动收尾）：无实质活行即
    非阻塞（无行单或仅检查行照报保 patrol exists 幂等，实质
    行全 done 的 issue 归 zombie 除外）；有实质活行时，至少
    一行未被未满足
    前置（blocked_by 文本门控/未 done 行/悬空号）卡住、且不在
    预期等待（held、decide 裁决窗未到）才算非
    阻塞——全部活行都在阻塞/预期等待中则抑制。任务等待期
    已删（ops#526 板行 3707）、广播行预期等待窗已删（同单
    板行 3780），存量 meta 残留与广播行均不抑制。档案单按
    设计常驻，与 zombie 同豁免。
    updated_at 缺失/坏值的对象不判、计数披露（不猜时刻）。
    返回 (findings, updated_unknown_count)。
    """
    if not xrepo:
        return [], 0
    index = snap["index"]
    by_id = index["by_id"]
    rows_by_ref = {}
    for r in snap["all_rows"]:
        ref = r.get("ref")
        if ref and not r.get("virtual"):
            rows_by_ref.setdefault(ref, []).append(r)
    # 已有同对象异常 finding 的 ref（去重）：行级 finding 无 ref
    # 字段，经 row_id 回查行 ref。
    covered_refs = set()
    for f in prior_findings or ():
        if f.get("category") not in ("stale_unblocked",
                                     "zombie_issue",
                                     "closed_issue_open_rows"):
            continue
        ref = f.get("ref") or (by_id.get(f.get("row_id")) or {}).get(
            "ref")
        if ref:
            covered_refs.add(ref)

    def _row_blocked(r):
        # 活行是否处于阻塞/预期等待（非阻塞口径，见函数头注）。
        if teamlib.is_held(r):
            return True
        if r.get("kind") == "decide" and (r.get("due") or 0) > now:
            return True
        bb = r.get("blocked_by") or []
        if not bb:
            return False
        # 前置全终结（done/cancel 同列，ops#534 板行 3807）＝
        # 非阻塞；文本门控/悬空/未终结走 blocked_resolved 未解。
        return not teamlib.blocked_resolved(
            bb, by_id, index.get("archived_ids") or ())

    findings = []
    unknown = 0
    for repo_full in sorted(xrepo):
        entry = xrepo[repo_full] or {}
        if "error" in entry:
            continue
        entities = [("issue", it)
                    for it in entry.get("open_issues") or ()]
        entities += [("pr", it)
                     for it in entry.get("open_prs") or ()]
        for kind, it in entities:
            if it.get("number") is None:
                continue
            ref = teamlib.make_ref(repo_full, it["number"])
            title = (it.get("title") or "").strip()
            if teamlib.is_archive_title(title):
                continue
            updated = _iso_epoch(it.get("updated_at"))
            if updated is None:
                unknown += 1
                continue
            if now - updated <= teamlib.STALE_ENTITY_SEC:
                continue
            if ref in covered_refs:
                continue
            rows = rows_by_ref.get(ref) or []
            live = [r for r in rows
                    if not teamlib.dependency_terminal(r)]
            substantive = [r for r in rows
                           if not teamlib.is_patrol_row(r)]
            # 非阻塞判定只看实质活行：本检测检查行本身不算
            # （审查必改 1），否则实质行全转阻塞后 finding 仍
            # 报、ready 检查行永不自动收尾。
            live_sub = [r for r in substantive
                        if not teamlib.dependency_terminal(r)]
            if any((r.get("src") or "").startswith(
                    "ops-issue-norow-") for r in live):
                continue  # 已有无板行检查行覆盖，不叠行
            cooled = False
            for r in rows:
                if r["state"] != "done" or not (
                        r.get("src") or "").startswith(
                        STALE_ENTITY_SRC_PREFIX):
                    continue
                meta = teamlib.parse_meta(r.get("meta") or "")
                if meta.get("patrol_closed"):
                    continue  # 自动收尾不启动冷却，见头注
                det = meta.get("detected_at", "")
                # 冷却基准 max(检出, done 时刻)（审查必改 2）：
                # 检查耗时超 3h 时 done 后仍冷却满 3h。
                if det.isdigit() and updated <= int(det) and \
                        now - max(int(det), r.get("updated") or 0) \
                        <= teamlib.STALE_ENTITY_SEC:
                    cooled = True
                    break
            if cooled:
                continue  # 本段静默已检查过，冷却内不重复触发
            if not live_sub and substantive and kind == "issue":
                # 实质行全 done 的 issue 归 zombie_issue（含宽限
                # 窗）：宽限内是关单窗口、超宽限 zombie 已报
                # （covered）；尚有活检查行时抑制 finding，
                # patrol 随即自动收尾该 ready 检查行。只有本
                # 检测检查行 done 不算此形态，冷却后静默再满
                # 3h 照常再触发。
                continue
            if live_sub and all(_row_blocked(r) for r in live_sub):
                continue  # 阻塞/预期等待中，非本检测对象
            findings.append({
                "category": "stale_entity",
                "row_id": min((r["id"] for r in live_sub),
                              default=None),
                "row_ids": sorted(r["id"] for r in rows),
                "owner": "pool", "ref": ref,
                "entity_kind": kind,
                "entity_updated_at": updated,
                "entity_title": title,
                "waiting_on": (
                    f"{ref}（{'PR' if kind == 'pr' else '单'}）"
                    f"非阻塞但最后更新超 "
                    f"{teamlib.STALE_ENTITY_SEC // 3600} 小时"
                    + (f"「{title[:40]}」" if title else "")
                    + ("，无实质活板行" if not live_sub else
                       f"，活行 {'、'.join('#' + str(r['id']) for r in live_sub)}")),
                "since": updated,
                "action": "认领检查：先定位是不是工具问题（检测"
                          "漏报、派生/门铃/文员判读错误、状态同步"
                          "丢失）——是工具问题同链立行修工具、修法"
                          "面向该类问题不许只修这一件；是人的等待/"
                          "裁决按常例处置（落行给责任人或 gate 写明"
                          "等谁、到期动作，评论不承载义务）。禁止"
                          "自动评论/刷 updated 销账（ops#499 工具"
                          "自优化处置口径）"})
    findings.sort(key=lambda f: (f["since"], f["ref"]))
    return findings, unknown



def stuck_result(snap, now, ages=None, xrepo=None, gh_by_ref=None,
                 unknown_segments=None, budget_sec=None,
                 elapsed_sec=None):
    """板侧谓词（teamgraph）＋GitHub 侧三类（板与 GitHub 打架、
    僵尸单 zombie_issue、反向僵尸 closed_issue_open_rows）拼合。
    open PR 待审/返工/复审由 derive
    review/rework/re-review 义务呈现（板行 3053 删 stuck 两型
    判据与无待审行类）。xrepo 为 ghread.xrepo_snapshot 输出，
    gh_by_ref 为 {ref: ghread.ref_status|None}（CLI 备好传入）。"""
    index = snap["index"]
    findings = teamgraph.board_findings(
        index, snap["rows"], snap["stamp_epochs"], now, ages)
    # 反向僵尸先算（ops#537）：同单 open 行的 board_gh_conflict
    # 逐行报与 stale_unblocked/ready_unclaimed 行级报都由按单
    # 收尾行一并承接，不双报叠行。
    closed_findings = _closed_issue_findings(snap, now, xrepo,
                                             gh_by_ref)
    closed_refs = {f["ref"] for f in closed_findings}
    closed_row_ids = {i for f in closed_findings
                      for i in f["row_ids"]}
    findings = [f for f in findings
                if not (f["category"] in ("stale_unblocked",
                                          "ready_unclaimed")
                        and f["row_id"] in closed_row_ids)]
    # stale_unblocked 检查行人工 done 后冷却（ops#537，与
    # stale_entity 同口径）：行本段静默已检查过，窗内不重报，
    # 窗满仍静默再报；行又动过（updated 晚于检出）是新一段。
    findings = [f for f in findings
                if f["category"] != "stale_unblocked"
                or not _patrol_cooled(
                    snap["all_rows"],
                    STALE_ROW_SRC_PREFIX + str(f["row_id"]), now,
                    basis_epoch=f.get("since"))]
    out = _base("stuck", snap, now)
    gh_unknown = 0
    if xrepo is not None:
        error_repos = [k for k, v in xrepo.items() if "error" in v]
        if error_repos:
            out["disclosures"]["xrepo_error_repos"] = error_repos
        degraded = [f"{k}: {d}" for k, v in xrepo.items()
                    for d in (v.get("degraded") or ())]
        if degraded:
            out["disclosures"]["xrepo_degraded"] = degraded
    # 时延预算降级披露（ops#379 板行 3832）：预算耗尽未读的段
    # 列 unknown_segments，恒 present（空＝全段读完）；budget/
    # elapsed 供消费方核时延。读不到不当干净。
    out["disclosures"]["unknown_segments"] = list(unknown_segments or ())
    if budget_sec is not None:
        out["disclosures"]["budget_sec"] = budget_sec
    if elapsed_sec is not None:
        out["disclosures"]["elapsed_sec"] = round(elapsed_sec, 1)
    if gh_by_ref is not None:
        # gh_unknown 按实际查询面计数（板行 3847 一审必改）：
        # 与 cmd_stuck 共用 teamlib.stuck_gh_query_refs 单一
        # 正本（ready/doing 实质行全 kind，排除巡查/cancelled，
        # 按 ref 去重），不再只数 work/review 行——否则名下
        # 只有 check/decide 等 kind 行的已关单读失败时披露
        # 为 0，patrol 收尾门看不见。board_gh_conflict 逐行报
        # 仍只 work/review（下循环），与披露计数分开。
        gh_unknown = sum(
            1 for ref in teamlib.stuck_gh_query_refs(snap["rows"])
            if gh_by_ref.get(ref) is None)
        for r in sorted(snap["rows"], key=lambda x: x["id"]):
            ref = r.get("ref")
            if not ref or r["state"] == "done":
                continue
            if (r.get("kind") or "") not in ("work", "review"):
                continue
            st = gh_by_ref.get(ref)
            if st is None:
                continue
            if teamlib.normalize_ref(ref) in closed_refs \
                    and not st.get("merged"):
                continue  # 已关单 open 行归反向僵尸按单收尾
            if st.get("merged") or st.get("state") == "closed":
                findings.append({
                    "category": "board_gh_conflict", "row_id": r["id"],
                    "owner": r["owner"], "ref": ref,
                    "waiting_on": f"{ref} 已"
                                  f"{'合入' if st.get('merged') else '关闭'}"
                                  f"但行 #{r['id']} 未 done",
                    "since": None,
                    "action": "核行去向：活已完则 done 收口；改目标续做"
                              "则更新行标题与 ref"})
    findings.extend(_zombie_findings(snap, now, xrepo, gh_by_ref))
    findings.extend(closed_findings)
    stale_entities, stale_unknown = _stale_entity_findings(
        snap, now, xrepo, findings)
    findings.extend(stale_entities)
    if stale_unknown:
        out["disclosures"]["stale_entity_unknown_updated"] = \
            stale_unknown
    if gh_unknown:
        out["disclosures"]["gh_unknown_refs"] = gh_unknown
    out["findings"] = findings
    out["count"] = len(findings)
    out["expected_waiting"] = teamgraph.expected_waiting(
        index, snap["rows"], now)
    return out


_STUCK_LABEL = {
    "dispatch_stale": "派单悬置", "lease_expired": "租约过期",
    "owner_silent": "持活者静默", "blocker_idle": "blocker 静默卡人",
    "ready_unclaimed": "ready 无人认领",
    "stale_unblocked": "无阻塞超 3 小时未动",
    "dangling_block": "悬空门控", "cycle": "依赖成环",
    "board_gh_conflict": "板与 GitHub 打架",
    "zombie_issue": "僵尸单（行全 done 单未关）",
    "closed_issue_open_rows": "反向僵尸（单已关行未收）",
    "stale_entity": "久未更新（单/PR 级超 3 小时）",
}


def fmt_stuck(res, local_only=False):
    unknown = (res.get("disclosures") or {}).get("unknown_segments") or []
    if not res["findings"]:
        if local_only:
            lines = ["[本地板面段] 无卡住项（跨仓段进行中）"]
        elif unknown:
            lines = ["无已确认卡住项（有段 unknown，未读不当干净，见下）"]
        else:
            lines = ["无卡住项（板侧＋GitHub 侧都干净）"]
    else:
        head = "[本地板面段] " if local_only else ""
        tail = "（跨仓段进行中）" if local_only else ""
        lines = [f"{head}卡住 {res['count']} 项{tail}："]
        for f in res["findings"]:
            label = _STUCK_LABEL.get(f["category"], f["category"])
            since = (f"（自 {_fmt_ts(f['since'])} 起）"
                     if f.get("since") else "")
            lines.append(f"[{label}] {f['waiting_on']}{since}")
            lines.append(f"  建议：{f['action']}")
    exp = res.get("expected_waiting") or []
    if exp:
        lines.append(f"-- 预期等待 {len(exp)} 项（不计卡住数） --")
        for f in exp:
            lines.append(f"[预期等待] {f['waiting_on']}")
            lines.append(f"  建议：{f['action']}")
    d = res["disclosures"]
    if d.get("gh_unknown_refs"):
        lines.append(f"⚠ {d['gh_unknown_refs']} 个 ref 的 GitHub 状态"
                     "读不到（已计数，不当无问题）")
    if d.get("stale_entity_unknown_updated"):
        lines.append(f"⚠ {d['stale_entity_unknown_updated']} 个 open "
                     "单/PR 的 updated_at 读不到（久未更新检测"
                     "跳过并计数，不当干净）")
    if d.get("xrepo_error_repos"):
        lines.append(f"⚠ 跨仓快照失败的仓：{d['xrepo_error_repos']}"
                     "（这些仓的 PR 无行检查本轮缺省）")
    if d.get("xrepo_degraded"):
        lines.append(f"⚠ 跨仓列表降级：{d['xrepo_degraded']}")
    if unknown:
        lines.append(f"⚠ 时延预算内未读完，{len(unknown)} 段 "
                     f"unknown（未读不当干净）：{unknown}")
    if not local_only:
        lines.append("（只报告不处置：补行/改派/关单请走原命令，评论不承载义务）")
    return lines


# ---------- show ----------

def show_result(snap, rid, now, versions=None, with_chain=False):
    """单行全史。versions 为 boardhist.row_versions 输出（None 时
    历史段缺省并披露）。行不存在返回 None。"""
    index = snap["index"]
    row = index["by_id"].get(rid)
    if row is None or row.get("virtual"):
        return None
    out = _base("show", snap, now)
    out["row"] = row_view(index, row, now)
    out["chain"] = teamgraph.chain_metrics(index, rid)
    if with_chain:
        out["chain_rows"] = {
            "ancestors": [row_view(index, index["by_id"][i], now)
                          for i in out["chain"]["ancestors"]],
            "descendants": [row_view(index, index["by_id"][i], now)
                            for i in out["chain"]["descendants"]]}
    if versions is None:
        out["history"] = None
        out["disclosures"]["history"] = "unavailable"
        out["version_time"] = None
    else:
        import boardhist
        out["history"] = boardhist.transitions(versions)
        entered = boardhist.entered_at(versions)
        out["version_time"] = (
            {"entered_at": entered, "age_sec": now - entered}
            if entered else None)
        if entered is None:
            out["disclosures"]["version_time"] = "unknown"
    sibs = [r for r in snap["all_rows"]
            if r.get("ref") and r.get("ref") == row.get("ref")
            and r["id"] != rid]
    out["siblings"] = [row_view(index, r, now)
                       for r in sorted(sibs, key=lambda x: x["id"])]
    return out


def fmt_show(res):
    r = res["row"]
    lines = [f"#{r['id']} [{r['state']}] {r['title']}"
             + (f"（{r['ref']}）" if r["ref"] else "")
             + ("（已归档）" if r["archived"] else "")]
    lines.append(f"  owner {r['owner']}｜gen {r['gen']}｜kind "
                 f"{r['kind'] or '-'}"
                 + (f"｜租约剩 {_fmt_dur(r['lease_left_sec'])}"
                    if r["lease_left_sec"] is not None else "")
                 + (f"｜已派子 agent（{_fmt_ts(r['dispatched_ts'])}）"
                    if r["dispatched_ts"] else ""))
    _note = [f"分支 {r['branch']}" if r.get("branch") else "",
             f"下一步：{r['next']}" if r.get("next") else "",
             f"工单 {r['wo']}" if r.get("wo") else ""]
    _note = [x for x in _note if x]
    if _note:
        lines.append("  " + "｜".join(_note))
    if r["blocked"]:
        parts = []
        for b in r["blocked"]:
            if "id" in b:
                parts.append(f"#{b['id']}（{b['status']}）")
            else:
                parts.append(f"{b['text']}（外部等待）")
        lines.append("  卡在：" + "；".join(parts))
    vt = res.get("version_time")
    if vt:
        lines.append(f"  当前状态进入于 {_fmt_ts(vt['entered_at'])}"
                     f"（已 {_fmt_dur(vt['age_sec'])}）")
    c = res["chain"]
    lines.append(f"  链：前链深度 {c['fwd_depth']}、未完 {c['fwd_open']}/"
                 f"共 {c['fwd_total']}；后链深度 {c['back_depth']}、未完 "
                 f"{c['back_open']}/共 {c['back_total']}"
                 + ("；⚠ 在依赖环内" if c["in_cycle"] else "")
                 + (f"；悬空门控 {c['dangling']}" if c["dangling"] else ""))
    if res.get("history"):
        lines.append("  -- 历史 --")
        for t in res["history"]:
            ch = ",".join(t["changed"])
            disp = {"set": "｜派单标记置位",
                    "cleared": "｜派单标记清除"}.get(t["dispatched"], "")
            lines.append(f"  {_fmt_ts(t['epoch'])} gen{t['gen']} "
                         f"{t['state']}/{t['owner']}（{ch}）{disp}")
    if res.get("siblings"):
        lines.append("  -- 同 ref 兄弟行 --")
        for s in res["siblings"]:
            lines.append(f"  #{s['id']} [{s['state']}] {s['title']}"
                         f"（owner {s['owner']}）")
    if res.get("chain_rows"):
        for label, key in (("前链", "ancestors"), ("后链", "descendants")):
            if res["chain_rows"][key]:
                lines.append(f"  -- {label} --")
                for s in res["chain_rows"][key]:
                    lines.append(f"  #{s['id']} [{s['state']}] {s['title']}"
                                 f"（owner {s['owner']}）")
    d = res["disclosures"]
    if d.get("bad_board_files"):
        lines.append(f"  ⚠ 坏板文件 {d['bad_board_files']} 个已跳过并计数")
    return lines
