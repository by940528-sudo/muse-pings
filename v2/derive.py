"""派生：纯函数，状态 → 谁欠什么。

只算义务，不写任何东西、不出 findings/对账/容量——异常处置
靠人看板面与单据，工具不替人分类催办。输入形状由上游单形
保证：rows 来自 ledger.parse_row，members 来自成员戳汇表，
github facts 来自 cli.collect_facts；这里不做防御校验。

  rows:    板面行 dict 列表（ledger 行形）
  github:  {ref: {kind, state, merged, author, head, comments,
                  title, created_at, updated_at}}
  members: {成员名: {used_pct, last_seen, reset_at}}
  now:     epoch 秒

输出 {"obligations": {成员名或 "pool": [义务, ...]}}，义务
kind ∈ work/claim/review/rework/unblock。
"""

import re
from collections import defaultdict

import ledger

# ---------------------------------------------------------------- verdict

_VERDICT_RE = re.compile(
    r"^verdict:\s*(approve|changes)\s*@([0-9a-fA-F]{8})\s+by\s+(\S+)\s*$",
    re.MULTILINE)


def parse_verdicts(comments):
    """从评论正文里抽机读 verdict 行，保持评论顺序。
    只认一形：``verdict: <approve|changes> @<head8> by <member>``。"""
    out = []
    for body in comments or []:
        out += [{"verdict": m.group(1), "head8": m.group(2).lower(),
                 "by": m.group(3)} for m in _VERDICT_RE.finditer(body)]
    return out


def review_state(pr):
    """PR 审查链状态（唯一判读，合入门与审查义务共用）。

    只认绑当前头的 verdict；作者自审不算；changes 之后此前的
    approve 全部作废。单个非作者 approve 即满额。
    返回 {status, approvers, approvals}，
    status ∈ approved/changes/awaiting。
    """
    head8 = (pr.get("head") or "")[:8].lower()
    approvers = []
    status = "awaiting"
    for v in parse_verdicts(pr.get("comments")):
        if v["head8"] != head8 or v["by"] == pr.get("author"):
            continue
        if v["verdict"] == "changes":
            approvers = []
            status = "changes"
        else:
            if v["by"] not in approvers:
                approvers.append(v["by"])
            status = "awaiting"
    if approvers:
        status = "approved"
    return {"status": status, "approvers": approvers,
            "approvals": len(approvers)}


# ---------------------------------------------------------------- 额度窗

QUOTA_PERIOD_SEC = 7 * 86400  # 订阅窗 7 天


def window_t(now, rec):
    """成员额度窗进度 t（0..1）：窗 = [reset_at-7d, reset_at)。
    reset_at 缺失/过期/未开始时返回 None 表示未知——未知不算
    有量，调用方不得把 None 当 t=1 放行。"""
    reset = (rec or {}).get("reset_at")
    if not isinstance(reset, (int, float)) \
            or not (now < reset <= now + QUOTA_PERIOD_SEC):
        return None
    return 1.0 - (reset - now) / QUOTA_PERIOD_SEC


# ---------------------------------------------------------------- 可认领

def _claimable_shape(row, now):
    """pool ready，或 doing 且租约已过期（视同回池，与
    ledger.claim 同口径——只判不写回收动作）。"""
    if row["owner"] == ledger.POOL and row["state"] == "ready":
        return True
    if row["state"] == "doing":
        lease = row.get("lease_until")
        return lease is None or lease < now
    return False


def can_claim(member, row, by_id, now):
    """某人能否认领某行：可认领形状、无未解 blocked_by
    （判读正本 ledger.unresolved_blockers）、不在 excluded。"""
    return (_claimable_shape(row, now)
            and not ledger.unresolved_blockers(row, by_id)
            and member not in ledger.excluded_members(row))


# ---------------------------------------------------------------- 主函数

def derive(rows, github, members, now):
    """状态 → {每人的义务清单}。纯函数，不写任何东西。"""
    by_id = {r["id"]: r for r in rows}
    obligations = defaultdict(list)

    # ① 本人的活：owner=本人的 doing/ready 行。
    for row in rows:
        owner = row["owner"]
        if owner == ledger.POOL or row["state"] == "done":
            continue
        obligations[owner].append({
            "kind": "work", "row": row["id"], "ref": row["ref"],
            "blocked_by": ledger.unresolved_blockers(row, by_id),
            "evidence": f"owner={owner} state={row['state']}",
        })

    # ② 池里可认领：逐行算 claimable_by（通则见 can_claim）。
    for row in rows:
        if not _claimable_shape(row, now):
            continue
        claimable_by = [name for name in members
                        if can_claim(name, row, by_id, now)]
        if claimable_by:
            obligations[ledger.POOL].append({
                "kind": "claim", "row": row["id"], "ref": row["ref"],
                "claimable_by": claimable_by,
                "since": row["created"],
                "evidence": f"pool ready，可认领：{','.join(claimable_by)}",
            })

    # ③ PR 待审：open PR 当前头未被 approve 覆盖。
    for ref, fact in github.items():
        if fact.get("kind") != "pr" or fact.get("state") != "open":
            continue
        st = review_state(fact)
        author = fact.get("author")
        if st["status"] == "changes":
            if author is not None:
                obligations[author].append({
                    "kind": "rework", "row": None, "ref": ref,
                    "evidence": f"当前头 {(fact.get('head') or '')[:8]} "
                                "被 changes，待作者返工",
                })
        elif st["status"] != "approved":
            obligations[ledger.POOL].append({
                "kind": "review", "row": None, "ref": ref,
                "eligible": [name for name in members
                             if name != author
                             and name not in st["approvers"]],
                "title": fact.get("title") or "",
                "since": fact.get("created_at")
                or fact.get("updated_at") or now,
                "approvals": st["approvals"],
                "evidence": f"当前头 {(fact.get('head') or '')[:8]} "
                            f"approve {st['approvals']}/1",
            })

    # ④ 解卡：被 blocked_by 指向的未完行，其 owner 欠解卡。
    # 自己卡自己不重复出声（①已覆盖），pool 行无 owner 可派。
    unblock = {}
    for row in rows:
        if row["state"] == "done":
            continue
        for bid in ledger.unresolved_blockers(row, by_id):
            blocker = by_id.get(bid)
            if blocker is None:
                continue  # 悬空指针无 owner 可派
            bowner = blocker["owner"]
            if bowner == ledger.POOL or bowner == row["owner"]:
                continue
            unblock.setdefault((bowner, bid), []).append(row["id"])
    for (bowner, bid), for_rows in sorted(unblock.items()):
        obligations[bowner].append({
            "kind": "unblock", "row": bid, "ref": by_id[bid]["ref"],
            "for_rows": for_rows,
            "evidence": f"本行卡着 {len(for_rows)} 行："
                        f"{','.join(str(x) for x in for_rows)}",
        })

    return {"obligations": dict(obligations)}


# ---------------------------------------------------------------- 巡扫清单

PATROL_FRESH_SEC = 3600  # 巡扫：updated 距今小于此秒数不扫


def patrol_scan_list(rows, now, scanned=None, fresh_sec=PATROL_FRESH_SEC):
    """巡扫待扫清单（纯函数）：现行规则 derive 本班待扫集。

    规则：done 行不扫；有未解 blocked_by 的行不扫（等前置，
    不空转，判读正本 ledger.unresolved_blockers）；updated
    距今 < fresh_sec（默认 1h）的行不扫（刚动过）。updated
    缺失/非法按年龄未知处理：进待扫集并标 age_sec=None，
    不静默漏扫。scanned 为本班已扫行 id 集合：待扫集中已扫
    的标 scanned=True，remaining 只数未扫，供值班者判本班
    是否扫完。输出按 updated 升序（最久未动先扫），年龄
    未知排最前。输入行形由上游单形保证，不做防御校验。
    """
    scanned_ids = set(scanned or [])
    by_id = {r["id"]: r for r in rows}
    scan, skipped_fresh, skipped_blocked, done_count = [], [], [], 0
    for row in rows:
        if row["state"] == "done":
            done_count += 1
            continue
        if ledger.unresolved_blockers(row, by_id):
            skipped_blocked.append(row["id"])
            continue
        updated = row.get("updated")
        if isinstance(updated, bool) or not isinstance(updated, (int, float)):
            age = None
        else:
            age = now - updated
        if age is not None and age < fresh_sec:
            skipped_fresh.append(row["id"])
            continue
        scan.append({
            "id": row["id"], "owner": row["owner"],
            "state": row["state"], "ref": row["ref"],
            "age_sec": age, "scanned": row["id"] in scanned_ids,
        })
    scan.sort(key=lambda e: (e["age_sec"] is not None,
                             -(e["age_sec"] or 0), e["id"]))
    return {
        "scan": scan,
        "remaining": sum(1 for e in scan if not e["scanned"]),
        "skipped_fresh": sorted(skipped_fresh),
        "skipped_blocked": sorted(skipped_blocked),
        "done_count": done_count,
    }
