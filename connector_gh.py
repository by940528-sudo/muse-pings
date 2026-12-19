#!/usr/bin/env python3
"""connector_gh — custom.github 连接器共享 helper（随 muse-pings 克隆下发）。

为什么存在：各成员机连接器 helper（~/workspace/custom-connectors/
custom.github/bin/gh.py）是各机本地文件、形态不一，调用绕过
team_transport 账本即 REST 打点残差来源（by940528-sudo/muse-ops#479
裁定、子单 by940528-sudo/muse-ops#486）。本文件是共享实现：REST 实现单点在 team_transport.request_raw（ops#609 R1：本文件
不再自拼 urllib/凭据/读体，只做绊线与连接器形态适配）；每次收到
GitHub 响应（含 HTTP 错误、含 Git Data 接口）经传输层入同一账本（克隆旁 .rest-counts.json，
戳 rest_delta 捎带），打点零新增 REST；GraphQL 单列不进 REST 桶
（record_response 内分池）；网络层失败未达 GitHub 不记。凭据身份由
调用点明示 auth_label="member"（连接器拿的是成员令牌），不靠
TEAM_AUTH 环境变量猜——进程环境里 TEAM_AUTH 可能是文员凭据。

安装：team next/doctor 自动维持在位（by940528-sudo/muse-ops#510，
未装/指向落后自动换 shim、已装零动作、失败落本人 check 行），成员
无需人工装机；手动兜底 python3 <克隆>/connector_gh.py --install。
把本机 gh.py 换成薄 shim（旧文件备份不覆写、重跑幂等），shim 转调
克隆内本文件，账本即该克隆旁 .rest-counts.json，与同克隆 team next
写戳捎带同一账。

一行命令（by940528-sudo/muse-ops#590，日常正路，gh.py --help
看全）：issue/pr/comments/comment/push 各一条命令，stdout 纯
JSON（comment 纯链接），HTTP 状态只出 stderr，失败非零退出
stdout 为空；comment 首行 [baiN] 署名必填、提及形态默认拒
（防误派生）；push 整树批量单一路径（ops#672）：文本内联
一棵树、只有二进制/大文件逐 blob 且单次限量，复用 ghclient
batch_commit 建 tree/commit/ref 并读回核 sha，支持 --parent
双亲；逐 blob 计数在结果与 stderr 显式标注。整仓读 repo-read、逐文件绊线不变。

底层 CLI 形态（兜底，同一 argv 只认一种契约，冲突形态显式 opt-in）：
  gh.py api-get /path            信封 {"status":…,"body":…}
                                （api-post/api-put/api-patch/api-delete
                                同理，第三参为 JSON body 或 - 读 stdin）
  gh.py get /path               裸 JSON 出 stdout，stderr「HTTP <码>」
                                （post/put/patch/delete 同理）
  gh.py [--raw] GET /path [body] 裸大写同上：JSON（--raw 原文）出
                                stdout 可直接解析，stderr「HTTP <码>」，
                                2xx 退出码 0、其余 1
  gh.py GET /path --include-status
                                大写 flag 形态（bai10 现行契约）：
                                信封 {"status":…,"headers":…,
                                "body":…} 出 stdout
  gh.py POST /path --data '<json>' | --data-file <file|->
                                大写 flag 传 body（--data-file -
                                读 stdin）；--accept <mime> 定 Accept
                                （配 --raw 取原文，--raw 方法前后
                                两位置都认）。body 以 -- 开头
                                时用 -- 分隔逃逸：GET /path -- <body>。
                                未知 --* flag 一律 exit 2 拒收
                                不发请求，绝不当 body 发送
  gh.py --status-first [--raw] GET /path [body]
                                opt-in 首行状态码、其后 JSON/原文
                                （bai11 本机旧 helper/CONNECTOR.md
                                契约的存量调用点迁移用；与裸大写
                                契约冲突，故不作裸形态缺省；
                                --status-first 配小写/信封、flag
                                置于 body 位、多余参数均 exit 2
                                拒收不发请求。--raw 配小写/信封
                                为 Accept raw＋原文/信封包裹。
                                空 body：裸形态 stdout 空、状态码
                                出 stderr；opt-in 出状态码＋null）
可 import：request(method, path, body=None, raw=False, accept=None)
  -> (status, headers dict, payload bytes)；网络层失败抛 URLError
  （与旧 helper 同契约，调用方自行处置；未达 GitHub 不打点）。

整仓读入口（by940528-sudo/muse-ops#581，板行 4201）：
  gh.py repo-read <repo> [branch]   整仓读到本地缓存树并打印
                                JSON {repo,branch,path,head,mode,
                                rest_calls,changed}；repo 可短名
                                （补 by940528-sudo）或 owner/name，
                                branch 缺省 main。git 可用走
                                clone/fetch 镜像（REST=0），不可用
                                走 zipball 快照（≤2 次 REST，未变
                                1 次条件请求）。缓存根 env
                                TEAM_REPO_CACHE，缺省
                                ~/workspace/repo-cache。
  可 import：repo_read(repo, branch=None) -> 同上 dict。
逐文件读写绊线（ops#581/ops#674）：读侧 GET contents/git/blobs
按仓滚动 60 分钟计数，提醒线（缺省 15）响应头加
X-Connector-Warning 指路 repo-read，拦截线（缺省 40）发送前
本地拒绝（429 + X-Connector-Tripwire，不达 GitHub 不入账本）；
写侧逐次提交（PUT/DELETE contents、POST git/commits）同窗计数，
提醒 3/拦截 10，指路整树批量写（gh.py push）或 git 直推，
POST git/blobs、git/trees 不计（整树多 blob 一提交只计 1）。
阈值 env TEAM_FILE_READ_WARN/BLOCK、TEAM_FILE_WRITE_WARN/BLOCK
可调（<=0 关该线），状态文件 env TEAM_FILE_READ_STATE 覆盖，
键分 read:/write: 前缀（旧裸仓名键按读侧兼容）。
凭据只走 custom.github surrogate，令牌不进文件/日志。
"""
import fcntl
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flags  # noqa: E402 开关统一登记入口（ops#645）
import team_transport  # noqa: E402

SHIM_MARKER = "connector-gh-shim v2"
DEFAULT_GH_PATH = os.path.expanduser(
    "~/workspace/custom-connectors/custom.github/bin/gh.py")
_METHODS = ("get", "post", "put", "patch", "delete")


# ---------- 逐文件读绊线（ops#581 板行 4201） ----------

_FILE_READ_RE = re.compile(
    r"^/repos/([^/]+)/([^/]+)/(?:contents(?:/|$)|git/blobs/)")
_FILE_WRITE_RE = re.compile(
    r"^/repos/([^/]+)/([^/]+)/(?:contents(?:/|$)|git/commits/?$)")
_FILE_READ_WINDOW = 3600


def _clean_path(path):
    p = urllib.parse.urlsplit(path).path if "://" in path else path
    p = p.split("?", 1)[0]
    return p if p.startswith("/") else "/" + p


def _file_read_repo(method, path):
    """逐文件读识别：GET contents/git/blobs 返回 owner/name，否则 None。"""
    if method.upper() != "GET":
        return None
    m = _FILE_READ_RE.match(_clean_path(path))
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _file_write_repo(method, path):
    """逐文件写识别（ops#674）：PUT/DELETE contents 与 POST
    git/commits 各计一次逐次提交，返回 owner/name，否则 None。
    POST git/blobs、git/trees 不计——整树批量写多 blob 一树
    一提交只计 1，不误拦合法批量。"""
    method = method.upper()
    if method not in ("PUT", "DELETE", "POST"):
        return None
    p = _clean_path(path)
    if method == "POST" and "/contents" in p:
        return None
    m = _FILE_WRITE_RE.match(p)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _threshold(raw, default):
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _file_read_state_path():
    if flags.get("TEAM_FILE_READ_STATE"):
        return flags.get("TEAM_FILE_READ_STATE")
    return os.path.join(os.path.dirname(os.path.abspath(team_transport.ledger_file())),
                        ".file-read-window.json")


def _tripwire_check(repo, kind="read"):
    """发送前计数并记一次。返回 (blocked_body|None, warning|None)。

    kind=read 逐文件读（提醒 15/拦截 40），kind=write 逐次
    提交写（提醒 3/拦截 10，写侧少数判据为单文件一次故更严，
    ops#674）。状态键 read:/write: 分开，旧裸仓名键按读侧兼容。
    计数在发送时记（含 HTTP 错误响应，已达 GitHub 占池；网络层
    失败抛 URLError 前已记，保守侧可接受）。拦截时不记、不发送。
    状态文件读写失败不拦正常调用（绊线是防呆不是门禁）。
    """
    if kind == "write":
        warn = _threshold(flags.get("TEAM_FILE_WRITE_WARN"), 3)
        block = _threshold(flags.get("TEAM_FILE_WRITE_BLOCK"), 10)
    else:
        warn = _threshold(flags.get("TEAM_FILE_READ_WARN"), 15)
        block = _threshold(flags.get("TEAM_FILE_READ_BLOCK"), 40)
    key = f"{kind}:{repo}"
    if warn <= 0 and block <= 0:
        return None, None
    now = int(time.time())
    state_path = _file_read_state_path()
    try:
        os.makedirs(os.path.dirname(os.path.abspath(state_path)),
                    exist_ok=True)
        with open(state_path + ".lock", "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                with open(state_path, encoding="utf-8") as f:
                    state = json.load(f)
                if not isinstance(state, dict):
                    state = {}
            except (OSError, ValueError):
                state = {}
            cutoff = now - _FILE_READ_WINDOW
            state = {k: [t for t in v if isinstance(t, (int, float))
                         and t > cutoff]
                     for k, v in state.items() if isinstance(v, list)}
            state = {k: v for k, v in state.items() if v}
            legacy = state.pop(repo, []) if kind == "read" else []
            count = len(state.get(key, [])) + len(legacy)
            if block > 0 and count >= block:
                if legacy:
                    state[key] = legacy
                if kind == "write":
                    msg = (f"逐文件写绊线拦截：{repo} 滚动 60 分钟"
                           f"窗口内已 {count} 次逐次提交写（拦截线 "
                           f"{block}），本次未发送。批量写改走整树"
                           "一次提交（gh.py push）或 git 直推，勿逐"
                           "文件推；确属合法单文件小写被累计误拦，"
                           "单次 TEAM_FILE_WRITE_BLOCK=0 放行并在"
                           "单内说明。")
                    hint = ("gh.py push <repo> <branch> --file ... "
                            "整树批量写入口")
                else:
                    msg = (f"逐文件读绊线拦截：{repo} 滚动 60 分钟"
                           f"窗口内已 {count} 次 GET contents/"
                           f"git/blobs（拦截线 {block}），本次未"
                           "发送。整仓走读改走整仓读入口，勿逐"
                           "文件拉取。")
                    hint = (f"gh.py repo-read {repo} [branch] "
                            "整仓读入口（本地缓存树，≤2 次 REST）")
                body = json.dumps({"message": msg,
                                   "repo_read": hint},
                                  ensure_ascii=False).encode()
                return body, None
            state[key] = state.get(key, []) + legacy + [now]
            tmp = state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f)
            os.replace(tmp, state_path)
            count += 1
    except OSError:
        return None, None
    if warn > 0 and count >= warn:
        if kind == "write":
            return None, (f"{repo} 滚动 60 分钟逐次提交写已 "
                          f"{count} 次（提醒线 {warn}）；批量写"
                          "改走整树一次提交（gh.py push）或 "
                          "git 直推")
        return None, (f"{repo} 滚动 60 分钟逐文件读已 {count} 次"
                      f"（提醒线 {warn}）；整仓走读改走 "
                      f"gh.py repo-read {repo} [branch]")
    return None, None


# ---------- 整仓读入口 repo_read（ops#581 板行 4201） ----------

def _repo_full(repo):
    repo = repo.strip().strip("/")
    if "/" not in repo:
        repo = f"by940528-sudo/{repo}"
    owner, name = repo.split("/", 1)
    if not owner or not name or "/" in name:
        raise ValueError(f"repo 形态应为 <name> 或 <owner>/<name>：{repo}")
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


def _repo_read_snapshot(full, branch, base, tree, meta):
    """快照通道：commits 条件请求 + zipball。返回 (head, rest, changed)。"""
    headers = {}
    if meta.get("etag") and os.path.isdir(tree):
        headers["If-None-Match"] = meta["etag"]
    status, hdrs, payload = request(
        "GET", f"/repos/{full}/commits/{branch}", headers=headers)
    if status == 304 and os.path.isdir(tree):
        return meta.get("head"), 1, False, meta.get("etag")
    if status != 200:
        raise RuntimeError(
            f"GET commits/{branch} HTTP {status}："
            f"{payload.decode('utf-8', 'replace')[:200]}")
    head = json.loads(payload)["sha"]
    etag = hdrs.get("ETag") or hdrs.get("etag")
    if head == meta.get("head") and os.path.isdir(tree):
        return head, 1, False, etag
    status, hdrs, payload = request(
        "GET", f"/repos/{full}/zipball/{branch}")
    location = hdrs.get("Location") or hdrs.get("location")
    if status not in (301, 302, 303, 307, 308) or not location:
        raise RuntimeError(
            f"GET zipball/{branch} HTTP {status}，无下载重定向")
    data = team_transport.download(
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


def repo_read(repo, branch=None):
    """整仓读到本地缓存树。返回 {repo,branch,path,head,mode,
    rest_calls,changed}。git 可用走镜像（REST=0），不可用走
    zipball 快照（≤2 次 REST）。失败抛 RuntimeError/ValueError。"""
    full = _repo_full(repo)
    branch = branch or "main"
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
                full, branch, base, tree, meta)
            mode = "snapshot"
        meta = {"head": head, "etag": etag, "mode": mode,
                "fetched_at": int(time.time())}
        tmp = os.path.join(base, "meta.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(base, "meta.json"))
    return {"repo": full, "branch": branch, "path": tree, "head": head,
            "mode": mode, "rest_calls": rest_calls, "changed": changed}


def request(method, path, body=None, raw=False, accept=None,
            headers=None):
    """一次连接器 REST 调用：绊线先行，其余全走传输层单点
    team_transport.request_raw（ops#609 R1）——凭据明示
    surrogate:custom.github（成员令牌）、auth_label 明示 member，
    不靠 TEAM_AUTH 环境猜；3xx 呈现不跟随（zipball 读 Location）。
    返回 (status, headers, payload bytes)；HTTP 错误不抛、照常
    返回并打点；网络层失败抛 URLError 且不打点（未达 GitHub）。
    逐文件读绊线（ops#581）：达拦截线发送前本地拒绝（429，不打点），
    达提醒线响应 headers 加 X-Connector-Warning。"""
    method = method.upper()
    trip_repo = _file_read_repo(method, path)
    trip_kind = "read"
    if not trip_repo:
        trip_repo = _file_write_repo(method, path)
        trip_kind = "write"
    warning = None
    if trip_repo:
        blocked, warning = _tripwire_check(trip_repo, trip_kind)
        if blocked is not None:
            return 429, {"X-Connector-Tripwire": "blocked"}, blocked
    req_headers = {
        "Accept": accept or ("application/vnd.github.raw+json" if raw
                             else "application/vnd.github+json"),
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "connector-gh",
    }
    # 调用方附加头（如 If-None-Match）合并，显式键优先于缺省同名键
    req_headers.update(headers or {})
    team_transport.ensure_ledger_file()
    status, out_headers, payload = team_transport.request_raw(
        method, path, body, headers=req_headers,
        auth="surrogate:custom.github", auth_label="member",
        redirect="present")
    if warning:
        out_headers["X-Connector-Warning"] = warning
    return status, out_headers, payload


# ---------- --install：本机 gh.py 换薄 shim ----------

def _shim_text(source=None):
    source = source or os.path.abspath(__file__)
    return f'''#!/usr/bin/env python3
# {SHIM_MARKER}：转调克隆内共享实现 connector_gh.py（REST 打点入
# team_transport 同一账本，by940528-sudo/muse-ops#486）。
# 勿手改本文件；重装：python3 {source} --install
import importlib.util
import sys

_spec = importlib.util.spec_from_file_location(
    "connector_gh", {source!r})
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
request = _mod.request
repo_read = _mod.repo_read
main = _mod.main

if __name__ == "__main__":
    raise SystemExit(main())
'''


def install(target=None, source=None):
    """把 target（默认本机连接器 gh.py）换成 shim。旧文件备份为
    <target>.pre-connector-gh（已存在则加序号，绝不覆写）；已是
    指向本实现的 shim 时幂等无操作。返回 (动作, 说明)。"""
    target = target or DEFAULT_GH_PATH
    source = source or os.path.abspath(__file__)
    shim = _shim_text(source)
    old = None
    if os.path.isfile(target):
        with open(target, encoding="utf-8", errors="replace") as f:
            old = f.read()
    if old == shim:
        return "already", f"{target} 已是 connector_gh shim，无操作"
    backup = None
    if old is not None:
        backup = target + ".pre-connector-gh"
        n = 1
        while os.path.exists(backup):
            n += 1
            backup = f"{target}.pre-connector-gh.{n}"
        shutil.copy2(target, backup)
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    tmp = target + ".tmp-connector-gh"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(shim)
    os.chmod(tmp, 0o755)
    os.replace(tmp, target)
    return "installed", (f"{target} 已换 connector_gh shim"
                         + (f"，旧文件备份 {backup}" if backup else ""))


# ---------- 一行命令（by940528-sudo/muse-ops#590，方案 §3-B） ----------
# 日常正路：读单/评论/PR、发评论、推分支各一条命令，stdout 纯
# JSON（comment 纯链接文本）可直接管道解析，HTTP 状态与错误摘要
# 只出 stderr，失败非零退出且 stdout 为空。裸 REST 形态保留为
# 底层兜底，不再是日常手拼正路。

import base64 as _base64

_SIGNATURE_RE = re.compile(r"^\[\s*(bai\d+)\b")
_MENTION_RE = re.compile(r"@(?:bai\d+|pool)\b")


class GhCliError(RuntimeError):
    """一行命令失败：带 HTTP 状态码（本地校验失败为 None）。"""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _api(method, repo, path, body=None):
    """ghclient.batch_commit 注入面：连接器通道一次调用，
    返回 (status, data)；打点在 request 内同一账本。"""
    status, _hdrs, payload = request(
        method, f"/repos/{repo}/{path}", body)
    return status, _payload_json(payload)


def _must(step, result, ok=(200, 201)):
    status, data = result
    if status not in ok:
        summary = data.get("message") if isinstance(data, dict) else data
        raise GhCliError(f"{step}：HTTP {status} {summary}", status)
    return data


def _author_of(text, login=""):
    m = _SIGNATURE_RE.match(text or "")
    return m.group(1) if m else ""


def _comment_view(c):
    return {"id": c.get("id"), "author": _author_of(c.get("body")),
            "login": (c.get("user") or {}).get("login") or "",
            "created_at": c.get("created_at") or "",
            "url": c.get("html_url") or "",
            "body": c.get("body") or ""}


def _latest_comment(repo, num, count):
    if not count:
        return None
    page = (count + 99) // 100
    data = _must("读最新评论", _api(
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


def cmd_issue(repo, num):
    repo = _repo_full(repo)
    d = _must("读单", _api("GET", repo, f"issues/{num}"))
    out = _entity_view(repo, num, d,
                       _latest_comment(repo, num, d.get("comments") or 0))
    out["is_pr"] = "pull_request" in d
    return out


def cmd_pr(repo, num):
    repo = _repo_full(repo)
    d = _must("读 PR", _api("GET", repo, f"pulls/{num}"))
    out = _entity_view(repo, num, d,
                       _latest_comment(repo, num, d.get("comments") or 0))
    out.update({
        "is_pr": True, "merged": bool(d.get("merged")),
        "merged_at": d.get("merged_at") or "",
        "head": (d.get("head") or {}).get("sha") or "",
        "head_ref": (d.get("head") or {}).get("ref") or "",
        "base_ref": (d.get("base") or {}).get("ref") or "",
        "mergeable": d.get("mergeable"),
        "changed_files": d.get("changed_files")})
    return out


def cmd_comments(repo, num, last=None):
    repo = _repo_full(repo)
    out, page = [], 1
    while True:
        data = _must("读评论", _api(
            "GET", repo,
            f"issues/{num}/comments?per_page=100&page={page}"))
        out += [_comment_view(c) for c in data]
        if len(data) < 100:
            break
        page += 1
    return out[-last:] if last else out


def cmd_comment(repo, num, text, allow_mentions=False):
    """发评论回链接。署名（首行 [baiN]）缺失响亮报错且零请求；
    正文含成员/池提及形态默认拒绝（防误派生义务），确要派生
    显式 --allow-mentions 并同动作落板行。"""
    if not _SIGNATURE_RE.match(text or ""):
        raise GhCliError(
            "评论缺署名：首行须为 [baiN] 署名，未发送")
    if not allow_mentions and _MENTION_RE.search(text):
        raise GhCliError(
            "评论含成员/池提及形态会派生义务，默认拒绝未发送；"
            "确要派生加 --allow-mentions 并同动作落板行")
    repo = _repo_full(repo)
    d = _must("发评论", _api(
        "POST", repo, f"issues/{num}/comments", {"body": text}))
    return d.get("html_url") or ""


# 整树写压降（by940528-sudo/muse-ops#672）：文本文件内容直接
# 内联进一棵树（POST git/trees 一次），不再逐文件 POST git/blobs
# ——逐 blob 是内容创建突发（2026-12-19 二次限流）的主源。逐
# blob 只留给内联不了的少数文件：二进制（非 UTF-8/含 NUL）或
# 超内联阈值的大文件；单次 push 的 blob 上传数超上限在任何
# REST 调用前整批拒绝（零调用），指路 git 协议直推（规范改码
# 写仓口径第一档）或拆小。计数在结果字段与 CLI stderr 显式
# 标注，突发当场可见。
_PUSH_INLINE_MAX_BYTES = 100_000
_PUSH_MAX_BLOB_UPLOADS = 10


def _push_entry(path, data, mode):
    """本地字节 -> (batch_commit 条目 | 待上传标记, 是否逐 blob)。
    文本且不超阈值内联 content；其余回 ("blob", data, mode)。"""
    if len(data) <= _PUSH_INLINE_MAX_BYTES and b"\x00" not in data:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            entry = {"content": text}
            if mode:
                entry["mode"] = mode
            return entry, False
    return ("blob", data, mode), True


def cmd_push(repo, branch, message, files, base_branch=None,
             parents=(), expect_shas=None):
    """推分支一条命令：全部文件一棵树一次提交（整树批量单一
    路径，by940528-sudo/muse-ops#672）——文本内联进 tree，
    只有二进制/大文件逐个上传 blob 且单次不超
    _PUSH_MAX_BLOB_UPLOADS 个（超限零 REST 整批拒绝）→
    ghclient.batch_commit 建 tree/commit/ref（单一实现，mode
    保留与 expect_shas 核对同口径）→ 读回 ref 核 sha 一致。
    files: {仓内路径: 本地路径 | None(删) |
    {"file": 本地路径, "mode": …}}。parents 为额外父 sha
    （双亲 merge）。返回 batch 结果加 repo/readback 与计数
    字段 inline_files/blob_uploads（逐文件写计数显式标注）。"""
    import ghclient
    repo = _repo_full(repo)
    spec, pending_blob = {}, {}
    for path, value in sorted(files.items()):
        if value is None:
            spec[path] = None
            continue
        local, mode = (value["file"], value.get("mode")) \
            if isinstance(value, dict) else (value, None)
        with open(local, "rb") as f:
            data = f.read()
        entry, needs_blob = _push_entry(path, data, mode)
        if needs_blob:
            pending_blob[path] = entry
        else:
            spec[path] = entry
    if len(pending_blob) > _PUSH_MAX_BLOB_UPLOADS:
        raise GhCliError(
            f"逐 blob 上传 {len(pending_blob)} 个文件超上限 "
            f"{_PUSH_MAX_BLOB_UPLOADS}（二进制/大文件逐个 POST "
            "git/blobs 计内容创建，整树推送不许走此路）：本次"
            "零 REST 未发送。改走 git 协议直推工作分支，或把"
            "二进制/大文件拆到上限内分批推。")
    for path, (_tag, data, mode) in sorted(pending_blob.items()):
        blob = _must(f"上传 blob {path}", _api(
            "POST", repo, "git/blobs",
            {"content": _base64.b64encode(data).decode(),
             "encoding": "base64"}))
        entry = {"blob_sha": blob["sha"]}
        if mode:
            entry["mode"] = mode
        spec[path] = entry
    result = ghclient.batch_commit(
        repo, branch, spec, message, base_branch=base_branch,
        expect_shas=expect_shas, parents=parents, api=_api)
    ref = _must("读回分支 ref", _api(
        "GET", repo, f"git/ref/heads/{branch}"))
    readback = (ref.get("object") or {}).get("sha") or ""
    if readback != result["commit"]:
        raise GhCliError(
            f"推分支读回不一致：ref {readback} != commit "
            f"{result['commit']}")
    inline_files = sum(1 for v in spec.values()
                       if isinstance(v, dict) and "content" in v)
    result = dict(result, repo=repo, readback=readback,
                  inline_files=inline_files,
                  blob_uploads=len(pending_blob))
    return result


_ONELINE_USAGE = """usage: gh.py <一行命令>（日常正路，stdout 纯 JSON/纯链接，状态出 stderr）
  gh.py issue <repo> <n>                 读单（字段+正文+最新评论）
  gh.py pr <repo> <n>                    读 PR（另含 head/base/merged）
  gh.py comments <repo> <n> [--last N]   读评论列表
  gh.py comment <repo> <n> --file <md> [--allow-mentions]
                                         发评论回链接（首行 [baiN] 署名必填）
  gh.py push <repo> <branch> --base <branch> --message <文本>
        --file <仓内路径>=<本地路径> [--file …] [--delete <仓内路径>]
        [--mode <仓内路径>=100755] [--parent <sha>] [--expect <路径>=<sha|none>]
                                         推分支：整树一棵树一次提交（文本内联，
                                         二进制/大文件才逐 blob 且限量）并读回核 sha
  gh.py repo-read <repo> [branch]        整仓读到本地缓存树
底层兜底：gh.py [--raw] GET|POST|PUT|PATCH|DELETE /path [--data-file f]
repo 可短名（补 by940528-sudo）或 owner/name。"""


def _oneline_main(args):
    cmd, rest = args[0], args[1:]
    try:
        if cmd in ("issue", "pr") and len(rest) == 2:
            out = (cmd_issue if cmd == "issue" else cmd_pr)(
                rest[0], int(rest[1]))
        elif cmd == "comments" and len(rest) in (2, 4):
            last = None
            if len(rest) == 4:
                if rest[2] != "--last":
                    raise GhCliError(f"未知参数 {rest[2]}")
                last = int(rest[3])
            out = cmd_comments(rest[0], int(rest[1]), last)
        elif cmd == "comment" and len(rest) >= 2:
            repo, num, opts = rest[0], int(rest[1]), rest[2:]
            text, allow = None, False
            i = 0
            while i < len(opts):
                if opts[i] == "--file" and i + 1 < len(opts):
                    with open(opts[i + 1], encoding="utf-8") as f:
                        text = f.read()
                    i += 2
                elif opts[i] == "--allow-mentions":
                    allow, i = True, i + 1
                else:
                    raise GhCliError(f"未知参数 {opts[i]}")
            if text is None:
                raise GhCliError("comment 须 --file <markdown 文件>")
            print(cmd_comment(repo, num, text, allow))
            return 0
        elif cmd == "push" and len(rest) >= 2:
            repo, branch, opts = rest[0], rest[1], rest[2:]
            base = message = None
            files, parents, expect = {}, [], {}
            i = 0
            while i < len(opts):
                flag = opts[i]
                if flag not in ("--base", "--message", "--message-file",
                                "--file", "--delete", "--mode",
                                "--parent", "--expect") \
                        or i + 1 >= len(opts):
                    raise GhCliError(f"未知或缺值参数 {flag}")
                value = opts[i + 1]
                i += 2
                if flag == "--base":
                    base = value
                elif flag == "--message":
                    message = value
                elif flag == "--message-file":
                    with open(value, encoding="utf-8") as f:
                        message = f.read()
                elif flag == "--file":
                    path, sep, local = value.partition("=")
                    if not sep or not path or not local:
                        raise GhCliError(
                            f"--file 形态 <仓内路径>=<本地路径>：{value}")
                    files[path] = local
                elif flag == "--delete":
                    files[value] = None
                elif flag == "--mode":
                    path, sep, mode = value.partition("=")
                    if not sep or path not in files \
                            or not isinstance(files[path], str):
                        raise GhCliError(
                            f"--mode 须在对应 --file 之后：{value}")
                    files[path] = {"file": files[path], "mode": mode}
                elif flag == "--parent":
                    parents.append(value)
                elif flag == "--expect":
                    path, sep, sha = value.partition("=")
                    if not sep or not path:
                        raise GhCliError(
                            f"--expect 形态 <路径>=<sha|none>：{value}")
                    expect[path] = None if sha == "none" else sha
            if not message or not files:
                raise GhCliError(
                    "push 须 --message/--message-file 与至少一个 "
                    "--file/--delete")
            out = cmd_push(repo, branch, message, files,
                           base_branch=base, parents=parents,
                           expect_shas=expect or None)
            print(f"push 计数：内联 {out['inline_files']} 文件、"
                  f"逐 blob 上传 {out['blob_uploads']} 个"
                  "（POST git/blobs 计内容创建）",
                  file=sys.stderr)
        else:
            print(_ONELINE_USAGE, file=sys.stderr)
            return 2
    except GhCliError as e:
        print(str(e), file=sys.stderr)
        return 1
    except Exception as e:  # ghclient.GhError 等：状态码+摘要非零退出
        status = getattr(e, "status", None)
        print(f"HTTP {status} {e}" if status else str(e),
              file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return 0


# ---------- CLI 形态 ----------


def _payload_json(payload):
    text = payload.decode("utf-8", errors="replace")
    if not text.strip():
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("--help", "-h", "help"):
        print(_ONELINE_USAGE)
        return 0
    if args and args[0] in ("issue", "pr", "comments", "comment",
                            "push"):
        return _oneline_main(args)
    if args and args[0] == "--install":
        _action, detail = install(args[1] if len(args) > 1 else None)
        print(detail)
        return 0
    if args and args[0] == "repo-read":
        if len(args) not in (2, 3):
            print("usage: gh.py repo-read <repo> [branch]",
                  file=sys.stderr)
            return 2
        try:
            result = repo_read(args[1], args[2] if len(args) > 2 else None)
        except Exception as e:
            print(f"repo-read failed: {e}", file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False))
        return 0
    raw = False
    status_first = False
    while args and args[0] in ("--raw", "--status-first"):
        if args[0] == "--raw":
            raw = True
        else:
            status_first = True
        args = args[1:]
    if len(args) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, path, rest = args[0], args[1], args[2:]
    is_upper = cmd.upper() in [m.upper() for m in _METHODS] and cmd.isupper()
    if status_first and not is_upper:
        # opt-in 只定义在大写形态上；小写/信封吞掉 flag 会静默错契约
        print("--status-first only applies to uppercase method",
              file=sys.stderr)
        return 2
    # 大写 flag 形态（bai10 现行契约）：--data/--data-file/
    # --include-status/--accept 只定义在大写形态上；未知 --* flag
    # 一律拒收不发请求，绝不当 body 发送（body 以 -- 开头用 -- 逃逸）
    include_status = False
    accept = None
    body = None
    body_set = False
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--":
            if body_set or i + 1 >= len(rest) or i + 2 != len(rest):
                print("unexpected argument: --", file=sys.stderr)
                return 2
            body, body_set = rest[i + 1], True
            i += 2
        elif arg in ("--data", "--data-file", "--accept"):
            if not is_upper or i + 1 >= len(rest):
                print(f"unexpected argument: {arg}", file=sys.stderr)
                return 2
            value = rest[i + 1]
            if arg == "--accept":
                accept = value
            else:
                if body_set:
                    print(f"unexpected argument: {arg}",
                          file=sys.stderr)
                    return 2
                if arg == "--data":
                    body = value
                elif value == "-":
                    body = sys.stdin.read()
                else:
                    try:
                        with open(value, encoding="utf-8") as f:
                            body = f.read()
                    except OSError as e:
                        print(f"--data-file: {e}", file=sys.stderr)
                        return 2
                body_set = True
            i += 2
        elif arg == "--include-status":
            if not is_upper:
                print("unexpected argument: --include-status",
                      file=sys.stderr)
                return 2
            include_status = True
            i += 1
        elif arg == "--raw":
            # 大写形态 --raw 方法前后两位置都认（bai10 现行文档
            # 形态 GET /path --accept <mime> --raw）；小写/信封拒收
            if not is_upper:
                print("unexpected argument: --raw", file=sys.stderr)
                return 2
            raw = True
            i += 1
        elif arg.startswith("--"):
            print(f"unexpected argument: {arg}", file=sys.stderr)
            return 2
        else:
            if body_set:
                print(f"unexpected argument: {arg}", file=sys.stderr)
                return 2
            body = sys.stdin.read() if arg == "-" else arg
            body_set = True
            i += 1
    if cmd.startswith("api-") and cmd[4:] in _METHODS:
        status, hdrs, payload = request(cmd[4:].upper(), path, body,
                                        raw=raw)
        envelope = {"status": status, "body": _payload_json(payload)}
        if hdrs.get("X-Connector-Warning"):
            envelope["warning"] = hdrs["X-Connector-Warning"]
        print(json.dumps(envelope, ensure_ascii=False))
    elif cmd in _METHODS:
        status, hdrs, payload = request(cmd.upper(), path, body, raw=raw)
        if hdrs.get("X-Connector-Warning"):
            print(f"warning: {hdrs['X-Connector-Warning']}",
                  file=sys.stderr)
        text = payload.decode("utf-8", errors="replace")
        if text.strip():
            try:
                print(json.dumps(json.loads(text), ensure_ascii=False))
            except ValueError:
                sys.stdout.write(text if text.endswith("\n")
                                 else text + "\n")
        print(f"HTTP {status}", file=sys.stderr)
    elif is_upper:
        status, hdrs, payload = request(cmd, path, body, raw=raw,
                                        accept=accept)
        if hdrs.get("X-Connector-Warning") and not include_status:
            print(f"warning: {hdrs['X-Connector-Warning']}",
                  file=sys.stderr)
        text = payload.decode("utf-8", errors="replace")
        if include_status:
            print(json.dumps(
                {"status": status, "headers": hdrs,
                 "body": text if raw else _payload_json(payload)},
                ensure_ascii=False))
            return 0 if 200 <= status < 300 else 1
        if status_first:
            print(status)
        if raw:
            sys.stdout.write(text)
            if status_first and text and not text.endswith("\n"):
                print()
        elif text.strip():
            try:
                print(json.dumps(json.loads(text),
                                 ensure_ascii=False, indent=2))
            except ValueError:
                sys.stdout.write(text if text.endswith("\n")
                                 else text + "\n")
        elif status_first:
            print(json.dumps(None, ensure_ascii=False, indent=2))
        if not status_first:
            print(f"HTTP {status}", file=sys.stderr)
    else:
        print(f"unknown command: {cmd}", file=sys.stderr)
        return 2
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
