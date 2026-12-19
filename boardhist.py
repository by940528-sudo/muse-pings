#!/usr/bin/env python3
"""boardhist — 板的 git 历史层（只读）：按行走版本、版本时间、转移序列。

为什么存在：年龄口径（设计稿 5.3）要「当前 (state, owner) 组合的
进入时刻」，这只能从 pings 仓 git 历史里走出来——每次板变更都是一
次提交，历史即时间序列，不落新快照（设计稿六节）。本模块是唯一
历史读法：show 的全史、load/stuck 的版本年龄、stats_extract 的
转移事件都建在它上面，不许各命令另拼 git log。

全部只读：只跑 git log 与常驻 git cat-file --batch，不写工作区、
不写远端。
"""
import atexit
import os
import select
import subprocess
import time

import facts


def _git(clone, *args, timeout=120):
    try:
        r = subprocess.run(["git", "-C", clone] + list(args),
                           capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        raise TimeoutError("boardhist git 超时（预算耗尽）")
    if r.returncode != 0:
        return ""
    return r.stdout


class _Batch:
    """常驻 git cat-file --batch 读 blob：一进程问答，免去逐次
    git show 的固定调用税（全量提取 85 秒里 96% 耗在那上面）。
    失败语义与 _git 一致：读不到返回 ""；进程异常退出则重开
    重试一次，再失败返回 ""。"""

    def __init__(self, clone):
        self.clone = clone
        self.proc = None
        self.buf = b""

    def _open(self):
        self._shut()
        self.proc = subprocess.Popen(
            ["git", "-C", self.clone, "cat-file", "--batch"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.buf = b""

    def _shut(self):
        if self.proc is not None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None

    def _fill(self, deadline):
        """select 等 cat-file 输出（deadline 强制，ops#666 返工）：
        到期抛 TimeoutError 不无限阻塞；EOF 抛 OSError。"""
        if deadline is not None:
            rem = deadline - time.monotonic()
            if rem <= 0 or not select.select(
                    [self.proc.stdout], [], [], rem)[0]:
                raise TimeoutError("boardhist 预算耗尽")
        chunk = os.read(self.proc.stdout.fileno(), 65536)
        if not chunk:
            raise OSError("cat-file 输出截断")
        self.buf += chunk

    def _readline(self, deadline):
        while b"\n" not in self.buf:
            self._fill(deadline)
        line, self.buf = self.buf.split(b"\n", 1)
        return line.decode("utf-8", "replace")

    def _read_exact(self, size, deadline):
        while len(self.buf) < size:
            self._fill(deadline)
        data, self.buf = self.buf[:size], self.buf[size:]
        return data

    def read(self, spec, deadline=None):
        """spec＝'<sha>:<path>'；不存在/失败返回 ""。deadline 到期
        抛 TimeoutError 并关进程防半截问答串话（不重试冒充）。"""
        for _try in range(2):
            try:
                if self.proc is None or self.proc.poll() is not None:
                    self._open()
                self.proc.stdin.write((spec + "\n").encode("utf-8"))
                self.proc.stdin.flush()
                header = self._readline(deadline)
                if not header or header.endswith(" missing"):
                    return ""
                size = int(header.split(" ")[2])
                data = self._read_exact(size, deadline)
                self._read_exact(1, deadline)  # 内容尾部的 LF
                return data.decode("utf-8", "surrogateescape")
            except TimeoutError:
                self._shut()
                raise
            except (OSError, ValueError, IndexError):
                self._shut()
        return ""

_batches = {}


def _read_blob(clone, spec, deadline=None):
    batch = _batches.get(clone)
    if batch is None:
        batch = _batches[clone] = _Batch(clone)
    return batch.read(spec, deadline=deadline)


@atexit.register
def _shut_batches():
    for batch in _batches.values():
        batch._shut()


def _row_at(clone, sha, rid, deadline=None):
    """某提交时该行的内容（先活板路径后归档路径）；不存在返回 None。"""
    for path in (f"board/{rid}.tsv", f"board-archive/{rid}.tsv"):
        text = _read_blob(clone, f"{sha}:{path}", deadline=deadline)
        if text:
            rows = facts.parse_board(text)
            if rows:
                return rows[0]
    return None


def row_versions(clone, rid, deadline=None):
    """该行全部版本 [(epoch, row|None)]，时刻升序。None＝该提交后
    文件不存在（删除点；归档是移动，删除点后通常紧跟归档版本）。
    deadline 为 time.monotonic() 时刻（板行 3832 本地段预算）：
    git log 超时按剩余预算截断，逐版本读 blob 前核到期，
    到期抛 TimeoutError 不返回半截版本序列冒充完整。"""
    timeout = 120
    if deadline is not None:
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise TimeoutError("boardhist 预算耗尽")
        timeout = min(120, rem)
    # 版本源两路：main 历史（活板期＋迁移前归档期路径）与
    # archive 孤儿分支历史（迁移后归档期，ops#658）。两路按
    # 时刻合并；迁移首版与迁移前末版内容相同，去连续重复版，
    # show/chain 呈现与迁移前逐例一致。
    seen_sha = set()
    entries = []
    for ref in ("HEAD", "origin/main",
                f"origin/{facts.ARCHIVE_BRANCH}"):
        out = _git(clone, "log", "--reverse", "--format=%H %ct",
                   ref, "--", f"board/{rid}.tsv",
                   f"board-archive/{rid}.tsv", timeout=timeout)
        for line in out.splitlines():
            parts = line.split()
            if len(parts) != 2 or parts[0] in seen_sha:
                continue
            seen_sha.add(parts[0])
            entries.append((int(parts[1]), parts[0]))
    entries.sort()
    versions = []
    for epoch, sha in entries:
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("boardhist 预算耗尽")
        row = _row_at(clone, sha, rid)
        if versions and row is not None \
                and versions[-1][1] == row:
            continue
        versions.append((epoch, row))
    return versions


def transitions(versions):
    """版本序列 -> 转移序列：每项 {epoch, gen, state, owner,
    lease_until, dispatched（set/cleared/None）, changed（变化字段名）,
    present}。首个版本 changed 记为 ["created"]（或归档首现）。"""
    out = []
    prev = None
    for epoch, row in versions:
        if row is None:
            if prev is not None:
                out.append({"epoch": epoch, "gen": prev.get("gen"),
                            "state": prev.get("state"),
                            "owner": prev.get("owner"),
                            "lease_until": prev.get("lease_until"),
                            "dispatched": None, "changed": ["deleted"],
                            "present": False})
            prev = None
            continue
        meta = facts.parse_meta(row.get("meta") or "")
        disp = "set" if meta.get("dispatched") else None
        if prev is None:
            changed = ["created"]
        else:
            changed = [k for k in ("state", "owner", "gen", "lease_until",
                                   "blocked_by", "kind", "ref", "title")
                       if row.get(k) != prev.get(k)]
            pmeta = facts.parse_meta(prev.get("meta") or "")
            if bool(pmeta.get("dispatched")) != bool(meta.get("dispatched")):
                disp = "set" if meta.get("dispatched") else "cleared"
                changed.append("dispatched")
            elif meta.get("dispatched") and \
                    meta.get("dispatched") != pmeta.get("dispatched"):
                disp = "set"
                changed.append("dispatched")
        out.append({"epoch": epoch, "gen": row.get("gen"),
                    "state": row.get("state"), "owner": row.get("owner"),
                    "lease_until": row.get("lease_until"),
                    "dispatched": disp, "changed": changed,
                    "present": True})
        prev = row
    return out


def entered_at(versions):
    """当前 (state, owner) 组合的进入时刻（版本时间）：从最新版本
    往回走，组合不变则继续，变了即停，取该段最早版本的时刻。
    无版本或最新版本不存在（行已删）返回 None。"""
    if not versions:
        return None
    latest = versions[-1][1]
    if latest is None:
        return None
    combo = (latest.get("state"), latest.get("owner"))
    since = versions[-1][0]
    for epoch, row in reversed(versions[:-1]):
        if row is None or (row.get("state"), row.get("owner")) != combo:
            break
        since = epoch
    return since


FAST_TIMEOUT_SEC = 120  # 无 deadline 时单行上限（旧路 _git 120s 同口径）


def _log_lines(proc, deadline):
    """git log stdout 逐行（select 强制 deadline，ops#666 返工）：
    git 阻塞无输出时到期抛 TimeoutError，不靠逐行核时。"""
    buf = b""
    while True:
        if b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            yield line.decode("utf-8", "replace")
            continue
        rem = deadline - time.monotonic()
        if rem <= 0 or not select.select(
                [proc.stdout], [], [], rem)[0]:
            raise TimeoutError("boardhist 预算耗尽")
        chunk = os.read(proc.stdout.fileno(), 65536)
        if not chunk:
            if buf:
                yield buf.decode("utf-8", "replace")
            return
        buf += chunk


def entered_at_fast(clone, rid, deadline=None):
    """entered_at 等价快路（ops#666）：git log 最新往回流式走，
    (state, owner) 组合变化/删除点即停并终止 git，不再逐行
    --reverse 全史扫描＋逐版本读 blob（实测全史路每行约
    2.5s 与版本数无关，12 行即耗尽 ages 预算；快路只扫到
    组合段边界，近期行近乎零成本）。结果与
    entered_at(row_versions(...)) 逐行一致：最新版本不存在
    （删除点）或无版本返回 None。deadline 强制：git log 与
    cat-file 两处阻塞读均 select 等待、到期抛 TimeoutError
    不返回半截；无 deadline 时以 FAST_TIMEOUT_SEC 为上限，
    ages_for 不失去旧路 120s 封顶。"""
    if deadline is None:
        deadline = time.monotonic() + FAST_TIMEOUT_SEC
    if time.monotonic() >= deadline:
        raise TimeoutError("boardhist 预算耗尽")
    proc = subprocess.Popen(
        ["git", "-C", clone, "log", "--format=%H %ct", "--",
         f"board/{rid}.tsv", f"board-archive/{rid}.tsv"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    try:
        combo = since = None
        for line in _log_lines(proc, deadline):
            parts = line.split()
            if len(parts) != 2:
                continue
            sha, epoch = parts[0], int(parts[1])
            row = _row_at(clone, sha, rid, deadline=deadline)
            if combo is None:
                if row is None:
                    return None
                combo = (row.get("state"), row.get("owner"))
                since = epoch
                continue
            if row is None or \
                    (row.get("state"), row.get("owner")) != combo:
                break
            since = epoch
        return since
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()

def ages_for(clone, rids):
    """批量取版本进入时刻 {rid: epoch|None}（load/stuck 的年龄源）。
    只对需要年龄的行调用（在办/池 ready），不全板走。逐行
    entered_at_fast 最新往回流式走（ops#666：实测 12 行
    全史路约 38s、快路约 5.5s；单次批量 git log --name-only
    反更慢约 11.6s、并行撞共享 cat-file 与 CPU，均不用），
    与全史路结果一致。"""
    return {rid: entered_at_fast(clone, rid) for rid in rids}


def ages_for_budget(clone, rids, deadline):
    """带预算的 ages_for（板行 3832 首审必改 2）：deadline 为
    time.monotonic() 时刻。返回 (ages, unfinished)：预算内算完
    的行 ages 为进入时刻（无版本 None），未算完的行 ages 为
    None 且列入 unfinished，调用方标 unknown 不当干净。"""
    ages, unfinished = {}, []
    for rid in rids:
        if unfinished or time.monotonic() >= deadline:
            ages[rid] = None
            unfinished.append(rid)
            continue
        try:
            ages[rid] = entered_at_fast(clone, rid,
                                        deadline=deadline)
        except TimeoutError:
            ages[rid] = None
            unfinished.append(rid)
    return ages, unfinished


def board_commits(clone):
    """全量走一遍板历史：生成 (epoch, sha, [(status, path), ...])，
    时刻升序。status 为 git name-status 的首字母（A/M/D/R/C）。
    stats_extract 的唯一历史入口（设计稿第 5 步）。"""
    # main 历史＋archive 分支历史合并（ops#658）：归档事件迁移
    # 后落在 archive 分支，统计口径不变。按时刻排序输出。
    commits = []
    seen_sha = set()
    for ref in ("HEAD", "origin/main",
                f"origin/{facts.ARCHIVE_BRANCH}"):
        out = _git(clone, "log", "--reverse",
                   "--format=COMMIT %H %ct", "--name-status",
                   ref, "--", "board", "board-archive")
        cur = None
        for line in out.splitlines():
            if line.startswith("COMMIT "):
                if cur is not None:
                    commits.append(cur)
                _c, sha, epoch = line.split()
                cur = (int(epoch), sha, [])
            elif line.strip() and cur is not None:
                parts = line.split("\t")
                status = parts[0][:1]
                path = parts[-1]
                if (path.startswith("board/") or
                        path.startswith("board-archive/")) \
                        and path.endswith(".tsv"):
                    cur[2].append((status, path))
        if cur is not None:
            commits.append(cur)
    commits.sort(key=lambda c: c[0])
    for epoch, sha, changes in commits:
        if sha in seen_sha:
            continue
        seen_sha.add(sha)
        yield epoch, sha, changes

def file_row_at(clone, sha, path):
    """某提交时某路径的行内容；不存在/解析不出返回 None。"""
    text = _read_blob(clone, f"{sha}:{path}")
    if not text:
        return None
    rows = facts.parse_board(text)
    return rows[0] if rows else None
