#!/usr/bin/env python3
"""connector_tripwire — 逐文件读写绊线（ops#581/ops#674）。

自 connector_gh.py 拆出（板行 4869：connector_gh.py 超体量门
文件上限 1000 行，新超标须拆小、不进灰名单）：短时高频判断
（2026-12-26 用户口径）——逐文件批量读写是短时连发，正常
成员操作间隔分钟级，长窗口只会误伤正常累计，故读/写两侧
同改滚动 60 秒窗口。读侧 GET contents/git/blobs 按仓计数，
提醒线（缺省 15）由调用方在响应头加 X-Connector-Warning 指路 repo-read，拦截线
（缺省 40）发送前本地拒绝（429 + X-Connector-Tripwire，不达
GitHub 不入账本）；写侧逐次提交（PUT/DELETE contents、POST
git/commits）同窗计数，提醒 3/拦截 10，指路整树批量写
（gh.py push）或 git 直推，POST git/blobs、git/trees 不计
（整树多 blob 一提交只计 1）。状态分支（board/stamps/
world）推送不计写侧：板行认领/办结、戳、快照缓存是新链
正常单文件状态推送，频率天然高，与逐文件批量写代码仓
不是一类；豁免只认分支类别，代码分支照旧计数拦截。阈值 env TEAM_FILE_READ_WARN/
BLOCK、TEAM_FILE_WRITE_WARN/BLOCK 可调（<=0 关该线），状态
文件 env TEAM_FILE_READ_STATE 覆盖，键分 read:/write: 前缀。
入口是 connector_gh.request，
本模块只做识别与计数。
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
_WINDOW = 60  # 滚动窗口秒数，读/写同窗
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


def _threshold(name, raw):
    """阈值 env 解析：非整数响亮报错指明开关名，不静默
    回退缺省把配置错误藏起来（fail-fast）。"""
    try:
        return int(raw)
    except (TypeError, ValueError):
        raise ValueError(
            f"绊线阈值 {name}={raw!r} 非整数；改整数"
            "（<=0 关该线）或取消该环境变量用登记缺省") from None


def _file_read_state_path():
    if flags.get("TEAM_FILE_READ_STATE"):
        return flags.get("TEAM_FILE_READ_STATE")
    return os.path.join(os.path.dirname(os.path.abspath(transport.ledger_file())),
                        ".file-read-window.json")


def _tripwire_check(repo, kind="read", now=None):
    """发送前计数并记一次。返回 (blocked_body|None, warning|None)。

    kind=read 逐文件读（提醒 15/拦截 40），kind=write 逐次
    提交写（提醒 3/拦截 10，写侧少数判据为单文件一次故更严，
    ops#674）；窗口滚动 60 秒，窗口内已达拦截线时本次拦
    （写侧即 1 分钟内第 11 次拦）。now 仅供测试注入。状态键
    read:/write: 分开。
    计数在发送时记（含 HTTP 错误响应，已达 GitHub 占池；网络层
    失败抛 URLError 前已记，保守侧可接受）。拦截时不记、不发送。
    kind 非 read/write 响亮抛 ValueError（调用方 bug 不许
    默认按 read 计数蒙混）。状态文件损坏隔离留存、告警后
    重建空窗口；读写失败告警但不拦正常调用（绊线是防呆
    不是门禁），不静默吞错。
    """
    if kind not in ("read", "write"):
        raise ValueError(
            f"绊线 kind 非法：{kind!r}（只许 'read'/'write'）")
    if kind == "write":
        warn = _threshold("TEAM_FILE_WRITE_WARN",
                          flags.get("TEAM_FILE_WRITE_WARN"))
        block = _threshold("TEAM_FILE_WRITE_BLOCK",
                           flags.get("TEAM_FILE_WRITE_BLOCK"))
    else:
        warn = _threshold("TEAM_FILE_READ_WARN",
                          flags.get("TEAM_FILE_READ_WARN"))
        block = _threshold("TEAM_FILE_READ_BLOCK",
                           flags.get("TEAM_FILE_READ_BLOCK"))
    key = f"{kind}:{repo}"
    if warn <= 0 and block <= 0:
        return None, None
    now = int(time.time()) if now is None else int(now)
    state_path = _file_read_state_path()
    try:
        os.makedirs(os.path.dirname(os.path.abspath(state_path)),
                    exist_ok=True)
        with open(state_path + ".lock", "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                with open(state_path, encoding="utf-8") as f:
                    state = json.load(f)
            except FileNotFoundError:
                state = {}  # 首跑无状态，正常
            except (OSError, ValueError) as e:
                transport._quarantine_file(
                    state_path,
                    f"绊线状态损坏不可读（{type(e).__name__}: {e}）")
                state = {}
            if not isinstance(state, dict) or any(
                    not isinstance(v, list) or any(
                        not isinstance(t, (int, float))
                        or isinstance(t, bool) for t in v)
                    for v in state.values()):
                transport._quarantine_file(
                    state_path, "绊线状态结构损坏（非 dict 或"
                    "窗口记录非时间戳列表）")
                state = {}
            cutoff = now - _WINDOW
            state = {k: [t for t in v if t > cutoff]
                     for k, v in state.items()}
            state = {k: v for k, v in state.items() if v}
            count = len(state.get(key, []))
            if block > 0 and count >= block:
                stamps = state.get(key, [])
                wait = max(1, int(min(stamps)) + _WINDOW - now) \
                    if stamps else _WINDOW
                # 拦截输出必须带原因与正确方法指路（2026-12-26
                # 用户口径）：不能只报错啥也不说。
                if kind == "write":
                    msg = (
                        f"逐文件写绊线拦截（未发送）：{repo} 滚动 "
                        f"60 秒窗口内已 {count} 次逐次提交写，达"
                        f"拦截线 {block}，本次是窗口内第 "
                        f"{count + 1} 次。拦的原因：短时高频逐文件"
                        "写是逐文件批量写仓的形状，会吃 GitHub "
                        "内容创建二次限流（约 500 次/小时，主额度"
                        "百分比看不见），也绕过批量口径，故设此门。"
                        "正确方法：多文件改动整树一次提交——"
                        f"gh.py push {repo} <branch> --file "
                        "<仓内路径>=<本地文件> 可带多个 --file，"
                        "一提交只计 1 次；或 git 直推。确属单文件"
                        f"小写，等窗口滑过约 {wait} 秒再推即可。"
                        "状态分支 board/stamps/world 已豁免不计"
                        "（板行/戳/快照正常推送不会撞此门，撞了"
                        "说明推的是代码分支）。确属误拦单次 "
                        "TEAM_FILE_WRITE_BLOCK=0 放行并在单内说明。")
                    hint = (f"gh.py push {repo} <branch> --file "
                            "<仓内路径>=<本地文件> [...] 整树批量写入口")
                else:
                    msg = (
                        f"逐文件读绊线拦截（未发送）：{repo} 滚动 "
                        f"60 秒窗口内已 {count} 次 GET contents/"
                        f"git/blobs，达拦截线 {block}，本次是窗口"
                        f"内第 {count + 1} 次。拦的原因：短时高频"
                        "逐文件读是逐文件拉整仓的形状，吃二次限流"
                        "与额度，故设此门。正确方法：整仓/整目录"
                        f"走整包——gh.py repo-read {repo} [branch]"
                        "（本地缓存树，≤2 次 REST）；只读少数文件"
                        f"等窗口滑过约 {wait} 秒再读即可。确属误拦"
                        "单次 TEAM_FILE_READ_BLOCK=0 放行并在单内"
                        "说明。")
                    hint = (f"gh.py repo-read {repo} [branch] "
                            "整仓读入口（本地缓存树，≤2 次 REST）")
                body = json.dumps(
                    {"message": msg, "repo_read": hint,
                     "retry_after_seconds": wait},
                    ensure_ascii=False).encode()
                return body, None
            state[key] = state.get(key, []) + [now]
            tmp = state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f)
            os.replace(tmp, state_path)
            count += 1
    except OSError as e:
        # 状态读写失败不拦调用，但告警可见：绊线失效期间
        # 逐文件高频无人拦，静默吞错会把失效藏起来。
        print(f"[connector_tripwire] 警告：绊线状态读写失败"
              f"（{state_path}），本次未计数放行："
              f"{type(e).__name__}: {e}", file=sys.stderr)
        return None, None
    if warn > 0 and count >= warn:
        if kind == "write":
            return None, (f"{repo} 滚动 60 秒逐次提交写已 "
                          f"{count} 次（提醒线 {warn}）；批量写"
                          "改走整树一次提交（gh.py push）或 "
                          "git 直推")
        return None, (f"{repo} 滚动 60 秒逐文件读已 {count} 次"
                      f"（提醒线 {warn}）；整仓走读改走 "
                      f"gh.py repo-read {repo} [branch]")
    return None, None
