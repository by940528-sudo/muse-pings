#!/usr/bin/env python3
"""orgfacts — 组织仓 ref 状态的成员机发布面与消费面
（裁定 B 为主＋A 的成员机发布面，否 C 豁免；出处见
rules.registry）。

组织仓（reporeg.ORG_REPO_REGISTRY 整类）不进 world 快照：
文员凭据读不到，patrol 在 Actions 以 CLERK_GH_TOKEN 运行、
无成员机 surrogate，逐 ref 读恒报 unknown。治法分两面，
同一读路（mergegate.ref_api 路由）：

- 成员机（持组织注册凭据）：stuck/find 逐 ref 现读 API，
  见 mergegate.ref_api；团队仓仍 localfacts 零 REST。
- 无组织凭据面（Actions patrol）：消费本模块发布面——持
  组织凭据的成员机生产者（doorbell 每轮顺带，best-effort）
  把板面引用到的组织仓 ref 状态发布到 world 分支
  org-facts.json（含 closed/merged 与 generated_at/
  逐 ref fetched_at 新鲜度），patrol/stuck 经 api() 消费。

保真口径（否 C）：发布面缺失、过期（超 FRESH_SEC）、ref
不在发布面、生产者现读真 404，一律仍报读不到（unknown），
不豁免、不冒充干净；已合入/已关闭的组织仓 ref 名下未结行
照报 board_gh_conflict/closed_issue_open_rows（判据在
render/teamgraph，本模块只供状态事实）。

发布不扩散凭据：不给 Actions 新增组织令牌；组织凭据只在
成员机连接器面现读，发布物只是状态事实。org-facts.json
不在 worldbuild 受管命名空间（inbox/*.json 才受管删除），
world 发布保留本文件；单写者登记见 store.SINGLE_WRITERS
org-facts 类（成员机生产者，本模块唯一构造写）。
"""
import json
import os
import re
import subprocess
import time

import flags
import schema
import store
from gh import transport

WORLD_BRANCH = "world"
FACTS_PATH = "org-facts.json"
# 消费新鲜线：生产者随 doorbell 15 分钟一轮、多成员错峰，
# 45 分钟容忍两轮生产者缺席；超线即过期 unknown，不拿旧
# 状态冒充现状态（事实过期仍 unknown）。
FRESH_SEC = 45 * 60
# 生产者节流：world 上已有未超此龄的发布面则本轮跳过，
# 多成员同窗只一台真读组织仓（同 worldbuild 新鲜守卫口径）。
PUBLISH_MIN_INTERVAL_SEC = 10 * 60
# 未来时间戳容差：generated_at/fetched_at 超 now 加此容差
# 按无效处理（生产者时钟快不得饿死节流、不得绕新鲜线；
# 容差内小偏差按正常时钟差接受）。
FUTURE_SKEW_SEC = 5 * 60
_CACHE = {}


class OrgFactsError(RuntimeError):
    pass


def _root(root=None):
    # 与 localfacts/team CLONE 同序。
    return (root or flags.get("TEAM_CLONE")
            or flags.get("TEAM_EXEC_ORIGIN")
            or os.path.dirname(os.path.abspath(__file__)))


def _git(root, args, timeout=60):
    try:
        p = subprocess.run(["git", "-C", root] + list(args),
                           capture_output=True, timeout=timeout,
                           env={**os.environ,
                                "GIT_TERMINAL_PROMPT": "0"})
    except Exception:
        return 1, b""
    return p.returncode, p.stdout


def board_org_refs(rows):
    """板面引用到的组织仓 ref 集（ready/doing 行 ref 归一
    去重排序）：stuck 逐 ref 查询面（teamlib.
    stuck_gh_query_refs）的超集——含巡查/静默行借挂的组织
    ref，多读有界（板面行数封顶），不漏 patrol 消费面。
    覆盖 ORG_REPO_REGISTRY 整类，不按仓名特判。"""
    refs = set()
    for r in rows or ():
        if r.get("state") not in ("ready", "doing"):
            continue
        parsed = schema.parse_ref(r.get("ref") or "")
        if parsed and schema.is_org_repo(
                schema.repo_full_target(parsed[0])):
            refs.add(schema.make_ref(
                schema.repo_full_target(parsed[0]), parsed[1]))
    return sorted(refs)


def _entry_from_issue(repo, num, issue, pull, now):
    merged_at = (pull or {}).get("merged_at") or ""
    return {
        "repo": repo, "number": num,
        "state": (pull or issue).get("state") or "",
        "title": issue.get("title") or "",
        "body": issue.get("body") or "",
        "is_pr": pull is not None,
        "merged": bool((pull or {}).get("merged") or merged_at),
        "merged_at": merged_at,
        "closed_at": issue.get("closed_at")
        or (pull or {}).get("closed_at") or merged_at or "",
        "created_at": issue.get("created_at") or "",
        "updated_at": issue.get("updated_at") or "",
        "head_sha": ((pull or {}).get("head") or {}).get("sha")
        or "",
        "head_branch": ((pull or {}).get("head") or {}).get("ref")
        or "",
        "base_ref": ((pull or {}).get("base") or {}).get("ref")
        or "",
        "draft": bool((pull or {}).get("draft")),
        "author": (issue.get("user") or {}).get("login") or "",
        "url": issue.get("html_url") or "",
        "fetched_at": now,
    }


def fetch_entry(ref, now, api=None):
    """单组织 ref 现读 -> 发布面条目。api 缺省按注册凭据
    路由（transport.auth_scope(repo_auth)）；真 404 落 error
    条目（权威读不到，消费面照报 unknown 并带原文）；其余
    失败（5xx/异常）抛 OrgFactsError，调用方保留上一轮条目
    靠 fetched_at 过期收口，不拿一台成员机的瞬时失败覆盖
    仍新鲜的事实。"""
    parsed = schema.parse_ref(ref or "")
    if not parsed:
        raise OrgFactsError(f"ref 认不出：{ref}")
    repo = schema.repo_full_target(parsed[0])
    num = parsed[1]
    call = api or transport.call_api
    with transport.auth_scope(schema.repo_auth(repo)):
        status, issue = call("GET", repo, f"issues/{num}")
        if status == 404:
            msg = (issue.get("message")
                   if isinstance(issue, dict) else "") or "Not Found"
            return {"repo": repo, "number": num,
                    "error": f"issues/{num} HTTP 404: {msg}",
                    "fetched_at": now}
        if status != 200 or not isinstance(issue, dict):
            raise OrgFactsError(
                f"{ref} issues/{num} 现读失败 status={status}")
        pull = None
        if "pull_request" in issue:
            ps, pdata = call("GET", repo, f"pulls/{num}")
            if ps != 200 or not isinstance(pdata, dict):
                raise OrgFactsError(
                    f"{ref} pulls/{num} 现读失败 status={ps}")
            pull = pdata
    return _entry_from_issue(repo, num, issue, pull, now)


def collect(refs, now, prev=None, api=None):
    """refs 逐个现读组装发布面 doc；瞬时失败保留 prev 同
    ref 条目（fetched_at 不刷新，过期后消费面报 unknown），
    无 prev 条目则不落该 ref（消费面缺失报 unknown）。
    返回 (doc, errors)。"""
    prev_refs = (prev or {}).get("refs") or {}
    out, errors = {}, []
    for ref in refs:
        try:
            out[ref] = fetch_entry(ref, now, api=api)
        except Exception as e:  # 单 ref 失败不拖垮整面发布
            errors.append(f"{ref}: {e}")
            prev_entry = prev_refs.get(ref)
            fetched = (prev_entry or {}).get("fetched_at")
            # 未来 fetched_at 的旧条目是毒面，不带进新面
            # 继续冒充新鲜（消费面同口径拒收，见 _fresh_entry）。
            if isinstance(prev_entry, dict) and not (
                    isinstance(fetched, (int, float))
                    and fetched > now + FUTURE_SKEW_SEC):
                out[ref] = prev_entry
    return {"version": 1, "generated_at": now, "refs": out}, errors


def load_doc(root=None, fetch=True):
    """读 origin/world:org-facts.json -> doc|None（缺失/坏档
    回 None，消费面按缺失报 unknown，不抛错拖垮 stuck）。
    同进程缓存一份。"""
    root = _root(root)
    if root in _CACHE:
        return _CACHE[root]
    if fetch:
        _git(root, schema.fetch_args(WORLD_BRANCH))
    rc, out = _git(root, ["show",
                          f"origin/{WORLD_BRANCH}:{FACTS_PATH}"])
    doc = None
    if rc == 0 and out:
        try:
            parsed = json.loads(out.decode("utf-8", "replace"))
            if isinstance(parsed, dict) \
                    and isinstance(parsed.get("refs"), dict):
                doc = parsed
        except ValueError:
            doc = None
    _CACHE[root] = doc
    return doc


def clear_cache():
    _CACHE.clear()


def _fresh_entry(doc, repo, num, now):
    """发布面中 (repo,num) 的新鲜条目 -> (entry, error)：
    缺失/过期/error 条目回 (None, 披露原文)，消费面据此
    报 unknown 并带原因（不静默、不豁免）。"""
    if not doc:
        return None, (f"{repo}#{num} 组织仓状态发布面缺失"
                      "（org-facts.json 未发布/读不到）")
    entry = None
    for ref, e in (doc.get("refs") or {}).items():
        if isinstance(e, dict) and e.get("repo") == repo \
                and e.get("number") == num:
            entry = e
            break
    if entry is None:
        return None, (f"{repo}#{num} 不在组织仓状态发布面"
                      f"（generated_at={doc.get('generated_at')}）")
    fetched = entry.get("fetched_at")
    if isinstance(fetched, (int, float)) \
            and fetched > now + FUTURE_SKEW_SEC:
        return None, (f"{repo}#{num} 组织仓状态事实时间戳在"
                      f"未来（fetched_at={fetched}，now={now}，"
                      f"容差 {FUTURE_SKEW_SEC}s），按无效处理")
    if not isinstance(fetched, (int, float)) \
            or now - fetched > FRESH_SEC:
        age = (now - fetched) if isinstance(
            fetched, (int, float)) else "unknown"
        return None, (f"{repo}#{num} 组织仓状态事实过期"
                      f"（fetched_at={fetched}，年龄 {age}s，"
                      f"新鲜线 {FRESH_SEC}s）")
    if entry.get("error"):
        return None, str(entry["error"])
    return entry, ""


def api(method, repo, path, body=None, root=None, now=None,
        doc=None):
    """发布面只读 api（签名同 transport.call_api/localfacts.
    api）：只供组织仓 ref 状态面 issues/N、pulls/N；评论等
    未发布面回 404 Not Found（上层按读不到降级，如 find
    verdicts 回 None，不冒充无 verdict）。缺失/过期/真
    404 回 404 带披露原文，gh.entity 据此报 unknown。"""
    if method != "GET":
        raise OrgFactsError(
            f"orgfacts 只读：{method} {repo}/{path}")
    now = int(time.time()) if now is None else now
    doc = load_doc(root) if doc is None else doc
    m = re.fullmatch(r"(issues|pulls)/(\d+)", path.strip("/"))
    if not m:
        return 404, {"message": "Not Found"}
    num = int(m.group(2))
    entry, err = _fresh_entry(doc, repo, num, now)
    if entry is None:
        return 404, {"message": err}
    if m.group(1) == "pulls" and not entry.get("is_pr"):
        return 404, {"message": "Not Found"}
    if m.group(1) == "issues":
        out = {"number": num, "state": entry.get("state"),
               "title": entry.get("title") or "",
               "body": entry.get("body") or "",
               "created_at": entry.get("created_at") or "",
               "updated_at": entry.get("updated_at") or "",
               "closed_at": entry.get("closed_at") or "",
               "html_url": entry.get("url") or "",
               "user": {"login": entry.get("author") or ""}}
        if entry.get("is_pr"):
            out["pull_request"] = {
                "merged_at": entry.get("merged_at") or "",
                "url": entry.get("url") or ""}
        return 200, out
    return 200, {
        "number": num, "state": entry.get("state"),
        "title": entry.get("title") or "",
        "body": entry.get("body") or "",
        "created_at": entry.get("created_at") or "",
        "updated_at": entry.get("updated_at") or "",
        "closed_at": entry.get("closed_at") or None,
        "merged_at": entry.get("merged_at") or None,
        "merged": bool(entry.get("merged")),
        "draft": bool(entry.get("draft")),
        "html_url": entry.get("url") or "",
        "head": {"sha": entry.get("head_sha") or "",
                 "ref": entry.get("head_branch") or "",
                 "repo": {"full_name": repo}},
        "base": {"ref": entry.get("base_ref") or ""},
        "user": {"login": entry.get("author") or ""}}


def publish(root, member, rows, now=None, api=None,
            backend=None):
    """成员机生产者一轮：板面组织 ref 现读后发布 world
    org-facts.json。节流：发布面 generated_at 未超
    PUBLISH_MIN_INTERVAL_SEC 跳过（多成员错峰只一台真读；
    generated_at 在未来超容差为毒面，不认节流、照常真读
    覆盖）；refs 非空且无一 ref 新鲜取到（真 404 error
    条目算取到）时不写面、不刷 generated_at——失败成员
    不得重置节流窗饿死持凭据成员；无组织 ref 且发布面
    已空/缺失跳过。返回说明 dict；
    失败抛 store.WriteError/OrgFactsError 由调用方
    best-effort 记 degraded，不拖垮门铃。"""
    now = int(time.time()) if now is None else now
    refs = board_org_refs(rows)
    prev = load_doc(root)
    gen = (prev or {}).get("generated_at")
    if isinstance(gen, (int, float)) \
            and gen <= now + FUTURE_SKEW_SEC \
            and now - gen < PUBLISH_MIN_INTERVAL_SEC:
        return {"published": False, "refs": refs,
                "reason": f"发布面新鲜（age={int(now - gen)}s），"
                          "节流跳过"}
    if not refs and not (prev or {}).get("refs"):
        return {"published": False, "refs": refs,
                "reason": "板面无组织仓 ref，跳过"}
    doc, errors = collect(refs, now, prev=prev, api=api)
    if refs and len(errors) >= len(refs):
        return {"published": False, "refs": refs,
                "errors": errors,
                "reason": "组织仓 ref 全部现读失败，不写发布面、"
                          "不刷 generated_at（不重置节流窗）"}
    doc["generated_by"] = member
    text = json.dumps(doc, ensure_ascii=False, sort_keys=True,
                      indent=1) + "\n"
    # 成员机无 git push 凭据：走 RestBackend API 写（同门铃
    # 心跳 write_file CAS 路径），不走 Actions 的 GitBackend。
    backend = backend or store.RestBackend()
    store.Store(backend).write_file(
        FACTS_PATH, text,
        f"org ref facts {len(doc['refs'])} refs "
        f"(by940528-sudo/muse-ops#286 板行 8492)",
        branch=WORLD_BRANCH, retries=3,
        on_retry=lambda *a: None)
    clear_cache()
    return {"published": True, "refs": refs, "errors": errors,
            "reason": f"已发布 {len(doc['refs'])} 个组织仓 ref 状态"}
