#!/usr/bin/env python3
"""teamgraph — team 查询面的纯函数图与聚合层（零 I/O）。

为什么存在：链长、负载分解、卡住判据这类口径，过去每次巡查都靠人
手拼板数据，拼两次可能得两个结论。本模块把全部口径收敛到一处：
输入只有 teamlib 的 Row dict、戳与时刻，输出只有结构化 dict；
读板、读 GitHub、格式化全在别的模块（boardsnap / ghread /
teamquery），本模块不碰任何 I/O，夹具可全量断言。

口径正本＝查询面设计稿（team-query-design.md）第五节：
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

import teamlib

READY_UNCLAIMED_SEC = 4 * 3600  # stuck「ready 无人认领」阈值（2026-12-11 裁定 4h）
DISPATCH_CAP_SEC = 6 * 3600     # 派单悬置上限（ops#121 既定，与 team DISPATCH_CAP 同值）
BLOCKER_IDLE_SEC = 3600         # stuck「blocker 静默卡人」阈值（ops#261 Phase 0）：被卡等待与 blocker 静默双超 1 小时才报，与 T1 同值


def broadcast_updated(r):
    """广播行 updated 解析：缺失/坏值返回 0（异常口径）。"""
    try:
        return int(r.get("updated") or 0)
    except (TypeError, ValueError):
        return 0


def expected_waiting(index, rows, now):
    """预期等待单列呈现（不计卡住数、不触发巡查异常行）：恒空。

    任务等待期已删（by940528-sudo/muse-ops#526 板行 3707），
    广播行 24h 预期等待窗亦删（同单板行 3780，裁定评论
    7770904485）：广播行落行后下一轮即以 ready_unclaimed 出声，
    不再单列。字段保留为空表，兼容 patrol/teamquery 消费面与
    查询 schema（QUERY_SCHEMA_VER=11）。"""
    return []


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


def all_chain_metrics(index):
    """全图每行链指标 {id: metrics}（load/stuck 批量消费）。"""
    return {rid: chain_metrics(index, rid) for rid in index["by_id"]}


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

def board_findings(index, rows, stamp_epochs, now, ages=None,
                   ready_unclaimed_sec=READY_UNCLAIMED_SEC,
                   dispatch_cap=DISPATCH_CAP_SEC,
                   blocker_idle_sec=BLOCKER_IDLE_SEC):
    """板侧卡住扫描。stamp_epochs 为 {代号: 戳 epoch}。每条 finding：
    {category, row_id, owner, waiting_on, since, action}（EXP-0007
    四件套）。GitHub 侧类别（open PR 无行／板与 GitHub 打架）不在
    本函数，由 teamquery 拼 ghread 结果补入。"""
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

    def _unblocked(r):
        # 无未满足前置：blocked_by 为空，或每项前置已终结
        # （done/cancel 同列解除，ops#534 板行 3807，判据单点
        # teamlib.blocked_resolved 沿 superseded 链/归档判解）。
        # 文本门控/悬空行号/未终结前置都算有阻塞（不猜已解）。
        bb = r.get("blocked_by") or []
        return not bb or teamlib.blocked_resolved(
            bb, by_id, index.get("archived_ids") or ())

    def _stale_unblocked(r):
        # 用户 2026-12-13 23:45 亲令、2026-12-18 改 2 小时：无前置阻塞超阈值未更新即
        # 异常。只判 ready：doing 已有 lease_expired（1h）/
        # dispatch_stale（6h）覆盖，不重复报。广播行落行即以
        # ready_unclaimed 出声（ops#526 板行 3780 删 24h 预期
        # 等待窗），不与 stale_unblocked 双报；held 行已声明
        # 暂停、decide 带未来 due 是裁决窗——不算「无阻塞
        # 静默」，各有单列/到期机制。任务等待期已删（同单
        # 板行 3707），存量 meta 残留不豁免。
        if r["state"] != "ready" or not _unblocked(r):
            return False
        if teamlib.is_broadcast(r) or teamlib.is_held(r):
            return False
        # 巡查机制行不自触发（ops#537 板行 3830）：stale 检查行
        # 本身 ready 无阻塞，超阈值再报会为检查行叠检查行；
        # 机制行有自动收尾生命周期，不算实质静默行。
        if teamlib.is_patrol_row(r):
            return False
        if r.get("kind") == "decide" and (r.get("due") or 0) > now:
            return False
        updated = r.get("updated") or 0
        return bool(updated) and now - updated > \
            teamlib.STALE_UNBLOCKED_SEC
    idle_candidates = []
    for r in sorted(rows or (), key=lambda x: x["id"]):
        dts = dispatched_ts(r)
        if r["state"] == "doing":
            if dts and now - dts > dispatch_cap:
                add("dispatch_stale", r, f"{r['owner']} 的子 agent 派单",
                    dts, "派工者收口：判读子 agent 交件后续办或 done；"
                         "子 agent 已死则 claim 接管")
            elif r.get("lease_until") and r["lease_until"] < now \
                    and not (dts and now - dts <= dispatch_cap):
                add("lease_expired", r, r["owner"], r["lease_until"],
                    "催 owner claim 续租续办或 done 收口；无人接手落 pool 行请认领者改派")
            stall = teamlib.progress_stall(r, now)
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
                    "进度文件接续或 claim 接管收口，不许只刷 "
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
        stale = _stale_unblocked(r)
        if stale:
            add("stale_unblocked", r,
                f"#{r['id']}（owner {r['owner']}）无未满足前置，"
                f"updated={r['updated']} 起超 {teamlib.STALE_UNBLOCKED_SEC // 3600} 小时未动",
                r["updated"],
                "认领推进或指派接手人并落行；确在等前置就 gate 挂"
                "blocked_by 写明等谁、到期动作（任务不许设等待期，"
                "by940528-sudo/muse-ops#526）；结论"
                "登记 by940528-sudo/muse-ops#379。禁止为销账"
                "自动评论/刷 updated（用户 2026-12-13 23:45 "
                "亲令：治阻塞不治形式）")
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
        if r["state"] != "done" and r.get("updated") \
                and now - r["updated"] > blocker_idle_sec:
            for b in r.get("blocked_by") or ():
                if not isinstance(b, int):
                    continue
                tgt = by_id.get(b)
                if tgt is None or teamlib.dependency_terminal(tgt) \
                        or tgt.get("virtual") \
                        or (r["id"] in in_cycle and b in in_cycle):
                    continue
                if not tgt.get("updated") \
                        or now - tgt["updated"] <= blocker_idle_sec:
                    continue
                idle_candidates.append((r, tgt, {
                    "category": "blocker_idle", "row_id": r["id"],
                    "owner": tgt["owner"],
                    "waiting_on": (
                        f"#{r['id']}（owner {r['owner']}）等 "
                        f"#{b}（owner {tgt['owner']}，{tgt['state']}）"
                        f"已 {(now - r['updated']) // 60} 分钟，"
                        f"#{b} 自 updated 起静默 "
                        f"{(now - tgt['updated']) // 60} 分钟"),
                    "since": r["updated"],
                    "action": f"催 {tgt['owner']} 推进或收口 #{b}"
                              "（done 解锁下游）；活已转手则改派/落行"
                              "给接手人，不许只在评论里说"}))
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
