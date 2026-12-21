#!/usr/bin/env python3
"""gh.sync — Facts 增量读模型（by940528-sudo/muse-ops#649）。

fetch_facts(api, prev=None, repos=None, owner=OWNER, now=None)
-> {prs, issues, branches, watermarks, degraded, rest}：
每仓以 updated_at 水位 since 增量拉 issues 列表（含 PR），
与 prev 快照按 repo#number 合并，只有新增/变更 PR 补 pulls
详情/头提交/verdict 评论，未变更实体零补取；since 包含式
边界重读靠 updated_at 去重。列表接口对刚创建/刚更新实体
可能短暂不可见（实证：新 PR 创建后 3 秒的快照水位已
越过其 updated_at 而实体不在 facts，纯水位增量永不重读、
claim 现查连续拒绝），故 since 恒回退 OVERLAP_SEC 重叠窗
重读、去重兜底；已越过重叠窗的漏收由 wanted（板行 ref
差集，worldio 组装时传入）逐实体直读回填自愈。单仓失败
保留旧实体、水位不推进、degraded 出声（unknown 不冒充
空）；PR 补取未齐水位压到该实体保证下轮重试（水位单调
不回退）。开放 PR 每轮刷新 check-runs 并合并 world-ci
写回。RestMeter 只计数不改行为。
"""
import base64
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import schema  # noqa: E402  仓注册表唯一正本

OWNER = "by940528-sudo"
PER_PAGE = 100
MAX_PAGES = 50
COMMENTS_MAX_PAGES = 20
# 增量列表重叠窗（world facts 漏收）：since=水位-900s 重读，覆盖
# 列表可见性延迟与分页期间实体移位造成的跳过；窗内未变更
# 实体靠 updated_at 去重零补取，代价只是列表分页本身。
OVERLAP_SEC = 900


def _endpoint_kind(path):
    head = path.split("?", 1)[0].strip("/").split("/")
    if len(head) >= 3 and head[2] == "comments":
        return "comments"
    if head and head[-1] == "check-runs":
        return "check-runs"
    return head[0] if head and head[0] else "other"


class RestMeter:
    """api 调用计数包装：签名同 gh.transport.call_api
    (method, repo_full, path) -> (status, data)。只计数不改行为，
    异常照抛（计入 errors 后原样抛出，调用方按失败降级）。"""

    def __init__(self, api):
        self._api = api
        self._lock = threading.Lock()
        self.total = 0
        self.errors = 0
        self.by_repo = {}
        self.by_kind = {}
        self.by_status = {}

    def __call__(self, method, repo, path):
        kind = _endpoint_kind(path)
        with self._lock:
            self.total += 1
            self.by_repo[repo] = self.by_repo.get(repo, 0) + 1
            self.by_kind[kind] = self.by_kind.get(kind, 0) + 1
        try:
            status, data = self._api(method, repo, path)
        except Exception:
            with self._lock:
                self.errors += 1
            raise
        with self._lock:
            key = str(status)
            self.by_status[key] = self.by_status.get(key, 0) + 1
        return status, data

    def metrics(self):
        return {"total": self.total, "errors": self.errors,
                "by_repo": dict(sorted(self.by_repo.items())),
                "by_kind": dict(sorted(self.by_kind.items())),
                "by_status": dict(sorted(self.by_status.items()))}


def repo_fulls(owner=OWNER):
    """协作仓全名清单：只派生自 schema.REPO_REGISTRY（单一正本），
    本模块不写死任何仓名。组织仓不入清单（不进 world 快照，
    板行 7540）。"""
    return [schema.repo_full_target(name)
            for name, _short, _base in schema.REPO_REGISTRY]


# ---------------------------------------------------------------- REST 增量

def _iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _overlap_since(watermark):
    """增量列表 since：水位回退 OVERLAP_SEC（world facts 漏收）。
    水位本身不回退、只放宽重读窗；空/不可解析水位原样返回
    （空＝全量首拉，不可解析不猜）。"""
    if not watermark:
        return ""
    try:
        dt = datetime.strptime(watermark, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return watermark
    return (dt - timedelta(seconds=OVERLAP_SEC)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _author(item):
    """作者代号：标题首署名 -> 正文 Agent 行 -> 未知空值。
    禁止回退共享 login（muse-ops#500 裁定四：login 分不出
    成员，回退即把身份未知冒充已知、污染 excluded）。"""
    return schema.author_identity(item.get("title") or "",
                                   item.get("body") or "")


def _issue_fact(repo, item):
    state = item.get("state") or ""
    return {"repo": repo, "number": item.get("number"), "state": state,
            "created_at": item.get("created_at") or "",
            "updated_at": item.get("updated_at") or "",
            # closed_at 必须入事实面：证据锚判读
            # （teamlib.is_evidence_anchor_row）靠它区分关单后
            # 新建行与关单前存量行；缺失时豁免整类失效。
            "closed_at": item.get("closed_at") or "",
            "author": _author(item), "title": item.get("title") or "",
            "url": item.get("html_url") or "",
            "body": (item.get("body") or "") if state == "open" else ""}


def _pr_fact(repo, item):
    pr = item.get("pull_request") or {}
    return {"repo": repo, "number": item.get("number"),
            "state": item.get("state") or "",
            "merged_at": pr.get("merged_at") or "",
            "closed_at": item.get("closed_at") or "",
            "base_ref": "", "head_sha": "", "head_branch": "",
            "head_pushed_at": "", "head_pusher": "",
            "mergeable": "unknown",
            "mergeable_since": "",
            "created_at": item.get("created_at") or "",
            "updated_at": item.get("updated_at") or "",
            "author": _author(item), "title": item.get("title") or "",
            "body": item.get("body") or "",
            "url": item.get("html_url") or "", "verdicts": None,
            # 作者返工完成信号事实（by940528-sudo/muse-ops#600）：
            # [{by, at}]，与 verdicts 同批评论补取；None＝未补取/
            # 取不到，derive 判信号不成立仍派 rework。
            "rework_done": None,
            # 挂起续审信号事实（板行 4767）：[{by, head_sha, at}]，
            # 与 verdicts 同批评论补取；None＝未补取/取不到。
            "suspended_reviews": None,
            # 改动文件清单（板行 3555 大件判据：触 spec/ 即规范
            # 变更大件须双审）；None＝未补取/取不到，derive 判
            # unknown 不派 merge-ready。
            "changed_files": None,
            "checks": None, "checks_error": "", "checks_head_sha": ""}


def _pr_missing(pr):
    """补取未齐的字段名清单：成功补取必齐的字段任一缺失即未齐。
    head_sha/head_branch/base_ref 来自 pulls 详情、head_pushed_at
    来自头提交、verdicts 来自评论，三步任一步失败或返回空值
    都落在这里（不逐个失败形态打补丁）；开放 PR 的 mergeable
    unknown 是 GitHub 异步未算完、同样未齐，已关 PR 恒 unknown
    不算（见文件头）。"""
    missing = []
    if not pr.get("head_sha"):
        missing.append("head_sha")
    if not pr.get("head_branch"):
        missing.append("head_branch")
    if not pr.get("base_ref"):
        missing.append("base_ref")
    if not pr.get("head_pushed_at"):
        missing.append("head_pushed_at")
    if "head_pusher" not in pr:
        # 存量快照无推头者键（板行 3462 前）：判未齐补取一次；
        # 新事实恒带键，空值＝头提交署名认不出（未知不冒充）。
        missing.append("head_pusher")
    if pr.get("verdicts") is None:
        missing.append("verdicts")
    if pr.get("rework_done") is None:
        # 存量快照无此键/评论补取失败同判未齐（ops#600）：
        # 缺键时正文类返工信号永不呈现，须强制补取一次。
        missing.append("rework_done")
    if pr.get("suspended_reviews") is None:
        # 存量快照缺 suspended_reviews 键同判未齐（板行 4767）。
        missing.append("suspended_reviews")
    if pr.get("changed_files") is None:
        # 存量快照无此键/补取失败同判未齐（板行 3555）：大件
        # 判据靠它，缺失时 derive 不派 merge-ready 兜底。
        missing.append("changed_files")
    if pr.get("state") == "open" \
            and pr.get("mergeable") in ("", "unknown", None):
        missing.append("mergeable")
    return missing


def _pr_incomplete(pr):
    """补取未齐的 PR：重读到时即使 updated_at 未变也要重试补取，
    且水位压到该实体处保证下轮必被重读（见 fetch_facts）。"""
    return bool(_pr_missing(pr))


def _get(meter, repo, path):
    status, data = meter("GET", repo, path)
    if status != 200:
        raise RuntimeError(f"GET {repo}/{path} -> {status}")
    return data


def _list_changed(meter, repo, since):
    """增量拉一仓 issues 列表（state=all，updated 升序分页取全）。
    返回实体 item 列表；失败抛异常由调用方整仓降级。"""
    out = []
    page = 1
    while True:
        path = (f"issues?state=all&sort=updated&direction=asc"
                f"&per_page={PER_PAGE}&page={page}")
        if since:
            path += f"&since={since}"
        data = _get(meter, repo, path)
        if not isinstance(data, list):
            raise RuntimeError(
                f"issues 列表返回非 list（{type(data).__name__}）")
        out += data
        if len(data) < PER_PAGE:
            return out
        if page >= MAX_PAGES:
            raise RuntimeError(
                f"issues 列表超 {MAX_PAGES * PER_PAGE} 条分页上限，"
                f"按读取失败处理（水位不推进）")
        page += 1


def _comments(meter, repo, number):
    out, page = [], 1
    while True:
        data = _get(meter, repo,
                    f"issues/{number}/comments"
                    f"?per_page={PER_PAGE}&page={page}")
        if not isinstance(data, list):
            raise RuntimeError("评论列表返回非 list")
        out += data
        if len(data) < PER_PAGE:
            return out
        if page >= COMMENTS_MAX_PAGES:
            raise RuntimeError(
                f"评论超 {COMMENTS_MAX_PAGES * PER_PAGE} 条分页上限，"
                f"按读取失败处理")
        page += 1


def _supplement_pr(meter, pr, degraded):
    """补一张变更 PR 的 pulls 详情、头提交时刻与 verdict 评论。
    任一步失败：对应字段留空/None、degraded 出声、返回 False。
    请求成功但字段未齐（_pr_missing 非空）由调用方同样压住
    水位下轮重试。"""
    repo, n = pr["repo"], pr["number"]
    ok = True
    try:
        d = _get(meter, repo, f"pulls/{n}") or {}
        head = d.get("head") or {}
        pr["head_sha"] = head.get("sha") or ""
        pr["head_branch"] = head.get("ref") or ""
        pr["base_ref"] = (d.get("base") or {}).get("ref") or ""
        if d.get("merged_at"):
            pr["merged_at"] = d["merged_at"]
        state = d.get("mergeable_state") or ""
        if state:
            pr["mergeable"] = state
        elif d.get("mergeable") is True:
            pr["mergeable"] = "clean"
        elif d.get("mergeable") is False:
            pr["mergeable"] = "dirty"
        else:
            pr["mergeable"] = "unknown"
        if not pr["head_sha"]:
            raise RuntimeError("pulls 响应无 head sha")
    except Exception as e:
        ok = False
        degraded.append(f"{repo}#{n} PR 详情读取失败"
                        f"（{type(e).__name__}: {e}），字段记 unknown")
    if pr["head_sha"]:
        try:
            cd = _get(meter, repo, f"commits/{pr['head_sha']}") or {}
            commit = cd.get("commit") or {}
            pr["head_pushed_at"] = (
                (commit.get("committer") or {}).get("date")
                or (commit.get("author") or {}).get("date") or "")
            # 推头者（板行 3462）：当前头提交信息署名（首 [baiX]
            # -> Agent 行 -> 板行号线索 assemble 反查），与作者/
            # verdict 同一身份口径、禁回退共享 login。解冲突
            # 推头者与作者不同人时靠此键进复核 excluded，标题
            # 自由文本不再是唯一记载。认不出留空（未知不排除）。
            # 板行 4725：带全部候选供 assemble 同判据反查
            # （引用行不预筛，本 PR 审查行判定读板后才知）。
            _msg = commit.get("message") or ""
            by = schema.author_prefix(_msg) or \
                schema.agent_line(_msg) or ""
            pr["head_pusher"] = by
            if not by:
                cands = [[rid, sig] for rid, sig in
                         schema.identity_candidates(_msg)]
                if cands:
                    pr["head_pusher_candidates"] = cands
            if not pr["head_pushed_at"]:
                raise RuntimeError("头提交无时刻")
        except Exception as e:
            ok = False
            pr["head_pushed_at"] = ""
            degraded.append(f"{repo}#{n} 头提交时刻读取失败"
                            f"（{type(e).__name__}: {e}）")
    try:
        files, page = [], 1
        while True:
            data = _get(meter, repo,
                        f"pulls/{n}/files?per_page={PER_PAGE}"
                        f"&page={page}")
            if not isinstance(data, list):
                raise RuntimeError("files 返回非 list")
            files += [f.get("filename") or "" for f in data
                      if isinstance(f, dict)]
            if len(data) < PER_PAGE:
                break
            page += 1
            if page > 30:
                raise RuntimeError("改动文件超 3000，清单截断不判")
        pr["changed_files"] = files
    except Exception as e:
        ok = False
        pr["changed_files"] = None
        degraded.append(f"{repo}#{n} 改动文件清单读取失败"
                        f"（{type(e).__name__}: {e}），大件判 unknown")
    try:
        from .entity import comment_facts
        (pr["verdicts"], pr["rework_done"],
         pr["suspended_reviews"], deg) = comment_facts(
            _comments(meter, repo, n))
        degraded += [f"{repo}#{n} {d}" for d in deg]
    except Exception as e:
        ok = False
        pr["verdicts"] = None
        pr["rework_done"] = None
        pr["suspended_reviews"] = None
        degraded.append(f"{repo}#{n} 评论读取失败"
                        f"（{type(e).__name__}: {e}），verdict 记 unknown")
    return ok


# ---------------------------------------------------------------- CI 事实

def _fetch_checks(meter, pr):
    """刷新一张开放 PR 当前头的 check-runs 精确读数（就地写 pr）。
    读不到（403 无 Checks 权限等）记 checks=None＋checks_error 状态码，
    不进 degraded（每轮必现即噪音，同文员 gh.xrepo 口径），判读层
    check_green 据此 unknown、ci_state 退 mergeable_state。"""
    sha = pr.get("head_sha") or ""
    if not sha:
        pr["checks"], pr["checks_error"] = None, "no-head-sha"
        pr["checks_head_sha"] = ""
        return
    runs, page = [], 1
    while True:
        try:
            status, data = meter(
                "GET", pr["repo"],
                f"commits/{sha}/check-runs?per_page={PER_PAGE}&page={page}")
        except Exception as e:
            pr["checks"] = None
            pr["checks_error"] = f"{type(e).__name__}: {e}"
            pr["checks_head_sha"] = sha
            return
        if status != 200 or not isinstance(data, dict):
            pr["checks"], pr["checks_error"] = None, str(status)
            pr["checks_head_sha"] = sha
            return
        batch = data.get("check_runs") or []
        runs += batch
        total = data.get("total_count")
        if len(batch) < PER_PAGE or (isinstance(total, int)
                                     and len(runs) >= total):
            break
        page += 1
        if page > MAX_PAGES:
            pr["checks"], pr["checks_error"] = None, "check-runs 分页超限"
            pr["checks_head_sha"] = sha
            return
    pr["checks"] = [{
        "name": c.get("name") or "", "status": c.get("status") or "",
        "conclusion": c.get("conclusion") or "", "head_sha": sha,
        # id 单调供同名多跑判先后（cancelled 被 success 覆盖不
        # 判红，板行 2063/2094）；缺失记 0 由时刻/优先级兜底。
        "id": c.get("id") if isinstance(c.get("id"), int) else 0,
        "at": c.get("completed_at") or c.get("started_at") or "",
        "source": "check-runs", "url": c.get("html_url") or "",
    } for c in runs]
    pr["checks_error"] = ""
    pr["checks_head_sha"] = sha


def _writeback_entries(repo, fname, doc):
    """一份 world/ci/<检查名>.json -> 规范化写回条目列表。
    认三种形态：{entries:[{pr,head_sha,conclusion|ok,...}]}、
    单条 {pr,head_sha,...}、main 线 {ok,checked_at,source:{sha}}
    （spec-consistency 先例，pr 空、靠 head_sha 与 PR 头对齐）。
    解析不了的条目跳过不猜。"""
    if not isinstance(doc, dict):
        return []
    check = str(doc.get("check") or doc.get("name")
                or fname.rsplit("/", 1)[-1].removesuffix(".json"))
    raw = doc.get("entries")
    if not isinstance(raw, list):
        raw = [doc]
    out = []
    for e in raw:
        if not isinstance(e, dict):
            continue
        src = e.get("source") if isinstance(e.get("source"), dict) else {}
        concl = str(e.get("conclusion") or "")
        if not concl and isinstance(e.get("ok"), bool):
            concl = "success" if e["ok"] else "failure"
        head = str(e.get("head_sha") or e.get("sha")
                   or src.get("sha") or "")
        pr_no = e.get("pr") or e.get("number")
        if not concl and not head:
            continue
        rid = e.get("id")
        out.append({
            "repo": repo,
            "check": str(e.get("check") or e.get("name") or check),
            "pr": pr_no if isinstance(pr_no, int) else None,
            # id 保留供同名多跑判先后（板行 2128 往返同判）；
            # 无 id 的旧写回为 None，判读退 at/结论优先级兜底。
            "id": rid if isinstance(rid, int)
            and not isinstance(rid, bool) else None,
            "head_sha": head,
            "status": str(e.get("status") or "completed"),
            "conclusion": concl,
            "at": str(e.get("at") or e.get("checked_at") or ""),
            "source_file": fname,
        })
    return out


def _fetch_writeback(meter, repo, degraded):
    """读一仓 world-ci 分支 world/ci/*.json 写回全集。
    分支/目录不存在（404）＝该仓尚未写回，返回 [] 不出声；
    其余失败 degraded 出声（写回面读不到不冒充无写回）。"""
    try:
        status, data = meter("GET", repo,
                             "contents/world/ci?ref=world-ci")
    except Exception as e:
        degraded.append(f"{repo} world-ci 写回目录读取失败"
                        f"（{type(e).__name__}: {e}）")
        return []
    if status == 404:
        return []
    if status != 200 or not isinstance(data, list):
        degraded.append(f"{repo} world-ci 写回目录读取失败（{status}）")
        return []
    entries = []
    for item in data:
        path = item.get("path") or ""
        if item.get("type") != "file" or not path.endswith(".json"):
            continue
        try:
            st, doc = meter("GET", repo, f"contents/{path}?ref=world-ci")
            if st != 200 or not isinstance(doc, dict):
                raise RuntimeError(f"GET contents/{path} -> {st}")
            text = base64.b64decode(doc.get("content") or "").decode(
                "utf-8", "replace")
            entries += _writeback_entries(repo, path, json.loads(text))
        except Exception as e:
            degraded.append(f"{repo} 写回文件 {path} 读取/解析失败"
                            f"（{type(e).__name__}: {e}）")
    return entries


def _merge_writeback(prs, entries):
    """写回条目合并进开放 PR checks：按 pr 号挂载、或 head_sha 与
    当前头对齐时挂载；挂载不等于计入当前头——旧头/无头条目原样
    保留其 head_sha（无头为空），由 derive 判读层按头绑定落
    unknown（合并门挂起），不许在此替无头条目补当前头、也不许
    丢弃无头条目退回 mergeable_state 落 green。精确 check-runs
    已有同名检查时不覆盖（精确优先），写回补缺；checks=None 且
    有写回条目时以写回为检查面（checks_error 保留披露精确读数
    缺失原因）。"""
    for pr in prs.values():
        if pr.get("state") != "open":
            continue
        mine = [e for e in entries if e["repo"] == pr["repo"] and (
            e["pr"] == pr["number"]
            or (e["head_sha"] and pr.get("head_sha")
                and (pr["head_sha"].startswith(e["head_sha"])
                     or e["head_sha"].startswith(pr["head_sha"]))))]
        if not mine:
            continue
        as_checks = [{
            "name": e["check"], "status": e["status"],
            "conclusion": e["conclusion"], "head_sha": e["head_sha"],
            "at": e["at"], "source": "writeback", "url": "",
            "id": e.get("id"),
        } for e in mine]
        if pr.get("checks") is None:
            pr["checks"] = as_checks
        else:
            have = {c.get("name") for c in pr["checks"]}
            pr["checks"] = pr["checks"] + [c for c in as_checks
                                           if c["name"] not in have]


def _refresh_ci(meter, prs, listed, repo_list, degraded,
                max_workers):
    """开放 PR check-runs 刷新 + world-ci 写回合并；返回
    ci_writeback 全集。列仓失败的仓整段跳过保留旧事实。"""
    # CI 事实刷新（check_green 全量）：成功列仓的开放 PR 逐张刷
    # check-runs＋各仓 world-ci 写回合并。列仓失败的仓整段跳过，
    # 保留旧事实（与增量降级同口径，不拿半截读数覆盖）。
    open_prs = [pr for pr in prs.values()
                if pr.get("state") == "open" and pr["repo"] in listed]
    # check-runs 每仓只探第一张（by940528-sudo/muse-ops#452）：令牌无 Checks 权限
    # 是仓级事实，逐 PR 重试 403 纯烧共享池（实测一轮 13 次全
    # 403）。探针按仓序/号序确定性先行；探针 401/403 后本仓
    # 其余 PR 直接记同一错误，权限恢复下轮探针即发现；探针
    # 成功才并发刷其余。判读层对 checks=None＋error 的退路
    # （mergeable_state/writeback）不变，不卡单。
    by_repo = {}
    for pr in sorted(open_prs,
                     key=lambda p: (str(p["repo"]), p["number"])):
        by_repo.setdefault(pr["repo"], []).append(pr)
    rest_prs = []
    for repo in sorted(by_repo, key=str):
        first, others = by_repo[repo][0], by_repo[repo][1:]
        _fetch_checks(meter, first)
        if first.get("checks_error") in ("401", "403"):
            for pr in others:
                pr["checks"] = None
                pr["checks_error"] = first["checks_error"]
                pr["checks_head_sha"] = pr.get("head_sha") or ""
        else:
            rest_prs += others
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        list(pool.map(lambda pr: _fetch_checks(meter, pr), rest_prs))
    ci_writeback = []
    for repo in repo_list:
        if repo in listed:
            ci_writeback += _fetch_writeback(meter, repo, degraded)
    ci_writeback.sort(key=lambda e: (e["repo"], e["check"],
                                     e["pr"] or 0, e["head_sha"]))
    _merge_writeback(prs, ci_writeback)
    return ci_writeback


def _run_supplements(meter, jobs, decide_jobs, prs, branches,
                     per_repo, degraded, changed, max_workers):
    """变更 PR 并发补取 + decide 标记补取 + 合并收口
    （补取未齐压水位、mergeable_since、分支事实）。"""
    def supplement(job):
        _repo, pr, _old, _updated = job
        deg = []
        ok = _supplement_pr(meter, pr, deg)
        return ok, deg

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        results = list(pool.map(supplement, jobs))

    def supplement_decide(job):
        repo, fact = job
        deg = []
        try:
            key = ""
            for c in _comments(meter, repo, fact["number"]):
                m = re.search(r"<!-- clerk:(decide-default:[^>]+) -->",
                              c.get("body") or "")
                if m:
                    key = m.group(1)
            fact["decide_defaulted"] = bool(key)
            fact["decide_default_key"] = key
        except Exception as e:
            deg.append(f"{repo}#{fact['number']} decide 标记补取失败"
                       f"（{type(e).__name__}: {e}），义务暂不消解")
        return deg

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        for deg in pool.map(supplement_decide, decide_jobs):
            degraded += deg
    for (repo, pr, old, updated), (ok, deg) in zip(jobs, results):
        degraded += deg
        missing = _pr_missing(pr)
        if missing:
            # 补取未齐一律压水位：只靠 _pr_incomplete 判重试不够，
            # 水位越过该实体后下轮 since 根本重读不到它。失败
            # 形态已在 _supplement_pr 逐项出声；请求成功但字段
            # 未齐（mergeable 未算完/详情字段空）在此补出声。
            if ok:
                degraded.append(
                    f"{repo}#{pr['number']} PR 补取未齐"
                    f"（{'/'.join(missing)}），水位压住下轮重试")
            info = per_repo[repo]
            if not info["hold_at"] or updated < info["hold_at"]:
                info["hold_at"] = updated
        if old and old.get("mergeable") != pr["mergeable"]:
            pr["mergeable_since"] = updated
        elif pr["mergeable"] in ("dirty", "conflicting") \
                and not pr["mergeable_since"]:
            pr["mergeable_since"] = updated
        prs[(repo, pr["number"])] = pr
        changed["prs"] += 1
        if pr["head_branch"]:
            branches[(repo, pr["head_branch"])] = {
                "repo": repo, "branch": pr["head_branch"],
                "head_sha": pr["head_sha"],
                "head_pushed_at": pr["head_pushed_at"]}


def _closed_at_backfill_repos(issues, prs, repo_list):
    """存量事实缺 closed_at 键的仓：增量水位永不重读窗外
    老关单，只补新事实修不好存量，该仓本轮改全量列表一次
    （state=all 分页，零逐实体补取），回填后键齐、下轮回
    增量。"""
    return {repo for repo in repo_list
            if any("closed_at" not in e
                   for e in list(issues.values())
                   + list(prs.values())
                   if e.get("repo") == repo)}


def _converge_closed_at(issues, prs, repos):
    """全量列表仍查不到的存量实体置空键收敛，不每轮重复
    全量（空＝关闭时刻 unknown，判读侧披露）。"""
    for e in list(issues.values()) + list(prs.values()):
        if e.get("repo") in repos and "closed_at" not in e:
            e["closed_at"] = ""


def _list_repos(meter, repo_list, watermarks, backfill_repos,
                degraded, max_workers):
    """并发拉各仓增量列表（回填仓全量）；单仓失败保留旧
    事实、水位不推进并 degraded 出声。"""
    def list_repo(repo):
        try:
            since = "" if repo in backfill_repos else _overlap_since(
                watermarks.get(repo) or "")
            return repo, _list_changed(meter, repo, since), None
        except Exception as e:
            return repo, None, e

    listed = {}
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        for repo, items, err in pool.map(list_repo, repo_list):
            if err is not None:
                degraded.append(f"{repo} 增量列表读取失败"
                                f"（{type(err).__name__}: {err}），"
                                f"保留旧事实、水位不推进")
            else:
                listed[repo] = items
    return listed


def _backfill_wanted(meter, wanted, listed, prs, issues, jobs,
                     decide_jobs, per_repo, degraded, changed):
    """板行 ref 差集回填（漏收自愈面）：wanted 中不在
    facts 的实体逐个直读 issues/{n} 补入——漏收已越过重叠窗
    （或列表可见性延迟超窗）时纯增量永不重读，claim 现查
    fail-closed 连续拒绝；直读不依赖列表可见性。只补本轮
    列表成功的仓（列表失败仓已 degraded、水位不推进，下轮
    重试）；实体不存在/读失败 degraded 出声不冒充已补，
    下轮仍在差集内自然重试。PR 走与增量同批补取 jobs。"""
    for repo, number in sorted({(r, n) for r, n in wanted or ()
                                 if isinstance(n, int)}):
        if repo not in listed or (repo, number) in prs \
                or (repo, number) in issues:
            continue
        try:
            status, item = meter("GET", repo, f"issues/{number}")
        except Exception as e:
            degraded.append(
                f"{repo}#{number} 板行引用实体回填读取失败"
                f"（{type(e).__name__}: {e}），下轮重试")
            continue
        if status != 200 or not isinstance(item, dict):
            degraded.append(
                f"{repo}#{number} 板行引用实体回填读取失败"
                f"（status={status}），facts 仍无此实体，下轮重试")
            continue
        updated = item.get("updated_at") or ""
        info = per_repo[repo]
        if updated > info["max_updated"]:
            info["max_updated"] = updated
        if "pull_request" in item:
            jobs.append((repo, _pr_fact(repo, item), None, updated))
        else:
            fact = _issue_fact(repo, item)
            issues[(repo, number)] = fact
            changed["issues"] += 1
            if fact["state"] == "open" and "decide_default" \
                    in (fact.get("body") or ""):
                decide_jobs.append((repo, fact))


def _advance_watermarks(per_repo, watermarks, now):
    """水位收口：补取未齐压到失败实体处（含）下轮重叠窗
    重读重试；单调不回退——重叠窗内旧实体未齐时 hold_at
    早于 prev 水位，靠未齐强制补取重试，不拖回水位扩大
    重读窗。无变更实体时水位取本轮时刻（若给了 now）。"""
    for repo, info in per_repo.items():
        if info["hold_at"]:
            watermarks[repo] = max(info["hold_at"],
                                   watermarks.get(repo) or "")
        elif info["max_updated"]:
            watermarks[repo] = info["max_updated"]
        elif now is not None:
            watermarks[repo] = _iso(now)


def fetch_facts(api, prev=None, repos=None, owner=OWNER, now=None,
                max_workers=8, wanted=None):
    """REST 增量取全仓 PR/Issue 事实：prev 为上一份快照
    dict（读 facts/watermarks），None 全量首拉；wanted 为
    [(repo_full, number)] 板行引用实体差集候选（不在 facts
    者直读回填）；有界并发、确定性收口。返回
    {facts, watermarks, degraded, rest, changed}。"""
    started = time.monotonic()
    meter = RestMeter(api)
    prev = prev or {}
    prev_facts = prev.get("facts") or {}
    prs = {(p.get("repo"), p.get("number")): dict(p)
           for p in prev_facts.get("prs") or []}
    issues = {(i.get("repo"), i.get("number")): dict(i)
              for i in prev_facts.get("issues") or []}
    branches = {(b.get("repo"), b.get("branch")): dict(b)
                for b in prev_facts.get("branches") or []}
    watermarks = dict(prev.get("watermarks") or {})
    degraded = []
    changed = {"prs": 0, "issues": 0}
    repo_list = repos if repos is not None else repo_fulls(owner)

    backfill_repos = _closed_at_backfill_repos(
        issues, prs, repo_list)
    listed = _list_repos(meter, repo_list, watermarks,
                         backfill_repos, degraded, max_workers)

    # 先判变更、攒补取任务；补取并发跑，合并按仓序确定性收口。
    jobs = []       # (repo, pr dict, old dict|None, updated)
    decide_jobs = []  # (repo, issue fact)：decide 标记补取（3D）
    per_repo = {}   # repo -> {max_updated, hold_at}
    for repo in repo_list:
        if repo not in listed:
            continue
        since = watermarks.get(repo) or ""
        info = per_repo[repo] = {"max_updated": since, "hold_at": ""}
        for item in listed[repo]:
            number = item.get("number")
            updated = item.get("updated_at") or ""
            if number is None:
                degraded.append(f"{repo} 列表条目缺 number，跳过")
                continue
            if updated > info["max_updated"]:
                info["max_updated"] = updated
            if "pull_request" in item:
                old = prs.get((repo, number))
                if (old and old.get("updated_at") == updated
                        and not _pr_incomplete(old)):
                    if "closed_at" not in old:  # 存量回填
                        old["closed_at"] = item.get("closed_at") or ""
                    continue  # 水位边界重读且补取已齐：去重零补取
                pr = _pr_fact(repo, item)
                if old and old.get("mergeable_since"):
                    pr["mergeable_since"] = old["mergeable_since"]
                jobs.append((repo, pr, old, updated))
            else:
                old = issues.get((repo, number))
                if old and old.get("updated_at") == updated:
                    if "closed_at" not in old:  # 存量回填
                        old["closed_at"] = item.get("closed_at") or ""
                    continue
                fact = _issue_fact(repo, item)
                issues[(repo, number)] = fact
                changed["issues"] += 1
                # decide 合同单补取默认生效标记（3D）：正文带
                # decide_default 的开放单才付一次评论读数，标记
                # 在册 -> derive 消解 decide 义务（文员执行留痕
                # 的消解面）；无 decide 字段的单零新增 REST。
                if fact["state"] == "open" and "decide_default" \
                        in (fact.get("body") or ""):
                    decide_jobs.append((repo, fact))

    _backfill_wanted(meter, wanted, listed, prs, issues, jobs,
                     decide_jobs, per_repo, degraded, changed)

    # 存量快照缺键强制补取一次（板行 3470 必改 2）：prev 中
    # _pr_incomplete 的开放 PR 即使本轮 since 列表未返回也补取，
    # 补齐后下轮零补取；只补缺键存量、一次收敛。
    _job_keys = {(j[0], j[1].get("number")) for j in jobs}
    for (repo, number), old in sorted(prs.items(),
                                      key=lambda kv: (str(kv[0][0]),
                                                      kv[0][1] or 0)):
        if repo not in listed or (repo, number) in _job_keys:
            continue
        if old.get("state") == "open" and _pr_incomplete(old):
            pr = dict(old)
            jobs.append((repo, pr, old, old.get("updated_at") or ""))

    _converge_closed_at(issues, prs, backfill_repos & set(listed))
    _run_supplements(meter, jobs, decide_jobs, prs, branches,
                     per_repo, degraded, changed, max_workers)
    _advance_watermarks(per_repo, watermarks, now)
    ci_writeback = _refresh_ci(meter, prs, listed, repo_list,
                               degraded, max_workers)
    facts = {
        "prs": [prs[k] for k in sorted(prs, key=lambda k: (str(k[0]), k[1]))],
        "ci_writeback": ci_writeback,
        "issues": [issues[k] for k in
                   sorted(issues, key=lambda k: (str(k[0]), k[1]))],
        "branches": [branches[k] for k in
                     sorted(branches, key=lambda k: (str(k[0]), str(k[1])))],
    }
    rest = meter.metrics()
    rest["changed"] = changed
    rest["elapsed_ms"] = int((time.monotonic() - started) * 1000)
    return {"facts": facts, "watermarks": watermarks,
            "degraded": sorted(degraded), "rest": rest,
            "unknown_repos": sorted(
                r for r in repo_list if r not in listed),
            "changed": changed}


# ---------------------------------------------------------------- git 读板戳

