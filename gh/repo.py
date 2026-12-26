#!/usr/bin/env python3
"""gh.repo — 整仓读与实体视图读（by940528-sudo/muse-ops#649）。

repo_read(repo, branch=None, request=None)：整仓读到本地缓存
树，git 镜像可用走 fetch/reset（REST=0），不可用走 commits
ETag 条件请求 + zipball 快照（≤2 REST，304 不重拉全量）；
branch 缺省取 reporeg 注册 base（未注册仓缺省 main）；
request 为连接器通道注入面 (method, path, headers=) ->
(status, headers, payload)，缺省 gh.transport.request_raw，
凭据按 reporeg 注册派生（组织仓走其连接规格、其余成员
凭据）。仓 token 认注册短名/仓名/owner/name，未注册裸名
报错提示 owner/name，不猜 owner。issue_view/pr_view/
comments_view(api, repo, num) 经注入 api 读实体/评论视图，
失败抛 GhError 带状态码。
"""
import fcntl
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile

import flags  # noqa: E402 开关统一登记入口（ops#645）
import reporeg  # noqa: E402 仓注册表 owner 维度单点

from . import transport
from .batch import GhError

_SIGNATURE_RE = re.compile(r"^\[\s*(bai\d+)\b")


def _default_request(full):
    """缺省通道：凭据按 reporeg 注册自动派生（组织仓走其
    连接规格并落 tssl-org 标签，其余成员凭据），不靠环境猜。"""
    auth = reporeg.repo_auth(full) or "surrogate:custom.github"

    def _request(method, path, headers=None):
        transport.ensure_ledger_file()
        return transport.request_raw(
            method, path, headers=headers, auth=auth,
            auth_label=transport._auth_label(auth),
            redirect="present")

    return _request


def _must(step, result, ok=(200, 201)):
    status, data = result
    if status not in ok:
        summary = data.get("message") if isinstance(data, dict) else data
        raise GhError(step, status, summary)
    return data


def _repo_full(repo):
    """仓 token -> owner/name：注册短名/仓名/owner/name 经
    reporeg 解析；未注册裸名响亮报错提示 owner/name，
    不再默认补团队 owner 猜仓（同名异 owner 会读错仓）。"""
    repo = str(repo or "").strip().strip("/")
    target = reporeg.repo_full_target(repo)
    if target:
        return target
    if "/" not in repo:
        shorts = "/".join(sorted(reporeg.REPO_FULL))
        raise ValueError(
            f"未注册仓裸名 {repo!r}：不猜 owner，请写 "
            f"owner/name 全称（如 by940528-sudo/{repo or '<name>'}）；"
            f"已注册仓可用短名：{shorts}")
    owner, name = repo.split("/", 1)
    if not owner or not name or "/" in name:
        raise ValueError(f"repo 形态应为 <owner>/<name>：{repo}")
    return f"{owner}/{name}"


def _git_env():
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _run_git(args, cwd=None):
    return subprocess.run(["git"] + args, cwd=cwd, env=_git_env(),
                          capture_output=True, text=True, timeout=300)


def _swap_tree(new_tree, tree):
    old = tree + ".old"
    shutil.rmtree(old, ignore_errors=True)
    if os.path.exists(tree):
        os.replace(tree, old)
    os.replace(new_tree, tree)
    shutil.rmtree(old, ignore_errors=True)


def _repo_read_git(full, branch, base, tree):
    """git 通道：已有镜像 fetch 刷新，否则试 clone。成功返回 head。"""
    if os.path.isdir(os.path.join(tree, ".git")):
        r = _run_git(["fetch", "origin", branch], cwd=tree)
        if r.returncode != 0:
            return None
        r = _run_git(["reset", "--hard", f"origin/{branch}"], cwd=tree)
        if r.returncode != 0:
            return None
        r = _run_git(["rev-parse", "HEAD"], cwd=tree)
        return r.stdout.strip() if r.returncode == 0 else None
    tmp = tempfile.mkdtemp(prefix=".clone-", dir=base)
    try:
        dest = os.path.join(tmp, "tree")
        r = _run_git(["clone", "--branch", branch, "--single-branch",
                      f"https://github.com/{full}.git", dest])
        if r.returncode != 0:
            return None
        r = _run_git(["rev-parse", "HEAD"], cwd=dest)
        if r.returncode != 0:
            return None
        head = r.stdout.strip()
        _swap_tree(dest, tree)
        return head
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _repo_read_snapshot(full, branch, base, tree, meta, _request):
    """快照通道：commits 条件请求 + zipball。返回 (head, rest, changed)。"""
    headers = {}
    if meta.get("etag") and os.path.isdir(tree):
        headers["If-None-Match"] = meta["etag"]
    status, hdrs, payload = _request(
        "GET", f"/repos/{full}/commits/{branch}", headers=headers)
    if status == 304 and os.path.isdir(tree):
        return meta.get("head"), 1, False, meta.get("etag")
    if status != 200:
        raise RuntimeError(
            f"GET commits/{branch} HTTP {status}："
            f"{payload.decode('utf-8', 'replace')[:200]}")
    head = json.loads(payload)["sha"]
    etag = transport._header_value(hdrs, "etag")
    if head == meta.get("head") and os.path.isdir(tree):
        return head, 1, False, etag
    status, hdrs, payload = _request(
        "GET", f"/repos/{full}/zipball/{branch}")
    location = transport._header_value(hdrs, "location")
    if status not in (301, 302, 303, 307, 308) or not location:
        raise RuntimeError(
            f"GET zipball/{branch} HTTP {status}，无下载重定向")
    data = transport.download(
            location, headers={"User-Agent": "connector-gh"})
    tmp = tempfile.mkdtemp(prefix=".snap-", dir=base)
    try:
        dest = os.path.join(tmp, "tree")
        os.makedirs(dest)
        dest_real = os.path.realpath(dest)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                parts = info.filename.split("/", 1)
                rel = parts[1] if len(parts) > 1 else ""
                if not rel:
                    continue
                target = os.path.realpath(os.path.join(dest, rel))
                if target != dest_real and not target.startswith(
                        dest_real + os.sep):
                    raise RuntimeError(f"zip 成员路径越界：{info.filename}")
                if info.is_dir():
                    os.makedirs(target, exist_ok=True)
                else:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with zf.open(info) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
        _swap_tree(dest, tree)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return head, 2, head != meta.get("head"), etag


def repo_read(repo, branch=None, request=None):
    """整仓读到本地缓存树。返回 {repo,branch,path,head,mode,
    rest_calls,changed}。branch 缺省取 reporeg 注册 base
    （trpg/btc/tssl 为 dev、sw 为 sw25-convert-v1 等），
    未注册仓无注册 base 时缺省 main。git 可用走镜像
    （REST=0），不可用走 zipball 快照（≤2 次 REST）。
    失败抛 RuntimeError/ValueError。"""
    full = _repo_full(repo)
    branch = branch or reporeg.repo_base(full) or "main"
    owner, name = full.split("/", 1)
    root = os.path.expanduser(flags.get("TEAM_REPO_CACHE"))
    base = os.path.join(root, f"{owner}__{name}@{branch}")
    tree = os.path.join(base, "tree")
    os.makedirs(base, exist_ok=True)
    with open(os.path.join(base, ".lock"), "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        meta = {}
        try:
            with open(os.path.join(base, "meta.json"),
                      encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            meta = {}
        head = _repo_read_git(full, branch, base, tree)
        if head:
            mode, rest_calls = "git", 0
            changed = head != meta.get("head")
            etag = None
        else:
            head, rest_calls, changed, etag = _repo_read_snapshot(
                full, branch, base, tree, meta,
                request or _default_request(full))
            mode = "snapshot"
        meta = {"head": head, "etag": etag, "mode": mode,
                "fetched_at": int(time.time())}
        tmp = os.path.join(base, "meta.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(base, "meta.json"))
    return {"repo": full, "branch": branch, "path": tree, "head": head,
            "mode": mode, "rest_calls": rest_calls, "changed": changed}



def _author_of(text, login=""):
    m = _SIGNATURE_RE.match(text or "")
    return m.group(1) if m else ""


def _comment_view(c):
    return {"id": c.get("id"), "author": _author_of(c.get("body")),
            "login": (c.get("user") or {}).get("login") or "",
            "created_at": c.get("created_at") or "",
            "url": c.get("html_url") or "",
            "body": c.get("body") or ""}


def _latest_comment(api, repo, num, count):
    if not count:
        return None
    page = (count + 99) // 100
    data = _must("读最新评论", api(
        "GET", repo, f"issues/{num}/comments?per_page=100&page={page}"))
    return _comment_view(data[-1]) if data else None


def _entity_view(repo, num, d, latest):
    return {"repo": repo, "number": num, "title": d.get("title") or "",
            "state": d.get("state") or "",
            "author": _author_of(d.get("body")),
            "login": (d.get("user") or {}).get("login") or "",
            "url": d.get("html_url") or "",
            "comments": d.get("comments") or 0,
            "created_at": d.get("created_at") or "",
            "updated_at": d.get("updated_at") or "",
            "body": d.get("body") or "",
            "latest_comment": latest}


def issue_view(api, repo, num):
    repo = _repo_full(repo)
    d = _must("读单", api("GET", repo, f"issues/{num}"))
    out = _entity_view(repo, num, d,
                       _latest_comment(api, repo, num, d.get("comments") or 0))
    out["is_pr"] = "pull_request" in d
    return out


def pr_view(api, repo, num):
    repo = _repo_full(repo)
    d = _must("读 PR", api("GET", repo, f"pulls/{num}"))
    out = _entity_view(repo, num, d,
                       _latest_comment(api, repo, num, d.get("comments") or 0))
    out.update({
        "is_pr": True, "merged": bool(d.get("merged")),
        "merged_at": d.get("merged_at") or "",
        "head": (d.get("head") or {}).get("sha") or "",
        "head_ref": (d.get("head") or {}).get("ref") or "",
        "base_ref": (d.get("base") or {}).get("ref") or "",
        "mergeable": d.get("mergeable"),
        "changed_files": d.get("changed_files")})
    return out


def comments_view(api, repo, num, last=None):
    repo = _repo_full(repo)
    out, page = [], 1
    while True:
        data = _must("读评论", api(
            "GET", repo,
            f"issues/{num}/comments?per_page=100&page={page}"))
        out += [_comment_view(c) for c in data]
        if len(data) < 100:
            break
        page += 1
    return out[-last:] if last else out


