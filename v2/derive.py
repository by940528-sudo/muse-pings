"""派生：纯函数，状态 → 谁欠什么。

北极星：实现分布式高效 Git 工作配合。派生只算不写——不落任何板行，
finding 只是数据（呈现层消费），处置由人或后续模块决定。

输入（全部为普通 dict/list，JSON 形状）：

  rows:    板面行列表，每行字段
           {id, title, kind, owner, state, blocked_by, lease_until,
            gen, ref, excluded, next, created, updated}
           kind ∈ work/review/decide/check；state ∈ ready/doing/done；
           owner 为成员名或 "pool"；blocked_by 只认行 id 列表（list[int]，
           可为空）；excluded 只认逗号串（"" 或 "bai1,bai2"，与账本 TSV
           同形）。两字段任一形状不合，整行隔离：不派生义务、不进
           可认领/对账 auto，只出 malformed_row finding 等人订正源数据；
           ref 为 GitHub 对象键，如 "ops#1068"、"pings#510"；
           created/updated/lease_until 为 epoch 秒（可为 None）。
  github:  {ref: 事实} —— 事实字段：
           {kind: "issue"|"pr", state: "open"|"closed", merged: bool,
            author: 成员名, head: 当前头 sha（PR）, comments: [评论正文 str],
            labels: [str], changed_files: int, additions: int}
  members: {成员名: {used_pct: 0..1 的小数, last_seen: epoch 秒,
                     reset_at: 额度窗重置 epoch 秒}}
  now:     epoch 秒。
  config:  可选，覆盖 DEFAULT_CONFIG 的阈值。额度窗进度 t 由成员
           reset_at 算（见 window_t）；缺 reset_at 或窗已过期时 t 未知
           （None），不算有量。

输出：

  {"obligations": {成员名或 "pool": [义务, ...]},
   "findings":    [finding, ...],
   "capacity":    {"claimable": int, "assignable": int,
                   "assignable_unknown": int（额度未知人数，不算有量）,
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

_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _row_shape_errors(row):
    """行形状校验：blocked_by/excluded 只认一形（见模块头）。

    返回错误列表，空 = 形状合法。坏行由调用方隔离并出 finding，
    不在此猜测/兼容旧形——兼容正是坏数据长期潜伏的通道。"""
    if not isinstance(row, dict):
        return [f"row 非 dict: {row!r}"]
    errors = []
    rid = row.get("id")
    if isinstance(rid, bool) or not isinstance(rid, int) or rid < 1:
        errors.append(f"id 须为正整数: {rid!r}")
    blocked = row.get("blocked_by")
    if not isinstance(blocked, list) or any(
            isinstance(b, bool) or not isinstance(b, int) or b < 1
            for b in blocked):
        errors.append(f"blocked_by 须为 list[int]: {blocked!r}")
    elif len(set(blocked)) != len(blocked):
        errors.append(f"blocked_by 有重复: {blocked!r}")
    for k in ("title","kind","owner","state","ref","next"):
        if k in row and row.get(k) is not None and not isinstance(row.get(k), str):
            errors.append(f"{k} 须为 str: {row.get(k)!r}")
    if row.get("kind") is not None and row.get("kind") not in ("work","review","decide","check"):
        errors.append(f"kind 非法: {row.get('kind')!r}")
    if row.get("state") is not None and row.get("state") not in ("ready","doing","done"):
        errors.append(f"state 非法: {row.get('state')!r}")
    for k in ("created","updated","lease_until"):
        v=row.get(k)
        if v is not None and (isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0):
            errors.append(f"{k} 须为非负 epoch 或 None: {v!r}")
    if isinstance(row.get("owner"),str) and row.get("owner") in _excluded_names(row):
        errors.append("owner 同时在 excluded 里，死局")
    excluded = row.get("excluded")
    if not isinstance(excluded, str):
        errors.append(f"excluded 须为逗号串: {excluded!r}")
    elif excluded:
        names = excluded.split(",")
        if any(not _NAME_RE.match(n) for n in names):
            errors.append(f"excluded 成员名非法: {excluded!r}")
        elif len(set(names)) != len(names):
            errors.append(f"excluded 有重复: {excluded!r}")
    return errors


def _partition_rows(rows):
    """行 -> (合法行, [(坏行, 错误列表), ...])。id 重复的后到行隔离，
    不许静默覆盖先到行。"""
    valid, bad, seen = [], [], set()
    for row in rows or []:
        errors = _row_shape_errors(row)
        if not errors and row["id"] in seen:
            errors = [f"id 重复: {row['id']}"]
        if errors:
            bad.append((row, errors))
        else:
            seen.add(row["id"])
            valid.append(row)
    return valid, bad


def _blocked_ids(row):
    """合法行的 blocked_by（调用方已分区；坏行返回空，不猜形状）。"""
    blocked = row.get("blocked_by") if isinstance(row, dict) else None
    return blocked if isinstance(blocked, list) else []


def _excluded_names(row):
    excluded = row.get("excluded") if isinstance(row, dict) else None
    return excluded.split(",") if isinstance(excluded,str) and excluded else []


def _unresolved_blockers(row, by_id):
    """未解阻塞者 id 列表：指向未 done 的行，或指向不存在/已隔离的
    行（悬空指针不算已解——与 ledger.claim 同口径，认领被阻断，
    dangling_blocker finding 指出该 ungate 哪一条）。"""
    out = []
    for bid in _blocked_ids(row):
        target = by_id.get(bid)
        if target is None or target.get("state") != "done":
            out.append(bid)
    return out


# ---------------------------------------------------------------- verdict

_VERDICT_RE = re.compile(
    r"^verdict:\s*(approve|changes)\s*@([0-9a-fA-F]{8})\s+by\s+(\S+)\s*$",
    re.MULTILINE)
# 形似机读 verdict 的行（现行 verdict: 或已删的旧 /verdict 开头）：
# 不合现行格式即畸形，出 finding 让人按现行格式重发，不静默吞掉。
_VERDICT_LIKE_RE = re.compile(r"^(?:/verdict\b|verdict\s*:)")


def parse_verdicts(comments):
    """从评论正文里抽机读 verdict 行，保持评论顺序。
    只认现行格式 ``verdict: <approve|changes> @<head8> by <member>``；
    旧格式已删，不再兼容（畸形行见 malformed_verdict_lines）。"""
    out = []
    for body in comments or []:
        if not isinstance(body, str):
            continue
        out += [{"verdict": m.group(1), "head8": m.group(2).lower(),
                 "by": m.group(3)} for m in _VERDICT_RE.finditer(body)]
    return out


def malformed_verdict_lines(comments):
    """形似 verdict 但不合现行格式的行（旧格式、head 位数不对、
    缺署名等），逐行原文返回，供 finding 披露。"""
    out = []
    for body in comments or []:
        if not isinstance(body, str):
            out.append(repr(body))
            continue
        for line in body.splitlines():
            stripped = line.strip()
            if _VERDICT_LIKE_RE.match(stripped) and \
                    not _VERDICT_RE.match(stripped):
                out.append(stripped)
    return out


def is_big_pr(pr, cfg):
    """大件判读一条通则：带大件标签，或改动体积超阈。"""
    if cfg["big_label"] in (pr.get("labels") or []):
        return True
    return ((pr.get("changed_files") or 0) >= cfg["big_changed_files"]
            or (pr.get("additions") or 0) >= cfg["big_additions"])


def review_state(pr, cfg, members=None):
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
        # 只认与当前头 head8 等值的 verdict，前缀相近不算绑上。
        if v["head8"] != head8 or v["by"] == pr.get("author"):
            continue
        if members is not None and v["by"] not in members:
            continue  # 非名册署名不计票，伪造/拼错不进合入门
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
        return now is not None and (lease is None or lease < now)
    return False


def can_claim(member, member_rec, row, by_id, now=None):
    """某人能否认领某行（通则②）：pool ready 或租约过期 doing 行、
    无未解 blocked_by、本人不在 excluded。"""
    if _row_shape_errors(row):
        return False  # 坏行隔离，不可认领
    if not _claimable_shape(row, now):
        return False
    if _unresolved_blockers(row, by_id):
        return False
    if member in _excluded_names(row):
        return False
    return True


# ---------------------------------------------------------------- 期望对表

def _exp_lease_expired(ctx, row):
    """doing 超租约未动：doing 行租约已过。"""
    if row.get("state") != "doing":
        return None
    lease = row.get("lease_until")
    if lease is not None and lease >= ctx["now"]:
        return None
    return {"lease_until": lease, "overdue_sec": ctx["now"] - lease if lease else None}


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
    """blocked_by 悬空：只指向不存在的行才出 finding。指向已
    done 的行阻塞已解，claim 顺手清指针，不催人工。"""
    if row.get("state") == "done":
        return None
    bad = []
    for bid in _blocked_ids(row):
        target = ctx["by_id"].get(bid)
        if target is None:
            bad.append({"blocker": bid, "blocker_state": "missing"})
    if not bad:
        return None
    return {"dangling": bad}


def _exp_member_silent(ctx, name):
    """成员静默超阈：由戳算（last_seen 距今超阈）。"""
    rec = ctx["members"].get(name)
    if not isinstance(rec, dict):
        return None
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
    """全部 open 行逐行分类 -> 覆盖率与 auto 候选。坏行计入
    quarantined 类（覆盖率不藏行），永不进 auto。"""
    valid, bad = _partition_rows(rows)
    by_id = {r["id"]: r for r in valid}
    cats = {}
    auto = []
    total = 0
    for row, _errors in bad:
        if isinstance(row, dict) and row.get("state") == "done":
            continue
        total += 1
        cats["quarantined"] = cats.get("quarantined", 0) + 1
    for row in valid:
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
            "quarantined": cats.get("quarantined", 0),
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
    reset_at 来自本人戳。

    缺 reset_at、reset_at 形状非法、窗已过期（reset_at <= now，
    戳是上一窗的）或窗还没开始（reset_at > now+7d）时返回 None
    表示未知：未知不算有量，调用方不得把 None 当 t=1 放行
    （额度门/assignable 一律按未知处置并披露）。"""
    reset = rec.get("reset_at") if isinstance(rec, dict) else None
    if isinstance(reset, bool) or not isinstance(reset, (int, float)) \
            or not math.isfinite(reset):
        return None
    if not (now < reset <= now + QUOTA_PERIOD_SEC):
        return None
    return 1.0 - (reset - now) / QUOTA_PERIOD_SEC


def derive(rows, github, members, now, config=None):
    """状态 → {每人的义务清单, findings, 池容量}。纯函数，不写任何东西。"""
    cfg = dict(DEFAULT_CONFIG)
    cfg_errors=[]
    if config:
        if not isinstance(config,dict): cfg_errors.append(f"config 非 dict: {config!r}")
        else:
            for k,v in config.items():
                if k not in DEFAULT_CONFIG: cfg_errors.append(f"config 未知键 {k}")
                elif type(v) is not type(DEFAULT_CONFIG[k]) or (isinstance(v,(int,float)) and (not math.isfinite(v) or v<0)):
                    cfg_errors.append(f"config {k} 形状非法: {v!r}，回退默认")
                else: cfg[k]=v
    all_rows = list(rows or [])
    rows, bad_rows = _partition_rows(all_rows)  # 坏行隔离，只出 finding
    github = github if isinstance(github,dict) else {}
    members_in = members if isinstance(members,dict) else {}
    members={}; member_errors=[]
    for name,rec in members_in.items():
        if not isinstance(name,str) or not _NAME_RE.match(name) or name=="pool" or not isinstance(rec,dict):
            member_errors.append((name,"成员名/记录形状非法，隔离")); continue
        bad=[k for k in ("last_seen","reset_at","used_pct") if rec.get(k) is not None and (isinstance(rec.get(k),bool) or not isinstance(rec.get(k),(int,float)) or not math.isfinite(rec.get(k)))]
        if bad: member_errors.append((name,f"字段非数 {bad}，隔离")); continue
        members[name]=rec
    github={r:f for r,f in github.items() if isinstance(f,dict)}
    by_id = {r["id"]: r for r in rows}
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
                "since": row.get("created") or row.get("updated") or 0,
                "evidence": f"pool ready，可认领：{','.join(claimable_by)}",
            })

    # ③ PR 待审：open PR 的当前头未被 verdict 覆盖到所需人数。
    for ref, fact in github.items():
        if fact.get("kind") != "pr" or fact.get("state") != "open":
            continue
        st = review_state(fact, cfg, members)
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
                "eligible": eligible, "title": fact.get("title") or "",
                # 无创建时间不冒充最旧（0 永居队首）：按现在计，
                # 排在有真实时间的审查之后。
                "since": fact.get("created_at")
                or fact.get("updated_at") or now,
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
            blocker = by_id.get(bid)
            if blocker is None:
                continue  # 悬空指针无 owner 可派，dangling finding 出声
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

    # 池容量：assignable 只数额度确知且在 √t 门内的人；缺
    # reset_at/used_pct 或数值非法者计入 assignable_unknown，
    # 不冒充有量（也不冒充超线）。
    assignable = 0
    assignable_unknown = 0
    for rec in members.values():
        t = window_t(now, rec)
        used = rec.get("used_pct") if isinstance(rec, dict) else None
        if t is None or isinstance(used, bool) \
                or not isinstance(used, (int, float)) \
                or not math.isfinite(used) or not (0 <= used <= 1):
            assignable_unknown += 1
        elif used <= math.sqrt(t):
            assignable += 1
    ready_ages = [now - (r.get("created") or r.get("updated") or now)
                  for r in rows
                  if r.get("owner") == "pool" and r.get("state") == "ready"]
    capacity = {
        "claimable": len(claim_rows),
        "assignable": assignable,
        "assignable_unknown": assignable_unknown,
        "oldest_ready_age": max(ready_ages) if ready_ages else None,
    }

    findings = run_expectations(ctx)
    for e in cfg_errors:
        findings.append({"expectation":"malformed_config","target":{"type":"member","id":None},"evidence":{"errors":[e]},"tier":"human"})
    for name,e in member_errors:
        findings.append({"expectation":"malformed_member","target":{"type":"member","id":name},"evidence":{"errors":[e]},"tier":"human"})
    for row in rows:
        o=row.get("owner")
        if o not in (None,"pool") and o not in members and row.get("state")!="done":
            findings.append({"expectation":"unknown_owner","target":{"type":"row","id":row.get("id")},"evidence":{"owner":o},"tier":"human"})
    for row, errors in bad_rows:
        findings.append({
            "expectation": "malformed_row",
            "target": {"type": "row",
                       "id": row.get("id") if isinstance(row, dict)
                       else None},
            "evidence": {"errors": errors}, "tier": "human",
        })
    for ref, fact in github.items():
        if not isinstance(fact, dict) or fact.get("kind") != "pr" \
                or fact.get("state") != "open":
            continue
        lines = malformed_verdict_lines(fact.get("comments"))
        if lines:
            findings.append({
                "expectation": "malformed_verdict",
                "target": {"type": "pr", "id": ref},
                "evidence": {"lines": lines}, "tier": "human",
            })

    return {"obligations": dict(obligations),
            "findings": findings,
            "reconcile": reconcile(all_rows, github, now),
            "capacity": capacity}
