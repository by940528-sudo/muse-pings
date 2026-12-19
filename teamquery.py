#!/usr/bin/env python3
"""teamquery — 查询面用例层：把 boardsnap 快照＋boardhist 历史＋
gh.entity 状态拼成结构化结果 dict，文本与 --json 由同一 dict 格式化
（EXP-0012，禁止两条拼装路径）。本层不做 I/O：快照、版本、GitHub
状态都由调用方（team CLI）备好传入，判读口径全在判据层（teamgraph/teamlib 单点），
本层只组装呈现形状与格式化（ops#613 R5）。

结果 dict 通用字段：schema（teamlib.QUERY_SCHEMA_VER）、kind、
generated_at（epoch）、disclosures（坏行/读不到/缺省项计数披露，
工程原则 18：被丢弃的数据必须计数）。
"""
import teamgraph
import teamlib


def _index(snap):
    """图索引（判据层 teamgraph）：快照自带则用之，否则现建并缓存
    回快照 dict——boardsnap 事实层不建判读索引（R2 分层）。"""
    idx = snap.get("index")
    if idx is None:
        idx = teamgraph.build_index(snap["all_rows"],
                                    snap.get("archived_ids") or ())
        snap["index"] = idx
    return idx

# --json 口径自 QUERY_SCHEMA_VER=1 定版（第 4 步）：五命令
# （find/show/chain/stuck/load）的结果 dict 字段只增不改义，
# 口径变更必须递增 teamlib.QUERY_SCHEMA_VER 并在此注明。
# QUERY_SCHEMA_VER=28（出处见 rules.registry，原 27 与 main 撞号、同步 main 解冲突顺延 28）：stale_entity/stale_unblocked 实质板面活动候选增 meta created_at（boardactivity.substantive_activity_at 单点）——派生/指名 ready 行新建未满阈值不报、创建后静默满阈值照报；字段不变、判据口径变。
# QUERY_SCHEMA_VER=27：closed_issue_open_rows/board_gh_conflict finding 增 closed_at_unknown 字段、disclosures 增 closed_at_unknown_refs——closed_at 缺失时照报并披露 unknown、证据锚豁免只认显式标记；world facts 补齐 closed_at 传递与存量回填使窗外老关单证据锚豁免恢复。字段只增，出处见 rules.registry。
# QUERY_SCHEMA_VER=26（by940528-sudo/muse-ops#668 板行 4716，原 24 与 by940528-sudo/muse-ops#650、25 与 by940528-sudo/muse-ops#667 先后撞号，同步 main 顺延）：stale_entity/stale_unblocked 静默起算计入 blocked 期间——逐可行动行 max(对象 updated, blocked_by 解锁时刻 teamlib.unblocked_since, 实质板面活动 boardactivity.substantive_activity_at) 取最早一段，刚解锁行不掩盖真静默、满阈值照报；无前置/无实质行维持原口径。
# QUERY_SCHEMA_VER=25（by940528-sudo/muse-ops#667 板行 4688）：stuck board_gh_conflict/closed_issue_open_rows 区分证据锚 follow-up 行（meta ref_anchor=evidence／created_at 晚于 ref 关闭时刻／ages 兜底，teamlib.is_evidence_anchor_row 单点），证据锚行不报打架/反向僵尸、停滞按龄报；字段只增。
# QUERY_SCHEMA_VER=24（by940528-sudo/muse-ops#650 板行 4698）：stale_entity 静默基准计入解除阻塞/认领/派工/进度等实质板面活动（boardactivity.substantive_activity_at 单点，不认行 updated/lease/note 刷新），finding 增 board_activity_at、since 为基准时刻；回收自动解除与 gate 撤空门控落 meta unblocked_at。
# QUERY_SCHEMA_VER=23（by940528-sudo/muse-ops#666 板行 4643）：stuck disclosures 增 xrepo_errors（仓名->截断脱敏错误原文）与 gh_unknown_detail（ref->失败原因），find 同增 gh_unknown_detail；patrol 收件箱同步呈现。字段只增、判据不变。
# QUERY_SCHEMA_VER=22（by940528-sudo/muse-ops#615 板行 4352 R7 收口）：静默检出阈值 2 小时改 1.5 小时（teamlib.STALE_THRESHOLD_SEC 单一正本、显示走 stale_threshold_label）；巡查落行并入文员 15 分钟轮、patrol.yml 撤。
# QUERY_SCHEMA_VER=21（by940528-sudo/muse-ops#596 板行 4250）：新增 team ready 查询面（ready_result/fmt_ready，PR 就绪一句话判据 teamlib.pr_ready_verdict＋derive.verdict_chain，文本与 --json 同 dict）。
# QUERY_SCHEMA_VER=20（by940528-sudo/muse-ops#594 板行 4248）：stuck 新增 progress_stalled 类（长任务进度停滞，判据 teamlib.progress_stall，patrol 按行落 pool 检查行 src=patrol-progress-stalled:<行号>，人工 done 后冷却同 stale_row）；row_view 增 progress 摘要字段。
# QUERY_SCHEMA_VER=19（by940528-sudo/muse-ops#577 板行 4168）：静默检出阈值统一 3 小时改 2 小时（teamlib.STALE_THRESHOLD_SEC 单一正本，stale_unblocked/stale_entity/held_only/hold 豁免上限/巡查冷却同调）。
# QUERY_SCHEMA_VER=18（by940528-sudo/muse-ops#571 板行 4144）：stuck 新增 held_only_issue 类（open 单实质行已有终结、剩余活行全 /hold 且 hold 超 3 小时，patrol 按单落 pool 检查行 src=patrol-held-only:<ref>）；stale_entity 的 hold 豁免加 3 小时上限。
# QUERY_SCHEMA_VER=17（by940528-sudo/muse-ops#559 板行 4021）：stuck 撤 zombie_issue 类——板行全终结单未关改由文员每轮直关（识别即关，不落池行不等宽限），巡查 findings 不再报本类；stale_entity 对本类让位简化为文员直关承接不重复报（常驻/总单/档案豁免形态除外，照报 stale）。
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
        "progress": teamlib.row_progress(row),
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
        if rid in _index(snap)["by_id"]:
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
    refs = sorted({_index(snap)["by_id"][i].get("ref")
                   for i in ids if _index(snap)["by_id"][i].get("ref")})
    return {"mode": "keyword", "refs": refs, "row_ids": ids}


def find_result(snap, query, now, gh_by_ref=None, plan=None):
    """gh_by_ref 为 {ref: {"status": gh.ref_status|None,
    "verdicts": [...]|None}}，由 CLI 经 gh.entity 备好传入。"""
    index = _index(snap)
    plan = plan or resolve_query(snap, query)
    out = _base("find", snap, now)
    out["query"] = query
    out["mode"] = plan["mode"]
    out["rows"] = [row_view(index, index["by_id"][i], now)
                   for i in plan["row_ids"]
                   if i in index["by_id"] and not index["by_id"][i].get("virtual")]
    entities = []
    gh_unknown = 0
    gh_unknown_detail = {}
    for ref in plan["refs"]:
        gh = (gh_by_ref or {}).get(ref) or {}
        status = gh.get("status")
        if status is None:
            gh_unknown += 1
            gh_unknown_detail[ref] = teamlib.disclosure_error(
                gh.get("error") or "原因未记录（调用方未传 error）")
        review_rows = [r["id"] for r in snap["all_rows"]
                       if r.get("ref") == ref and teamlib.is_review_row(r)]
        entities.append({
            "ref": ref, "status": status,
            "verdicts": gh.get("verdicts"),
            "has_verdict": (bool(gh.get("verdicts"))
                            if gh.get("verdicts") is not None else None),
            "review_rows": review_rows})
    out["entities"] = entities
    if gh_unknown:
        out["disclosures"]["gh_unknown_refs"] = gh_unknown
        out["disclosures"]["gh_unknown_detail"] = gh_unknown_detail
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
        for ref, err in sorted(
                (d.get("gh_unknown_detail") or {}).items()):
            lines.append(f"  {ref}：{err}")
    return lines


# ---------- chain ----------

def chain_result(snap, target, now):
    """target 为行号（int）或 ref（str，取主行：未 done 最小行号，
    全 done 取最小行号）。行不存在返回 None。"""
    index = _index(snap)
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
    median = teamgraph.load_assignable(entries)
    pool_rows = [r for r in rows if r["owner"] == "pool"
                 and r["state"] in ("ready", "doing")]
    out = _base("load", snap, now)
    out["people"] = entries
    out["median_total"] = median
    out["pool"] = {"total": len(pool_rows),
                   "review_open": sum(1 for r in pool_rows
                                      if teamlib.is_review_row(r)),
                   "rows": [row_view(_index(snap), r, now)
                            for r in pool_rows]}
    if who is not None:
        mine = [r for r in rows if r["owner"] == who
                and r["state"] != "done"]
        out["detail"] = {
            "who": who,
            "rows": [row_view(_index(snap), r, now)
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


# ---------- stuck（判读单点 teamgraph.stuck_findings，
# 本节只组装结果 dict 与格式化，ops#613 R5） ----------


def stuck_result(snap, now, ages=None, xrepo=None, gh_by_ref=None,
                 unknown_segments=None, budget_sec=None,
                 elapsed_sec=None, gh_errors=None):
    """stuck 结果 dict：判读只调 teamgraph.stuck_findings（板侧＋
    GitHub 侧＋去重/冷却，ops#613 R5），本函数只组装呈现形状与
    输入侧披露（xrepo 错误/降级段、时延预算段），不判读。
    xrepo 为 gh.xrepo_snapshot 输出，gh_by_ref 为
    {ref: gh.ref_status|None}（CLI 备好传入）。"""
    index = _index(snap)
    findings, judged = teamgraph.stuck_findings(
        index, snap["rows"], snap["all_rows"], snap["stamp_epochs"],
        now, ages=ages, xrepo=xrepo, gh_by_ref=gh_by_ref,
        gh_errors=gh_errors)
    out = _base("stuck", snap, now)
    if xrepo is not None:
        error_repos = [k for k, v in xrepo.items() if "error" in v]
        if error_repos:
            out["disclosures"]["xrepo_error_repos"] = error_repos
            # 错误原文披露（ops#666）：仓名清单之外带截断脱敏
            # 原文，事后可区分二级限流/5xx/超时/权限。
            out["disclosures"]["xrepo_errors"] = {
                k: teamlib.disclosure_error(xrepo[k].get("error"))
                for k in error_repos}
        degraded = [f"{k}: {d}" for k, v in xrepo.items()
                    for d in (v.get("degraded") or ())]
        if degraded:
            out["disclosures"]["xrepo_degraded"] = degraded
    # 时延预算降级披露（ops#379 板行 3832）：预算耗尽未读的段
    # 列 unknown_segments，恒 present（空＝全段读完）；budget/
    # elapsed 供消费方核时延。读不到不当干净。
    out["disclosures"]["unknown_segments"] = list(
        unknown_segments or ())
    if budget_sec is not None:
        out["disclosures"]["budget_sec"] = budget_sec
    if elapsed_sec is not None:
        out["disclosures"]["elapsed_sec"] = round(elapsed_sec, 1)
    out["disclosures"].update(judged)
    out["findings"] = findings
    out["count"] = len(findings)
    out["expected_waiting"] = teamgraph.expected_waiting(
        index, snap["rows"], now)
    return out


_STUCK_LABEL = {
    "dispatch_stale": "派单悬置", "lease_expired": "租约过期",
    "owner_silent": "持活者静默", "blocker_idle": "blocker 静默卡人",
    "ready_unclaimed": "ready 无人认领",
    "stale_unblocked": f"无阻塞超 {teamlib.stale_threshold_label()}未动",
    "dangling_block": "悬空门控", "cycle": "依赖成环",
    "board_gh_conflict": "板与 GitHub 打架",
    "closed_issue_open_rows": "反向僵尸（单已关行未收）",
    "stale_entity": f"久未更新（单/PR 级超 {teamlib.stale_threshold_label()}）",
    "held_only_issue": "活干完只剩 held 行（单未关无人提醒）",
    "progress_stalled": "进度停滞（长任务超 30 分钟无进度）",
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
        for ref, err in sorted(
                (d.get("gh_unknown_detail") or {}).items()):
            lines.append(f"  {ref}：{err}")
    if d.get("closed_at_unknown_refs"):
        lines.append(f"⚠ {len(d['closed_at_unknown_refs'])} 个已关"
                     "单/PR 的 closed_at unknown（关闭时刻缺失，"
                     "证据锚豁免只认显式标记，finding 照报）："
                     f"{d['closed_at_unknown_refs']}")
    if d.get("stale_entity_unknown_updated"):
        lines.append(f"⚠ {d['stale_entity_unknown_updated']} 个 open "
                     "单/PR 的 updated_at 读不到（久未更新检测"
                     "跳过并计数，不当干净）")
    if d.get("xrepo_error_repos"):
        lines.append(f"⚠ 跨仓快照失败的仓：{d['xrepo_error_repos']}"
                     "（这些仓的 PR 无行检查本轮缺省）")
        for repo, err in sorted(
                (d.get("xrepo_errors") or {}).items()):
            lines.append(f"  {repo}：{err}")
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
    index = _index(snap)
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


# ---------- ready（PR 就绪一句话，by940528-sudo/muse-ops#596） ----------

def ready_result(ref, facts, chain, now):
    """PR 就绪结果 dict：判据只调 teamlib.pr_ready_verdict，
    chain 由调用方经 derive.verdict_chain 备好；文本与 --json
    同一 dict 格式化（EXP-0012）。facts 为 None/not_pr 时由
    调用方先行处置，不进本函数。"""
    verdict = teamlib.pr_ready_verdict(facts, chain=chain, now=now)
    return {"schema": teamlib.QUERY_SCHEMA_VER, "kind": "ready",
            "generated_at": now, "ref": facts.get("ref") or ref,
            "url": facts.get("url") or "",
            "title": facts.get("title") or "",
            "head_sha": facts.get("head_sha") or "",
            "base_ref": facts.get("base_ref") or "",
            "verdict": verdict,
            "disclosures": {"bad_board_files": 0, "bad_files": []}}


def fmt_ready(res):
    v = res["verdict"]
    lines = [f"== team ready · {res['ref']} ==",
             v["summary"]]
    for b in v["blockers"]:
        lines.append(f"  卡点：{b}")
    for u in v["unknowns"]:
        lines.append(f"  未核实：{u}")
    for n in v["notes"]:
        lines.append(f"  已核：{n}")
    if v.get("queue_reason"):
        lines.append(f"  排队原因：{v['queue_reason']}")
    lines.append(f"  当前头 {(res['head_sha'] or '')[:8]}"
                 f"｜目标分支 {res['base_ref'] or 'unknown'}"
                 f"｜截至 {_fmt_ts(v['as_of'])} JST"
                 f"｜来源：{v['source']}")
    if res.get("url"):
        lines.append(f"  {res['url']}")
    return lines
