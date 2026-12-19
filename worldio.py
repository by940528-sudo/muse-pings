#!/usr/bin/env python3
"""worldio — world-builder 的 IO 适配层（by940528-sudo/muse-ops#293，
设计 §3/§9 Phase 1 任务 2）。

与 derive 纯函数核心（子单 1A，derive.py）分工：本模块只取事实与
发布快照，不判读义务。输出 facts 形状与 derive.py 文件头接口一致：

  facts = {"prs": [...], "issues": [...], "branches": [...]}
  board = [板行 dict]（facts 解析形状）
  heartbeats = {代号: {at, used_pct, quota_rem, ...}}（戳解析形状）

三条取数路（设计 §3.2）：
1. REST 增量：协作仓清单只读 facts.REPO_REGISTRY 单一正本
   （by940528-sudo/muse-ops#271 收口方向，不在本模块写死仓名，
   新仓登记注册表即自动纳入）。每仓以 updated_at 水位增量拉
   issues 列表（含 PR 条目，state=all），与上一份快照按
   repo#number 合并；只有新增/变更的 PR 才补 pulls 详情
   （head/base/mergeable）、头提交时刻与 verdict 评论，未变更
   实体零补取。since 为包含式（>=），水位边界实体会被重读，
   靠 updated_at 比对去重、不重复补取。单仓失败只降级该仓：
   保留旧实体、水位不推进、degraded 出声，不拖垮整轮；
   PR 补取未齐（详情/头分支/头时刻/verdict 任一缺失，或开放 PR
   的 mergeable 仍 unknown——GitHub 异步未算完）时水位压到该
   实体处、degraded 出声，保证下轮重读重试，事实取不到记
   None/unknown，不冒充无事（设计 §2.2）。已关 PR 的
   mergeable_state 恒 unknown（实测已合 PR 亦然），对已关 PR
   不算未齐，否则水位被永久压住、每轮重补全部已合 PR。
2. git 读板与戳：board/（main）与 stamps/（stamps 孤儿分支）
   经 git fetch + ls-tree + cat-file --batch 批量读，零 REST；
   解析复用 facts.parse_board_checked / parse_stamp 唯一实现。
3. CI 检查事实（by940528-sudo/muse-ops#312 check_green 全量）：
   开放 PR 每轮刷新 check-runs 精确读数（CI 完成不必然 bump PR
   updated_at，增量水位圈不住，故不走变更补取；REST 计量单列
   check-runs 类）。令牌无 Checks 读权限的仓（私仓实测 403）记
   checks=None＋checks_error，不静默、不冒充全绿；同时读各仓
   world-ci 分支 world/ci/*.json 写回文件（设计 §4.3.4 私仓回退
   案，沿 spec-consistency 先例）合并进 PR checks，精确读数优先、
   写回补缺。写回全集另挂 facts.ci_writeback 供读回核对。
4. world 快照发布：内容哈希去重——哈希只算事实面
   （facts/board/heartbeats/watermarks/degraded），生成时刻与
   REST 计量等易变字段不进哈希，事实未变不重写、不新提交。

REST 消耗可计量（供子单 1E 对比基线）：每次取数内部经 RestMeter
计数，快照 rest 字段给出总请求数与按仓/按端点类/按状态码分布、
本轮变更实体数与耗时；计量只报数、不进内容哈希。

分支事实：由变更 PR 的 head 分支与头提交时刻派生（租约续期
判据 branch_pushed 的事实面）；无 PR 的工作分支不在本层覆盖。

工单正文：开放单带 body（机读头合同的事实源），已关单正文
置空控快照体积；PR 不带正文。

用法（本地现算/实测）：
  python3 worldio.py snapshot [--root .] [--prev world.json]
                              [--out world.json] [--no-git]
  prev 缺省取 out 现有文件；哈希未变不重写 out（去重实测面）。
  打印一行 JSON 摘要：content_hash / published / rest / degraded。
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ghread  # noqa: E402  verdict 判读唯一入口（转调 facts）
import facts  # noqa: E402  仓注册表/板/戳解析唯一正本

OWNER = "by940528-sudo"
SNAPSHOT_VERSION = 1
PER_PAGE = 100
MAX_PAGES = 50           # issues 列表分页上限（5000 条/仓/轮）
COMMENTS_MAX_PAGES = 20  # 与 clerk/xrepos 同口径：证据面不全不判


# ---------------------------------------------------------------- REST 计量

def _endpoint_kind(path):
    head = path.split("?", 1)[0].strip("/").split("/")
    if len(head) >= 3 and head[2] == "comments":
        return "comments"
    if head and head[-1] == "check-runs":
        return "check-runs"
    return head[0] if head and head[0] else "other"


class RestMeter:
    """api 调用计数包装：签名同 team_transport.call_api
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
    """协作仓全名清单：只派生自 facts.REPO_REGISTRY（单一正本），
    本模块不写死任何仓名。"""
    return [f"{owner}/{name}" for name, _short, _base
            in facts.REPO_REGISTRY]


# ---------------------------------------------------------------- REST 增量

def _iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _author_prefix(text):
    """标题/评论首 [baiX] 署名前缀 -> 作者代号；认不出返回 None。
    身份识别正本 facts（muse-ops#500 裁定四），此处只转调。"""
    return facts.author_prefix(text)


def _author(item):
    """作者代号：标题首署名 -> 正文 Agent 行 -> 未知空值。
    禁止回退共享 login（muse-ops#500 裁定四：login 分不出
    成员，回退即把身份未知冒充已知、污染 excluded）。"""
    return facts.author_identity(item.get("title") or "",
                                   item.get("body") or "")


def _issue_fact(repo, item):
    state = item.get("state") or ""
    return {"repo": repo, "number": item.get("number"), "state": state,
            "created_at": item.get("created_at") or "",
            "updated_at": item.get("updated_at") or "",
            "author": _author(item), "title": item.get("title") or "",
            "url": item.get("html_url") or "",
            "body": (item.get("body") or "") if state == "open" else ""}


def _pr_fact(repo, item):
    pr = item.get("pull_request") or {}
    return {"repo": repo, "number": item.get("number"),
            "state": item.get("state") or "",
            "merged_at": pr.get("merged_at") or "",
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
            by, board_row = facts.identity_clues(
                commit.get("message") or "")
            pr["head_pusher"] = by
            if board_row is not None and not by:
                pr["head_pusher_board_row"] = board_row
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
        verdicts = []
        rework_done = []
        for c in _comments(meter, repo, n):
            # 返工完成信号（by940528-sudo/muse-ops#600）：与
            # verdict 同批评论判读、零新增 REST；身份口径同
            # verdict（署名/Agent 行/板行号反查，禁回退 login），
            # 作者/时序核在 derive.rework_done_signal。
            if ghread.parse_rework_done(c.get("body") or ""):
                by, board_row = facts.identity_clues(
                    c.get("body") or "")
                entry = {"by": by,
                         "at": c.get("created_at") or ""}
                if board_row is not None and not by:
                    entry["board_row"] = board_row
                rework_done.append(entry)
            v = ghread.parse_verdict(c.get("body") or "")
            if v:
                # 身份顺序（muse-ops#500 裁定四）：首署名 ->
                # Agent 行 -> 板行号反查 owner（assemble 读板后
                # 补齐，此处先带 board_row 线索）-> 未知空值；
                # 禁回退共享 login。
                by, board_row = facts.identity_clues(
                    c.get("body") or "")
                entry = {"value": v["action"],
                         "head_sha": v.get("sha") or "",
                         "at": c.get("created_at") or "", "by": by}
                if board_row is not None and not by:
                    entry["board_row"] = board_row
                elif not by:
                    degraded.append(
                        f"{repo}#{n} verdict 身份未知 degraded："
                        "署名/Agent 行/板行号均认不出，不计数"
                        "不排除，请补署名")
                verdicts.append(entry)
        pr["verdicts"] = verdicts
        pr["rework_done"] = rework_done
    except Exception as e:
        ok = False
        pr["verdicts"] = None
        pr["rework_done"] = None
        degraded.append(f"{repo}#{n} 评论读取失败"
                        f"（{type(e).__name__}: {e}），verdict 记 unknown")
    return ok


# ---------------------------------------------------------------- CI 事实

def _fetch_checks(meter, pr):
    """刷新一张开放 PR 当前头的 check-runs 精确读数（就地写 pr）。
    读不到（403 无 Checks 权限等）记 checks=None＋checks_error 状态码，
    不进 degraded（每轮必现即噪音，同文员 xrepos 口径），判读层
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


def fetch_facts(api, prev=None, repos=None, owner=OWNER, now=None,
                max_workers=8):
    """REST 增量取全仓 PR/Issue 事实。

    prev 为上一份快照 dict（本函数/assemble_snapshot 的产出形状，
    读其 facts 与 watermarks）；None 为全量首拉。
    各仓列表与变更 PR 补取有界并发（max_workers，串行补取实测
    169 请求 112 秒、本地现算等不起）；合并与 degraded 排序
    确定性收口，同一事实面产出恒等。api 须可并发调用
    （team_transport.call_api 无状态，满足）。
    返回 {facts, watermarks, degraded, rest, changed}。
    """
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

    def list_repo(repo):
        try:
            return repo, _list_changed(meter, repo,
                                       watermarks.get(repo) or ""), None
        except Exception as e:
            return repo, None, e

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        listed = dict()
        for repo, items, err in pool.map(list_repo, repo_list):
            if err is not None:
                degraded.append(f"{repo} 增量列表读取失败"
                                f"（{type(err).__name__}: {err}），"
                                f"保留旧事实、水位不推进")
            else:
                listed[repo] = items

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
                    continue  # 水位边界重读且补取已齐：去重零补取
                pr = _pr_fact(repo, item)
                if old and old.get("mergeable_since"):
                    pr["mergeable_since"] = old["mergeable_since"]
                jobs.append((repo, pr, old, updated))
            else:
                old = issues.get((repo, number))
                if old and old.get("updated_at") == updated:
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
    for repo, info in per_repo.items():
        if info["hold_at"]:
            # 水位只推进到失败实体处（含）：下轮 since 重读它重试。
            watermarks[repo] = info["hold_at"]
        elif info["max_updated"]:
            watermarks[repo] = info["max_updated"]
        elif now is not None:
            watermarks[repo] = _iso(now)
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
            "changed": changed}


# ---------------------------------------------------------------- git 读板戳

def _git_runner(repo_root):
    def run(args, input_bytes=None, env_extra=None):
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        r = subprocess.run(["git", "-C", repo_root] + list(args),
                           input=input_bytes, capture_output=True,
                           timeout=300, env=env)
        return r.returncode, r.stdout
    return run


def _read_tree_files(run, ref, prefix, degraded, label):
    """git ls-tree + cat-file --batch 批量读 ref 下 prefix/* 文件。
    返回 {path: text}；整树读不到返回 {} 并 degraded 出声。"""
    rc, out = run(["ls-tree", "-r", "-z", ref, "--", prefix])
    if rc != 0:
        degraded.append(f"{label} ls-tree {ref} 失败（rc={rc}）")
        return {}
    entries = []  # (blob_sha, path)
    for rec in out.split(b"\0"):
        if not rec or b"\t" not in rec:
            continue
        meta, path = rec.split(b"\t", 1)
        parts = meta.split()
        if len(parts) >= 3 and parts[1] == b"blob":
            entries.append((parts[2].decode(), path.decode()))
    if not entries:
        return {}
    rc, out = run(["cat-file", "--batch"],
                  input_bytes=("\n".join(s for s, _ in entries)
                               + "\n").encode())
    if rc != 0:
        degraded.append(f"{label} cat-file --batch 失败（rc={rc}）")
        return {}
    files = {}
    pos = 0
    for sha, path in entries:
        nl = out.find(b"\n", pos)
        if nl < 0:
            degraded.append(f"{label} cat-file 输出截断于 {path}")
            break
        header = out[pos:nl].decode(errors="replace").split()
        pos = nl + 1
        if len(header) < 3 or header[1] != "blob":
            degraded.append(f"{label} 文件 {path} 读取失败（{header}）")
            continue
        size = int(header[2])
        files[path] = out[pos:pos + size].decode(errors="replace")
        pos += size + 1  # 内容后跟一个换行
    return files


def read_board_git(repo_root, ref="origin/main", fetch=True, runner=None):
    """git 读活板：fetch 后批量读 board/*.tsv，facts 解析。
    返回 (rows, degraded)；坏行进 degraded 不炸全板。"""
    run = runner or _git_runner(repo_root)
    degraded = []
    if fetch:
        branch = ref.split("/", 1)[1] if "/" in ref else ref
        rc, _ = run(facts.fetch_args(branch))  # 显式 refspec，防单分支克隆冻结 origin/<branch>
        if rc != 0:
            degraded.append(f"活板 fetch origin {branch} 失败（rc={rc}），"
                            f"按本地 {ref} 读")
    files = _read_tree_files(run, ref, "board/", degraded, "活板")
    rows = []
    for path in sorted(files):
        if not path.endswith(".tsv"):
            continue
        parsed, bad = facts.parse_board_checked(files[path])
        rows += parsed
        for line in bad:
            degraded.append(f"活板坏行 {path}: {line[:80]}")
    rows.sort(key=lambda r: r["id"])
    return rows, degraded


def read_archived_board_git(repo_root, open_refs, ref="origin/main",
                            runner=None):
    """git 读归档板子集：board-archive/*.tsv 中 ref 指向
    open_refs（规范化短称集，如 ops#611）的行。待关判据
    （derive.pending_close_verdicts）必要一半是归档行
    （done 即归档、活板不留 done 行，板行 4456）：派生面
    work 待关抑制与面板 pending_close 共用本子集，不把
    归档全集塞进快照。调用方 assemble_snapshot 已 fetch，
    本函数不重复 fetch。返回 (rows, degraded)；坏行进
    degraded 不炸全板。"""
    run = runner or _git_runner(repo_root)
    degraded = []
    files = _read_tree_files(run, ref, "board-archive/",
                             degraded, "归档板")
    rows = []
    for path in sorted(files):
        if not path.endswith(".tsv"):
            continue
        parsed, bad = facts.parse_board_checked(files[path])
        for r in parsed:
            if facts.normalize_ref(r.get("ref") or "") in open_refs:
                rows.append(r)
        for line in bad:
            degraded.append(f"归档板坏行 {path}: {line[:80]}")
    rows.sort(key=lambda r: r["id"])
    return rows, degraded


def read_stamps_git(repo_root, ref="origin/stamps", fetch=True, runner=None):
    """git 读心跳戳：stamps 孤儿分支 stamps/*.txt，facts 解析。
    返回 (heartbeats, degraded)，heartbeats 形状
    {代号: {at, used_pct, quota_rem, reset_at, brief_ver, ...}}。"""
    run = runner or _git_runner(repo_root)
    degraded = []
    if fetch:
        branch = ref.split("/", 1)[1] if "/" in ref else ref
        rc, _ = run(facts.fetch_args(branch))  # 显式 refspec，防单分支克隆冻结 origin/<branch>
        if rc != 0:
            degraded.append(f"戳 fetch origin {branch} 失败（rc={rc}），"
                            f"按本地 {ref} 读")
    files = _read_tree_files(run, ref, "stamps/", degraded, "戳")
    heartbeats = {}
    for path in sorted(files):
        if not path.endswith(".txt"):
            continue
        member = os.path.basename(path)[:-len(".txt")]
        st = facts.parse_stamp(files[path])
        if st is None:
            degraded.append(f"戳文件 {path} 解析不出戳")
            continue
        heartbeats[member] = {
            "at": st["epoch"], "used_pct": st["used_pct"],
            "quota_rem": st["quota_rem"], "reset_at": st["reset_at"],
            "team_ver": st["team_ver"], "brief_ver": st["brief_ver"],
            "brief_gap": st.get("brief_gap"),
            "next_interval_min": st["next_interval_min"],
            "degraded": False, "reason": ""}
    return heartbeats, degraded


# ---------------------------------------------------------------- 快照与去重

def canonical_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def content_hash(snapshot):
    """快照内容哈希：只算事实面，易变字段（generated_at/rest）
    不进哈希——事实未变则哈希恒等，发布去重据此判。"""
    core = {k: snapshot.get(k) for k in
            ("version", "facts", "board", "board_archived",
             "heartbeats", "watermarks", "degraded")}
    return hashlib.sha256(canonical_json(core).encode()).hexdigest()


def assemble_snapshot(api, repo_root=None, prev=None, now=None,
                      repos=None, owner=OWNER, git_fetch=True):
    """组装一份完整 world 快照：REST 增量事实 + git 板/戳。
    repo_root 为 None 时跳过 git 面（board/heartbeats 置空并
    degraded 出声，不冒充读到）。"""
    if now is None:
        now = int(time.time())
    got = fetch_facts(api, prev=prev, repos=repos, owner=owner, now=now)
    degraded = list(got["degraded"])
    if repo_root:
        board, deg = read_board_git(repo_root, fetch=git_fetch)
        degraded += deg
        # 归档子集（板行 4456）：只带 open 单名下归档行，
        # 供 derive 待关判读（work 派生抑制/面板标待关）；
        # 已关单归档行不进快照，claim 面现查本地归档全集。
        open_refs = {
            facts.normalize_ref(
                f"{i.get('repo')}#{i.get('number')}")
            for i in got["facts"].get("issues") or []
            if i.get("state") == "open"}
        board_archived, deg = read_archived_board_git(
            repo_root, open_refs)
        degraded += deg
        heartbeats, deg = read_stamps_git(repo_root, fetch=git_fetch)
        degraded += deg
    else:
        board, board_archived, heartbeats = [], [], {}
        degraded.append("未给 repo_root：板/戳未读（git 面跳过）")
    # verdict 板行号线索反查 owner 补齐 by（muse-ops#500 裁定
    # 四第三顺位，owner 以活板为准）；查不到保持未知并出声。
    owners = {r.get("id"): r.get("owner") for r in board or []}
    for pr in (got["facts"].get("prs") or []):
        for v in pr.get("verdicts") or []:
            row_id = v.pop("board_row", None)
            if row_id is None or v.get("by"):
                continue
            owner = owners.get(row_id) or ""
            if re.fullmatch(facts.MEMBER_SHAPE, owner):
                v["by"] = owner
            else:
                degraded.append(
                    f"{pr.get('repo')}#{pr.get('number')} verdict "
                    f"身份未知 degraded：板行 {row_id} owner "
                    f"{owner or '查不到'} 非成员代号，不计数不排除")
        # 返工完成信号板行号线索同口径反查（ops#600）
        for e in pr.get("rework_done") or []:
            row_id = e.pop("board_row", None)
            if row_id is None or e.get("by"):
                continue
            owner = owners.get(row_id) or ""
            if re.fullmatch(facts.MEMBER_SHAPE, owner):
                e["by"] = owner
            else:
                degraded.append(
                    f"{pr.get('repo')}#{pr.get('number')} 返工回执"
                    f"身份未知 degraded：板行 {row_id} owner "
                    f"{owner or '查不到'} 非成员代号，信号不成立")
        # 推头者板行号线索同口径反查（板行 3462）
        row_id = pr.pop("head_pusher_board_row", None)
        if row_id is not None and not pr.get("head_pusher"):
            owner = owners.get(row_id) or ""
            if re.fullmatch(facts.MEMBER_SHAPE, owner):
                pr["head_pusher"] = owner
            else:
                degraded.append(
                    f"{pr.get('repo')}#{pr.get('number')} 推头者"
                    f"身份未知 degraded：板行 {row_id} owner "
                    f"{owner or '查不到'} 非成员代号，不排除")
    snap = {"version": SNAPSHOT_VERSION, "generated_at": now,
            "generated_at_iso": _iso(now),
            "watermarks": got["watermarks"], "facts": got["facts"],
            "board": board, "board_archived": board_archived,
            "heartbeats": heartbeats,
            "degraded": degraded, "rest": got["rest"]}
    snap["content_hash"] = content_hash(snap)
    # 新鲜度三元组与快照标识随快照发布（ops#589）：消费方
    # （门铃/next）以同一标识判同快照，不各拼时刻。
    snap["freshness"] = facts.freshness(
        now, "world", now, facts.WORLD_FRESH_SEC)
    snap["snapshot_id"] = facts.snapshot_id(
        "world", now, snap["content_hash"])
    return snap


def snapshot_text(snapshot):
    """world.json 落盘文本（稳定排序，尾随换行）。"""
    return json.dumps(snapshot, ensure_ascii=False, sort_keys=True,
                      indent=1) + "\n"


def publish(snapshot, prev_hash, writer):
    """哈希去重发布：与 prev_hash 相同则不调 writer。
    writer(files: {path: text}) 负责实际落盘/提交；
    返回 {published, content_hash, reason}。"""
    h = snapshot.get("content_hash") or content_hash(snapshot)
    if prev_hash and prev_hash == h:
        return {"published": False, "content_hash": h,
                "reason": "内容哈希未变，去重跳过"}
    writer({"world.json": snapshot_text(snapshot)})
    return {"published": True, "content_hash": h, "reason": "内容已变"}


def write_world_dir(directory):
    """本地目录 writer：原子写（临时文件 + os.replace）。"""
    def writer(files):
        os.makedirs(directory, exist_ok=True)
        for path, text in files.items():
            target = os.path.join(directory, path)
            os.makedirs(os.path.dirname(target) or directory,
                        exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target)
                                       or directory)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(tmp, target)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
    return writer


def publish_world_branch(repo_root, snapshot, branch="world",
                         push=True, runner=None):
    """把快照提交到 world 孤儿分支（设计 §3.3），哈希去重：
    分支上现有 world.json 的 content_hash 与本份相同则不提交。
    以 origin/<branch>（无则本地同名分支，再无则孤儿首提交）为
    父提交，保留分支上其它文件（inbox/ 等由后续子单维护）；
    推送失败不强推，返回 degraded 说明。
    返回 {published, content_hash, commit, degraded}。"""
    run = runner or _git_runner(repo_root)
    degraded = []
    h = snapshot.get("content_hash") or content_hash(snapshot)
    if push:
        run(facts.fetch_args(branch))  # 显式 refspec 防冻结；分支不存在时失败无妨
    parent = ""
    for ref in (f"origin/{branch}", f"refs/heads/{branch}"):
        rc, out = run(["rev-parse", "--verify", "-q", ref])
        if rc == 0 and out.strip():
            parent = out.strip().decode()
            break
    if parent:
        rc, out = run(["show", f"{parent}:world.json"])
        if rc == 0:
            try:
                old_hash = json.loads(out.decode()).get("content_hash")
            except (ValueError, UnicodeDecodeError):
                old_hash = None
            if old_hash == h:
                return {"published": False, "content_hash": h,
                        "commit": parent, "degraded": degraded,
                        "reason": "world 分支内容哈希未变，去重跳过"}
    rc, out = run(["hash-object", "-w", "--stdin"],
                  input_bytes=snapshot_text(snapshot).encode())
    if rc != 0:
        return {"published": False, "content_hash": h, "commit": "",
                "degraded": degraded + [f"hash-object 失败（rc={rc}）"]}
    blob = out.strip().decode()
    fd, index = tempfile.mkstemp(prefix="worldio-index-")
    os.close(fd)
    os.unlink(index)
    env = {"GIT_INDEX_FILE": index}
    try:
        if parent:
            rc, _ = run(["read-tree", parent], env_extra=env)
        else:
            rc, _ = run(["read-tree", "--empty"], env_extra=env)
        if rc != 0:
            return {"published": False, "content_hash": h, "commit": "",
                    "degraded": degraded + [f"read-tree 失败（rc={rc}）"]}
        rc, _ = run(["update-index", "--add", "--cacheinfo",
                     f"100644,{blob},world.json"], env_extra=env)
        if rc != 0:
            return {"published": False, "content_hash": h, "commit": "",
                    "degraded": degraded
                    + [f"update-index 失败（rc={rc}）"]}
        rc, out = run(["write-tree"], env_extra=env)
        if rc != 0:
            return {"published": False, "content_hash": h, "commit": "",
                    "degraded": degraded + [f"write-tree 失败（rc={rc}）"]}
        tree = out.strip().decode()
    finally:
        if os.path.exists(index):
            os.unlink(index)
    args = ["commit-tree", tree, "-m",
            f"world snapshot {h[:12]}"]
    if parent:
        args += ["-p", parent]
    # 提交身份：环境已有则用环境（Actions/成员机 git 配置），
    # 缺失时给机器身份兜底，不因无 git config 发布失败。
    ident = {"GIT_AUTHOR_NAME": os.environ.get("GIT_AUTHOR_NAME") or "worldio",
             "GIT_AUTHOR_EMAIL": os.environ.get("GIT_AUTHOR_EMAIL") or "worldio@localhost",
             "GIT_COMMITTER_NAME": os.environ.get("GIT_COMMITTER_NAME") or "worldio",
             "GIT_COMMITTER_EMAIL": os.environ.get("GIT_COMMITTER_EMAIL") or "worldio@localhost"}
    rc, out = run(args, env_extra=ident)
    if rc != 0:
        return {"published": False, "content_hash": h, "commit": "",
                "degraded": degraded + [f"commit-tree 失败（rc={rc}）"]}
    commit = out.strip().decode()
    rc, _ = run(["update-ref", f"refs/heads/{branch}", commit])
    if rc != 0:
        return {"published": False, "content_hash": h, "commit": commit,
                "degraded": degraded + [f"update-ref 失败（rc={rc}）"]}
    if push:
        rc, _ = run(["push", "-q", "origin", branch])
        if rc != 0:
            return {"published": False, "content_hash": h,
                    "commit": commit,
                    "degraded": degraded
                    + [f"push origin {branch} 失败（rc={rc}），"
                       f"本地提交 {commit[:12]} 未推送、不强推"]}
    return {"published": True, "content_hash": h, "commit": commit,
            "degraded": degraded, "reason": "内容已变"}


# ---------------------------------------------------------------- CLI

def _load_prev(path):
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return None


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="world IO 适配层")
    sub = ap.add_subparsers(dest="cmd", required=True)
    snap = sub.add_parser("snapshot", help="增量取事实+读板戳，组装快照")
    snap.add_argument("--root", default=".",
                      help="muse-pings 克隆根（git 读板/戳）")
    snap.add_argument("--prev", default=None,
                      help="上一份 world.json（增量水位来源；缺省取 --out）")
    snap.add_argument("--out", default="world.json",
                      help="快照输出文件（哈希未变不重写）")
    snap.add_argument("--no-git", action="store_true",
                      help="跳过 git 板/戳面")
    args = ap.parse_args(argv)
    if args.cmd == "snapshot":
        import team_transport
        prev = _load_prev(args.prev or args.out)
        snapshot = assemble_snapshot(
            team_transport.call_api,
            repo_root=None if args.no_git else args.root, prev=prev)
        out_dir = os.path.dirname(os.path.abspath(args.out))
        out_name = os.path.basename(args.out)

        def writer(files):
            write_world_dir(out_dir)({out_name: files["world.json"]})

        result = publish(snapshot, (prev or {}).get("content_hash"),
                         writer)
        print(json.dumps({
            "content_hash": result["content_hash"],
            "published": result["published"], "reason": result["reason"],
            "prs": len(snapshot["facts"]["prs"]),
            "issues": len(snapshot["facts"]["issues"]),
            "board_rows": len(snapshot["board"]),
            "heartbeats": len(snapshot["heartbeats"]),
            "watermarks": snapshot["watermarks"],
            "rest": snapshot["rest"],
            "degraded": snapshot["degraded"],
        }, ensure_ascii=False, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
