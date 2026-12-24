#!/usr/bin/env python3
"""gh.entity — 单实体 GitHub 读模型（by940528-sudo/muse-ops#649）。

ref_status/entity_comments/entity_verdicts/pr_review_facts/
pr_readiness_facts/branch_pushed_at：全部经注入 api
(method, repo_full, path) -> (status, data) 读取，判读复用
facts 单点。读不到返回 None（unknown），不冒充空/无问题；
非 PR 与读失败以 {"not_pr": True} 与 None 区分（三值）。
"""
from datetime import datetime as _datetime, timezone as _timezone
from urllib.parse import quote

import schema


def ref_target(ref):
    """ref -> (repo_full, number)；认不出返回 None（schema.parse_ref
    唯一口径，与 team.ref_target 同）。"""
    pr = schema.parse_ref(ref)
    if pr is None:
        return None
    return schema.repo_full_target(pr[0]), pr[1]


def _clip(text, limit=240):
    """可披露原因截断：单行化＋限长，原文关键字段在前段。"""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit] + "…"


def _http_error(status, data, what):
    msg = ""
    if isinstance(data, dict):
        msg = str(data.get("message") or "")
    return _clip(f"{what} HTTP {status}" + (f": {msg}" if msg else ""))


def _exc_error(what, e):
    return _clip(f"{what} {type(e).__name__}: {e}")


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
        return None, _exc_error(f"issues/{num}", e)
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
            return None, _exc_error(f"pulls/{num}", e)
        if ps != 200 or not isinstance(pdata, dict):
            return None, _http_error(ps, pdata, f"pulls/{num}")
        out["head"] = ((pdata.get("head") or {}).get("sha") or "")[:8]
        out["merged"] = bool(pdata.get("merged"))
        out["state"] = pdata.get("state")
        # issues 面 closed_at 缺失时以 pulls 面关闭/合入时刻
        # 补齐：证据锚判读不因单面缺字段失效。
        out["closed_at"] = (out["closed_at"]
                            or pdata.get("closed_at")
                            or pdata.get("merged_at") or "")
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
parse_verdict = schema.parse_verdict


parse_rework_done = schema.parse_rework_done


parse_suspended_review = schema.parse_suspended_review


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
        by = schema.author_prefix(body) or schema.agent_line(body) or ""
        cands = [[rid, sig] for rid, sig in
                 schema.identity_candidates(body)] if not by else []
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
    """评论正文列表 -> /verdict 判读列表（schema.parse_verdict 唯一
    实现，查询层只转调——与文员同口径，设计稿第 3 步验收判据）。"""
    parse = schema.parse_verdict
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




def _pr_comment_signals(api, repo, num, ref, board_rows):
    """评论分页＋verdict/返工/挂起信号判读（同批零新增
    REST）；读不到返回 (None, None, None, error)。"""
    comments, page = [], 1
    while True:
        try:
            status, data = api( "GET", repo,
                f"issues/{num}/comments?per_page=100&page={page}")
        except Exception as e:
            return None, None, None, _exc_error(
                f"issues/{num}/comments page={page}", e)
        if status != 200 or not isinstance(data, list):
            return None, None, None, _http_error(
                status, data, f"issues/{num}/comments page={page}")
        comments += data
        if len(data) < 100:
            break
        page += 1
        if page > 10:
            return None, None, None, f"issues/{num}/comments 分页超限（>10 页）"
    verdicts, rework_done, suspended_reviews = [], [], []
    for c in comments:
        if not isinstance(c, dict):
            continue
        v = parse_verdict(c.get("body") or "")
        if v:
            verdicts.append({
                "value": v["action"], "head_sha": v.get("sha") or "",
                "at": c.get("created_at") or "",
                "by": schema.resolve_identity(c.get("body") or "",
                                               board_rows, pr_ref=ref),
                "url": c.get("html_url") or ""})
        # 返工完成（ops#600）/挂起续审（板行 4767）信号：与 verdict 同批评论判读、零新增 REST，形状与 worldio 同构，
        # claim 现查与 derive 呈现同判据（rework_done_signal 核作者/时序）。
        susp = parse_suspended_review(c.get("body") or "")
        if susp:
            suspended_reviews.append({
                "by": schema.resolve_identity(c.get("body") or "",
                                               board_rows, pr_ref=ref),
                "head_sha": susp["head_sha"], "at": c.get("created_at") or "",
                "url": c.get("html_url") or ""})
        if parse_rework_done(c.get("body") or ""):
            rework_done.append({
                "by": schema.resolve_identity(c.get("body") or "",
                                               board_rows, pr_ref=ref),
                "at": c.get("created_at") or "",
                "url": c.get("html_url") or ""})
    return verdicts, rework_done, suspended_reviews, ""


def pr_review_facts_detail(api, ref, board_rows=None):
    """claim 落行前现查的 PR 评审事实（by940528-sudo/muse-ops#500
    裁定三）：pulls 详情 + 评论 verdict 链，形状与 worldio PR
    事实同构（state/merged_at/head_sha/head_pushed_at/author/
    verdicts/url），供 derive.review_obligation_dissolved 同判据
    复核。身份识别同 facts 口径（首署名 -> Agent 行 -> 板行号
    反查 owner -> 未知，禁回退 login）；board_rows 须为
    schema.identity_rows(活板, 归档行) 并集（
    verdict/返工回执/推头者同口径，审查行归档后仍反查得到）。
    任一步读不到返回 (None, error)（error 带底层
    原因——异常类型/原文截断、HTTP 状态与 message、缺失字段，
    调用方拒绝文案原样带出，fail-closed 口径不变：仍拒绝、
    不落行、不凭缺失放行；成功 error 为空串）。
    REST 成本：pulls 1 + 评论分页（通常 1）+ 头提交 1（推头者
    适格判读恒需，板行 3462），调用方 60 秒同 ref 缓存复用。
    ref 非 PR（pulls 404）返回 ({"not_pr": True}, "") 与读
    失败区分：非 PR 无推头者、不硬拒认领。例外：404 message
    明示实体不在 world facts（localfacts 缺实体标记，含
    generated_at）时不是「已证非 PR」而是事实缺失，返回
    (None, error) 让 claim fail-closed 并带原因（验收：PR 不在 facts 与真非 PR 可区分）。"""
    tgt = ref_target(ref)
    if tgt is None:
        return None, f"ref 认不出：{ref}"
    repo, num = tgt
    try:
        status, d = api("GET", repo, f"pulls/{num}")
    except Exception as e:
        return None, _exc_error(f"pulls/{num}", e)
    if status == 404:
        msg = str(d.get("message") or "") if isinstance(d, dict) else ""
        if "不在 world facts" in msg:
            return None, _http_error(status, d, f"pulls/{num}")
        return {"not_pr": True, "state": "", "verdicts": [],
                "rework_done": [], "suspended_reviews": [],
                "author": "", "head_pusher": "", "url": ""}, ""
    if status != 200 or not isinstance(d, dict):
        return None, _http_error(status, d, f"pulls/{num}")
    head_sha = ((d.get("head") or {}).get("sha") or "")
    if not head_sha:
        return None, f"pulls/{num} 响应缺 head.sha（{repo}#{num}）"
    verdicts, rework_done, suspended_reviews, _err = \
        _pr_comment_signals(api, repo, num, ref, board_rows)
    if _err:
        return None, _err
    # 头提交恒读：推头者身份（提交信息署名， facts 同口径）进复核适格判读，解冲突推头者与作者 不同人时 claim 现查硬拦，不靠快照/标题。读不到返回
    # None（调用方拒绝认领稍后重试，不凭缺失放行）。
    try:
        status, cd = api("GET", repo, f"commits/{head_sha}")
    except Exception as e:
        return None, _exc_error(f"commits/{head_sha[:8]}", e)
    if status != 200 or not isinstance(cd, dict):
        return None, _http_error(status, cd, f"commits/{head_sha[:8]}")
    commit = cd.get("commit") or {}
    head_pushed_at = ((commit.get("committer") or {}).get("date")
                      or (commit.get("author") or {}).get("date")
                      or "")
    if not head_pushed_at:
        return None, (f"commits/{head_sha[:8]} 响应缺提交时刻"
                      f"（{repo}#{num} head_pushed_at 空）")
    head_pusher = schema.resolve_identity(
        commit.get("message") or "", board_rows, pr_ref=ref)
    changed_files = _pr_changed_files(api, repo, num)
    short = schema.normalize_ref(ref)
    # 机读行事实（板行 4083）：正文缺有效机读行时 verdict 链 无法派生，team merge 正门据此硬拦并提示补行+/verdict。
    # 解析复用 schema.parse_machine_line 唯一实现，成员集合由 板行现算（形状准入兜底，valid_owner 口径）。
    ml = schema.parse_machine_line( d.get("body") or "",
        schema.derive_members(board_rows or ()))
    return {"repo": repo, "number": num,
            "machine_line_valid": bool(ml.get("valid")),
            "machine_line_author": ml.get("author") or "",
            "machine_line_reviewer": ml.get("reviewer") or "",
            "state": d.get("state") or "",
            "merged_at": d.get("merged_at") or "",
            "merge_commit_sha": d.get("merge_commit_sha") or "",
            # 就绪判据事实（by940528-sudo/muse-ops#596）：原始 mergeable_state 不折叠（blocked/unstable 与冲突
            # dirty 是不同卡点，derive._mergeable 的冲突口径 折叠不适用于就绪呈现）。
            "mergeable_state": d.get("mergeable_state") or "",
            "mergeable": d.get("mergeable"),
            "draft": bool(d.get("draft")),
            "base_ref": (d.get("base") or {}).get("ref") or "",
            "base_sha": (d.get("base") or {}).get("sha") or "",
            "head_branch": (d.get("head") or {}).get("ref") or "",
            "head_repo": (((d.get("head") or {}).get("repo")
                           or {}).get("full_name") or ""),
            "head_sha": head_sha, "head_pushed_at": head_pushed_at,
            "author": schema.author_identity(d.get("title") or "",
                                              d.get("body") or ""),
            "title": d.get("title") or "",
            "body": d.get("body") or "",
            "changed_files": changed_files,
            "url": d.get("html_url") or "",
            "ref": short, "verdicts": verdicts,
            "rework_done": rework_done,
            "suspended_reviews": suspended_reviews,
            "head_pusher": head_pusher}, ""




def _pr_changed_files(api, repo, num):
    """改动文件清单（大件判据）：取不到记 None
    交 verdict_chain 判 unknown 拒绝合入，不拖垮 claim。"""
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
    return changed_files

def pr_review_facts(api, ref, board_rows=None):
    """pr_review_facts_detail 只丢 error 的兼容面（同
    ref_status/ref_status_detail 先例）；拒绝文案须带
    底层原因的调用方（claim/merge/ready）直调 detail 版。"""
    return pr_review_facts_detail(api, ref, board_rows=board_rows)[0]


def _fetch_check_runs(api, repo, sha):
    """单 sha 的 check-runs 全分页 -> (条目列表, "") 或
    (None, 原因)。条目形状与 gh.sync _fetch_checks 同构
    （name/status/conclusion/head_sha/id/at/source/url）。"""
    runs, page = [], 1
    while True:
        try:
            status, data = api(
                "GET", repo,
                f"commits/{sha}/check-runs?per_page=100&page={page}")
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"
        if status != 200 or not isinstance(data, dict):
            return None, f"HTTP {status}"
        batch = data.get("check_runs") or []
        runs += batch
        total = data.get("total_count")
        if len(batch) < 100 or (isinstance(total, int)
                                and len(runs) >= total):
            break
        page += 1
        if page > 10:
            return None, "check-runs 分页超限"
    return [{
        "name": c.get("name") or "", "status": c.get("status") or "",
        "conclusion": c.get("conclusion") or "", "head_sha": sha,
        "id": c.get("id") if isinstance(c.get("id"), int) else 0,
        "at": c.get("completed_at") or c.get("started_at") or "",
        "source": "check-runs", "url": c.get("html_url") or "",
    } for c in runs if isinstance(c, dict)], ""


def _fetch_actions_runs(api, repo, sha):
    """单 head_sha 的 Actions workflow runs 全分页 -> (条目列表,
    "") 或 (None, 原因)。check-runs 403 时的替代核实事实面
    （板行 9456）：条目形状 name/status/conclusion/head_sha/
    workflow_id/id/at/source/url，分类判据在 teamlib 单点。
    只认 head_sha 相符的跑，异 sha 条目不进事实面。"""
    runs, page = [], 1
    while True:
        try:
            status, data = api(
                "GET", repo,
                f"actions/runs?head_sha={sha}&per_page=100"
                f"&page={page}")
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"
        if status != 200 or not isinstance(data, dict):
            return None, f"HTTP {status}"
        batch = data.get("workflow_runs") or []
        runs += batch
        total = data.get("total_count")
        if len(batch) < 100 or (isinstance(total, int)
                                and len(runs) >= total):
            break
        page += 1
        if page > 10:
            return None, "actions runs 分页超限"
    return [{
        "name": r.get("name") or "", "status": r.get("status") or "",
        "conclusion": r.get("conclusion") or "", "head_sha": sha,
        "workflow_id": r.get("workflow_id")
        if isinstance(r.get("workflow_id"), int) else 0,
        "id": r.get("id") if isinstance(r.get("id"), int) else 0,
        "at": r.get("updated_at") or r.get("created_at") or "",
        "source": "actions-runs", "url": r.get("html_url") or "",
    } for r in runs if isinstance(r, dict)
        and (r.get("head_sha") or sha) == sha], ""


def _has_latest_red(checks):
    """头 checks 最新结论有红否（仅作 base 现读触发，差分判据
    本体在判据层唯一实现，此处不另判存量/新增）。"""
    latest = {}
    for c in checks or []:
        name = c.get("name") or ""
        key = (c.get("id") or 0, str(c.get("at") or ""))
        if name not in latest or key >= latest[name][0]:
            latest[name] = (key, c)
    return any(str(c.get("status") or "") == "completed"
               and str(c.get("conclusion") or "") not in
               ("success", "neutral", "skipped")
               for _k, c in latest.values())


def pr_readiness_facts_detail(api, ref, board_rows=None):
    """PR 就绪判据事实（by940528-sudo/muse-ops#596）：评审事实
    （pr_review_facts）＋当前头 check-runs。checks 读不到记
    checks=None＋checks_error 原因（403 无 Checks 权限等），
    判据层据此明示未核实不假绿；不因 checks 失败整份作废，
    冲突/verdict 卡点照常呈现。头最新有红时才现读 base 分支头
    （branches 尖端 sha，pulls 的 base.sha 非分支尖端不作准）
    的 check-runs 进 base_checks/base_sha，省配额；base 读不到
    记 base_checks=None＋base_checks_error，判据层 fail-closed。
    无头红时 base_checks=None、base_checks_error 为空（未现读）。
    同名多跑判先后与差分归判据层。check-runs 恰 HTTP 403（令牌
    无 Checks 权限，板行 9456）时另现读 Actions runs（head_sha）
    进 actions_runs/actions_runs_error 供判据层明示替代核实；
    其余 checks 错误不触发替代、照 unknown 不假绿。"""
    facts, err = pr_review_facts_detail(
        api, ref, board_rows=board_rows)
    if not facts or facts.get("not_pr"):
        return facts, err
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
    facts["base_checks"], facts["base_checks_error"] = None, ""
    facts["actions_runs"], facts["actions_runs_error"] = None, ""
    facts["checks"], facts["checks_error"] = \
        _fetch_check_runs(api, repo, sha)
    if facts["checks"] is None:
        if facts["checks_error"] == "HTTP 403":
            facts["actions_runs"], facts["actions_runs_error"] = \
                _fetch_actions_runs(api, repo, sha)
        return facts, ""
    if not _has_latest_red(facts["checks"]):
        return facts, ""
    base_ref = facts.get("base_ref") or ""
    if not base_ref:
        facts["base_checks_error"] = "pulls 响应缺 base.ref"
        return facts, ""
    try:
        status, bd = api("GET", repo,
                         "branches/" + quote(base_ref, safe=""))
    except Exception as e:
        facts["base_checks_error"] = f"{type(e).__name__}: {e}"
        return facts, ""
    tip = (((bd.get("commit") or {}).get("sha") or "")
           if status == 200 and isinstance(bd, dict) else "")
    if not tip:
        facts["base_checks_error"] = f"branches/{base_ref} HTTP {status}"
        return facts, ""
    facts["base_sha"] = tip
    facts["base_checks"], facts["base_checks_error"] = \
        _fetch_check_runs(api, repo, tip)
    return facts, ""


def pr_readiness_facts(api, ref, board_rows=None):
    """pr_readiness_facts_detail 只丢 error 的兼容面。"""
    return pr_readiness_facts_detail(
        api, ref, board_rows=board_rows)[0]


def _iso_epoch(s):
    """GitHub ISO8601（...Z）-> epoch；坏值返回 None。"""
    if not s:
        return None
    try:
        return int(_datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=_timezone.utc).timestamp())
    except (ValueError, TypeError):
        return None


def branch_pushed_at(api, branch, ref=""):
    """分支头推送时刻 -> (epoch|None, known)。按 ref 仓 ->
    muse-pings -> muse-ops 顺序查（行 branch 列不带仓名），同名
    跨仓取最新推送（保守续期）；全仓 404＝确知无此分支
    (None, True)，任一仓读失败且无命中＝unknown (None, False)，
    调用方据此不误判 stale（by940528-sudo/muse-ops#309）。"""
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