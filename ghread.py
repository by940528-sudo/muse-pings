#!/usr/bin/env python3
"""ghread — 查询面的 GitHub 只读唯一入口。

为什么存在：GitHub 状态读取过去散在三处——team 的 fetch_ref_status、
clerk 的 xrepos 跨仓快照、verdict 文本解析。查询命令若
各拼一份 REST，口径必然漂移。本模块收敛为一处：单实体状态、评论
/verdict 判读、跨仓快照，全部经注入的 api 调用（签名同
team_transport.call_api：(method, repo_full, path) -> (status, data)），
实现一律复用既有件（fetch_ref_status 的读法、xrepos.XRepoSource、
facts.parse_verdict、ghsource.linked_issue_numbers），不复制逻辑。
clerk 侧改读本模块不在本期（设计稿未决点 4，已裁另开单）。
分工（by940528-sudo/muse-ops#590）：本模块是查询面判据的只读
事实层（verdict/评审事实/跨仓快照，供 team/clerk 程序内调用）；
成员日常一行命令正路在 connector_gh（gh.py issue/pr/comments/
comment/push），不在本模块另开 CLI，避免两套读法。
"""
import importlib.machinery
import importlib.util
import os

import facts

_DIR = os.path.dirname(os.path.abspath(__file__))
_CACHE = {}


def _load(mod_name, relpath):
    if mod_name in _CACHE:
        return _CACHE[mod_name]
    loader = importlib.machinery.SourceFileLoader(
        mod_name, os.path.join(_DIR, relpath))
    spec = importlib.util.spec_from_loader(mod_name, loader)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _CACHE[mod_name] = mod
    return mod


def _ghsource():
    return _load("ghsource_mod_ghread", os.path.join("clerk", "ghsource.py"))


def ref_target(ref):
    """ref -> (repo_full, number)；认不出返回 None（facts.parse_ref
    唯一口径，与 team.ref_target 同）。"""
    pr = facts.parse_ref(ref)
    if pr is None:
        return None
    return "by940528-sudo/" + facts.REPO_FULL[pr[0]], pr[1]


def _http_error(status, data, what):
    msg = ""
    if isinstance(data, dict):
        msg = str(data.get("message") or "")
    return f"{what} HTTP {status}" + (f": {msg}" if msg else "")


def ref_status_detail(api, ref):
    """ref_status + 失败原因（ops#666）：返回 (status|None, error)。
    成功 error 为空串；失败 error 为可披露原文（HTTP 状态/异常
    类型与原文/ref 认不出），调用方截断脱敏后进 disclosures，
    不再只剩 gh_unknown 计数无法事后定位。"""
    tgt = ref_target(ref)
    if tgt is None:
        return None, f"ref 认不出：{ref}"
    repo, num = tgt
    try:
        status, data = api("GET", repo, f"issues/{num}")
    except Exception as e:
        return None, f"issues/{num} {type(e).__name__}: {e}"
    if status != 200 or not isinstance(data, dict):
        return None, _http_error(status, data, f"issues/{num}")
    body = data.get("body") or ""
    first = next((l.strip() for l in body.splitlines() if l.strip()), "")
    out = {"state": data.get("state"), "title": data.get("title") or "",
           "first_line": first[:120],
           "head": "", "merged": False, "is_pr": "pull_request" in data,
           "closed_at": data.get("closed_at") or ""}
    if "pull_request" in data:
        try:
            ps, pdata = api("GET", repo, f"pulls/{num}")
        except Exception as e:
            return None, f"pulls/{num} {type(e).__name__}: {e}"
        if ps != 200 or not isinstance(pdata, dict):
            return None, _http_error(ps, pdata, f"pulls/{num}")
        out["head"] = ((pdata.get("head") or {}).get("sha") or "")[:8]
        out["merged"] = bool(pdata.get("merged"))
        out["state"] = pdata.get("state")
    return out, ""


def ref_status(api, ref):
    """单实体状态：{state, title, first_line, head, merged, is_pr,
    closed_at}；读不到返回 None（调用方标 unknown，不许渲染成
    无问题）。PR 第二请求失败同样 None，不拼半成品（板行 3832
    首审必改 3）。实现单点 ref_status_detail，本函数只丢 error；
    需要失败原文的调用方（stuck/find 披露）直调 detail 版。"""
    return ref_status_detail(api, ref)[0]

def entity_comments(api, ref):
    """实体评论正文列表（issues comments 端点，PR 评论同路）；
    读不到返回 None。"""
    tgt = ref_target(ref)
    if tgt is None:
        return None
    repo, num = tgt
    try:
        status, data = api("GET", repo, f"issues/{num}/comments?per_page=100")
    except Exception:
        return None
    if status != 200 or not isinstance(data, list):
        return None
    return [c.get("body") or "" for c in data if isinstance(c, dict)]


# verdict/返工标记文本解析单点 facts（ops#612 R4 下沉）：
# 查询面直引同一实现，不再经文员命令入口上行加载。
parse_verdict = facts.parse_verdict


parse_rework_done = facts.parse_rework_done


parse_suspended_review = facts.parse_suspended_review


def comment_facts(comments):
    """PR 评论批 -> (verdicts, rework_done, suspended_reviews,
    degraded 后缀列表)：三面信号同批判读、零新增 REST（返工
    ops#600、挂起续审板行 4767），worldio 补取唯一入口。
    身份顺序同 verdict（muse-ops#500 裁定四）：首署名 ->
    Agent 行 -> 板行候选（assemble 读板后同判据反查，此处
    带全部 board_candidates，引用行不预筛、板行 4725）->
    未知空值，禁回退共享 login；作者/时序/绑头核在 derive。"""
    verdicts, rework_done, suspended_reviews, degraded = [], [], [], []
    for c in comments or []:
        body = c.get("body") or ""
        at = c.get("created_at") or ""
        by = facts.author_prefix(body) or facts.agent_line(body) or ""
        cands = [[rid, sig] for rid, sig in
                 facts.identity_candidates(body)] if not by else []
        extra = {"board_candidates": cands} if cands else {}
        if parse_rework_done(body):
            rework_done.append({"by": by, "at": at, **extra})
        susp = parse_suspended_review(body)
        if susp:
            suspended_reviews.append(
                {"by": by, "head_sha": susp["head_sha"],
                 "at": at, **extra})
        v = parse_verdict(body)
        if v:
            if not by and not extra:
                degraded.append(
                    "verdict 身份未知 degraded：署名/Agent 行/"
                    "板行号均认不出，不计数不排除，请补署名")
            verdicts.append({"value": v["action"],
                             "head_sha": v.get("sha") or "",
                             "at": at, "by": by, **extra})
    return verdicts, rework_done, suspended_reviews, degraded


def verdicts_in_comments(bodies):
    """评论正文列表 -> /verdict 判读列表（facts.parse_verdict 唯一
    实现，查询层只转调——与文员同口径，设计稿第 3 步验收判据）。"""
    parse = facts.parse_verdict
    out = []
    for b in bodies or ():
        v = parse(b)
        if v:
            out.append(v)
    return out


def entity_verdicts(api, ref):
    """实体上的全部 /verdict 判读；评论读不到返回 None。"""
    bodies = entity_comments(api, ref)
    if bodies is None:
        return None
    return verdicts_in_comments(bodies)


def pr_review_facts(api, ref, board_rows=None):
    """claim 落行前现查的 PR 评审事实（by940528-sudo/muse-ops#500
    裁定三）：pulls 详情 + 评论 verdict 链，形状与 worldio PR
    事实同构（state/merged_at/head_sha/head_pushed_at/author/
    verdicts/url），供 derive.review_obligation_dissolved 同判据
    复核。身份识别同 facts 口径（首署名 -> Agent 行 -> 板行号
    反查 owner -> 未知，禁回退 login）；board_rows 须为
    facts.identity_rows(活板, 归档行) 并集（板行 4682：
    verdict/返工回执/推头者同口径，审查行归档后仍反查得到）。
    任一步读不到返回 None
    （调用方拒绝新建认领行并明示稍后重试，不凭缺失放行）。
    REST 成本：pulls 1 + 评论分页（通常 1）+ 头提交 1（推头者
    适格判读恒需，板行 3462），调用方 60 秒同 ref 缓存复用。
    ref 非 PR（pulls 404）返回 {"not_pr": True} 与读失败 None
    区分：非 PR 无推头者、不硬拒认领。"""
    tgt = ref_target(ref)
    if tgt is None:
        return None
    repo, num = tgt
    try:
        status, d = api("GET", repo, f"pulls/{num}")
    except Exception:
        return None
    if status == 404:
        return {"not_pr": True, "state": "", "verdicts": [],
                "rework_done": [], "suspended_reviews": [],
                "author": "", "head_pusher": "", "url": ""}
    if status != 200 or not isinstance(d, dict):
        return None
    head_sha = ((d.get("head") or {}).get("sha") or "")
    if not head_sha:
        return None
    comments, page = [], 1
    while True:
        try:
            status, data = api( "GET", repo,
                f"issues/{num}/comments?per_page=100&page={page}")
        except Exception:
            return None
        if status != 200 or not isinstance(data, list):
            return None
        comments += data
        if len(data) < 100:
            break
        page += 1
        if page > 10:
            return None
    verdicts, rework_done, suspended_reviews = [], [], []
    for c in comments:
        if not isinstance(c, dict):
            continue
        v = parse_verdict(c.get("body") or "")
        if v:
            verdicts.append({
                "value": v["action"], "head_sha": v.get("sha") or "",
                "at": c.get("created_at") or "",
                "by": facts.resolve_identity(c.get("body") or "",
                                               board_rows, pr_ref=ref),
                "url": c.get("html_url") or ""})
        # 返工完成（ops#600）/挂起续审（板行 4767）信号：与 verdict 同批评论判读、零新增 REST，形状与 worldio 同构，
        # claim 现查与 derive 呈现同判据（rework_done_signal 核作者/时序）。
        susp = parse_suspended_review(c.get("body") or "")
        if susp:
            suspended_reviews.append({
                "by": facts.resolve_identity(c.get("body") or "",
                                               board_rows, pr_ref=ref),
                "head_sha": susp["head_sha"], "at": c.get("created_at") or "",
                "url": c.get("html_url") or ""})
        if parse_rework_done(c.get("body") or ""):
            rework_done.append({
                "by": facts.resolve_identity(c.get("body") or "",
                                               board_rows, pr_ref=ref),
                "at": c.get("created_at") or "",
                "url": c.get("html_url") or ""})
    # 头提交恒读（板行 3462）：推头者身份（提交信息署名， facts 同口径）进复核适格判读，解冲突推头者与作者 不同人时 claim 现查硬拦，不靠快照/标题。读不到返回
    # None（调用方拒绝认领稍后重试，不凭缺失放行）。
    try:
        status, cd = api("GET", repo, f"commits/{head_sha}")
    except Exception:
        return None
    if status != 200 or not isinstance(cd, dict):
        return None
    commit = cd.get("commit") or {}
    head_pushed_at = ((commit.get("committer") or {}).get("date")
                      or (commit.get("author") or {}).get("date")
                      or "")
    if not head_pushed_at:
        return None
    head_pusher = facts.resolve_identity(
        commit.get("message") or "", board_rows, pr_ref=ref)
    # 改动文件清单（板行 3555 大件判据）：取不到记 None 交 verdict_chain 判 unknown 拒绝合入，不拖垮 claim 现查。
    changed_files, page = [], 1
    while True:
        try:
            status, data = api( "GET", repo,
                f"pulls/{num}/files?per_page=100&page={page}")
        except Exception:
            changed_files = None
            break
        if status != 200 or not isinstance(data, list):
            changed_files = None
            break
        changed_files += [f.get("filename") or "" for f in data
                          if isinstance(f, dict)]
        if len(data) < 100:
            break
        page += 1
        if page > 30:
            changed_files = None
            break
    short = facts.normalize_ref(ref)
    # 机读行事实（板行 4083）：正文缺有效机读行时 verdict 链 无法派生，team merge 正门据此硬拦并提示补行+/verdict。
    # 解析复用 facts.parse_machine_line 唯一实现，成员集合由 板行现算（形状准入兜底，valid_owner 口径）。
    ml = facts.parse_machine_line( d.get("body") or "",
        facts.derive_members(board_rows or ()))
    return {"repo": repo, "number": num,
            "machine_line_valid": bool(ml.get("valid")),
            "machine_line_author": ml.get("author") or "",
            "machine_line_reviewer": ml.get("reviewer") or "",
            "state": d.get("state") or "",
            "merged_at": d.get("merged_at") or "",
            # 就绪判据事实（by940528-sudo/muse-ops#596）：原始 mergeable_state 不折叠（blocked/unstable 与冲突
            # dirty 是不同卡点，derive._mergeable 的冲突口径 折叠不适用于就绪呈现）。
            "mergeable_state": d.get("mergeable_state") or "",
            "mergeable": d.get("mergeable"),
            "draft": bool(d.get("draft")),
            "base_ref": (d.get("base") or {}).get("ref") or "",
            "head_branch": (d.get("head") or {}).get("ref") or "",
            "head_repo": (((d.get("head") or {}).get("repo")
                           or {}).get("full_name") or ""),
            "head_sha": head_sha, "head_pushed_at": head_pushed_at,
            "author": facts.author_identity(d.get("title") or "",
                                              d.get("body") or ""),
            "title": d.get("title") or "",
            "body": d.get("body") or "",
            "changed_files": changed_files,
            "url": d.get("html_url") or "",
            "ref": short, "verdicts": verdicts,
            "rework_done": rework_done,
            "suspended_reviews": suspended_reviews,
            "head_pusher": head_pusher}


def pr_readiness_facts(api, ref, board_rows=None):
    """PR 就绪判据事实（by940528-sudo/muse-ops#596）：评审事实
    （pr_review_facts）＋当前头 check-runs。checks 读不到记
    checks=None＋checks_error 原因（403 无 Checks 权限等），
    判据层据此明示未核实不假绿；不因 checks 失败整份作废，
    冲突/verdict 卡点照常呈现。checks 条目形状与 worldio
    _fetch_checks 同构（name/status/conclusion/head_sha/id/
    at/source/url），同名多跑判先后归判据层。"""
    facts = pr_review_facts(api, ref, board_rows=board_rows)
    if not facts or facts.get("not_pr"):
        return facts
    if facts.get("mergeable") is None and str(
            facts.get("mergeable_state") or "").lower() in (
            "", "unknown"):
        # GitHub mergeable 异步计算：首读常为 null/unknown，
        # 短等后重读 pulls 一次（实测 pings#226/#228/#229 首读
        # 皆 unknown）；仍未算完交判据层明示未核实，不假绿。
        import time as _time
        _time.sleep(2)
        try:
            status, d = api("GET", facts["repo"],
                            f"pulls/{facts['number']}")
        except Exception:
            status, d = None, None
        if status == 200 and isinstance(d, dict):
            facts["mergeable_state"] = d.get("mergeable_state") or ""
            facts["mergeable"] = d.get("mergeable")
            facts["draft"] = bool(d.get("draft"))
    repo, sha = facts["repo"], facts["head_sha"]
    runs, page = [], 1
    while True:
        try:
            status, data = api(
                "GET", repo,
                f"commits/{sha}/check-runs?per_page=100&page={page}")
        except Exception as e:
            facts["checks"] = None
            facts["checks_error"] = f"{type(e).__name__}: {e}"
            return facts
        if status != 200 or not isinstance(data, dict):
            facts["checks"] = None
            facts["checks_error"] = f"HTTP {status}"
            return facts
        batch = data.get("check_runs") or []
        runs += batch
        total = data.get("total_count")
        if len(batch) < 100 or (isinstance(total, int)
                                and len(runs) >= total):
            break
        page += 1
        if page > 10:
            facts["checks"] = None
            facts["checks_error"] = "check-runs 分页超限"
            return facts
    facts["checks"] = [{
        "name": c.get("name") or "", "status": c.get("status") or "",
        "conclusion": c.get("conclusion") or "", "head_sha": sha,
        "id": c.get("id") if isinstance(c.get("id"), int) else 0,
        "at": c.get("completed_at") or c.get("started_at") or "",
        "source": "check-runs", "url": c.get("html_url") or "",
    } for c in runs if isinstance(c, dict)]
    facts["checks_error"] = ""
    return facts


def linked_issue_numbers(body):
    """PR 正文关联单号（ghsource 唯一实现，只转调）。"""
    return _ghsource().linked_issue_numbers(body)


# ---------- 带时刻事实的时刻解析（branch_pushed_at 用） ----------

from datetime import datetime as _datetime, timezone as _timezone


def _iso_epoch(s):
    """GitHub ISO8601（...Z）-> epoch；坏值返回 None。"""
    if not s:
        return None
    try:
        return int(_datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=_timezone.utc).timestamp())
    except (ValueError, TypeError):
        return None


def xrepo_snapshot(api, now=None):
    """全仓跨仓快照（xrepos.XRepoSource 唯一实现，只转调；形状与
    文员对账快照完全一致：{仓名: {open_prs, merged_prs,
    issue_bodies, issue_states, error?, degraded[]}}）。"""
    xrepos = _load("xrepos_mod_ghread", os.path.join("clerk", "xrepos.py"))
    return xrepos.XRepoSource(api).build_snapshot(now=now)


def xrepo_open_snapshot(api, deadline=None, progress=None):
    """open 列表轻快照（xrepos.XRepoSource.build_open_snapshot
    唯一实现，只转调；by940528-sudo/muse-ops#379 板行 3832）。
    供只消费 open 面的查询面用，deadline/progress 语义同实现。"""
    xrepos = _load("xrepos_mod_ghread", os.path.join("clerk", "xrepos.py"))
    return xrepos.XRepoSource(api).build_open_snapshot(
        deadline=deadline, progress=progress)


def branch_pushed_at(api, branch, ref=""):
    """分支头推送时刻 -> (epoch|None, known)。按 ref 仓 ->
    muse-pings -> muse-ops 顺序查（行 branch 列不带仓名），同名
    跨仓取最新推送（保守续期）；全仓 404＝确知无此分支
    (None, True)，任一仓读失败且无命中＝unknown (None, False)，
    调用方据此不误判 stale（by940528-sudo/muse-ops#309）。"""
    from urllib.parse import quote
    repos = []
    tgt = ref_target(ref) if ref else None
    if tgt:
        repos.append(tgt[0])
    for name in ("muse-pings", "muse-ops"):
        full = "by940528-sudo/" + name
        if full not in repos:
            repos.append(full)
    hits, saw_error = [], False
    for repo in repos:
        try:
            status, data = api(
                "GET", repo, "branches/" + quote(branch, safe=""))
        except Exception:
            saw_error = True
            continue
        if status == 200 and isinstance(data, dict):
            commit = (data.get("commit") or {}).get("commit") or {}
            ts = (_iso_epoch((commit.get("committer") or {}).get("date"))
                  or _iso_epoch((commit.get("author") or {}).get("date")))
            if ts is not None:
                hits.append(ts)
            else:
                saw_error = True
        elif status == 404:
            continue
        else:
            saw_error = True
    if hits:
        return max(hits), True
    return None, not saw_error
