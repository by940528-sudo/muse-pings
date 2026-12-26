"""派生：纯函数，状态 → 谁欠什么。

北极星：实现分布式高效 Git 工作配合。派生只算不写——不落任何板行，
finding 只是数据（呈现层消费），处置由人或后续模块决定。

输入（全部为普通 dict/list，JSON 形状）：

  rows:    板面行列表，每行字段
           {id, title, kind, owner, state, blocked_by, lease_until,
            gen, ref, capability, excluded, next, created, updated}
           kind ∈ work/review/decide/check；state ∈ ready/doing/done；
           owner 为成员名或 "pool"；blocked_by 为行 id 列表（或单值/None）；
           capability 为该行所需能力的提示 slug（逗号分隔，仅作
           呈现，不参与认领判读）；excluded 为不得认领的成员名列表（或逗号串）；
           ref 为 GitHub 对象键，如 "ops#1068"、"pings#510"；
           created/updated/lease_until 为 epoch 秒（可为 None）。
  github:  {ref: 事实} —— 事实字段：
           {kind: "issue"|"pr", state: "open"|"closed", merged: bool,
            author: 成员名, head: 当前头 sha（PR）, comments: [评论正文 str],
            labels: [str], changed_files: int, additions: int}
  members: {成员名: {used_pct: 0..1 的小数, last_seen: epoch 秒,
                     capabilities: [slug]}}
  now:     epoch 秒。
  config:  可选，覆盖 DEFAULT_CONFIG 的阈值；window 为 (起, 止) epoch，
           额度门 t = now 在窗口内的进度（0..1），缺省 t=1。

输出：

  {"obligations": {成员名或 "pool": [义务, ...]},
   "findings":    [finding, ...],
   "capacity":    {"claimable": int, "assignable": int,
                   "oldest_ready_age": 秒或 None}}

义务字段：{kind, row, ref, evidence, ...}——kind ∈ work/claim/review/
rework/unblock；claim 带 claimable_by，review 带 eligible/approvals/
needed，unblock 带 for_rows，work 带 blocked_by（未解阻塞者）。
finding 字段：{expectation, target: {type, id}, evidence}——只报事实，
不带处置建议。
"""

import math
import re
from collections import defaultdict

DEFAULT_CONFIG = {
    "ready_stale_sec": 90 * 60,   # pool ready 行多久无人认领算久置
    "silence_sec": 90 * 60,       # 成员多久没出现算静默
    "big_label": "large",         # 大件 PR 的标签判读
    "big_changed_files": 10,      # 大件 PR 的体积判读（改动文件数）
    "big_additions": 500,         # 大件 PR 的体积判读（新增行数）
}


# ---------------------------------------------------------------- 归一化

def _id_list(value):
    """blocked_by 归一化为 id 列表（接受 None/单值/列表）。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _name_list(value):
    """excluded/capability 归一化为名字列表（接受 None/逗号串/列表）。"""
    if value is None:
        return []
    if isinstance(value, str):
        return [p.strip() for p in value.split(",") if p.strip()]
    return list(value)


def _unresolved_blockers(row, by_id):
    """未解阻塞者 id 列表：指向存在且未 done 的行。指向已 done/不存在的
    不算未解（后者由 dangling_blocker 期望式出声）。"""
    out = []
    for bid in _id_list(row.get("blocked_by")):
        target = by_id.get(bid)
        if target is not None and target.get("state") != "done":
            out.append(bid)
    return out


# ---------------------------------------------------------------- verdict

_VERDICT_RE = re.compile(
    r"^verdict:\s*(approve|changes)\s*@([0-9a-fA-F]{8})\s+by\s+(\S+)\s*$",
    re.MULTILINE)
# 旧格式（v2 前全队在用）：/verdict approve@<sha7>，署名在评论尾
# Agent: baiN。存量 PR 的旧判定必须继续算数，否则审查链整体失明。
_LEGACY_VERDICT_RE = re.compile(
    r"^/verdict\s+(approve|changes)@([0-9a-fA-F]{7,40})\b", re.MULTILINE)
_AGENT_RE = re.compile(r"^Agent:\s*(\S+)\s*$", re.MULTILINE)


def parse_verdicts(comments):
    """从评论正文里抽机读 verdict 行，保持评论顺序。
    现行格式 ``verdict: <approve|changes> @<head8> by <member>``；
    旧格式 ``/verdict <approve|changes>@<sha>``＋尾行 ``Agent: <member>``
    同样认（head 取前 8 位与现行同口径比对）。"""
    out = []
    for body in comments or []:
        body = body or ""
        found = [(m.start(), {"verdict": m.group(1),
                              "head8": m.group(2).lower(),
                              "by": m.group(3)})
                 for m in _VERDICT_RE.finditer(body)]
        agent = _AGENT_RE.search(body)
        if agent:
            found += [(m.start(), {"verdict": m.group(1),
                                   "head8": m.group(2).lower()[:8]
                                   if len(m.group(2)) >= 8
                                   else m.group(2).lower(),
                                   "by": agent.group(1)})
                      for m in _LEGACY_VERDICT_RE.finditer(body)]
        out += [v for _pos, v in sorted(found)]
    return out


def is_big_pr(pr, cfg):
    """大件判读一条通则：带大件标签，或改动体积超阈。"""
    if cfg["big_label"] in (pr.get("labels") or []):
        return True
    return ((pr.get("changed_files") or 0) >= cfg["big_changed_files"]
            or (pr.get("additions") or 0) >= cfg["big_additions"])


def review_state(pr, cfg):
    """PR 审查链状态（唯一实现，合入门/关单共用同一判读）。

    只认绑当前头的 verdict；作者自审不算；changes 之后此前的 approve
    全部作废。返回 {status, approvers, approvals, needed, big}，
    status ∈ approved/changes/awaiting。
    """
    head8 = (pr.get("head") or "")[:8].lower()
    needed = 1  # 直推口径（用户 2026-12-26）：单个非作者 approve 即满额，
    # 大件只经 big 标记呈现，不再要求第二审——双审曾把全队堵死。
    approvers = []
    status = "awaiting"
    for v in parse_verdicts(pr.get("comments")):
        # 旧格式只绑 sha7：前缀对上即绑当前头（现行格式 8 位同理）。
        if not head8.startswith(v["head8"]) \
                or v["by"] == pr.get("author"):
            continue
        if v["verdict"] == "changes":
            approvers = []
            status = "changes"
        else:
            if v["by"] not in approvers:
                approvers.append(v["by"])
            status = "awaiting"
    if len(approvers) >= needed:
        status = "approved"
    return {"status": status, "approvers": approvers,
            "approvals": len(approvers), "needed": needed,
            "big": is_big_pr(pr, cfg)}


# ---------------------------------------------------------------- 可认领

def _claimable_shape(row, now):
    """行形状是否可认领：pool ready，或 doing 且租约已过期（视同回池，
    与 ledger.claim 同口径——只判不写回收动作）。"""
    if row.get("owner") == "pool" and row.get("state") == "ready":
        return True
    if row.get("state") == "doing":
        lease = row.get("lease_until")
        return lease is not None and now is not None and lease < now
    return False


def can_claim(member, member_rec, row, by_id, now=None):
    """某人能否认领某行（通则②）：pool ready 或租约过期 doing 行、
    无未解 blocked_by、本人不在 excluded。capability 只是行上的
    提示，不设认领门（用户 2026-12-26 裁定：能力锁卡活即删）。"""
    if not _claimable_shape(row, now):
        return False
    if _unresolved_blockers(row, by_id):
        return False
    if member in _name_list(row.get("excluded")):
        return False
    return True


# ---------------------------------------------------------------- 期望对表

def _exp_lease_expired(ctx, row):
    """doing 超租约未动：doing 行租约已过。"""
    if row.get("state") != "doing":
        return None
    lease = row.get("lease_until")
    if lease is None or lease >= ctx["now"]:
        return None
    return {"lease_until": lease, "overdue_sec": ctx["now"] - lease}


def _exp_ready_unclaimed(ctx, row):
    """ready 久置无人认领：pool 的 ready 行超过阈值没被认领。"""
    if row.get("owner") != "pool" or row.get("state") != "ready":
        return None
    since = row.get("updated") or row.get("created")
    if since is None or ctx["now"] - since <= ctx["cfg"]["ready_stale_sec"]:
        return None
    return {"age_sec": ctx["now"] - since}


def _exp_issue_closed_row_open(ctx, row):
    """单据已关但行未 done。"""
    if row.get("state") == "done":
        return None
    fact = ctx["github"].get(row.get("ref") or "")
    if not fact or fact.get("kind") != "issue":
        return None
    if fact.get("state") != "closed":
        return None
    return {"ref": row.get("ref"), "issue_state": "closed"}


def _exp_pr_merged_row_open(ctx, row):
    """PR 已合但行未 done。"""
    if row.get("state") == "done":
        return None
    fact = ctx["github"].get(row.get("ref") or "")
    if not fact or fact.get("kind") != "pr":
        return None
    if not fact.get("merged"):
        return None
    return {"ref": row.get("ref"), "pr_merged": True}


def _exp_dangling_blocker(ctx, row):
    """blocked_by 悬空：指向已 done 的行（阻塞其实已解、指针没清）
    或指向不存在的行。"""
    if row.get("state") == "done":
        return None
    bad = []
    for bid in _id_list(row.get("blocked_by")):
        target = ctx["by_id"].get(bid)
        if target is None:
            bad.append({"blocker": bid, "blocker_state": "missing"})
        elif target.get("state") == "done":
            bad.append({"blocker": bid, "blocker_state": "done"})
    if not bad:
        return None
    return {"dangling": bad}


def _exp_member_silent(ctx, name):
    """成员静默超阈：由戳算（last_seen 距今超阈）。"""
    rec = ctx["members"].get(name) or {}
    seen = rec.get("last_seen")
    if seen is None or ctx["now"] - seen <= ctx["cfg"]["silence_sec"]:
        return None
    return {"last_seen": seen, "silent_sec": ctx["now"] - seen}


# 期望式表：一行一条期望。加新检出＝往表里加一行，不新增机制。
EXPECTATIONS = [
    {"name": "lease_expired", "target": "row", "check": _exp_lease_expired},
    {"name": "ready_unclaimed", "target": "row", "check": _exp_ready_unclaimed},
    {"name": "issue_closed_row_open", "target": "row",
     "check": _exp_issue_closed_row_open},
    {"name": "pr_merged_row_open", "target": "row",
     "check": _exp_pr_merged_row_open},
    {"name": "dangling_blocker", "target": "row",
     "check": _exp_dangling_blocker},
    {"name": "member_silent", "target": "member", "check": _exp_member_silent},
]


# 对账分层（2026-12-26 重新设计）：旧判定「ref 关闭⇒行可关」
# 对残件/check/确认行误杀（autoclose 误关 8 行实证）。新设计
# 机械确定层才进 auto 候选（kind=work、ref 与事实类型匹配且
# 已关/已合、无未解阻塞、无活租约、标题无残件语义、owner
# 为 pool）；其余一律 human 层只呈现认领处置，永不自动关。
# 完整性：全部 open 行逐行分类，未分类计数显式呈现，覆盖率
# 可见，不靠中心扫描轮次。
_RESIDUAL_WORDS = ("确认", "残件", "check", "実機", "实机",
                   "スクショ", "截图", "残り", "残")


def reconcile_tier(row, fact, by_id, now):
    if row.get("state") == "done" or not fact:
        return "human"
    if row.get("kind") != "work" or row.get("owner") != "pool":
        return "human"
    if _unresolved_blockers(row, by_id):
        return "human"
    lease = row.get("lease_until")
    if lease and lease >= now:
        return "human"
    title = row.get("title") or ""
    if any(w in title for w in _RESIDUAL_WORDS):
        return "human"
    if fact.get("kind") == "issue" and fact.get("state") == "closed":
        return "auto"
    if fact.get("kind") == "pr" and fact.get("merged"):
        return "auto"
    return "human"


def reconcile(rows, github, now):
    """全部 open 行逐行分类 -> 覆盖率与 auto 候选。"""
    by_id = {r.get("id"): r for r in rows}
    cats = {}
    auto = []
    total = 0
    for row in rows:
        if row.get("state") == "done":
            continue
        total += 1
        fact = github.get(row.get("ref") or "")
        lease = row.get("lease_until")
        if row.get("state") == "doing" and lease and lease < now:
            cat = "lease_expired"
        elif fact and fact.get("kind") == "issue" \
                and fact.get("state") == "closed":
            cat = "issue_closed"
        elif fact and fact.get("kind") == "pr" and fact.get("merged"):
            cat = "pr_merged"
        elif _unresolved_blockers(row, by_id):
            cat = "blocked"
        elif row.get("owner") == "pool" and row.get("state") == "ready":
            cat = "pool_ready"
        elif row.get("state") in ("ready", "doing"):
            cat = "in_progress"
        else:
            cat = "unclassified"
        cats[cat] = cats.get(cat, 0) + 1
        if cat in ("issue_closed", "pr_merged") and \
                reconcile_tier(row, fact, by_id, now) == "auto":
            auto.append(row.get("id"))
    return {"open_rows": total, "by_category": cats,
            "unclassified": cats.get("unclassified", 0),
            "auto_candidates": auto}


def run_expectations(ctx):
    findings = []
    for exp in EXPECTATIONS:
        if exp["target"] == "row":
            objects = [(r.get("id"), r) for r in ctx["rows"]]
        else:
            objects = [(name, name) for name in ctx["members"]]
        for oid, obj in objects:
            evidence = exp["check"](ctx, obj)
            if evidence is not None:
                tier = "human"
                if exp["target"] == "row":
                    tier = reconcile_tier(
                        obj, ctx["github"].get(obj.get("ref") or ""),
                        ctx["by_id"], ctx["now"])
                findings.append({
                    "expectation": exp["name"],
                    "target": {"type": exp["target"], "id": oid},
                    "evidence": evidence, "tier": tier,
                })
    return findings


# ---------------------------------------------------------------- 主函数

QUOTA_PERIOD_SEC = 7 * 86400  # 订阅窗 7 天（旧 teamlib 同口径）


def window_t(now, rec):
    """成员额度窗进度 t（0..1）：窗 = [reset_at-7d, reset_at)，
    reset_at 来自本人戳。戳里没有 reset_at 时 t=1（未知不冒充
    超线、不拦人）；有 reset_at 就真算，√t 门才不是摆设。"""
    reset = (rec or {}).get("reset_at")
    if not reset:
        return 1.0
    t = (now - (reset - QUOTA_PERIOD_SEC)) / QUOTA_PERIOD_SEC
    return min(1.0, max(0.0, t))


def derive(rows, github, members, now, config=None):
    """状态 → {每人的义务清单, findings, 池容量}。纯函数，不写任何东西。"""
    cfg = dict(DEFAULT_CONFIG)
    if config:
        cfg.update(config)
    rows = list(rows or [])
    github = github or {}
    members = members or {}
    by_id = {r.get("id"): r for r in rows}
    ctx = {"rows": rows, "github": github, "members": members,
           "by_id": by_id, "now": now, "cfg": cfg}

    obligations = defaultdict(list)

    # ① 本人的活：owner=本人的 doing/ready 行。
    for row in rows:
        owner = row.get("owner")
        if owner in (None, "pool") or row.get("state") not in ("ready", "doing"):
            continue
        obligations[owner].append({
            "kind": "work", "row": row.get("id"), "ref": row.get("ref"),
            "blocked_by": _unresolved_blockers(row, by_id),
            "evidence": f"owner={owner} state={row.get('state')}",
        })

    # ② 池里可认领：pool ready + 租约过期 doing 行逐行算
    # claimable_by（通则见 can_claim）。
    claim_rows = []
    for row in rows:
        if not _claimable_shape(row, now):
            continue
        claimable_by = [name for name in members
                        if can_claim(name, members[name], row, by_id, now)]
        if claimable_by:
            claim_rows.append(row)
            obligations["pool"].append({
                "kind": "claim", "row": row.get("id"),
                "ref": row.get("ref"), "claimable_by": claimable_by,
                "evidence": f"pool ready，可认领：{','.join(claimable_by)}",
            })

    # ③ PR 待审：open PR 的当前头未被 verdict 覆盖到所需人数。
    for ref, fact in github.items():
        if fact.get("kind") != "pr" or fact.get("state") != "open":
            continue
        st = review_state(fact, cfg)
        author = fact.get("author")
        if st["status"] == "changes":
            # 最新结论是 changes：活回到作者手里（返工），不再欠审查。
            if author is not None:
                obligations[author].append({
                    "kind": "rework", "row": None, "ref": ref,
                    "evidence": f"当前头 {(fact.get('head') or '')[:8]} "
                                f"被 changes，待作者返工",
                })
        elif st["status"] != "approved":
            eligible = [name for name in members
                        if name != author and name not in st["approvers"]]
            obligations["pool"].append({
                "kind": "review", "row": None, "ref": ref,
                "eligible": eligible,
                "approvals": st["approvals"], "needed": st["needed"],
                "evidence": f"当前头 {(fact.get('head') or '')[:8]} "
                            f"approve {st['approvals']}/{st['needed']}",
            })

    # ④ 解卡：被 blocked_by 指向的未完行，其 owner 欠解卡——挂在
    # blocker 行的义务里呈现，不另落行。自己卡自己不重复出声（①已覆盖）。
    unblock = {}
    for row in rows:
        if row.get("state") == "done":
            continue
        for bid in _unresolved_blockers(row, by_id):
            blocker = by_id[bid]
            bowner = blocker.get("owner")
            if bowner in (None, "pool") or bowner == row.get("owner"):
                continue
            unblock.setdefault((bowner, bid), []).append(row.get("id"))
    for (bowner, bid), for_rows in sorted(unblock.items()):
        obligations[bowner].append({
            "kind": "unblock", "row": bid, "ref": by_id[bid].get("ref"),
            "for_rows": for_rows,
            "evidence": f"本行卡着 {len(for_rows)} 行："
                        f"{','.join(str(x) for x in for_rows)}",
        })

    # 池容量：三数直算。
    assignable = sum(
        1 for rec in members.values()
        if (rec.get("used_pct") or 0) <= math.sqrt(window_t(now, rec)))
    ready_ages = [now - (r.get("created") or r.get("updated") or now)
                  for r in rows
                  if r.get("owner") == "pool" and r.get("state") == "ready"]
    capacity = {
        "claimable": len(claim_rows),
        "assignable": assignable,
        "oldest_ready_age": max(ready_ages) if ready_ages else None,
    }

    return {"obligations": dict(obligations),
            "findings": run_expectations(ctx),
            "reconcile": reconcile(rows, github, now),
            "capacity": capacity}
