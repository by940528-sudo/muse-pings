#!/usr/bin/env python3
"""connector_tripwire — 逐文件读写绊线（ops#581/ops#674）。

自 connector_gh.py 拆出（板行 4869：connector_gh.py 超体量门
文件上限 1000 行，新超标须拆小、不进灰名单）：读侧 GET
contents/git/blobs 按仓滚动 60 分钟计数，提醒线（缺省 15）由
调用方在响应头加 X-Connector-Warning 指路 repo-read，拦截线
（缺省 40）发送前本地拒绝（429 + X-Connector-Tripwire，不达
GitHub 不入账本）；写侧逐次提交（PUT/DELETE contents、POST
git/commits）同窗计数，提醒 3/拦截 10，指路整树批量写
（gh.py push）或 git 直推，POST git/blobs、git/trees 不计
（整树多 blob 一提交只计 1）。状态分支（board/stamps/
world）推送不计写侧：板行认领/办结、戳、快照缓存是新链
正常单文件状态推送，频率天然高，与逐文件批量写代码仓
不是一类；豁免只认分支类别，代码分支照旧计数拦截。阈值 env TEAM_FILE_READ_WARN/
BLOCK、TEAM_FILE_WRITE_WARN/BLOCK 可调（<=0 关该线），状态
文件 env TEAM_FILE_READ_STATE 覆盖，键分 read:/write: 前缀
（旧裸仓名键按读侧兼容）。入口仍是 connector_gh.request，
本模块只做识别与计数，connector_gh re-export 兼容旧引用。
"""
import contextlib
import contextvars
import fcntl
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flags  # noqa: E402 开关统一登记入口（ops#645）
from gh import transport  # noqa: E402 账本路径单点（ops#649）


_FILE_READ_RE = re.compile(
    r"^/repos/([^/]+)/([^/]+)/(?:contents(?:/|$)|git/blobs/)")
_FILE_WRITE_RE = re.compile(
    r"^/repos/([^/]+)/([^/]+)/(?:contents(?:/|$)|git/commits/?$)")
_FILE_READ_WINDOW = 3600
STATE_BRANCHES = frozenset({"board", "stamps", "world"})
# cmd_push 整树提交期间的目标分支（POST git/commits 本身
# 不带分支，只能由推送入口声明）；状态分支据此豁免写计数。
_push_branch = contextvars.ContextVar("push_branch", default=None)


@contextlib.contextmanager
def push_branch(branch):
    token = _push_branch.set(branch)
    try:
        yield
    finally:
        _push_branch.reset(token)


def _is_state_write(method, path, body):
    """状态分支写识别：contents 写看 body.branch，整树提交
    看推送入口声明的分支。"""
    if isinstance(body, dict) and body.get("branch") in STATE_BRANCHES:
        return True
    return _push_branch.get() in STATE_BRANCHES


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
    return os.path.join(os.path.dirname(os.path.abspath(transport.ledger_file())),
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
