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
BROADCAST_MAX_SEC = 24 * 3600   # 广播行预期等待上限（by940528-sudo/muse-ops#286 板行 1912 裁定）：自 updated 起 24h 内不报 ready_unclaimed、归 expected_waiting，超 24h 未关恢复报（防真遗忘无人收尾）


def expected_waiting_roots(index, now):
    """每行预期等待根集合 {行号: {not_before 在未来的根行号}}；
    非预期等待行不入表（ops#286 板行 1807 裁定二）。

    判据：行自身 meta not_before 在未来即根；否则须有 blocked_by
    且每个未满足前置都传递归到未来 not_before 根（done 前置视为
    已满足、不计）。任一前置是自由文本门控、悬空行号、无
    not_before 的未完行或环内行 -> 不是预期等待（照常报警，
    防拿无期限等待藏卡死）。"""
    by_id = index["by_id"]
    memo = {}

    def roots(rid, seen):
        if rid in memo:
            return memo[rid]
        if rid in seen:
            return None
        row = by_id.get(rid)
        if row is None or row.get("state") == "done":
            return set()
        if teamlib.not_before(row) > now:
            if teamlib.is_long_pure_wait(row, now):
                # 长纯等待（剩余超 3 小时无批准出处，ops#379
                # 板行 2330）不是预期等待：不抑制本行与下游报警，
                # 由 board_findings 报 long_pure_wait
                memo[rid] = None
                return None
            memo[rid] = {rid}
            return memo[rid]
        blocked = row.get("blocked_by") or ()
        if not blocked:
            memo[rid] = None
            return None
        seen = seen | {rid}
        out = set()
        for b in blocked:
            if not isinstance(b, int) or b not in by_id:
                memo[rid] = None
                return None
            sub_roots = roots(b, seen)
            if sub_roots is None:
                memo[rid] = None
                return None
            out |= sub_roots
        memo[rid] = out or None
        return memo[rid]

    result = {}
    for rid, row in by_id.items():
        if row.get("state") == "done" or row.get("virtual"):
            continue
        r = roots(rid, frozenset())
        if r:
            result[rid] = r
    return result


def broadcast_updated(r):
    """广播行 updated 解析：缺失/坏值返回 0（异常口径）。"""
    try:
        return int(r.get("updated") or 0)
    except (TypeError, ValueError):
        return 0


def broadcast_waiting(rows, now):
    """广播行预期等待项（by940528-sudo/muse-ops#286 板行 1912
    裁定 A 变体）：pool ready、无 blocked_by 的广播行
    （teamlib.is_broadcast）自 updated 起未超 BROADCAST_MAX_SEC
    时单列；超龄不再单列，由 board_findings 报
    ready_unclaimed；updated 缺失/异常（<=0 或在未来）不豁免、
    不单列，同样由 board_findings 照报（防静默豁免无期限）。"""
    out = []
    for r in sorted(rows or (), key=lambda x: x["id"]):
        if r.get("state") != "ready" or r.get("owner") != "pool" \
                or r.get("blocked_by") or not teamlib.is_broadcast(r):
            continue
        updated = broadcast_updated(r)
        deadline = updated + BROADCAST_MAX_SEC
        if updated <= 0 or updated > now or now > deadline:
            continue
        out.append({
            "category": "expected_waiting", "kind": "broadcast",
            "row_id": r["id"], "owner": r.get("owner", ""),
            "not_before": deadline, "broadcast_deadline": deadline,
            "affected_row_ids": [],
            "waiting_on": (f"#{r['id']} 广播行按设计不认领，"
                           "等全队各自办完回帖后关行"),
            "since": updated,
            "action": "勿认领免堵他人；全员齐后认领关行，"
                      "超 24h 未关巡查再报 ready_unclaimed"})
    return out


def expected_waiting(index, rows, now):
    """预期等待单列呈现（不计卡住数、不触发巡查异常行）：not_before
    传递等待按根行聚合，下游受影响行以清单附在根项下（去重：同根
    只一条）；广播行（broadcast_waiting）同段单列，已是 not_before
    根的行不重复列。"""
    roots_map = expected_waiting_roots(index, now)
    by_root = {}
    for rid in sorted(roots_map):
        for root_id in sorted(roots_map[rid]):
            if rid != root_id:
                by_root.setdefault(root_id, []).append(rid)
    out = []
    for root_id in sorted(set(by_root) | {r for r in roots_map
                                          if r in roots_map[r]}):
        row = index["by_id"].get(root_id) or {}
        nb = teamlib.not_before(row)
        affected = by_root.get(root_id, [])
        approved = teamlib.not_before_approved(row)
        out.append({
            "category": "expected_waiting", "kind": "not_before",
            "row_id": root_id,
            "owner": row.get("owner", ""), "not_before": nb,
            "not_before_approved": approved,
            "affected_row_ids": affected,
            "waiting_on": (f"#{root_id}（owner {row.get('owner', '')}）"
                           f"not_before 未到，下游 {len(affected)} 行"
                           "预期等待"
                           + (f"（用户批准长等，出处 {approved}）"
                              if approved else "")),
            "since": None,
            "action": "到期未动再报；到期后池内认领根行推进，"
                      "下游按 blocked_by 逐级解锁"})
    seen = {e["row_id"] for e in out}
    out.extend(e for e in broadcast_waiting(rows, now)
               if e["row_id"] not in seen)
    out.sort(key=lambda e: e["row_id"])
    return out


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

    def add(cat, r, waiting_on, since, action):
        out.append({"category": cat, "row_id": r["id"],
                    "owner": r["owner"], "waiting_on": waiting_on,
                    "since": since, "action": action})

    in_cycle = {x for cyc in index["cycles"] for x in cyc}
    exp_roots = expected_waiting_roots(index, now)

    def _unblocked(r):
        # 无未满足前置：blocked_by 为空，或每项都是已 done 行。
        # 文本门控/悬空行号/未 done 前置都算有阻塞（不猜已解）。
        for b in r.get("blocked_by") or ():
            if not isinstance(b, int):
                return False
            tgt = by_id.get(b)
            if tgt is None or tgt.get("state") != "done":
                return False
        return True

    def _stale_unblocked(r):
        # 用户 2026-12-13 23:45 亲令：无前置阻塞 3 小时未更新即
        # 异常。只判 ready：doing 已有 lease_expired（1h）/
        # dispatch_stale（6h）覆盖，不重复报。广播行按设计等
        # 全队（24h 口径单列）、held 行已声明暂停、decide 带
        # 未来 due 是裁决窗、not_before 未到是预期等待——四者
        # 不算「无阻塞静默」，各自有单列/到期机制。
        if r["state"] != "ready" or not _unblocked(r):
            return False
        if teamlib.is_broadcast(r) or teamlib.is_held(r):
            return False
        if teamlib.not_before(r) > now:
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
            if r["owner"] != "pool":
                ep = (stamp_epochs or {}).get(r["owner"])
                if ep is None or now - ep > teamlib.T1_SEC:
                    add("owner_silent", r, r["owner"], ep,
                        "owner 戳已过期：先敲 owner 确认存活；确认掉线按"
                        "改派流程接手（活的恢复与人解耦）")
        if teamlib.is_long_pure_wait(r, now):
            # 存量长纯等待（旧工具/手改/批准出处缺失绕过写路）：
            # 巡检对比发现即报，处置登记 ops#379（patrol 落池
            # check 行，认领者处置并登记，不靠自动刷评论）
            add("long_pure_wait", r,
                f"#{r['id']}（owner {r['owner']}）not_before="
                f"{teamlib.not_before(r)} 剩余超 3 小时且无用户"
                "批准出处，纯等待阻塞",
                r.get("updated") or None,
                "清除/缩短 not_before 至 3 小时内，或改事件驱动"
                "（blocked_by 挂前置/验收行）；确须长等先取得用户"
                "批准并以 team gate --not-before-approved <批准"
                "出处> 重落；处置与结论登记 "
                "by940528-sudo/muse-ops#379。禁止只刷 updated/"
                "评论销账")
        stale = _stale_unblocked(r)
        if stale:
            add("stale_unblocked", r,
                f"#{r['id']}（owner {r['owner']}）无未满足前置，"
                f"updated={r['updated']} 起超 3 小时未动",
                r["updated"],
                "认领推进或指派接手人并落行；确在等事就 gate 挂"
                "blocked_by/not_before 写明等谁、到期动作；结论"
                "登记 by940528-sudo/muse-ops#379。禁止为销账"
                "自动评论/刷 updated（用户 2026-12-13 23:45 "
                "亲令：治阻塞不治形式）")
        if r["state"] == "ready" and r["owner"] == "pool" \
                and not r.get("blocked_by") and r["id"] not in exp_roots \
                and not stale:
            if teamlib.is_broadcast(r):
                # 广播行按设计不认领（板行 1912 裁定）：24h 内归
                # expected_waiting 不报；自 updated 超 24h 未关
                # 恢复报，since 用 updated（裁定口径，不靠版本龄）。
                updated = broadcast_updated(r)
                if updated <= 0 or updated > now:
                    # updated 缺失/异常不豁免：无可信起点就不能
                    # 证明在 24h 窗内，照报并披露异常值。
                    add("ready_unclaimed", r,
                        f"广播行 updated 异常（{updated}，缺失或在"
                        "未来），无可信 24h 豁免起点",
                        updated if updated > 0 else None,
                        "核行数据 updated 来源并修正；全队回帖齐则"
                        "认领关行，未齐催缺席成员并在单内留痕")
                elif now - updated > BROADCAST_MAX_SEC:
                    add("ready_unclaimed", r,
                        "广播行超 24h 未关（按设计不认领的预期等待"
                        "已过期）", updated,
                        "核全队回帖是否齐：齐则认领关行，未齐催缺席"
                        "成员并在单内留痕；确已遗忘则收尾关行")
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
        # blocker_idle（ops#261 Phase 0）：被卡行等着、blocker 行却
        # 静默——球在 blocker owner 手里没人催。口径写明：被卡等待
        # 自被卡行 updated 起算、blocker 静默自 blocker 行 updated
        # 起算（板上无 blocked 起点列，updated 为现有可得口径，只
        # 会低估不会高估），双超 blocker_idle_sec（1 小时，与 T1
        # 同值）才报；blocker owner 本人戳新鲜但在忙别的照样报，
        # 静默看行不看人。环内互卡由 cycle 类别覆盖，不重复报。
        if r["state"] != "done" and r["id"] not in exp_roots \
                and r.get("updated") \
                and now - r["updated"] > blocker_idle_sec:
            for b in r.get("blocked_by") or ():
                if not isinstance(b, int):
                    continue
                tgt = by_id.get(b)
                if tgt is None or tgt.get("state") == "done" \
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
        if any(isinstance(b, int)
               and (by_id.get(b) or {}).get("state") != "done"
               and b in by_id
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
    order = {"long_pure_wait": 0, "dispatch_stale": 1,
             "lease_expired": 2, "owner_silent": 3,
             "stale_unblocked": 4, "blocker_idle": 5,
             "ready_unclaimed": 6, "dangling_block": 7, "cycle": 8}
    out.sort(key=lambda f: (order.get(f["category"], 9), f["row_id"]))
    return out


# ---------- ops#131：post-verdict 无人接的 PR（stuck 两型） ----------

def _latest_verdict(verdicts):
    """带时刻判读列表 -> 最近一条（ts 为主序、同刻取列表靠后者；
    无 ts 时退列表序）。空返回 None。"""
    best = None
    for i, v in enumerate(verdicts or ()):
        key = (v.get("ts") or 0, i)
        if best is None or key >= best[0]:
            best = (key, v)
    return best[1] if best else None


def pr_findings(all_rows, facts_list, is_review_row):
    """ops#131 两型判据（纯函数）：open PR 在审查结论之后无人接。
    facts_list 每项 ghread.pr_facts 形状 {ref, author, verdicts,
    head_ts}（只对 open PR 调用）。

    共用门「无人接」：指向该 PR 的活行（ready/doing、未归档）里
    既没有待审/复审行、也没有作者本人的行——任一侧有活行，球就
    在那一侧手里，不判卡。实测锚点：ops#114 复审行 #825 落行后
    即脱卡；pings 七 PR 返工行 #818–824 落行后即脱卡。

    变体①（pr_changes_no_rework）：最近结论为 changes 且无人接。
    另须作者可考：作者认不出时「作者名下无活行」无从判，本型跳过。
    变体②（pr_head_no_review）：当前头时刻晚于最近结论时刻且无
    人接。结论为 approve 亦算：verdict 绑头，头一动旧结论即不覆
    新头，复审同样落空（文员 reconcile 的补行判据覆盖不到本型，
    见 ops#131）。

    verdicts=None（GitHub 读不到）整 PR 跳过——由调用方计数披露，
    不当无问题；verdicts 为空（从未出结论）归 pr_no_review_row
    一类管，本函数不判。"""
    live_by_ref = {}
    for r in all_rows or ():
        if r.get("archived") or r.get("state") not in ("ready", "doing"):
            continue
        live_by_ref.setdefault(r.get("ref") or "", []).append(r)
    out = []
    for f in facts_list or ():
        ref = f.get("ref")
        verdicts = f.get("verdicts")
        if not ref or verdicts is None or not verdicts:
            continue
        latest = _latest_verdict(verdicts)
        if latest is None:
            continue
        live = live_by_ref.get(ref, [])
        if any(is_review_row(r) for r in live):
            continue  # 复审已在队：球在审查侧
        author = f.get("author")
        if author and any(r.get("owner") == author for r in live):
            continue  # 作者侧有活行在办（返工中）：球在作者侧
        vts = latest.get("ts")
        vdesc = "/verdict " + str(latest.get("action")) + \
            ("@" + latest["sha"] if latest.get("sha") else "")
        if latest.get("action") == "changes" and author:
            out.append({
                "category": "pr_changes_no_rework", "row_id": None,
                "owner": author, "ref": ref,
                "waiting_on": f"{ref} 已打回（{vdesc}）但作者 {author} "
                              "名下无活行、亦无待审行——结论只落评论，"
                              "返工无人欠",
                "since": vts,
                "action": f"给作者 {author} 落返工行（kind=work、ref "
                          f"指向 {ref}、行内指到打回评论）；作者交件"
                          "时须同落复审行"})
        hts = f.get("head_ts")
        if hts and vts and hts > vts:
            out.append({
                "category": "pr_head_no_review", "row_id": None,
                "owner": author or "pool", "ref": ref,
                "waiting_on": f"{ref} 当前头晚于最近审查结论（{vdesc}）"
                              "且无待审/复审行——新头无人审",
                "since": hts,
                "action": f"落复审行（kind=review、ref 指向 {ref}、"
                          "owner 回原审查者或 pool）；文员对账补行"
                          "覆盖不到本型，不许只等文员"})
    return out

