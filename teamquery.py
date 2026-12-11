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
                status = "resolved" if tgt.get("state") == "done" else "open"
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
