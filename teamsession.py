#!/usr/bin/env python3
"""teamsession — 本机稳定会话号与 holder 串（命令层下沉件）。

会话号是本机逻辑身份：显式 TEAM_SESSION 优先，未设取本机
稳定会话文件（clone 之外、不进 git），同机同代号跨进程取
同一值；读/写失败回退确定性派生并出声，永不每进程随机。
team 以 from-import 转出本模块符号，调用点与测试面不变。
"""
import hashlib
import os
import re
import secrets
import socket
import sys
import time

import flags  # 开关统一登记入口（TEAM_SESSION_FILE）


# ---------- 会话锁（holder 列） ----------
# 会话号来源（现状）：
# - 显式设了 TEAM_SESSION：以它为准。故意多会话隔离、takeover 演练、
#   轮次正文带固定值都走这条；显式不同值之间 holder 仍互拦。
# - 未设：取本机稳定会话文件 ~/.team-session（clone 之外、不进 git、
#   不被 clone 同步覆盖；TEAM_SESSION_FILE 可改路径，供测试隔离）。
#   文件不存在时生成一次并以 O_EXCL 原子落盘，此后同机同代号的
#   父轮、子 agent 与后续轮次跨进程取到同一值，claim→dispatch/done
#   不靠每轮带 TEAM_SESSION。不同机器各自生成、取值不同，跨机双开
#   仍被 holder 拦下。
# - 取舍：稳定源使同机同代号的 holder 成为「本机逻辑身份」，同机
#   双开不再被 holder 区分；并发保护靠 gen/owner 核对、CAS 写、
#   租约与 next 呈现。需要真隔离时显式设 TEAM_SESSION。
# - 稳定文件读/写失败或内容不合法：回退确定性派生
#   （hostname＋machine-id＋home 的 sha256 前缀）并向 stderr 提示，
#   永不回退每进程随机——随机正是跨进程 holder 必拦的根因。

_SESSION_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")


def _session_file():
    return os.path.expanduser(flags.get("TEAM_SESSION_FILE"))


def _fallback_session(reason):
    parts = [socket.gethostname(), os.path.expanduser("~")]
    try:
        with open("/etc/machine-id", encoding="utf-8") as f:
            parts.append(f.read().strip())
    except OSError:
        pass
    digest = hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]
    print(f"warning: 本机稳定会话文件不可用（{reason}），会话号回退"
          f"确定性派生 host-{digest}（不随机）；修好会话文件或显式设 "
          f"TEAM_SESSION 可恢复本机逻辑身份", file=sys.stderr)
    return f"host-{digest}"


def _read_session_file(path):
    """读稳定会话文件：合法返回会话号，内容不合法返回 None，
    文件不存在抛 FileNotFoundError，其余读错抛 OSError。"""
    with open(path, encoding="utf-8") as f:
        value = f.read().strip()
    return value if _SESSION_RE.fullmatch(value) else None


def _stable_session(path=None):
    path = path or _session_file()
    try:
        value = _read_session_file(path)
    except FileNotFoundError:
        value = None
        missing = True
    except OSError as e:
        return _fallback_session(f"读 {path} 失败：{e}")
    else:
        missing = False
        if value:
            return value
    if not missing:
        return _fallback_session(f"{path} 内容不合法")
    value = secrets.token_hex(8)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # 并发首创：另一进程刚建文件，等它写完再读同一值
        for _ in range(50):
            try:
                got = _read_session_file(path)
            except OSError:
                got = None
            if got:
                return got
            time.sleep(0.02)
        return _fallback_session(f"并发创建 {path} 后读不到合法会话号")
    except OSError as e:
        return _fallback_session(f"写 {path} 失败：{e}")
    try:
        os.write(fd, (value + "\n").encode())
    except OSError as e:
        return _fallback_session(f"写 {path} 失败：{e}")
    finally:
        os.close(fd)
    return value


def resolve_session():
    explicit = os.environ.get("TEAM_SESSION")
    if explicit:
        return explicit
    return _stable_session()


_SESSION = None


def session_id():
    global _SESSION
    if _SESSION is None:
        _SESSION = resolve_session()
    return _SESSION


def my_holder(me):
    return f"{me}/{session_id()}"


