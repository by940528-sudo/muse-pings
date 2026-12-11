#!/usr/bin/env python3
"""ghread — 查询面的 GitHub 只读唯一入口。

为什么存在：GitHub 状态读取过去散在三处——team 的 fetch_ref_status、
clerk 的 xrepos 跨仓快照、clerk 的 parse_verdict 判读。查询命令若
各拼一份 REST，口径必然漂移。本模块收敛为一处：单实体状态、评论
/verdict 判读、跨仓快照，全部经注入的 api 调用（签名同
team_transport.call_api：(method, repo_full, path) -> (status, data)），
实现一律复用既有件（fetch_ref_status 的读法、xrepos.XRepoSource、
clerk.parse_verdict、ghsource.linked_issue_numbers），不复制逻辑。
clerk 侧改读本模块不在本期（设计稿未决点 4，已裁另开单）。
"""
import importlib.machinery
import importlib.util
import os

import teamlib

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


def _clerk():
    return _load("clerk_mod_ghread", os.path.join("clerk", "clerk.py"))


def _ghsource():
    return _load("ghsource_mod_ghread", os.path.join("clerk", "ghsource.py"))


def ref_target(ref):
    """ref -> (repo_full, number)；认不出返回 None（teamlib.parse_ref
    唯一口径，与 team.ref_target 同）。"""
    pr = teamlib.parse_ref(ref)
    if pr is None:
        return None
    return "by940528-sudo/" + teamlib.REPO_FULL[pr[0]], pr[1]


def ref_status(api, ref):
    """单实体状态：{state, title, first_line, head, merged, is_pr}；
    读不到返回 None（调用方标 unknown，不许渲染成无问题）。
    读法与 team.fetch_ref_status 原实现一致（issues 端点判 PR、
    再补 pulls 取头与合入），team 现有调用点已改转调本函数。"""
    tgt = ref_target(ref)
    if tgt is None:
        return None
    repo, num = tgt
    try:
        status, data = api("GET", repo, f"issues/{num}")
    except Exception:
        return None
    if status != 200 or not isinstance(data, dict):
        return None
    body = data.get("body") or ""
    first = next((l.strip() for l in body.splitlines() if l.strip()), "")
    out = {"state": data.get("state"), "title": data.get("title") or "",
           "first_line": first[:120],
           "head": "", "merged": False, "is_pr": "pull_request" in data}
    if "pull_request" in data:
        try:
            ps, pdata = api("GET", repo, f"pulls/{num}")
        except Exception:
            ps, pdata = None, None
        if ps == 200 and isinstance(pdata, dict):
            out["head"] = ((pdata.get("head") or {}).get("sha") or "")[:8]
            out["merged"] = bool(pdata.get("merged"))
            out["state"] = pdata.get("state")
    return out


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


def verdicts_in_comments(bodies):
    """评论正文列表 -> /verdict 判读列表（clerk.parse_verdict 唯一
    实现，查询层只转调——与文员同口径，设计稿第 3 步验收判据）。"""
    parse = _clerk().parse_verdict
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


def linked_issue_numbers(body):
    """PR 正文关联单号（ghsource 唯一实现，只转调）。"""
    return _ghsource().linked_issue_numbers(body)


def xrepo_snapshot(api, now=None):
    """五仓跨仓快照（xrepos.XRepoSource 唯一实现，只转调；形状与
    文员对账快照完全一致：{仓名: {open_prs, merged_prs,
    issue_bodies, issue_states, error?, truncated?}}）。"""
    xrepos = _load("xrepos_mod_ghread", os.path.join("clerk", "xrepos.py"))
    return xrepos.XRepoSource(api).build_snapshot(now=now)
