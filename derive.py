#!/usr/bin/env python3
"""derive 纯函数核心 + 谓词库第一批（ops#292，设计 §2/§3.1/§9 Phase 1）。

零 IO：输入规范化事实快照，输出义务/动作提议/指标。IO 适配层（子单 1B）
负责取事实与执行 actions；本模块只判读。接口形状（1B 按此喂数）：

  facts = {
    "prs": [{repo, number, state, merged_at, base_ref, head_sha,
             head_pushed_at, created_at, author, mergeable,
             mergeable_since, verdicts: [{value, head_sha, at, by}] | None,
             checks: [{name, status, conclusion, head_sha, at, source}]
                     | None, checks_error, title, url}],
    "issues": [{repo, number, state, created_at, author, title, url}],
    "branches": [{repo, branch, head_pushed_at}],
  }
  board = [{id, owner, state, ref, title, lease_until, updated,
            blocked_by, branch, wo, gen}]        # 板行快照
  contracts = [{repo, number, needs, close_when, decider, due, origin,
                author, involved, decide: {question, due, default}}]
  heartbeats = {代号: {at, degraded: bool, reason}}
  now = epoch 秒；prev = 上一轮输出的 state（防抖计数，首次 None）

时刻字段接受 epoch 数或 ISO8601 字符串。谓词求值三值：
True / False / None(unknown，带 reason)——事实取不到不误判（§2.2）。

义务 kind 沿 §2.4 十类：work/review/rework/re-review/unblock/close/
decide/stale-lease/conflict/degraded。斜杠命令（by940528-sudo/muse-ops#302，
设计 §5）：板行 meta hold 非空＝/hold 暂停，该行 work/stale-lease/unblock
义务标 suspended 不进池/收件箱催办，/ready 清除后恢复；human(谁:事项)
谓词读板行 meta.human_done 落痕（/done human: 写入，条目带全称 ref 与
合同 ref 对齐）。呈现两路（去值日口径 ops#323/#324）：
已认领/定向义务进本人 inbox，待认领进 pool（decide/degraded 同样进池、
涉事排除）；decider=bai0|user 不进池不产 duty，进 relay 转达清单。
"""
import hashlib
import json
import re
from urllib.parse import unquote
from datetime import datetime, timezone

# ---------------------------------------------------------------- 谓词库

PREDICATES = ("pr_merged", "issue_closed", "verdict", "time",
              "branch_pushed", "pr_mergeable", "human", "check_green")
_REF = re.compile(r"^([\w.-]+/[\w.-]+)#(\d+)$")
_DUR = re.compile(r"^(\d+)(s|m|h|d)?$")


def parse_time(v):
    """epoch 数 / ISO8601 -> epoch 秒；不可解析 -> None。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if re.fullmatch(r"\d+(\.\d+)?", str(v).strip()):
        return float(v)
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _dur(v):
    m = _DUR.match(str(v).strip())
    if not m:
        return None
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400,
                              None: 1}[m.group(2)]


def parse_predicate(text):
    """`pr_merged(owner/repo#N, into=dev)` -> {name, args, kwargs}；
    结构化 dict 原样规范化；不可解析 -> None。"""
    if isinstance(text, dict):
        name = text.get("name") or ""
        if name not in PREDICATES:
            return None
        return {"name": name, "args": list(text.get("args") or []),
                "kwargs": dict(text.get("kwargs") or {})}
    m = re.match(r"^(\w+)\((.*)\)$", str(text).strip(), re.S)
    if not m or m.group(1) not in PREDICATES:
        return None
    args, kwargs = [], {}
    for part in _split_args(m.group(2)):
        if "=" in part and not part.startswith("http"):
            k, v = part.split("=", 1)
            kwargs[k.strip()] = v.strip()
        elif part:
            args.append(part)
    return {"name": m.group(1), "args": args, "kwargs": kwargs}


def _split_args(s):
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            depth += (ch == "(") - (ch == ")")
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


class Facts:
    """规范化事实索引（谓词与 derive 共用同一判读面）。"""

    def __init__(self, facts):
        facts = facts or {}
        self.raw = facts
        self.prs = {(p.get("repo"), p.get("number")): p
                    for p in facts.get("prs") or []}
        self.issues = {(i.get("repo"), i.get("number")): i
                       for i in facts.get("issues") or []}
        self.branches = {(b.get("repo"), b.get("branch")): b
                         for b in facts.get("branches") or []}

    def pr(self, ref):
        m = _REF.match(str(ref or ""))
        return self.prs.get((m.group(1), int(m.group(2)))) if m else None

    def issue(self, ref):
        m = _REF.match(str(ref or ""))
        return self.issues.get((m.group(1), int(m.group(2)))) if m else None


def _tri(value, reason=""):
    return {"value": value, "reason": reason}


def current_verdict(pr):
    """当前头有效 verdict（头 sha 绑定；无绑头须不早于头推送，§2.2）。
    返回 (verdict|None, unknown_reason)。verdicts=None 表示事实未取到。"""
    if pr.get("verdicts") is None:
        return None, "verdict 事实未取到"
    head = pr.get("head_sha") or ""
    if not head:
        return None, "PR 当前头 sha 未取到"
    pushed = parse_time(pr.get("head_pushed_at"))
    best = None
    for v in pr["verdicts"]:
        sha = v.get("head_sha") or ""
        if sha:
            if not head.startswith(sha) and not sha.startswith(head):
                continue
        elif pushed is not None:
            at = parse_time(v.get("at"))
            if at is None or at < pushed:
                continue
        if best is None or (parse_time(v.get("at")) or 0) >= \
                (parse_time(best.get("at")) or 0):
            best = v
    return best, ""


def _row_meta(row):
    """板行 meta（字符串 k=v;k=v 百分号编码，或已解析 dict）-> dict。"""
    meta = (row or {}).get("meta") or {}
    if isinstance(meta, dict):
        return meta
    out = {}
    for part in str(meta).split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = unquote(v.strip())
    return out


def human_done_entries(facts, board):
    """human 落痕条目全集：facts.human_done（IO 层直喂）＋板行
    meta.human_done（JSON 列表，/done human: 落痕正本）。返回
    (条目列表, 事实面是否在位)——两面皆缺时谓词 unknown，不误判。"""
    entries, present = [], False
    fx = facts if isinstance(facts, dict) else {}
    if isinstance(fx.get("human_done"), list):
        present = True
        entries += [e for e in fx["human_done"] if isinstance(e, dict)]
    if board is not None:
        present = True
        for r in board or []:
            raw = _row_meta(r).get("human_done")
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if isinstance(parsed, list):
                entries += [e for e in parsed if isinstance(e, dict)]
    return entries, present


# ---------------------------------------------------------------- CI 检查
# check_green 正本（by940528-sudo/muse-ops#312，设计 §2.2/§4.3.4/§9
# Phase 5 任务 1）：用户已裁不开分支保护（by940528-sudo/muse-ops#311），
# required check 不落地；合并门走无保护等价口径——命名检查在 PR 当前头
# 为绿才算绿，事实经 check-runs 精确读数或各仓 world-ci 写回文件
# （world/ci/<检查名>.json）供读回，写回/读数未到为 unknown，不拿
# mergeable_state 冒充命名检查绿（它只说全部检查的聚合态，归 ci_state
# 的红义务判读，与文员先行件 plan_xrepo_ci_rows 同口径）。
CHECK_GREEN_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})
CHECK_RED_CONCLUSIONS = frozenset({
    "failure", "timed_out", "cancelled", "action_required",
    "startup_failure"})
CI_RED_GRACE_SEC = 20 * 60  # mergeable_state 退路判红头龄门槛（同文员）


def _check_at(c):
    return parse_time(c.get("at") or c.get("completed_at")
                      or c.get("started_at")) or 0


def _head_match(check_sha, head):
    if not check_sha:
        return True        # 写回/读数未带头：由 IO 层按当前头圈定
    if not head:
        return False
    return head.startswith(check_sha) or check_sha.startswith(head)


def check_green_value(pr, check_name):
    """命名检查在 PR 当前头的三值 -> {value, reason}（§2.2）。
    绿=true；红=false；在跑/未出现/事实未取到/头不符=unknown 带原因。
    同名多跑取最新一跑（重跑覆盖旧结论）。"""
    name = str(check_name or "").strip()
    if not name:
        return _tri(None, "check_green 缺检查名")
    checks = pr.get("checks")
    if checks is None:
        err = pr.get("checks_error") or ""
        return _tri(None, f"检查事实未取到{('（' + str(err) + '）') if err else ''}"
                    "，写回/读数未到")
    head = pr.get("head_sha") or ""
    named = [c for c in checks if isinstance(c, dict)
             and str(c.get("name") or "") == name]
    if not named:
        return _tri(None, f"检查 {name} 未在当前头出现（写回前 unknown）")
    current = [c for c in named if _head_match(c.get("head_sha") or "", head)]
    if not current:
        return _tri(None, f"检查 {name} 读数头与 PR 当前头不符，待新头读数")
    latest = max(current, key=_check_at)
    if latest.get("status") != "completed":
        return _tri(None, f"检查 {name} 在跑（{latest.get('status') or '未知状态'}）")
    concl = str(latest.get("conclusion") or "")
    if concl in CHECK_GREEN_CONCLUSIONS:
        return _tri(True)
    if concl in CHECK_RED_CONCLUSIONS:
        return _tri(False, f"检查 {name} 红（{concl}）")
    return _tri(None, f"检查 {name} 结论不可判读（{concl or '空'}）")


def ci_state(pr, now):
    """PR 当前头 CI 聚合态 -> (state, 红项名列表)，state ∈
    red/green/pending/unknown/none。none＝检查事实面不在位（旧快照/
    IO 层未喂），义务面不据此动作。精确读数优先（有红即 red、全绿
    green、无检查项 green、在跑 pending）；读数缺失退 mergeable_state
    持续判读（clean/has_hooks green，unstable/blocked 且头龄过门槛
    red、未过 pending，其余 unknown）。与文员 _ci_state 同口径，
    本函数为 derive 侧正本，文员过渡件删除归 Phase 5 收尾。"""
    if "checks" not in pr:
        return "none", []
    checks = pr.get("checks")
    if checks is not None:
        head = pr.get("head_sha") or ""
        current = [c for c in checks if isinstance(c, dict)
                   and _head_match(c.get("head_sha") or "", head)]
        # 同名多跑只认最新，避免重跑已绿仍被旧红判 red。
        latest = {}
        for c in current:
            n = str(c.get("name") or "")
            if n not in latest or _check_at(c) >= _check_at(latest[n]):
                latest[n] = c
        runs = list(latest.values())
        failed = [str(c.get("name") or "") for c in runs
                  if c.get("conclusion") in CHECK_RED_CONCLUSIONS]
        if failed:
            return "red", sorted(failed)
        if any(c.get("status") != "completed" for c in runs):
            return "pending", []
        return "green", []
    ms = str(pr.get("mergeable") or "")
    if ms in ("clean", "has_hooks"):
        return "green", []
    if ms in ("unstable", "blocked"):
        pushed = parse_time(pr.get("head_pushed_at"))
        if pushed is not None and now - pushed >= CI_RED_GRACE_SEC:
            return "red", []
        return "pending", []
    return "unknown", []


def eval_predicate(pred, facts, now, ctx=None, board=None):
    """谓词求值 -> {value: True|False|None, reason}。pred 可为字符串/dict。"""
    p = parse_predicate(pred)
    if p is None:
        return _tri(None, f"谓词不可解析或不在库内: {pred!r}")
    name, args, kw = p["name"], p["args"], p["kwargs"]
    fx = facts if isinstance(facts, Facts) else Facts(facts)
    if name == "time":
        t = parse_time(args[0]) if args else None
        if t is None:
            return _tri(None, "time 参数不可解析")
        return _tri(now >= t, "" if now >= t else "未到期")
    if name == "branch_pushed":
        if not args or ":" not in args[0]:
            return _tri(None, "branch_pushed 参数须为 repo:branch")
        repo, branch = args[0].split(":", 1)
        b = fx.branches.get((repo, branch))
        if b is None:
            return _tri(None, f"分支事实未取到: {args[0]}")
        pushed = parse_time(b.get("head_pushed_at"))
        if pushed is None:
            return _tri(None, "分支头时间未取到")
        within = _dur(kw.get("within", "45m"))
        if within is None:
            return _tri(None, "within 时长不可解析")
        return _tri(now - pushed <= within)
    if name == "human":
        # human(谁:事项)：/done human: 落痕为据（设计 §2.2）。
        # ctx=合同全称 ref 时只认同 ref 条目（无 ref 条目为调用方
        # 已按单圈定的事实面，照认）；事实面缺失 unknown。
        arg = args[0] if args else ""
        who, sep, item = str(arg).partition(":")
        if not sep or not who.strip() or not item.strip():
            return _tri(None, f"human 参数须 谁:事项: {arg!r}")
        entries, present = human_done_entries(
            facts.raw if isinstance(facts, Facts) else facts, board)
        if not present:
            return _tri(None, "human 落痕事实面未取到")
        for e in entries:
            if ctx and e.get("ref") and e["ref"] != ctx:
                continue
            if (str(e.get("who") or "") == who.strip()
                    and str(e.get("item") or "") == item.strip()):
                return _tri(True)
        return _tri(False, f"human({who.strip()}:{item.strip()}) 未落痕")
    if name == "check_green":
        # check_green(name, repo#N)（设计 §2.2 参数序）；name 含空格时
        # 合同里写 check_green(name=..., repo#N) 亦认。
        check_name = kw.get("name") or (args[0] if len(args) > 1 else "")
        ref = args[1] if len(args) > 1 else (args[0] if args else "")
        pr = fx.pr(ref)
        if pr is None:
            return _tri(None, f"PR 事实未取到: {ref}")
        return check_green_value(pr, check_name)
    if not args:
        return _tri(None, f"{name} 缺目标参数")
    if name == "issue_closed":
        issue = fx.issue(args[0])
        if issue is None:
            return _tri(None, f"工单事实未取到: {args[0]}")
        return _tri(issue.get("state") == "closed")
    pr = fx.pr(args[0])
    if pr is None:
        return _tri(None, f"PR 事实未取到: {args[0]}")
    if name == "pr_merged":
        # into 省略＝合入其 base_ref 即落地（§2.2），不硬编码 main
        if not pr.get("merged_at"):
            return _tri(False, "未合入")
        into = kw.get("into")
        if into and pr.get("base_ref") != into:
            return _tri(False, f"合入 {pr.get('base_ref')} 非 {into}")
        return _tri(True)
    if name == "verdict":
        want = args[1] if len(args) > 1 else kw.get("value", "approve")
        v, why = current_verdict(pr)
        if why:
            return _tri(None, why)
        return _tri(bool(v) and v.get("value") == want,
                    "" if v else "当前头无 verdict")
    if name == "pr_mergeable":
        state = _mergeable(pr)
        if state == "unknown":
            return _tri(None, "mergeable 计算中/未取到")
        want = args[1] if len(args) > 1 else kw.get("state", "clean")
        return _tri(state == want, f"mergeable={state}")
    return _tri(None, f"未实现谓词: {name}")


def _mergeable(pr):
    s = str(pr.get("mergeable") or "unknown").lower()
    return {"clean": "clean", "dirty": "dirty", "conflicting": "dirty",
            "blocked": "clean", "unstable": "clean"}.get(s, "unknown")


def eval_all(preds, facts, now, ctx=None, board=None):
    """一组谓词 -> (all_true, any_unknown, 明细列表)。"""
    detail = [{"pred": str(p),
               **eval_predicate(p, facts, now, ctx=ctx, board=board)}
              for p in preds or []]
    return (all(d["value"] is True for d in detail),
            any(d["value"] is None for d in detail), detail)


# ---------------------------------------------------------------- 义务派生

URGENCY = {"unblock": 0, "conflict": 1, "rework": 2, "re-review": 2,
           "close": 3, "review": 4, "work": 5, "decide": 6,
           "stale-lease": 7, "degraded": 8}
APPEAR_STREAK = 2        # 义务出现须持续 ≥2 次 derive（§2.4 防抖）
APPEAR_AGE = 300         # 或已持续 ≥5 分钟
CONFLICT_POOL_AFTER = 3600   # 作者缺席/久等转 pool 阈值（§2.4 第 4 点）
HEARTBEAT_STALE = 3600


def _ob(kind, target_type, target, created, assignee=None, pool=False,
        subtype="", excluded=(), evidence="", command="", origin="",
        suspended=False, suspend_reason=""):
    key = f"{kind}:{target_type}:{target}:{subtype}"
    return {"id": hashlib.sha256(key.encode()).hexdigest()[:12],
            "kind": kind, "subtype": subtype,
            "target": {"type": target_type, "ref": target},
            "created_at": created, "assignee": assignee, "pool": pool,
            "excluded": sorted(set(excluded)), "evidence": evidence,
            "command": command, "origin": origin,
            "suspended": suspended, "suspend_reason": suspend_reason}


def claimable_by(ob, member):
    """池义务认领资格：涉事排除（decide/degraded/审查作者不可认领）。"""
    return bool(ob.get("pool")) and member not in ob.get("excluded", [])


def _candidates(fx, board, contracts, heartbeats, now):
    obs, notes, relay = [], [], []
    rows = board or []
    covered = set()
    for r in rows:
        if r.get("state") in ("done", "archived"):
            continue
        if r.get("wo"):
            covered.add(str(r["wo"]))
        if r.get("ref"):
            covered.add(str(r["ref"]))

    # /hold 暂停的全称 ref 集（meta hold_ref，clerk 落痕）：PR/合同
    # 义务与板行义务同挂起，/ready 清除后恢复。
    held_refs = {}
    for r in rows:
        if r.get("state") in ("done", "archived"):
            continue
        m = _row_meta(r)
        if m.get("hold") and m.get("hold_ref"):
            held_refs[m["hold_ref"]] = m["hold"]

    def _hold_susp(ref):
        hold = held_refs.get(ref)
        return {"suspended": bool(hold),
                "suspend_reason": f"hold 暂停：{hold}" if hold else ""}

    # --- PR 义务：review / rework / re-review / conflict
    for (repo, num), pr in sorted(fx.prs.items(),
                                   key=lambda kv: (str(kv[0][0]), kv[0][1])):
        if pr.get("state") != "open":
            continue
        ref = f"{repo}#{num}"
        author = pr.get("author") or ""
        created = parse_time(pr.get("created_at")) or now
        mergeable = _mergeable(pr)
        conflict = mergeable == "dirty"
        if conflict:
            since = parse_time(pr.get("mergeable_since")) or now
            author_gone = _heartbeat_gone(heartbeats, author, now)
            to_pool = author_gone or now - since > CONFLICT_POOL_AFTER \
                or not author
            obs.append(_ob(
                "conflict", "pr", ref, since,
                assignee=None if to_pool else author, pool=to_pool,
                subtype="merge-conflict", excluded=[author] if to_pool else [],
                evidence=f"mergeable=dirty base={pr.get('base_ref')}",
                command="合入目标分支解冲突后推新头",
                **_hold_susp(ref)))
        # CI 红义务（check_green 全量面）：当前头红是作者义务，派生
        # rework(ci-red)；与 verdict 返工并存（两因两义务，id 带
        # subtype 不互撞）。回绿即随事实消解，不落板行不需销账。
        ci, ci_failed = ci_state(pr, now)
        if ci == "red":
            detail = ("红项：" + "、".join(ci_failed[:5])) if ci_failed \
                else f"mergeable_state={pr.get('mergeable')} 持续未全过"
            obs.append(_ob(
                "rework", "pr", ref,
                parse_time(pr.get("head_pushed_at")) or created,
                assignee=author or None, pool=not author,
                subtype="ci-red",
                evidence=f"当前头 {(pr.get('head_sha') or '')[:7]} CI 未过（{detail}）",
                command="修 CI 推新头，复查全绿",
                **_hold_susp(ref)))
        v, why = current_verdict(pr)
        if why:
            notes.append(f"{ref} verdict unknown: {why}")
        elif v and v.get("value") == "changes":
            obs.append(_ob("rework", "pr", ref,
                           parse_time(v.get("at")) or created,
                           assignee=author or None, pool=not author,
                           evidence=f"verdict changes by {v.get('by')}",
                           command="按打回意见返工推新头",
                           **_hold_susp(ref)))
        elif v and v.get("value") in ("approve", "approve-final"):
            # 合并门（§4.3.4 无保护等价口径）：approve＋CI 全绿才
            # merge-ready；CI 红已另派 ci-red 返工，本义务挂起；
            # pending/unknown 挂起等读数，不催审查者合红/未定头。
            # ci=none（旧快照无检查面）不挂起，保持既有行为。
            ci_susp = ci in ("red", "pending", "unknown")
            susp = _hold_susp(ref)
            if ci_susp and not susp["suspended"]:
                susp = {"suspended": True,
                        "suspend_reason": (
                            "CI 红，作者修绿后恢复合并" if ci == "red"
                            else "CI 未全绿（在跑/读数未到），全绿后恢复合并")}
            obs.append(_ob("review", "pr", ref,
                           parse_time(v.get("at")) or created,
                           assignee=v.get("by"), subtype="merge-ready",
                           evidence=f"verdict {v['value']} by {v.get('by')}",
                           command="一审通过且 CI 全绿，审查者合入目标分支",
                           **susp))
        else:
            stale = [x for x in pr.get("verdicts") or []
                     if x.get("value") == "changes"]
            kind = "re-review" if stale else "review"
            at = created
            if stale:
                at = parse_time(pr.get("head_pushed_at")) or created
            obs.append(_ob(kind, "pr", ref, at, pool=True,
                           excluded=[author] if author else [],
                           evidence="open PR 待审" if kind == "review"
                           else "打回后新头待复审",
                           command="认领后先留接审、审当前头",
                           suspended=conflict or ref in held_refs,
                           suspend_reason=(
                               f"hold 暂停：{held_refs[ref]}"
                               if ref in held_refs else
                               f"与目标分支 {pr.get('base_ref')} "
                               "冲突，解冲突后恢复审查建议"
                               if conflict else "")))

    # --- 工单合同义务：work / close / decide / degraded(unknown 谓词)
    for c in contracts or []:
        ref = f"{c.get('repo')}#{c.get('number')}"
        issue = fx.issue(ref)
        if issue is None:
            notes.append(f"{ref} 合同在册但工单事实未取到")
            continue
        if issue.get("state") == "closed":
            continue                      # 已关：义务随事实消解（陈旧回收）
        created = parse_time(issue.get("created_at")) or now
        origin = c.get("origin") or ""
        close_ok, close_unknown, close_detail = eval_all(
            c.get("close_when"), fx, now, ctx=ref, board=rows)
        if c.get("close_when") and close_ok:
            obs.append(_ob("close", "issue", ref, created, pool=True,
                           evidence="close_when 全真: " + "; ".join(
                               d["pred"] for d in close_detail),
                           command="证据齐关单", origin=origin,
                           **_hold_susp(ref)))
            continue
        needs_ok, needs_unknown, needs_detail = eval_all(
            c.get("needs"), fx, now, ctx=ref, board=rows)
        if needs_unknown or (c.get("close_when") and close_unknown):
            bad = [d for d in needs_detail + close_detail
                   if d["value"] is None]
            obs.append(_ob("degraded", "issue", ref, created, pool=True,
                           subtype="predicate-unknown",
                           excluded=[c.get("author")] if c.get("author")
                           else [],
                           evidence="; ".join(f"{d['pred']}: {d['reason']}"
                                              for d in bad),
                           command="补齐事实后重新求值", origin=origin,
                           **_hold_susp(ref)))
        elif needs_ok and ref not in covered \
                and str(c.get("number")) not in covered:
            obs.append(_ob("work", "issue", ref, created, pool=True,
                           evidence="needs 全真且无板行覆盖",
                           command="认领开工，先读 origin 出处",
                           origin=origin, **_hold_susp(ref)))
        decide = c.get("decide")
        if decide:
            decider = c.get("decider") or "pool"
            if decider in ("bai0", "user"):
                relay.append({"ref": ref, "decider": decider,
                              "question": decide.get("question", ""),
                              "due": decide.get("due")})
            else:
                obs.append(_ob(
                    "decide", "issue", ref, created, pool=True,
                    excluded=list(c.get("involved") or [])
                    + ([c["author"]] if c.get("author") else []),
                    evidence=decide.get("question", ""),
                    command="认领即唯一裁决者（CAS/gen 防双裁）",
                    origin=origin, **_hold_susp(ref)))

    # --- 板行义务：work(ready/claimed) / stale-lease / unblock
    # /hold 暂停行（meta hold 非空）义务标 suspended：呈现面可见
    # 挂起原因，但不进池建议/收件箱催办（/ready 清除后恢复）。
    by_id = {r.get("id"): r for r in rows}
    for r in rows:
        state = r.get("state")
        if state in ("done", "archived"):
            continue
        created = float(r.get("updated") or now)
        hold = _row_meta(r).get("hold") or ""
        susp = {"suspended": bool(hold),
                "suspend_reason": f"hold 暂停：{hold}" if hold else ""}
        if state in ("ready", "open") and r.get("owner") in ("pool", "", None):
            obs.append(_ob("work", "board", str(r.get("id")), created,
                           pool=True, evidence=r.get("title", ""),
                           command="池内认领", **susp))
        elif state in ("doing", "claimed") and r.get("owner") \
                and r.get("owner") != "pool":
            lease = float(r.get("lease_until") or 0)
            if lease and lease < now and not _branch_fresh(fx, r, now):
                obs.append(_ob("stale-lease", "board", str(r.get("id")),
                               lease, pool=True,
                               excluded=[r["owner"]],
                               evidence=f"租约过期 owner={r['owner']} "
                                        "且分支无新推送",
                               command="送回池供认领，原行留痕", **susp))
            else:
                obs.append(_ob("work", "board", str(r.get("id")), created,
                               assignee=r["owner"],
                               evidence=r.get("title", ""),
                               command="在办行续做", **susp))
        for blocker_id in r.get("blocked_by") or []:
            b = by_id.get(blocker_id)
            if b and b.get("state") not in ("done", "archived") \
                    and b.get("owner") not in ("pool", "", None):
                bhold = _row_meta(b).get("hold") or ""
                obs.append(_ob("unblock", "board", str(blocker_id), created,
                               assignee=b["owner"], subtype=f"for-{r.get('id')}",
                               evidence=f"板行 {r.get('id')} 被此行阻塞",
                               command="先解阻塞行",
                               suspended=bool(bhold),
                               suspend_reason=(f"hold 暂停：{bhold}"
                                               if bhold else "")))

    # --- degraded：心跳过期/能力降级，进池且涉事排除（§4.1）
    for member, hb in sorted((heartbeats or {}).items()):
        at = parse_time((hb or {}).get("at"))
        if (hb or {}).get("degraded") or \
                (at is not None and now - at > HEARTBEAT_STALE):
            obs.append(_ob("degraded", "member", member,
                           at or now, pool=True, subtype="heartbeat",
                           excluded=[member],
                           evidence=(hb or {}).get("reason")
                           or "心跳过期/能力降级",
                           command="池内认领处置（涉事成员除外）"))
    # 同 id 去重（unblock 多等待者保留最早）
    dedup = {}
    for ob in obs:
        old = dedup.get(ob["id"])
        if old is None or ob["created_at"] < old["created_at"]:
            dedup[ob["id"]] = ob
    return list(dedup.values()), notes, relay


def _heartbeat_gone(heartbeats, member, now):
    if not member or not heartbeats or member not in heartbeats:
        return False
    at = parse_time((heartbeats[member] or {}).get("at"))
    return at is not None and now - at > HEARTBEAT_STALE


def _branch_fresh(fx, row, now):
    branch = row.get("branch")
    if not branch:
        return False
    for (repo, name), b in fx.branches.items():
        if name == branch:
            pushed = parse_time(b.get("head_pushed_at"))
            return pushed is not None and now - pushed <= 2700
    return False


def derive(facts, board, contracts, heartbeats, now, prev=None):
    """纯函数核心：-> {obligations, inbox, pool, suspended, relay,
    actions, metrics, notes, state}。state 回传下一轮作 prev（防抖）；
    actions 为 A 级提议（close/stale 须稳定 ≥2 次，§5），执行归 IO 层。"""
    fx = Facts(facts)
    candidates, notes, relay = _candidates(fx, board, contracts,
                                           heartbeats, now)
    prev = prev or {}
    state, present = {}, []
    cand_ids = set()
    for ob in candidates:
        cand_ids.add(ob["id"])
        streak = (prev.get(ob["id"]) or {}).get("streak", 0) + 1
        shown = streak >= APPEAR_STREAK or now - ob["created_at"] >= APPEAR_AGE
        state[ob["id"]] = {"streak": streak, "absent": 0,
                            "obligation": ob, "shown": shown}
        if shown:
            present.append({**ob, "streak": streak, "dissolving": False})
    # 消解防抖：已呈现义务消失后多留一轮标 dissolving，次轮回收
    # （陈旧义务两轮 derive 内消失，§9 行为回归）；未呈现过的直接丢弃。
    for oid, old in prev.items():
        if oid in cand_ids or not old.get("shown"):
            continue
        absent = old.get("absent", 0) + 1
        if absent >= 2:
            continue
        ob = {**old["obligation"], "streak": old.get("streak", 0),
              "dissolving": True, "suspended": False, "suspend_reason": ""}
        state[oid] = {**old, "absent": absent}
        present.append(ob)

    pool = sorted((o for o in present if o["pool"] and not o["suspended"]),
                  key=lambda o: (0 if o["target"]["type"] == "pr" else 1,
                                 o["created_at"], o["id"]))
    inbox = {}
    for ob in present:
        if ob["assignee"] and not ob["suspended"]:
            inbox.setdefault(ob["assignee"], []).append(ob)
    for lst in inbox.values():
        lst.sort(key=lambda o: (URGENCY.get(o["kind"], 9),
                                o["created_at"], o["id"]))
    actions = []
    for ob in present:
        if (ob["dissolving"] or ob["suspended"]
                or ob["streak"] < APPEAR_STREAK):
            continue
        if ob["kind"] == "close":
            actions.append({"kind": "close-issue", "ref": ob["target"]["ref"],
                            "evidence": ob["evidence"]})
        elif ob["kind"] == "stale-lease":
            actions.append({"kind": "return-to-pool",
                            "row": ob["target"]["ref"],
                            "evidence": ob["evidence"]})
    for c in contracts or []:
        decide = c.get("decide") or {}
        due = parse_time(decide.get("due"))
        issue = fx.issue(f"{c.get('repo')}#{c.get('number')}")
        if decide.get("default") and due is not None and now >= due \
                and (c.get("decider") or "pool") == "pool" \
                and issue is not None and issue.get("state") != "closed":
            actions.append({"kind": "decide-default",
                            "ref": f"{c.get('repo')}#{c.get('number')}",
                            "default": decide["default"]})
    metrics = {"obligations": len(present), "pool": len(pool),
               "inbox": {m: len(v) for m, v in sorted(inbox.items())},
               "suspended": sum(1 for o in present if o["suspended"]),
               "by_kind": {k: sum(1 for o in present if o["kind"] == k)
                           for k in sorted({o["kind"] for o in present})}}
    return {"obligations": present, "inbox": inbox, "pool": pool,
            "suspended": [o for o in present if o["suspended"]],
            "relay": relay, "actions": actions, "metrics": metrics,
            "notes": notes, "state": state}
