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
        "stamp_fresh": bool(stamp) and now - stamp["epoch"] <= teamlib.T1_SEC,
        "quota": quota,
    }


# ---------- 卡住判据（板侧，纯函数） ----------

def board_findings(index, rows, stamp_epochs, now, ages=None,
                   ready_unclaimed_sec=READY_UNCLAIMED_SEC,
                   dispatch_cap=DISPATCH_CAP_SEC):
    """板侧卡住扫描。stamp_epochs 为 {代号: 戳 epoch}。每条 finding：
    {category, row_id, owner, waiting_on, since, action}（EXP-0007
    四件套）。GitHub 侧类别（open PR 无行／板与 GitHub 打架）不在
    本函数，由 teamquery 拼 ghread 结果补入。"""
    by_id = index["by_id"]
    out = []

    def add(cat, r, waiting_on, since, action):
        out.append({"category": cat, "row_id": r["id"],
                    "owner": r["owner"], "waiting_on": waiting_on,
                    "since": since, "action": action})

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
                    "催 owner claim 续租续办或 done 收口；无人接手请值日改派")
            if r["owner"] != "pool":
                ep = (stamp_epochs or {}).get(r["owner"])
                if ep is None or now - ep > teamlib.T1_SEC:
                    add("owner_silent", r, r["owner"], ep,
                        "owner 戳已过期：先敲 owner 确认存活；确认掉线按"
                        "改派流程接手（活的恢复与人解耦）")
        if r["state"] == "ready" and r["owner"] == "pool" \
                and not r.get("blocked_by"):
            since = (ages or {}).get(r["id"])
            if since is not None and now - since > ready_unclaimed_sec:
                add("ready_unclaimed", r, "池中无人认领", since,
                    "值日巡查点名：适格者 claim；无人适格则挂起并注明等谁")
        for miss in index["dangling"].get(r["id"], ()):
            add("dangling_block", r, f"不存在的行 #{miss}", None,
                "核对 blocked_by 是否笔误；目标行已归档误删则补行或解门控")
    for cyc in index["cycles"]:
        first = by_id.get(cyc[0]) or {"id": cyc[0], "owner": ""}
        chain = " → ".join(f"#{x}" for x in cyc + [cyc[0]])
        out.append({"category": "cycle", "row_id": cyc[0],
                    "owner": first.get("owner", ""),
                    "waiting_on": f"依赖成环：{chain}", "since": None,
                    "action": "裁决拆环：环内至少一行的 blocked_by 须改指"
                              "或销行，链长数字对环内行只作参考"})
    order = {"dispatch_stale": 0, "lease_expired": 1, "owner_silent": 2,
             "ready_unclaimed": 3, "dangling_block": 4, "cycle": 5}
    out.sort(key=lambda f: (order.get(f["category"], 9), f["row_id"]))
    return out
