#!/usr/bin/env python3
"""teamgraph — team 查询面的纯函数图与聚合层（零 I/O）。

为什么存在：链长、负载分解、卡住判据这类口径，过去每次巡查都靠人
手拼板数据，拼两次可能得两个结论。本模块把全部口径收敛到一处：
输入只有 teamlib 的 Row dict、戳与时刻，输出只有结构化 dict；
读板、读 GitHub、格式化全在别的模块（boardsnap / gh.entity /
teamquery），本模块不碰任何 I/O，夹具可全量断言。

口径正本＝muse-ops spec/参考层/team查询面设计.md 第五节：
- 图节点＝活板行＋归档行（归档行以 archived=True 参与；只有 id、
  无行内容的归档号建成虚拟 done 节点，作链的合法终点）。
- 唯一计入链长的边＝blocked_by 里的整数行号。自由文本门控是
  外部等待：不入深度、随行计数披露。指向不存在行号的整数门控是
  悬空：不算解、不入深度、单列计数（与 teamlib.blocked_resolved
  「不存在不算解」同口径）。
- 四个数：前链深度（blocked_by 方向最长路径边数）／前链未完数
  （祖先中 state≠done 的数＝真正还在等的量）；后链深度（依赖者
  方向最长路径边数）／后链未完数（后代中未完成数＝一动解锁多少）。
  深度只答「链有多长」，与完成无关：done 节点照常计深度。
- 成环：环内深度按 SCC 压缩后一步计，环本身作异常单列
  （in_cycle／cycles），不许遍历爆栈或给环编造深度。
- 年龄一律以版本时间计（boardhist 给出 {行号: 当前 (state, owner)
  组合的进入时刻}）；无版本时间时年龄项为 None 并标 age_known
  为 False，不许拿 updated 冒充（updated 混着 nudge 等元数据写）。
- 负载标量不另立口径：total 直接用 teamlib.load_count
  （ready＋doing）；本模块只做分解。
"""
import statistics

import boardactivity
import stuckloop
import teamlib
from rules.policy import (  # noqa: E402 阈值单点
    BLOCKER_IDLE_BAI0_RELAY_SEC, BLOCKER_IDLE_SEC, DISPATCH_CAP_SEC,
    PATROL_COOLDOWN_SEC, READY_UNCLAIMED_SEC)



def broadcast_updated(r):
    """广播行 updated 解析：缺失/坏值返回 0（异常口径）。"""
    try:
        return int(r.get("updated") or 0)
    except (TypeError, ValueError):
        return 0


def dispatched_ts(row):
    """行 meta 的派单标记时刻；无标记／坏值返回 0（与 team 同口径）。"""
    v = teamlib.parse_meta(row.get("meta") or "").get("dispatched", "")
    return int(v) if str(v).isdigit() else 0


# ---------- 图索引 ----------

def build_index(rows, archived_ids=()):
    """行列表 -> 图索引 dict。rows 中归档行须带 archived=True；
    archived_ids 是全部归档号（供悬空判定与虚拟节点）。"""
    by_id = {}
    for r in rows or ():
        by_id[r["id"]] = r
    arch = {int(x) for x in archived_ids or ()}
    for aid in arch:
        if aid not in by_id:
            by_id[aid] = {"id": aid, "owner": "", "state": "done",
                          "blocked_by": [], "lease_until": 0, "gen": 0,
                          "ref": "", "title": "(归档行)", "updated": 0,
                          "kind": "", "src": "", "due": 0, "holder": "",
                          "meta": "", "archived": True, "virtual": True}
    edges, children, dangling, ext_gates = {}, {}, {}, {}
    for rid, r in by_id.items():
        ints, texts = [], []
        for b in r.get("blocked_by") or ():
            (ints if isinstance(b, int) else texts).append(b)
        live = [b for b in ints if b in by_id]
        miss = [b for b in ints if b not in by_id]
        edges[rid] = live
        if miss:
            dangling[rid] = miss
        if texts:
            ext_gates[rid] = list(texts)
        for b in live:
            children.setdefault(b, []).append(rid)
    for v in children.values():
        v.sort()
    return {"by_id": by_id, "edges": edges, "children": children,
            "dangling": dangling, "ext_gates": ext_gates,
            "archived_ids": arch,
            "cycles": _cycles(by_id, edges)}


def _cycles(by_id, edges):
    """Tarjan SCC：size>1 的分量与自环即环。返回环列表（每环 id 升序）。"""
    index_of, low, on_stack, stack, out = {}, {}, set(), [], []
    counter = [0]
    import sys as _sys
    _sys.setrecursionlimit(max(1000, len(by_id) * 4 + 100))

    def strongconnect(v):
        index_of[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in edges.get(v, ()):
            if w not in index_of:
                strongconnect(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], index_of[w])
        if low[v] == index_of[v]:
            comp = []
            while True:
                w = stack.pop()
                on_stack.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                out.append(sorted(comp))
            elif v in edges.get(v, ()):
                out.append([v])

    for v in by_id:
        if v not in index_of:
            strongconnect(v)
    out.sort(key=lambda c: c[0])
    return out


def _comp_map(index):
    """行号 -> SCC 编号（环成员同号，其余各自一号）。"""
    comp = {}
    for i, cyc in enumerate(index["cycles"]):
        for rid in cyc:
            comp[rid] = ("cyc", i)
    for rid in index["by_id"]:
        comp.setdefault(rid, ("one", rid))
    return comp


def _reachable(index, start, adj):
    """从 start 沿 adj 可达的节点集（不含 start 本人；环绕回 start
    也不计本人）。"""
    seen, stack = set(), list(adj.get(start, ()))
    while stack:
        v = stack.pop()
        if v == start or v in seen:
            continue
        seen.add(v)
        stack.extend(adj.get(v, ()))
    return seen


def _depth(index, comp, adj):
    """压缩 DAG 上从 start 出发的最长路径边数（环压成一个节点，
    环内步数不另计）。返回函数 depth(rid)。"""
    import sys as _sys
    _sys.setrecursionlimit(max(1000, len(index["by_id"]) * 4 + 100))
    cadj = {}
    for rid, outs in adj.items():
        cs = {comp[o] for o in outs if comp[o] != comp[rid]}
        cadj.setdefault(comp[rid], set()).update(cs)
    memo = {}

    def depth_comp(c):
        if c in memo:
            return memo[c]
        memo[c] = 0  # 防御：压缩后应为 DAG，此行只作保险
        best = 0
        for nxt in cadj.get(c, ()):
            best = max(best, depth_comp(nxt) + 1)
        memo[c] = best
        return best

    return lambda rid: depth_comp(comp[rid])


def chain_metrics(index, rid):
    """单行链指标（设计稿 5.2 四个数＋披露项）。行不存在返回 None。"""
    by_id = index["by_id"]
    if rid not in by_id:
        return None
    comp = _comp_map(index)
    anc = _reachable(index, rid, index["edges"])
    desc = _reachable(index, rid, index["children"])
    fwd_depth = _depth(index, comp, index["edges"])
    back_depth = _depth(index, comp, index["children"])

    def open_count(nodes):
        return sum(1 for n in nodes
                   if (by_id.get(n) or {}).get("state") != "done")

    in_cycle = any(rid in c for c in index["cycles"])
    return {
        "id": rid,
        "fwd_depth": fwd_depth(rid),
        "fwd_total": len(anc),
        "fwd_open": open_count(anc),
        "back_depth": back_depth(rid),
        "back_total": len(desc),
        "back_open": open_count(desc),
        "ancestors": sorted(anc),
        "descendants": sorted(desc),
        "in_cycle": in_cycle,
        "dangling": list(index["dangling"].get(rid, ())),
        "ext_gates": list(index["ext_gates"].get(rid, ())),
        "fwd_external": sum(1 for n in anc if n in index["ext_gates"]),
    }


# ---------- 负载分解 ----------

def load_breakdown(rows, who, stamp=None, now=0, ages=None):
    """一人负载分解。stamp 为 teamlib.parse_stamp dict 或 None；
    ages 为 {行号: 版本进入时刻} 或 None（None 时年龄项缺省）。"""
    mine = [r for r in rows or () if r["owner"] == who]
    active = [r for r in mine if r["state"] in ("ready", "doing")]
    by_state = {"doing": 0, "ready_free": 0, "ready_gated": 0}
    by_kind = {}
    for r in active:
        if r["state"] == "doing":
            by_state["doing"] += 1
        elif r.get("blocked_by"):
            by_state["ready_gated"] += 1
        else:
            by_state["ready_free"] += 1
        k = r.get("kind") or "(无kind)"
        by_kind[k] = by_kind.get(k, 0) + 1
    doing_ages, age_known = [], True
    for r in mine:
        if r["state"] != "doing":
            continue
        since = (ages or {}).get(r["id"])
        if since is None:
            age_known = False
        else:
            doing_ages.append(max(0, now - since))
    doing_age = None
    if doing_ages:
        doing_age = {"oldest": max(doing_ages),
                     "median": int(statistics.median(doing_ages))}
    quota = {"state": "unknown", "u": None, "limit": None}
    if stamp is None:
        quota["state"] = "no_stamp"
    else:
        qn = teamlib.quota_numbers(stamp.get("raw") or {}, now)
        if qn is not None:
            u, _t, limit, _rem = qn
            quota = {"state": "ok" if u <= limit else "over",
                     "u": round(u, 4), "limit": round(limit, 4)}
    return {
        "who": who,
        "total": teamlib.load_count(rows or (), who),
        "by_state": by_state,
        "by_kind": by_kind,
        "doing_age": doing_age,
        "age_known": age_known and bool(doing_ages) if any(
            r["state"] == "doing" for r in mine) else True,
        "review_open": sum(1 for r in active
                           if (r.get("kind") or "") == "review"),
        "due_open": sum(1 for r in mine
                        if r["state"] != "done"
                        and (r.get("kind") or "") in ("ask", "veto")
                        and r.get("due") and r["due"] < now),
        "stamp_epoch": (stamp or {}).get("epoch"),
        "stamp_fresh": bool(stamp) and now - stamp["epoch"] <= teamlib.stamp_ttl_sec(stamp.get("raw") or {}, now, member=who),
        "quota": quota,
    }


# ---------- 卡住判据（板侧，纯函数） ----------

def _unblocked(r, by_id, arch):
    # 无未满足前置（done/cancel 同列，ops#534；判据单点
    # teamlib.blocked_resolved）；文本/悬空/未终结算阻塞。
    bb = r.get("blocked_by") or []
    return not bb or teamlib.blocked_resolved(
        bb, by_id, arch)

def _stale_unblocked(r, now, by_id, arch, stamp_meta=None):
    # 无阻塞超阈值未更新即异常（用户亲令，阈值现 1.5h）。只判
    # ready（doing 有 lease/dispatch 覆盖）；广播行 ready_unclaimed
    # 出声不双报，held/decide 裁决窗不算静默，meta 残留不豁免。
    if r["state"] != "ready" or not _unblocked(r, by_id, arch):
        return False
    # owner 周用量硬耗尽（判据 rules.quota.quota_exhausted）：
    # 池认领者不能替 owner 本人/用户面依赖推进，派生归因
    # 行只繁殖；重置后静默钟照旧起算、满阈值照报。
    if teamlib.quota_exhausted(
            (stamp_meta or {}).get(r.get("owner") or ""), now):
        return False
    if teamlib.is_broadcast(r) or teamlib.is_held(r):
        return False
    # 巡查机制行不自触发，不算实质静默行；例外归因行自指
    # 一层（判据 stuckloop.attribution_self_trigger，出处见
    # rules.registry），回路不靠人工巡查保。
    if teamlib.is_patrol_row(r) and not stuckloop.attribution_self_trigger(r):
        return False
    if r.get("kind") == "decide" and (r.get("due") or 0) > now:
        return False
    updated = r.get("updated") or 0
    if not updated:
        return False
    # 起算计入 blocked 期间（ops#668＋ops#650 unblocked_at
    # 落痕）：max(updated, 解锁时刻)，刚解锁不误报、满阈值
    # 照报；未来时刻是坏数据不作起算。返回 epoch 供 since/
    # 冷却同源。
    cand = max(teamlib.unblocked_since(
        r.get("blocked_by") or [], by_id, arch) or 0,
        boardactivity.substantive_activity_at(r, by_id, arch))
    since = max(updated, cand if cand <= now else 0)
    return since if now - since > teamlib.STALE_UNBLOCKED_SEC \
        else False


def _blocker_idle_finding(r, tgt, b, now):
    # relay-pending 单点判据：blocker owner=bai0 且静默未超窗
    # 标 True（finding 保留单列不进聚合唤醒），超窗转 False
    # 恢复报告；终结/改派/下游新增由 finding 消失或指纹
    # 稳定键变化自然恢复。
    relay = tgt["owner"] == "bai0" and now - tgt["updated"] <= BLOCKER_IDLE_BAI0_RELAY_SEC
    return {"category": "blocker_idle", "row_id": r["id"], "owner": tgt["owner"],
            "blocker_id": b, "blocker_owner": tgt["owner"],
            "blocker_state": tgt["state"], "blocker_updated": tgt["updated"],
            "relay_pending": relay, "since": r["updated"],
            "waiting_on": (f"#{r['id']}（owner {r['owner']}）等 #{b}（owner {tgt['owner']}，{tgt['state']}）"
                           f"已 {(now - r['updated']) // 60} 分钟，#{b} 自 updated 起静默 {(now - tgt['updated']) // 60} 分钟"),
            "action": (f"relay-pending：等 bai0 推进或收口 #{b}，聚合巡查不重复唤醒，静默超 24h 恢复报告" if relay else
                       f"催 {tgt['owner']} 推进或收口 #{b}（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说")}


def board_findings(index, rows, stamp_epochs, now, ages=None, stamp_meta=None,
                   ready_unclaimed_sec=READY_UNCLAIMED_SEC,
                   dispatch_cap=DISPATCH_CAP_SEC,
                   blocker_idle_sec=BLOCKER_IDLE_SEC):
    """板侧卡住扫描。stamp_epochs 为 {代号: 戳 epoch}。每条 finding： {category, row_id, owner, waiting_on,
    since, action}（EXP-0007 四件套）。GitHub 侧类别不在本函数，由同层 stuck_findings 拼 gh.entity 结果补入（ops#613
    R5）。"""
    by_id = index["by_id"]
    out = []

    def add(cat, r, waiting_on, since, action, **extra):
        f = {"category": cat, "row_id": r["id"],
             "owner": r["owner"], "ref": r.get("ref") or "",
             "waiting_on": waiting_on,
             "since": since, "action": action}
        f.update(extra)
        out.append(f)

    in_cycle = {x for cyc in index["cycles"] for x in cyc}

    idle_candidates = []
    for r in sorted(rows or (), key=lambda x: x["id"]):
        dts = dispatched_ts(r)
        if r["state"] == "doing":
            af = boardactivity.activity_finding(r, now, by_id, index.get("archived_ids") or (), dispatch_cap)
            if af and af[0] == "dispatch_stale":
                add("dispatch_stale", r, f"{r['owner']} 的子 agent 派单", af[1], "派工者收口：判读子 agent 交件后续办或 done；子 agent 已死且租约判读 stale 后 claim --takeover 接管（ops#969）")
            elif af:
                add("lease_expired", r, r["owner"], af[1], "催 owner claim 续租续办或 done 收口；无人接手落 pool 行请认领者改派")
            stall = teamlib.progress_stall(r, now, by_id, index.get("archived_ids") or ())
            if stall:
                # 长任务进度停滞（by940528-sudo/muse-ops#594
                # 板行 4248）：判据单点 teamlib.progress_stall
                # （doing＋派单＋进度指针，基准超 30 分钟）；
                # 回明最后进度时刻/阶段/计数，不靠日志推断。
                _cnt = (f"已完成 {stall['done']}"
                        + (f"/{stall['total']}"
                           if stall["total"] is not None else "")
                        if stall["done"] is not None
                        else "尚无进度上报")
                add("progress_stalled", r,
                    f"#{r['id']}（owner {r['owner']}）进度停滞："
                    f"最后进度 {stall['last_at']}（epoch）"
                    + (f"、阶段「{stall['stage']}」"
                       if stall["stage"] else "")
                    + f"、{_cnt}，指针 {stall['pointer']}",
                    stall["last_at"],
                    "owner 核子 agent/长跑存活：活着就 team "
                    "progress 上报进度续心跳；已死或超时就凭"
                    "进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 "
                    "updated 销账（by940528-sudo/muse-ops#594）",
                    progress_pointer=stall["pointer"],
                    progress_at=stall["last_at"],
                    progress_stage=stall["stage"],
                    progress_done=stall["done"],
                    progress_total=stall["total"])
            if r["owner"] != "pool":
                ep = (stamp_epochs or {}).get(r["owner"])
                if ep is None or now - ep > teamlib.T1_SEC:
                    add("owner_silent", r, r["owner"], ep,
                        "owner 戳已过期：先敲 owner 确认存活；确认掉线按"
                        "改派流程接手（活的恢复与人解耦）")
        stale = _stale_unblocked(r, now, by_id, index.get("archived_ids") or (), stamp_meta=stamp_meta)
        if stale:
            add("stale_unblocked", r,
                f"#{r['id']}（owner {r['owner']}）无未满足前置，"
                f"静默起算={stale}（max(updated={r['updated']}, "
                f"解锁时刻)，ops#668）起超 "
                f"{teamlib.stale_threshold_label()}未动",
                stale, stuckloop.ATTRIBUTION_ACTION,
                attribution_row=1 if stuckloop.is_attribution_row(r) else 0)
        if r["state"] == "ready" and r["owner"] == "pool" \
                and not r.get("blocked_by") and not stale:
            if teamlib.is_broadcast(r):
                # 广播行按设计不认领、等全队回帖后关行，但不再
                # 设预期等待窗（by940528-sudo/muse-ops#526 板行
                # 3780，裁定评论 7770904485）：落行后下一轮检出
                # 即以 ready_unclaimed 出声，不等 24h、也不等
                # ready 无人认领 4h 线（该线只管普通池行）。
                # since 用 updated（不靠版本龄）；updated 缺失/
                # 异常照报并披露异常值，防静默无期限。
                updated = broadcast_updated(r)
                _miss = teamlib.broadcast_missing(r)
                _miss_txt = (f"缺席 {'、'.join(_miss)}"
                             if _miss else
                             ("份额已齐" if teamlib.broadcast_roster(r)
                              else "存量无名册、回帖对账"))
                if updated <= 0 or updated > now:
                    add("ready_unclaimed", r,
                        f"广播行未关（updated 异常：{updated}，"
                        "缺失或在未来）",
                        updated if updated > 0 else None,
                        "核行数据 updated 来源并修正；"
                        + _miss_txt
                        + "；齐则带 --close-broadcast 认领关行，"
                        "未齐催缺席成员 team share 登记份额")
                else:
                    add("ready_unclaimed", r,
                        "广播行未关（按设计不认领；无预期等待窗，"
                        "落行即出声；" + _miss_txt + "）", updated,
                        "齐则带 --close-broadcast 认领关行，未齐"
                        "催缺席成员 team share 登记份额；确属误建"
                        "cancel --reason <说明链接> 销行留痕")
            else:
                since = (ages or {}).get(r["id"])
                if since is not None and now - since > ready_unclaimed_sec:
                    add("ready_unclaimed", r, "池中无人认领", since,
                        "池内认领者处置：适格者 claim；无人适格则挂起并注明等谁")
        # dangling_block 只查非终结行（裁定三）：done 行悬空门控
        # 是历史数据（锚点板行 1548->1546），不报、不改数据。
        for miss in (index["dangling"].get(r["id"], ())
                     if r["state"] != "done" else ()):
            add("dangling_block", r, f"不存在的行 #{miss}", None,
                "核对 blocked_by 是否笔误；目标行已归档误删则补行或解门控")
        # title_gate_mismatch（by940528-sudo/muse-ops#379 方案 C
        # 板行 3834）：存量未 done 行标题门控声明与机读门控
        # （blocked_by/hold）不一致——落行端 add/gate 已硬拒新
        # 增不一致，存量靠巡查同判据检出落 check 行处置。判据
        # 单点 teamlib.title_gate_errors（引号段/已终结前置/
        # decide·check 描述性弱触发/广播行豁免同落行端口径，
        # 防巡查刷误报）。
        if r["state"] != "done":
            for err in teamlib.title_gate_errors(
                    rows, r.get("title") or "",
                    r.get("blocked_by") or (), kind=r.get("kind") or "",
                    meta=r.get("meta") or "",
                    archived_ids=index.get("archived_ids") or ()):
                add("title_gate_mismatch", r, err, r.get("updated"),
                    "按标题声明补机读门控（team gate 挂 blocked_by，"
                    "或 /hold 写明恢复责任人），或确认标题声明已"
                    "失效后落行说明并关行/取代换行改标题；结论"
                    "登记 by940528-sudo/muse-ops#379")
        # blocker_idle（ops#261 Phase 0）：被卡行等着、blocker 行却
        # 静默——球在 blocker owner 手里没人催。口径写明：被卡等待
        # 自被卡行 updated 起算、blocker 静默自 blocker 行 updated
        # 起算（板上无 blocked 起点列，updated 为现有可得口径，只
        # 会低估不会高估），双超 blocker_idle_sec（1 小时，与 T1
        # 同值）才报；blocker owner 本人戳新鲜但在忙别的照样报，
        # 静默看行不看人。环内互卡由 cycle 类别覆盖，不重复报。
        if r["state"] != "done" and r.get("updated") and now - r["updated"] > blocker_idle_sec:
            for b in r.get("blocked_by") or ():
                if not isinstance(b, int):
                    continue
                tgt = by_id.get(b)
                if tgt is None or teamlib.dependency_terminal(tgt) \
                        or tgt.get("virtual") \
                        or (r["id"] in in_cycle and b in in_cycle):
                    continue
                if not tgt.get("updated") or now - tgt["updated"] <= blocker_idle_sec: continue
                idle_candidates.append((r, tgt, _blocker_idle_finding(r, tgt, b, now)))
    # blocker_idle 去重（裁定二）：同一根因只报根因行一条——
    # blocker 本人还被未完行卡住时，本条是传递等待，根因在更
    # 上游，由直接等根因的那条报；下游受影响行清单附根因项。
    for r, tgt, finding in idle_candidates:
        if any(isinstance(b, int) and b in by_id
               and not teamlib.dependency_terminal(by_id.get(b))
               for b in tgt.get("blocked_by") or ()):
            continue
        affected = sorted(
            x for x in _reachable(index, tgt["id"], index["children"])
            if (by_id.get(x) or {}).get("state") != "done")
        finding["affected_row_ids"] = affected
        if len(affected) > 1:
            finding["waiting_on"] += (
                f"；下游共 {len(affected)} 行受影响"
                f"（{'、'.join('#' + str(x) for x in affected)}）")
        out.append(finding)
    for cyc in index["cycles"]:
        first = by_id.get(cyc[0]) or {"id": cyc[0], "owner": ""}
        chain = " → ".join(f"#{x}" for x in cyc + [cyc[0]])
        out.append({"category": "cycle", "row_id": cyc[0],
                    "owner": first.get("owner", ""),
                    "waiting_on": f"依赖成环：{chain}", "since": None,
                    "action": "裁决拆环：环内至少一行的 blocked_by 须改指"
                              "或销行，链长数字对环内行只作参考"})
    order = {"dispatch_stale": 0, "progress_stalled": 1,
             "lease_expired": 2, "owner_silent": 3,
             "stale_unblocked": 4, "blocker_idle": 5,
             "ready_unclaimed": 6, "dangling_block": 7, "cycle": 8,
             "title_gate_mismatch": 9}
    out.sort(key=lambda f: (order.get(f["category"], 10), f["row_id"]))
    return out

# ---------- stuck GitHub 侧判读（ops#613 R5：自呈现层 teamquery
# 归位判据层；patrol 不再 import render，src 前缀直引 teamlib
# 单点。呈现层 stuck_result 只组装结果 dict 与格式化。） ----------


# 板行全终结单未关（原 zombie_issue）已由文员直关承接
# （by940528-sudo/muse-ops#559）：巡查不再报本类、不落收尾行；
# stale_entity 对本类的让位见 _stale_entity_findings。

# 巡查检查行人工 done 后冷却窗（与 stale_entity 同口径）：处置
# 不更新对象状态，无冷却则检查行一 done 下一巡查即叠新行；
# done 后静默再满窗仍未消解则再报（新一段）。patrol 自动收尾
# （meta.patrol_closed）不启动冷却。
# PATROL_COOLDOWN_SEC 定义在 rules.policy（阈值单点），上方导入。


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


def _closed_issue_findings(snap, now, xrepo, gh_by_ref, ages=None):
    """反向僵尸：issue 已 closed、名下仍有 open 实质行
    （ready/doing 均算，不限 kind）-> 一单一一条
    closed_issue_open_rows finding，交 patrol 按单落 pool
    收尾行（src 见 teamlib.CLOSED_ISSUE_SRC_PREFIX），义务
    ＝逐行判 done/cancel 并回帖关单单据。已关证据只认正
    证据：xrepo closed_issues（近窗）＋gh_by_ref 逐 ref
    状态（覆盖窗外老关单）；xrepo 某仓 error 时只靠
    gh_by_ref。实质行排除巡查机制行、cancelled 行、文员
    静默行（ref 借挂，生命周期归文员检出）与虚拟行；证据
    锚行不算实质行，同单另有实质行照常报。收尾行人工
    done 后冷却窗内不重报，窗满行仍 open 再报。"""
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
                cur["closed_at"] = cur["closed_at"] or _iso_epoch(st.get("closed_at"))
    if not closed:
        return []
    open_by_ref = {}
    for r in snap["all_rows"]:
        if r.get("virtual") or r["state"] not in ("ready", "doing"):
            continue
        if teamlib.is_patrol_row(r) or teamlib.is_cancelled(r) or teamlib.is_silence_row(r):
            continue
        ref = teamlib.normalize_ref(r.get("ref") or "")
        if ref in closed:
            # 证据锚 follow-up 行（ops#667）不算反向僵尸实质行，停滞按龄报；同单另有实质行照常报。
            if teamlib.is_evidence_anchor_row(r, closed[ref]["closed_at"], (ages or {}).get(r["id"])):
                continue
            open_by_ref.setdefault(ref, []).append(r)
    findings = []
    for ref in sorted(open_by_ref):
        rows = sorted(open_by_ref[ref], key=lambda r: r["id"])
        info = closed[ref]
        if _patrol_cooled(snap["all_rows"], teamlib.CLOSED_ISSUE_SRC_PREFIX + ref, now, basis_epoch=info["closed_at"]):
            continue
        ids = [r["id"] for r in rows]
        findings.append({
            "category": "closed_issue_open_rows",
            "row_id": ids[0], "row_ids": ids,
            "owner": "pool", "ref": ref,
            "entity_title": info["title"],
            "closed_at": info["closed_at"],
            # 关闭时刻缺失照报标 unknown（豁免只认显式标记）
            "closed_at_unknown": info["closed_at"] is None,
            "waiting_on": f"{ref} 已 closed 但名下仍有 "
                          f"{len(rows)} 行 open"
                          f"（{'、'.join('#' + str(i) for i in ids)}）"
                          + (f"「{info['title'][:40]}」"
                             if info["title"] else "")
                          + ("（closed_at unknown，豁免只认显式标记）"
                             if info["closed_at"] is None else ""),
            "since": info["closed_at"],
            "action": "认领收尾：逐行判 done/cancel（活已完/"
                      "已转手落新行改指/作废 cancel），并回帖"
                      "关单单据写明每行去向；确需续办则重开单"
                      "或落新单改指，不许留 open 行挂已关单"
                      "（by940528-sudo/muse-ops#537）"})
    return findings


def _held_only_findings(snap, now, xrepo):
    """活干完只剩 held 行的 open 单（by940528-sudo/muse-ops#571
    板行 4144，实证 ops#563：修法 PR 已合、实质行 4067/4074/4083
    全 done，唯一活行 4071 为等未来夜间窗的复测行 doing+/hold，
    文员直关因活行未终结不触发、stale 因 hold 豁免不触发、
    租约未过期，单呈「正在干」无人被提醒）。

    判据（全机械、零新增 REST，open 证据走 xrepo 快照同
    stale_entity）：open issue 名下实质行（排除巡查机制行与
    文员静默行，同 _closed_issue_findings 口径）至少一行已终结
    （dependency_terminal，含归档 done），剩余活行至少一行且
    全部 is_held，且最老 hold_at 距今超 STALE_ENTITY_SEC（1.5h，
    与无阻塞静默异常线同值；hold_at 缺失按起算不明计超窗，
    不让坏数据换无限豁免）。等待不合法：held 行不因登记
    时间等待豁免（无证据 hold 不放宽）。
    常驻/总单/档案形态豁免（同文员
    直关口径，is_standing_title）。xrepo 缺省/某仓 error 该仓
    不判（读不到不当 open 证据，disclosures 已报）。

    处置口径（禁等待期，ops#526）：关单不许挂未来时间窗复测
    ——证据齐（关联 PR 已合等）即关单，复测独立成行/成单、
    复测坏了走事故落单重开；确等事件（非日历）就 gate 挂
    blocked_by 写明等谁与到期动作并 /ready 解除 hold。finding
    交 patrol 按单落 pool 检查行（src=patrol-held-only:<ref>），
    人工 done 后冷却同 _patrol_cooled（basis=最老 hold_at，
    新一轮 hold 起算晚于检出即新一段不冷却）。"""
    if not xrepo:
        return []
    rows_by_ref = {}
    for r in snap["all_rows"]:
        if r.get("virtual"):
            continue
        ref = teamlib.normalize_ref(r.get("ref") or "")
        if ref:
            rows_by_ref.setdefault(ref, []).append(r)
    findings = []
    for repo_full in sorted(xrepo):
        entry = xrepo[repo_full] or {}
        if "error" in entry:
            continue
        for it in entry.get("open_issues") or ():
            if it.get("number") is None:
                continue
            title = (it.get("title") or "").strip()
            if teamlib.is_standing_title(title):
                continue
            ref = teamlib.make_ref(repo_full, it["number"])
            rows = [r for r in rows_by_ref.get(ref) or ()
                    if not teamlib.is_patrol_row(r)
                    and not teamlib.is_silence_row(r)]
            terminal = [r for r in rows if teamlib.dependency_terminal(r)]
            live = [r for r in rows if not teamlib.dependency_terminal(r)]
            if not terminal or not live: continue
            if not all(teamlib.is_held(r) for r in live):
                continue
            hold_ats = [teamlib.hold_at(r) for r in live]
            oldest = min(hold_ats) if all(hold_ats) else 0
            if oldest and now - oldest <= teamlib.STALE_ENTITY_SEC:
                continue
            if _patrol_cooled(snap["all_rows"],
                              teamlib.HELD_ONLY_SRC_PREFIX + ref, now,
                              basis_epoch=oldest or None):
                continue
            live_ids = sorted(r["id"] for r in live)
            findings.append({
                "category": "held_only_issue",
                "row_id": live_ids[0], "row_ids": live_ids,
                "owner": "pool", "ref": ref,
                "entity_title": title,
                "hold_since": oldest or None,
                "waiting_on": (
                    f"{ref} 实质行已有 {len(terminal)} 行终结、"
                    f"剩余活行 {'、'.join('#' + str(i) for i in live_ids)} "
                    f"全为 /hold 暂停且超 "
                    f"{teamlib.stale_threshold_label()}，"
                    "单仍 open 无人被提醒"
                    + (f"「{title[:40]}」" if title else "")),
                "since": oldest or None,
                "action": "认领处置：核关闭条件与关联 PR 合入证据，"
                          "证据齐即关单并把 held 复测行 done/取消"
                          "（复测独立成行/成单、坏了走事故落单重开，"
                          "关单不许挂未来时间窗，ops#526 禁等待期）；"
                          "确等事件（非日历）就 gate 挂 blocked_by "
                          "写明等谁与到期动作并 /ready 解除 hold；"
                          "禁止续 /hold 无限挂起销账"
                          "（by940528-sudo/muse-ops#571）"})
    findings.sort(key=lambda f: (f["since"] or 0, f["ref"]))
    return findings


def _stale_entity_findings(snap, index, now, xrepo, prior_findings, stamp_meta=None):
    """单/PR 级久未更新（by940528-sudo/muse-ops#499 板行 3417， 用户 2026-12-15 亲示）：非阻塞 open 单/PR 的静默起算距今超 teamlib.STALE_ENTITY_SEC（1.5h）-> 一对象一条 stale_entity finding，交 patrol
    按对象落 pool 检查行（src 机读标记见 teamlib.STALE_ENTITY_SRC_PREFIX）。对象取 xrepo 快照 open_issues＋
    open_prs 全仓列表（updated_at 列表响应自带，零新增 REST， 沿既有快照路径）；xrepo 缺省/某仓 error 时该仓 不判（disclosures
    已报 xrepo_error_repos，读不到不当干净）。

    覆盖 stale_unblocked（行级 ready）漏的形态：无行单、doing 态久未动、PR 久未动。去重（硬要求）：同 ref 已有 stale_unblocked
    finding 不重复报（同一对象同一时刻只许 一张活检查行，patrol 落行层再按 src 幂等）；板行全终结的 issue
    不报——文员直关承接（ops#559，无宽限无落行）， 常驻/总单/档案豁免形态除外（文员不直关，照报 stale）； 已有活的无板行检出行（src=ops-issue-
    norow-*，ops#84 B） 覆盖同一单时不叠第二张检查行。冷却：同对象久未更新检查行 已 done（人工处置，非 patrol 自动收尾）且冷却基准
    max(meta.detected_at, 检查行 updated 即 done 时刻）在本轮 静默段内、距今未超 1.5 小时不再报——板上处置不更新单/PR 的
    updated_at，无冷却则检查行一 done 下一巡查即叠新行， 检查耗时超 1.5 小时时只按检出时刻算亦然（审查必改 2）；done 后静默再满 1.5 小时仍未 更新则再报（新一段）。patrol 自动收尾（meta.patrol_closed，
    对象已更新/转阻塞）不启动冷却：对象更新后新一段静默本就 照报，转阻塞后解除阻塞亦不该被收尾时刻压住。活的检查行 不抑制 finding（与其它 finding
    同口径呈现，patrol 落行层 按 src 幂等、对象更新/转阻塞后 patrol 自动收尾未认领 检查行——转阻塞收尾靠非阻塞判定排除检查行本身，见下）。

    非阻塞口径只看实质活行（排除本检测检查行，审查必改 1： 检查行 ready 无 blocked_by，若算进活行则实质行全转阻塞后 finding 仍报、ready
    检查行永不自动收尾）：无实质活行即 非阻塞（无行单或仅检查行照报保 patrol exists 幂等，实质 行全终结的 issue 归文员直关除外）；有实质活行时，至少
    一行未被未满足 前置（blocked_by 文本门控/未 done 行/悬空号）卡住、且不在 预期等待（held、decide 裁决窗未到）才算非
    阻塞——全部活行都在阻塞/预期等待中则抑制。任务等待期 已删（ops#526 板行 3707）、广播行预期等待窗已删（同单 板行 3780），存量 meta
    残留与广播行均不抑制。档案单按 设计常驻豁免。静默起算计入 blocked 期间与实质板面活动（判据 boardactivity.stale_baseline，出处见 rules.registry）：可行动行逐行 max(updated_at, 解锁时刻 teamlib.unblocked_since, 实质活动 substantive_activity_at——新建 created_at/解除/认领/派工/进度机读落痕，不认 updated/lease/note 刷新）取最早一段，刚解锁/刚活动行不掩盖真静默、满阈值照报，finding 增 board_activity_at、since 为起算段时刻；stale_unblocked 同口径（解锁时刻含 unblocked_at 落痕）。 updated_at 缺失/坏值的对象不判、计数披露（不猜时刻）。 返回 (findings,
    updated_unknown_count)。"""
    if not xrepo:
        return [], 0
    by_id = index["by_id"]
    rows_by_ref = {}
    for r in snap["all_rows"]:
        ref = r.get("ref")
        if ref and not r.get("virtual"):
            rows_by_ref.setdefault(ref, []).append(r)
    # 已有同对象异常 finding 的 ref（去重）：行级 finding 无 ref 字段，经 row_id 回查行 ref。
    covered_refs = set()
    for f in prior_findings or ():
        if f.get("category") not in ("stale_unblocked", "closed_issue_open_rows",
                                     "held_only_issue"):
            continue
        ref = f.get("ref") or (by_id.get(f.get("row_id")) or {}).get("ref")
        if ref:
            covered_refs.add(ref)
    # 行级活动覆盖（板行 10422）：doing 行静默段已被
    # progress_stalled/dispatch_stale 活 finding 覆盖时，单级
    # 不再叠归因行——同一静默段只许一张活检查行。progress
    # 检查行人工 done 后 finding 被冷却过滤（stuck_findings
    # 先于本函数过滤），覆盖信号须从检查行本身读回：活行
    # 或冷却窗内人工 done（非 patrol 自动收尾）且 meta
    # progress_at 不早于本段静默起算（基准已推进＝新一段，
    # 不覆盖）。冷却过后 progress_stalled 再检出、活
    # finding 覆盖续上；不再停滞则单级照报。
    activity_covered = {f.get("row_id") for f in prior_findings or ()
                        if f.get("category") in ("progress_stalled",
                                                 "dispatch_stale")}
    progress_checks = {}
    for r in snap["all_rows"]:
        src = r.get("src") or ""
        if src.startswith(teamlib.PROGRESS_STALLED_SRC_PREFIX):
            progress_checks.setdefault(
                src[len(teamlib.PROGRESS_STALLED_SRC_PREFIX):],
                []).append(r)

    def _progress_covered(rid, since):
        if rid in activity_covered:
            return True
        for r in progress_checks.get(str(rid)) or ():
            meta = teamlib.parse_meta(r.get("meta") or "")
            if meta.get("patrol_closed"):
                continue
            pat = meta.get("progress_at", "")
            if not pat.isdigit() or int(pat) < since:
                continue
            if r["state"] != "done":
                return True
            det = meta.get("detected_at", "")
            if det.isdigit() and now - max(
                    int(det), r.get("updated") or 0) \
                    <= PATROL_COOLDOWN_SEC:
                return True
        return False

    def _row_blocked(r):
        # 活行是否处于阻塞（非阻塞口径，见函数头注）。
        # /hold 豁免有上限（ops#571 板行 4144）：hold 无到期字段，
        # 无限豁免会把「等未来时间窗」永久掩盖成预期等待——
        # hold_at 超 STALE_ENTITY_SEC（1.5h）或缺失（起算不明）后
        # 不再抑制 stale，单静默超窗照报、落检查行提醒处置。
        if teamlib.is_held(r):
            ha = teamlib.hold_at(r)
            return bool(ha) and now - ha <= teamlib.STALE_ENTITY_SEC
        if r.get("kind") == "decide" and (r.get("due") or 0) > now:
            return True
        # owner 周用量硬耗尽同阻塞（判据 rules.quota.quota_exhausted
        # 单点，出处见 rules.registry）：池认领者不能替 owner 本人/
        # 用户面依赖推进，行级抑制后单级再报只繁殖归因行；任一
        # 可行动行 owner 未耗尽/未知/已重置照报，无行单照报。
        if teamlib.quota_exhausted((stamp_meta or {}).get(r.get("owner") or ""), now):
            return True
        bb = r.get("blocked_by") or []
        if not bb: return False
        # 前置全终结（done/cancel 同列，ops#534 板行 3807）＝非阻塞；
        # 文本门控/悬空/未终结走 blocked_resolved 未解。
        return not teamlib.blocked_resolved(bb, by_id, index.get("archived_ids") or ())

    findings = []
    unknown = 0
    for repo_full in sorted(xrepo):
        entry = xrepo[repo_full] or {}
        if "error" in entry:
            continue
        entities = [("issue", it) for it in entry.get("open_issues") or ()] + [("pr", it) for it in entry.get("open_prs") or ()]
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
            live = [r for r in rows if not teamlib.dependency_terminal(r)]
            substantive = [r for r in rows if not teamlib.is_patrol_row(r) and not boardactivity.is_clerk_check_row(r)]
            # 非阻塞判定只看实质活行（本检测检查行不算，免 finding 永不收尾）
            live_sub = [r for r in substantive if not teamlib.dependency_terminal(r)]
            if any((r.get("src") or "").startswith("ops-issue-norow-") for r in live):
                continue  # 已有无板行检查行覆盖，不叠行
            cooled = False
            for r in rows:
                if r["state"] != "done" or not (r.get("src") or "").startswith(teamlib.STALE_ENTITY_SRC_PREFIX):
                    continue
                meta = teamlib.parse_meta(r.get("meta") or "")
                if meta.get("patrol_closed"):
                    continue  # 自动收尾不启动冷却，见头注
                det = meta.get("detected_at", "")
                # 冷却基准 max(检出, done 时刻)，done 后仍冷却满阈值
                if det.isdigit() and updated <= int(det) and now - max(int(det), r.get("updated") or 0) <= teamlib.STALE_ENTITY_SEC:
                    cooled = True
                    break
            if cooled:
                continue  # 本段静默已检查过，冷却内不重复触发
            if not live_sub and substantive and kind == "issue" \
                    and not teamlib.is_standing_title(title):
                # 实质行全终结的 issue 归文员直关（ops#559）：
                # 不报 stale、不落检查行与直关抢处置；尚有活
                # 检查行时 patrol 随即自动收尾该 ready 检查行。
                # 常驻/总单/档案形态文员不直关，落到下方照报。
                # 只有本检测检查行 done 不算此形态，冷却后
                # 静默再满 2h 照常再触发。
                continue
            actionable = [r for r in live_sub if not _row_blocked(r)]
            if live_sub and not actionable:
                continue  # 阻塞中，非本检测对象
            # 静默起算（ops#668＋ops#650，判据 boardactivity.
            # stale_baseline）：逐可行动行段取最早，刚解锁/刚
            # 活动不掩盖真静默；无可行动行以 updated 起算。
            activity, segments = boardactivity.stale_segments(updated, actionable, by_id, index.get("archived_ids") or (), now)
            since = min((seg for _, seg in segments), default=updated)
            stale_ids = [rid for rid, seg in segments if now - seg > teamlib.STALE_ENTITY_SEC]
            if now - since <= teamlib.STALE_ENTITY_SEC:
                continue  # 刚解锁/活动未满阈值，不计静默
            if stale_ids and all(
                    _progress_covered(rid, seg)
                    for rid, seg in segments if rid in stale_ids):
                continue  # 静默段已被行级活动检查覆盖，不叠归因行
            findings.append({
                "category": "stale_entity",
                "row_id": min((r["id"] for r in live_sub), default=None),
                "row_ids": sorted(r["id"] for r in rows),
                "owner": "pool", "ref": ref,
                "entity_kind": kind,
                "entity_updated_at": updated, "board_activity_at": activity or None,
                "entity_title": title,
                "waiting_on": (
                    f"{ref}（{'PR' if kind == 'pr' else '单'}）"
                    f"非阻塞静默超 "
                    f"{teamlib.stale_threshold_label()}"
                    f"（起算={since}，逐可行动行 max(最后更新, "
                    f"解锁/实质板面活动) 取最早段，ops#650/#668）"
                    + (f"「{title[:40]}」" if title else "")
                    + ("，无实质活板行" if not live_sub else
                       f"，静默可行动行 {'、'.join('#' + str(i) for i in stale_ids) or '无'}")),
                "since": since, "stale_row_ids": stale_ids,
                "action": stuckloop.ATTRIBUTION_ACTION})
    findings.sort(key=lambda f: (f["since"], f["ref"]))
    return findings, unknown


def stuck_findings(index, rows, all_rows, stamp_epochs, now, ages=None,
                   stamp_meta=None,
                   xrepo=None, gh_by_ref=None, gh_errors=None):
    """stuck 全部判读单点（ops#613 R5）：板侧 board_findings＋GitHub 侧反向僵尸/held
    滞留/久未更新/board_gh_conflict，含去重与巡查冷却过滤。snap 形状由调用方备好，
    本函数零 I/O。返回 (findings, disclosures)，disclosures 只含判读计数
    （gh_unknown_refs/gh_unknown_detail/stale_entity_unknown_updated），呈现披露
    （xrepo 错误段/预算段）由呈现层按输入形状组装，不在此判读。"""
    snap = {"rows": rows, "all_rows": all_rows, "stamp_epochs": stamp_epochs}
    findings = board_findings(index, rows, stamp_epochs, now, ages,
                              stamp_meta=stamp_meta)
    # 反向僵尸先算（ops#537）：同单 open 行的 board_gh_conflict 逐行报与
    # stale_unblocked/ready_unclaimed 行级报都由按单收尾行承接，不双报叠行。
    closed_findings = _closed_issue_findings(snap, now, xrepo, gh_by_ref, ages=ages)
    closed_refs = {f["ref"] for f in closed_findings}
    closed_row_ids = {i for f in closed_findings for i in f["row_ids"]}
    findings = [f for f in findings if not (
        f["category"] in ("stale_unblocked", "ready_unclaimed")
        and f["row_id"] in closed_row_ids)]
    # stale_unblocked/progress_stalled 检查行人工 done 后冷却
    # （ops#537/ops#594，与 stale_entity 同口径）：本段已检查过
    # 窗内不重报，基准时刻晚于检出是新一段不冷却。
    findings = [f for f in findings
                if f["category"] != "stale_unblocked"
                or not _patrol_cooled(
                    all_rows,
                    teamlib.STALE_ROW_SRC_PREFIX + str(f["row_id"]),
                    now, basis_epoch=f.get("since"))]
    findings = [f for f in findings
                if f["category"] != "progress_stalled"
                or not _patrol_cooled(
                    all_rows,
                    teamlib.PROGRESS_STALLED_SRC_PREFIX
                    + str(f["row_id"]),
                    now, basis_epoch=f.get("progress_at"))]
    disclosures = {}
    gh_unknown = 0
    if gh_by_ref is not None:
        # gh_unknown 按实际查询面计数（板行 3847 一审必改）：
        # 与 cmd_stuck 共用 teamlib.stuck_gh_query_refs 单一
        # 正本（ready/doing 实质行全 kind，排除巡查/cancelled，
        # 按 ref 去重）；board_gh_conflict 逐行报仍只
        # work/review，与披露计数分开。
        unknown_refs = [ref for ref in teamlib.stuck_gh_query_refs(rows)
                        if gh_by_ref.get(ref) is None]
        gh_unknown = len(unknown_refs)
        if unknown_refs:  # 失败原文披露（ops#666）：ref 清单＋原因（截断脱敏），无来源明示未记录
            disclosures["gh_unknown_detail"] = {ref: teamlib.disclosure_error(
                (gh_errors or {}).get(ref) or "原因未记录（调用方未传 gh_errors）")
                for ref in unknown_refs}
        for r in sorted(rows, key=lambda x: x["id"]):
            ref = r.get("ref")
            if not ref or r["state"] == "done":
                continue
            if (r.get("kind") or "") not in ("work", "review"):
                continue
            st = gh_by_ref.get(ref)
            if st is None:
                continue
            if teamlib.normalize_ref(ref) in closed_refs and not st.get("merged"):
                continue  # 已关单 open 行归反向僵尸按单收尾
            if st.get("merged") or st.get("state") == "closed":
                if teamlib.parse_meta(r.get("meta") or "").get("escape_proposal_mode") == "close":
                    continue  # escape close 提议待 confirm，不再报打架（rules.registry）
                closed_epoch = _iso_epoch(st.get("closed_at"))
                # 证据锚 follow-up 行（ops#667，实证 4682）不报打架，停滞按龄报；真忘收口照报。
                if teamlib.is_evidence_anchor_row(r, closed_epoch, (ages or {}).get(r["id"])):
                    continue
                findings.append({
                    "category": "board_gh_conflict",
                    "row_id": r["id"],
                    "owner": r["owner"], "ref": ref,
                    "closed_at_unknown": closed_epoch is None,
                    "waiting_on": f"{ref} 已{'合入' if st.get('merged') else '关闭'}但行 #{r['id']} 未 done"
                    + ("（closed_at unknown，豁免只认显式标记）"
                       if closed_epoch is None else ""),
                    "since": closed_epoch,
                    "action": "核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示、存量行 team correct-meta <行号> ref_anchor evidence --reason <证据链接> 补登"})
    findings.extend(closed_findings)
    findings.extend(_held_only_findings(snap, now, xrepo))
    stale_entities, stale_unknown = _stale_entity_findings(
        snap, index, now, xrepo, findings, stamp_meta=stamp_meta)
    findings.extend(stale_entities)
    if stale_unknown:
        disclosures["stale_entity_unknown_updated"] = stale_unknown
    if gh_unknown:
        disclosures["gh_unknown_refs"] = gh_unknown
    unknown_closed = sorted({f["ref"] for f in findings
                             if f.get("closed_at_unknown")})
    if unknown_closed:  # 缺失披露 unknown，不当判读已完备
        disclosures["closed_at_unknown_refs"] = unknown_closed
    if gh_by_ref is not None and (
            cands := stuckloop.merged_review_escape_candidates(
                rows, gh_by_ref)):
        disclosures["merged_review_escape_candidates"] = cands
    # pool 队列容量聚合（出处见 rules.registry）：检出不删。
    import poolqueue  # 延迟导入避循环（其消费本模块负载判读）
    disclosures["pool_queue"] = poolqueue.annotate(
        findings, rows, stamp_epochs, stamp_meta, now, ages)
    return findings, disclosures


def load_assignable(entries):
    """全员负载可派判读单点（ops#613 R5 自呈现层归位）：戳新鲜、
    额度 ok、负载不高于全员中位才可派；就地标注 entries 的
    assignable/assignable_reasons，返回中位 total。呈现层只
    格式化标注结果，不再自算可派。"""
    totals = sorted(e["total"] for e in entries.values())
    median = totals[len(totals) // 2] if totals else 0
    for e in entries.values():
        reasons = []
        if not e["stamp_fresh"]:
            reasons.append("戳不新鲜")
        if e["quota"]["state"] != "ok":
            reasons.append(f"额度{e['quota']['state']}")
        if e["total"] > median:
            reasons.append(f"负载 {e['total']} 高于全员中位 {median}")
        e["assignable"] = not reasons
        e["assignable_reasons"] = reasons
    return median
