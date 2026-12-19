#!/usr/bin/env python3
"""localfacts — 成员机零 REST 读的本地事实层（by940528-sudo/muse-ops#651）。

只有 Actions 读 GitHub 并把派生事实发布到 world 分支
（world.json facts: issues/prs/branches，含 verdicts/rework_done/
changed_files/checks/head_pusher）；成员机只 git fetch world 后
本地读。本模块把 world facts 适配成与 gh.transport.call_api
同签名的只读 api（(method, repo_full, path) -> (status, data)），
gh.entity/gh.xrepo 等查询面判据层不改口径、只换注入源。

fail-closed 口径：world.json 缺失/坏档/过期（超
facts.WORLD_FRESH_SEC）时 api 一律抛 LocalFactsError，
调用方按既有「读不到」路径拒绝/降级，不凭缺失放行、不回退
REST。非 GET 一律拒绝：成员写行走 store 单点，不经本层。
列表端点分页同 GitHub 语义（page 缺省 1、per_page 缺省 30
上限 100，统一 _paginate 切片）：消费方按 len<per_page 退出
的分页循环（team _open_pr_facts、gh.entity 评论/文件/check-runs）
靠此收敛，忽略分页会每页返全集致循环不退出（板行 4774）。
根目录解析与 team 本体 CLONE 同口径（ops#682）：显式 root
优先，其次 TEAM_CLONE、execsnap 注入的 TEAM_EXEC_ORIGIN
（快照子进程 __file__ 在临时目录，模块目录不是克隆），
最后模块所在目录；三者皆无/指错仍按上 fail-closed。
"""
import json
import os
import re
import subprocess
import time
from urllib.parse import parse_qs, unquote, urlsplit

import facts
import flags

WORLD_BRANCH = "world"
_CACHE = {}


class LocalFactsError(RuntimeError):
    pass


def _root(root=None):
    # 与 team CLONE 同序：TEAM_CLONE 显式优先，快照子进程认
    # TEAM_EXEC_ORIGIN 原目录（ops#682），模块目录兜底。
    return (root or flags.get("TEAM_CLONE")
            or flags.get("TEAM_EXEC_ORIGIN")
            or os.path.dirname(os.path.abspath(__file__)))


def _git(root, args, timeout=60):
    try:
        p = subprocess.run(["git", "-C", root] + list(args),
                           capture_output=True, timeout=timeout,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except Exception:
        return 1, b""
    return p.returncode, p.stdout


def load_world(root=None, now=None, fetch=True,
               fresh_sec=facts.WORLD_FRESH_SEC):
    """读 origin/world:world.json -> doc；缺失/坏档/过期抛
    LocalFactsError（fail-closed）。同进程缓存一份（成员命令
    一次性进程，判读面同快照不漂移）。"""
    root = _root(root)
    if root in _CACHE:
        return _CACHE[root]
    if fetch:
        _git(root, facts.fetch_args(WORLD_BRANCH))
    rc, out = _git(root, ["show", f"origin/{WORLD_BRANCH}:world.json"])
    if rc != 0 or not out:
        # 错误三分（板行 4980）：根目录非仓（快照目录误当克隆，
        # TEAM_CLONE/TEAM_EXEC_ORIGIN 未指向克隆）与仓内
        # origin/world 缺失处置不同，不再混报同一句。
        if _git(root, ["rev-parse", "--git-dir"])[0] != 0:
            raise LocalFactsError(
                f"world.json 本地读不到（根目录非 git 仓：{root}，"
                "TEAM_CLONE/TEAM_EXEC_ORIGIN 未指向克隆），"
                "成员侧零 REST 读不回退")
        raise LocalFactsError(
            "world.json 本地读不到（origin/world 未 fetch 或缺失），"
            "成员侧零 REST 读不回退，稍后重试")
    try:
        doc = json.loads(out.decode("utf-8", "replace"))
    except ValueError as e:
        raise LocalFactsError(f"world.json 解析失败：{e}")
    generated = doc.get("generated_at") if isinstance(doc, dict) else None
    now = int(time.time()) if now is None else now
    if not isinstance(generated, (int, float)) \
            or now - generated > fresh_sec:
        age = (now - generated) if isinstance(
            generated, (int, float)) else "unknown"
        raise LocalFactsError(
            f"world 快照过期/缺失（generated_at={generated}，"
            f"年龄 {age}s，新鲜线 {fresh_sec}s），成员侧零 REST "
            "读不回退，稍后重试")
    _CACHE[root] = doc
    return doc


def clear_cache():
    _CACHE.clear()


def _paginate(items, q):
    """列表切片同 GitHub 分页语义：page 缺省 1、per_page 缺省
    30 且上限 100（超限钳到 100，同 GitHub）；参数非整数或
    <1 抛 LocalFactsError（严格契约，不静默猜）。全部列表
    端点共用本单点，新列表端点必须经此切片。"""
    def _int(name, default):
        raw = (q.get(name) or [None])[0]
        if raw is None:
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise LocalFactsError(
                f"localfacts 分页参数非法：{name}={raw!r}")
        if value < 1:
            raise LocalFactsError(
                f"localfacts 分页参数非法：{name}={raw!r}")
        return value
    page = _int("page", 1)
    per_page = min(_int("per_page", 30), 100)
    start = (page - 1) * per_page
    return items[start:start + per_page]


class LocalFacts:
    """world facts 只读 api 适配。doc 可注入（夹具）；缺省现读
    本地 world.json。"""

    def __init__(self, doc=None, root=None, now=None):
        self.doc = doc if doc is not None else load_world(root, now=now)
        self.generated_at = self.doc.get("generated_at")
        facts = self.doc.get("facts") or {}
        self.issues = facts.get("issues") or []
        self.prs = facts.get("prs") or []
        self.branches = facts.get("branches") or []

    def _missing(self, repo, num):
        """实体不在 world facts 的 404（ops#683）：message 带
        generated_at 与缺失 ref，与「实体存在但非 PR」的普通
        Not Found 可区分，gh.entity 据此 fail-closed 带原因。"""
        return 404, {"message":
                     f"{repo}#{num} 不在 world facts"
                     f"（generated_at={self.generated_at}）"}

    # -- 实体查找 --
    def _issue(self, repo, num):
        for it in self.issues:
            if it.get("repo") == repo and it.get("number") == num:
                return it
        return None

    def _pr(self, repo, num):
        for it in self.prs:
            if it.get("repo") == repo and it.get("number") == num:
                return it
        return None

    @staticmethod
    def _issue_item(it, pr=None):
        out = {"number": it.get("number"), "state": it.get("state"),
               "title": it.get("title") or "",
               "body": it.get("body") or "",
               "created_at": it.get("created_at") or "",
               "updated_at": it.get("updated_at") or "",
               "closed_at": it.get("closed_at") or "",
               "html_url": it.get("url") or "",
               "user": {"login": it.get("author") or ""}}
        if pr is not None:
            out["pull_request"] = {
                "merged_at": pr.get("merged_at") or "",
                "url": pr.get("url") or ""}
            out["body"] = pr.get("body") or out["body"]
        return out

    @staticmethod
    def _pull_item(pr):
        merged_at = pr.get("merged_at") or ""
        mergeable = pr.get("mergeable")
        state = {"clean": "clean", "dirty": "dirty"}.get(
            mergeable, mergeable if isinstance(mergeable, str) else "")
        return {"number": pr.get("number"), "state": pr.get("state"),
                "title": pr.get("title") or "",
                "body": pr.get("body") or "",
                "created_at": pr.get("created_at") or "",
                "updated_at": pr.get("updated_at") or "",
                "closed_at": pr.get("closed_at") or merged_at or "",
                "merged_at": merged_at or None,
                "merged": bool(merged_at),
                "mergeable": (True if mergeable == "clean"
                              else False if mergeable == "dirty"
                              else None),
                "mergeable_state": state or "unknown",
                "draft": bool(pr.get("draft")),
                "html_url": pr.get("url") or "",
                "head": {"sha": pr.get("head_sha") or "",
                         "ref": pr.get("head_branch") or "",
                         "repo": {"full_name": pr.get("repo")}},
                "base": {"ref": pr.get("base_ref") or ""},
                "user": {"login": pr.get("author") or ""}}

    def _comments(self, repo, num, q=None):
        """评论面合成：world facts 只发布 verdict/rework 判读事实，
        按 facts.parse_verdict/parse_rework_done 可解析形态回放
        （署名行带 by，身份判读同口径）；其余评论不发布、
        成员侧判读不消费。"""
        pr = self._pr(repo, num)
        if pr is None:
            return 404, {"message": "Not Found"}
        out = []
        for v in pr.get("verdicts") or []:
            sha = (v.get("head_sha") or "")[:7]
            out.append({
                "body": f"[{v.get('by') or ''}] /verdict "
                        f"{v.get('value') or ''}"
                        + (f"@{sha}" if sha else "")
                        + " ｜ world facts 回放",
                "created_at": v.get("at") or "",
                "html_url": v.get("url") or ""})
        for e in pr.get("rework_done") or []:
            out.append({
                "body": f"[{e.get('by') or ''}] 返工交件（world facts 回放）",
                "created_at": e.get("at") or "",
                "html_url": e.get("url") or ""})
        out.sort(key=lambda c: c["created_at"])
        return 200, _paginate(out, q or {})

    def api(self, method, repo, path, body=None, timeout=None):
        if method != "GET":
            raise LocalFactsError(
                f"localfacts 只读：{method} {repo}/{path} 写走 store 单点")
        split = urlsplit(path)
        p, q = split.path.strip("/"), parse_qs(split.query)
        m = re.fullmatch(r"issues/(\d+)", p)
        if m:
            num = int(m.group(1))
            it, pr = self._issue(repo, num), self._pr(repo, num)
            if it is None and pr is None:
                return self._missing(repo, num)
            if it is None:
                it = {"repo": repo, "number": num,
                      "state": pr.get("state"),
                      "title": pr.get("title") or "",
                      "body": pr.get("body") or "",
                      "created_at": pr.get("created_at") or "",
                      "updated_at": pr.get("updated_at") or "",
                      # PR 在册而 issue 不在时关闭时刻取
                      # closed_at/merged_at，不留空
                      # 使证据锚判读失效。
                      "closed_at": pr.get("closed_at")
                      or pr.get("merged_at") or "",
                      "url": pr.get("url") or "",
                      "author": pr.get("author") or ""}
            return 200, self._issue_item(it, pr)
        m = re.fullmatch(r"issues/(\d+)/comments", p)
        if m:
            return self._comments(repo, int(m.group(1)), q)
        m = re.fullmatch(r"pulls/(\d+)", p)
        if m:
            num = int(m.group(1))
            pr = self._pr(repo, num)
            if pr is None:
                # issue 在册而 pr 不在＝已证普通 issue（非 PR）；
                # 两面皆无＝事实缺失，带标记让上层 fail-closed。
                if self._issue(repo, num) is not None:
                    return 404, {"message": "Not Found"}
                return self._missing(repo, num)
            return 200, self._pull_item(pr)
        m = re.fullmatch(r"pulls/(\d+)/files", p)
        if m:
            pr = self._pr(repo, int(m.group(1)))
            if pr is None or pr.get("changed_files") is None:
                return 404, {"message": "Not Found"}
            return 200, _paginate(
                [{"filename": f}
                 for f in pr.get("changed_files") or []], q)
        m = re.fullmatch(r"commits/([0-9a-fA-F]{7,40})/check-runs", p)
        if m:
            sha = m.group(1)
            for pr in self.prs:
                if pr.get("repo") == repo and \
                        (pr.get("head_sha") or "").startswith(sha[:7]):
                    if pr.get("checks") is None:
                        return 404, {"message": "checks 未发布"}
                    runs = pr.get("checks") or []
                    return 200, {"total_count": len(runs),
                                 "check_runs": _paginate(runs, q)}
            return 404, {"message": "Not Found"}
        m = re.fullmatch(r"commits/([0-9a-fA-F]{7,40})", p)
        if m:
            sha = m.group(1)
            for pr in self.prs:
                if pr.get("repo") == repo and \
                        (pr.get("head_sha") or "").startswith(sha[:7]):
                    pusher = pr.get("head_pusher") or ""
                    return 200, {"sha": pr.get("head_sha"),
                                 "commit": {
                                     "message": (f"[{pusher}] "
                                                 if pusher else ""),
                                     "committer": {
                                         "date": pr.get(
                                             "head_pushed_at") or ""},
                                     "author": {
                                         "date": pr.get(
                                             "head_pushed_at") or ""}}}
            return 404, {"message": "Not Found"}
        if p.startswith("branches/"):
            branch = unquote(p[len("branches/"):])
            for b in self.branches:
                if b.get("repo") == repo and b.get("branch") == branch:
                    return 200, {"name": branch, "commit": {
                        "sha": b.get("head_sha") or "",
                        "commit": {"committer": {
                            "date": b.get("head_pushed_at") or ""},
                            "author": {
                                "date": b.get("head_pushed_at") or ""}}}}
            return 404, {"message": "Not Found"}
        if p == "issues":
            state = (q.get("state") or ["open"])[0]
            since = (q.get("since") or [""])[0]
            out = []
            for it in self.issues:
                if it.get("repo") != repo:
                    continue
                if state != "all" and it.get("state") != state:
                    continue
                if since and (it.get("updated_at") or "") < since:
                    continue
                out.append(self._issue_item(
                    it, self._pr(repo, it.get("number"))))
            out.sort(key=lambda x: x.get("updated_at") or "")
            return 200, _paginate(out, q)
        if p == "pulls":
            state = (q.get("state") or ["open"])[0]
            out = [self._pull_item(pr) for pr in self.prs
                   if pr.get("repo") == repo
                   and (state == "all" or pr.get("state") == state)]
            return 200, _paginate(out, q)
        raise LocalFactsError(
            f"localfacts 未发布端点：GET {repo}/{path}（成员侧零 "
            "REST 读，缺面先扩 world 发布面）")


def api(method, repo, path, body=None, timeout=None, root=None):
    """成员侧只读 api 入口（签名同 transport.call_api）。"""
    return LocalFacts(root=root).api(method, repo, path, body,
                                     timeout=timeout)
