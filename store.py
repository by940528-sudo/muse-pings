#!/usr/bin/env python3
"""store — board/stamps/world/archive 唯一写路径（工具重构二轮
终稿第 8 条，by940528-sudo/muse-ops#647）。

CAS＋重试只留一处实现（本文件 Store）：调用方给 plan 闭包，
plan 每轮重读快照、重算写集（必须可重入）；Store 逐笔带
expect sha 落写，撞冲突（409，或新建撞已有文件的 422）整轮
重放 plan，业务异常（plan 抛的任何异常）直接上抛不重试，
非冲突写失败响亮抛 WriteError。单笔新建撞号可带 bump 闭包
就地顺延（不整笔重读），bump 规则由调用方判据决定。

三种后端（单次尝试、无重试，重试归 Store）：
- RestBackend：成员机 REST（Contents/Git Data API，经
  gh.transport 打点单点）；
- GitBackend：Actions 本地 git 管道（fetch 分支头→临时 index
  建 tree→commit-tree→push 非强推，push 撞并发回 409）；
- FakeBackend：测试/影子（内存，或 root 落盘影子文件；CAS
  语义与 GitHub Contents 同口径：sha 不符 409、新建撞已有
  422、删不存在 404）。

后端接口（鸭子类型，测试替身同形即可注入）：
  put_contents(repo, path, content, message, sha=None, branch=None)
  delete_contents(repo, path, message, sha=None, branch=None)
  batch_write(repo, branch, entries, message, expect_shas=None)
      entries=[(path, content|None)]，None=删除；expect_shas
      核对不符回 409 且零写入
  get_contents(repo, path, branch=None) -> (status, text, sha)
  issue 侧（文员动作执行用，可选）：get_issue/patch_issue/
      list_comments/post_comment
sha=None 表示新建（文件须不存在）；无条件覆盖走
Store.write_file（先读现行 sha 再写，冲突重读重试）。
"""
import base64
import hashlib
import inspect
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gh import transport  # noqa: E402

REPO = "by940528-sudo/muse-pings"
CONFLICT_STATUS = 409
CREATE_EXISTS_STATUS = 422

# ---- 单写者声明（工具重构二轮终稿第 12 条，ops#648）----
# 每类仓内数据恰一个写入者（角色）；modules 是该角色在代码里
# 允许构造写操作的模块名单（相对仓根），名单外模块写该类数据
# 由 clerk/tests/single_writer_test.py lint 报红（与
# layering_test/criteria_single_test 同款：声明在正本、检测放
# 测试）。类别与名单以落地时实测为准：新增数据类别或写入
# 模块先改本表、再写代码；删类别同批删行（lint 核覆盖）。
# board 的写入者是「认领人本人＋reconciler」一个角色面：
# 成员经 team 写自己的行，文员/巡查（reconciler 面）经
# reconciler/apply、patrol、wholeskip 落派生行与收尾——同一
# 角色声明、六个构造模块（boardio 承巡查物化/提交构造、
# reconciler/stale_copies 承已归档旧副本清扫），名单外
# 第七个模块写 board 即红。
# board 正本在孤儿分支：一切 board 写只落 board 分支，
# main 上无 board/、无回退声明。
SINGLE_WRITERS = (
    {"category": "board", "branch": "board",
     "paths": ("board/",),
     "writer": "认领人本人＋reconciler",
     "modules": ("team", "reconciler/apply.py", "patrol.py",
                 "wholeskip.py", "boardio.py",
                 "reconciler/stale_copies.py")},
    {"category": "archive", "branch": "archive",
     "paths": ("board-archive/",),
     "writer": "reconciler",
     "modules": ("reconciler/apply.py",
                 "reconciler/stale_copies.py")},
    {"category": "stamps", "branch": "stamps",
     "paths": ("stamps/",),
     "writer": "本人门铃",
     "modules": ("doorbell.py",)},
    {"category": "batch-ledger", "branch": "stamps",
     "paths": ("stamps/batches/",),
     "writer": "认领人本人",
     "modules": ("team",)},
    {"category": "world", "branch": "world",
     "paths": ("world.json", "brief.json", "inbox/", "ci/",
               "metrics/"),
     "writer": "reconciler",
     "modules": ("worldbuild.py",)},
    {"category": "readings-cache", "branch": "world",
     "paths": ("snapshot/readings.json",),
     "writer": "任一成员 publish panel 刷新（CAS 单赢家）",
     "modules": ("v2/publish.py",)},
    {"category": "clerk-metrics", "branch": "main",
     "paths": ("metrics/rest-clerk.json",
               "metrics/last-full-scan.json"),
     "writer": "文员",
     "modules": ("reconciler/common.py",)},
    {"category": "patrol-inbox", "branch": "world",
     "paths": ("inbox/patrol.json", "inbox/patrol.md"),
     "writer": "巡查",
     "modules": ("patrol.py",)},
    {"category": "org-facts", "branch": "world",
     "paths": ("org-facts.json",),
     "writer": "持组织凭据的成员机生产者（门铃顺带）",
     "modules": ("orgfacts.py",)},
    {"category": "transfer", "branch": "main",
     "paths": ("transfer/",),
     "writer": "文员（过期清理）",
     "modules": ("reconciler/apply.py",)},
)


def writer_for_path(path, branch=None):
    """路径（＋分支）-> 单写者声明行或 None。长前缀优先
    （stamps/batches/ 先于 stamps/，metrics 具名文件先于
    world 的 metrics/）；branch 给定时只认该分支的类别，
    不给时跨分支同名路径取长前缀者。"""
    best = None
    for row in SINGLE_WRITERS:
        branches = row["branch"] if isinstance(row["branch"], tuple) else (row["branch"],)
        if branch is not None and branch not in branches:
            continue
        for prefix in row["paths"]:
            if path == prefix or path.startswith(prefix):
                if best is None or len(prefix) > best[0]:
                    best = (len(prefix), row)
    return best[1] if best else None


def blob_sha(content):
    """git blob sha（与 GitHub blob sha 同算法），str/bytes 皆可。"""
    data = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha1(
        b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def summarize(data):
    """GitHub 错误体只取 message 一句（不整段 JSON 淹没真因）。"""
    if isinstance(data, dict):
        msg = data.get("message")
        if msg:
            return " ".join(str(msg).split())[:300]
        return " ".join(json.dumps(data, ensure_ascii=False).split())[:300]
    return " ".join(str(data).split())[:300] or "(无响应)"


class WriteError(RuntimeError):
    """非冲突写失败（或重试耗尽）：status/detail/path 供调用方
    分级处置，不静默吞。"""

    def __init__(self, status, detail, path=""):
        self.status = status
        self.detail = detail
        self.path = path
        super().__init__(f"write failed {path} status={status}: {detail}")


class ConflictError(WriteError):
    """CAS 冲突重试耗尽。"""


class Write:
    """一笔 CAS 写：content=None 删除；expect_sha=None 新建；
    bump 为可选闭包，单笔新建撞号时返回下一笔 Write（顺延
    行号等）或 None（放弃顺延、走整轮重放）。"""

    __slots__ = ("path", "content", "expect_sha", "branch", "bump",
                 "on_success", "message")

    def __init__(self, path, content, expect_sha, branch=None,
                 bump=None, on_success=None, message=None):
        self.path = path
        self.content = content
        self.expect_sha = expect_sha
        self.branch = branch
        self.bump = bump
        self.on_success = on_success
        self.message = message


def _is_conflict(status, expect_sha):
    return status == CONFLICT_STATUS or (
        status == CREATE_EXISTS_STATUS and expect_sha is None)


class Store:
    """唯一 CAS/重试实现。backend 为三后端之一（或同形替身）；
    log 为可选打点回调（每笔写一行），sleep 可注入（测试免等）。"""

    def __init__(self, backend, repo=REPO, log=None, sleep=None):
        self.backend = backend
        self.repo = repo
        self._log = log or (lambda _msg: None)
        self._sleep = sleep or (
            lambda attempt: time.sleep(random.uniform(0.3, 1.2) * attempt))

    # ---- 读 ----
    def read(self, path, branch=None):
        """-> (status, text, sha)；后端无 get_contents 时抛
        AttributeError，调用方按读不到处置。"""
        getter = self.backend.get_contents
        try:
            return getter(self.repo, path, branch=branch)
        except TypeError:
            return getter(self.repo, path)

    # ---- 单次尝试（无重试） ----
    def attempt_write(self, write, message):
        message = write.message or message
        """-> (ok, status, detail)。传输异常回 (False, None, …)
        不抛，调用方据 status 分级。"""
        try:
            if write.content is None:
                dele = self.backend.delete_contents
                try:
                    status, data = dele(self.repo, write.path, message,
                                        write.expect_sha,
                                        branch=write.branch)
                except TypeError:
                    status, data = dele(self.repo, write.path, message,
                                        write.expect_sha)
            else:
                put = self.backend.put_contents
                try:
                    status, data = put(self.repo, write.path, write.content,
                                       message, write.expect_sha,
                                       branch=write.branch)
                except TypeError:
                    status, data = put(self.repo, write.path, write.content,
                                       message, write.expect_sha)
        except Exception as e:
            self._log(f"PUT {write.path} transport-error {e}")
            return False, None, f"transport error: {e}"
        self._log(f"PUT {write.path} status={status}")
        if status in (200, 201):
            return True, status, ""
        return False, status, f"status={status} 响应：{summarize(data)}"

    # ---- 事务：plan 重放 ----
    def transact(self, plan, message, retries=5, on_retry=None):
        """plan() -> (writes, result)：writes 为 [Write]。
        任一笔 CAS 冲突整轮重放 plan（plan 须可重入、每轮重读
        快照重算）；plan 抛业务异常直接上抛；非冲突写失败抛
        WriteError；冲突耗尽抛 ConflictError。返回 result。"""
        last = None
        for attempt in range(1, retries + 1):
            writes, result = plan()
            conflict = None
            for write in writes:
                ok, status, detail = self.attempt_write(write, message)
                while (not ok and len(writes) == 1 and write.bump
                       and _is_conflict(status, write.expect_sha)):
                    nxt = write.bump()
                    if nxt is None:
                        break
                    write = nxt
                    ok, status, detail = self.attempt_write(write, message)
                if ok:
                    if write.on_success:
                        write.on_success()
                    continue
                if _is_conflict(status, write.expect_sha):
                    conflict = (write, status, detail)
                    break
                raise WriteError(status, detail, write.path)
            if conflict is None:
                return result
            write, status, detail = conflict
            last = ConflictError(status, detail, write.path)
            if attempt < retries:
                if on_retry:
                    on_retry(attempt, retries, write, status, detail)
                else:
                    print(f"write conflict on {write.path} "
                          f"(attempt {attempt}/{retries}): {detail} "
                          f"— 重读重算", file=sys.stderr)
                self._sleep(attempt)
        raise last

    # ---- 无条件覆盖（本人戳/metrics 等单写者文件） ----
    def write_file(self, path, content, message, branch=None,
                   known_sha=None, retries=5, on_retry=None):
        """无条件写一个文件：先读现行 sha 再带 sha 写（known_sha
        只许首轮用，冲突后重读现行 sha）。任何失败都重试至
        retries 次（单写者文件无业务冲突语义），耗尽抛
        WriteError。返回成功状态码。

        读不到 sha 时只有读回 404（确认文件不存在）才许无 sha
        新建；其余读失败（非 404 状态、200 无 sha、读抛异常）
        一律不落写、按失败尝试重试重读——把读失败当新建无 sha
        写既有文件必撞 422 sha wasn't supplied，且真因（读失败）
        被 422 掩盖（by940528-sudo/muse-ops#676 板行 4813）。"""
        last = ""
        status = None
        for attempt in range(1, retries + 1):
            sha = known_sha if attempt == 1 else None
            if sha is None:
                try:
                    _st, _text, sha = self.read(path, branch=branch)
                except Exception as e:
                    _st, sha = None, None
                    read_detail = f"read error: {e}"
                else:
                    read_detail = f"read status={_st} 无 sha"
                self._log(f"GET {path} status={_st}")
                if sha is None and _st != 404:
                    status, detail = _st, (
                        f"status={_st} 读现行 sha 失败（{read_detail}），"
                        "未确认不存在不无 sha 落写")
                    ok = False
                else:
                    ok, status, detail = self.attempt_write(
                        Write(path, content, sha, branch=branch),
                        message)
            else:
                ok, status, detail = self.attempt_write(
                    Write(path, content, sha, branch=branch), message)
            if ok:
                return status
            last = detail
            if attempt < retries:
                if on_retry:
                    on_retry(attempt, retries, path, status, detail)
                else:
                    print(f"write failed (attempt {attempt}/{retries}): "
                          f"PUT {path} -> {detail}", file=sys.stderr)
                self._sleep(attempt)
        raise WriteError(status, last, path)

    # ---- 整批发布（归档批写/world 发布） ----
    def publish(self, plan, message, branch="main", retries=2,
                on_retry=None):
        """plan() -> (entries, expect_shas, result)：entries 为
        [(path, content|None)] 整批一次落盘（后端 batch_write）；
        撞 409/422（expect 核对不符或 ref 并发）重放 plan 重读
        合并后重试；后端不支持 expect_shas 核对时 fail-closed
        抛 ConflictError 零写入，不降级无条件覆盖。"""
        batch = getattr(self.backend, "batch_write", None)
        if batch is None:
            raise WriteError(None, "no-batch-backend", branch)
        last = None
        for attempt in range(1, retries + 1):
            entries, expect_shas, result = plan()
            if not entries:
                return result  # 空批不落空提交（如归档 main 独有行无删除段）
            if expect_shas and not _accepts_expect_shas(batch):
                raise ConflictError(
                    CONFLICT_STATUS, "batch-no-expect-sha", branch)
            try:
                status, data = batch(self.repo, branch, entries, message,
                                     expect_shas=expect_shas)
            except Exception as e:
                raise WriteError(None, f"transport error: {e}", branch)
            self._log(f"BATCH {branch} {len(entries)} entries "
                      f"status={status}")
            if status in (200, 201):
                return result
            detail = f"status={status} 响应：{summarize(data)}"
            if status not in (CONFLICT_STATUS, CREATE_EXISTS_STATUS):
                raise WriteError(status, detail, branch)
            last = ConflictError(status, detail, branch)
            if attempt < retries:
                if on_retry:
                    on_retry(attempt, retries, branch, status, detail)
                self._sleep(attempt)
        raise last


def _accepts_expect_shas(fn):
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return "expect_shas" in params or any(
        v.kind == inspect.Parameter.VAR_KEYWORD for v in params.values())


# ---------------------------------------------------------------- 后端

class RestBackend:
    """成员 REST 后端：Contents/Git Data API 单次尝试，重试归
    Store。issue 侧凭据与写板分开：CLERK_GH_TOKEN 在位时 issue
    调用临时切换 TEAM_AUTH（文员 live 口径），写板恒 TEAM_AUTH。"""

    def put_contents(self, repo, path, content, message, sha=None,
                     branch=None):
        return transport.put_contents(repo, path, content, message,
                                           sha, branch=branch)

    def delete_contents(self, repo, path, message, sha=None, branch=None):
        return transport.delete_contents(repo, path, message, sha,
                                              branch=branch)

    def get_contents(self, repo, path, branch=None):
        st, data = transport.call("GET", repo, path, ref=branch)
        if st != 200 or not isinstance(data, dict):
            return st, None, None
        try:
            text = base64.b64decode(
                data.get("content") or "").decode("utf-8")
        except Exception:
            return st, None, None
        return 200, text, data.get("sha")

    def batch_write(self, repo, branch, entries, message,
                    expect_shas=None):
        """Git Data 一次 tree/commit 落多文件（单次尝试）：先读
        分支头与基树，expect_shas 核对不符回 409 零写入；ref
        更新 force=False，撞并发回 409/422 由 Store.publish
        重放 plan 重新核对，不带旧核对落盘。"""
        tree_entries = [
            {"path": path, "mode": "100644", "type": "blob",
             "sha": None} if content is None else
            {"path": path, "mode": "100644", "type": "blob",
             "content": content}
            for path, content in entries]
        status, data = transport.call_api(
            "GET", repo, f"git/ref/heads/{branch}")
        head = ((data or {}).get("object") or {}).get("sha") \
            if isinstance(data, dict) else None
        if status != 200 or not head:
            return status, data
        status, data = transport.call_api(
            "GET", repo, f"git/commits/{head}")
        base_tree = ((data or {}).get("tree") or {}).get("sha") \
            if isinstance(data, dict) else None
        if status != 200 or not base_tree:
            return status, data
        if expect_shas:
            status, data = transport.call_api(
                "GET", repo, f"git/trees/{base_tree}?recursive=1")
            if status != 200 or not isinstance(data, dict):
                return status, data
            current = {x["path"]: x.get("sha")
                       for x in data.get("tree", [])
                       if x.get("type") == "blob" and x.get("path")}
            mismatched = sorted(
                path for path, sha in expect_shas.items()
                if current.get(path) != sha)
            if mismatched:
                return CONFLICT_STATUS, {
                    "expect_shas_mismatch": mismatched}
        status, data = transport.call_api(
            "POST", repo, "git/trees",
            {"base_tree": base_tree, "tree": tree_entries})
        tree_sha = (data or {}).get("sha") if isinstance(data, dict) \
            else None
        if status not in (200, 201) or not tree_sha:
            return status, data
        status, data = transport.call_api(
            "POST", repo, "git/commits",
            {"message": message, "tree": tree_sha, "parents": [head]})
        commit_sha = (data or {}).get("sha") if isinstance(data, dict) \
            else None
        if status not in (200, 201) or not commit_sha:
            return status, data
        return transport.call_api(
            "PATCH", repo, f"git/refs/heads/{branch}",
            {"sha": commit_sha, "force": False})

    def _issue_api(self, method, repo, path, body=None):
        if not os.environ.get("CLERK_GH_TOKEN"):
            return transport.call_api(method, repo, path, body)
        # 线程级切换（与 reconciler 入口同口径）：改进程环境会让
        # 并发在飞的其它凭据请求在发出/记录时串池。
        old = transport.set_thread_auth("env:CLERK_GH_TOKEN")
        try:
            return transport.call_api(method, repo, path, body)
        finally:
            transport.set_thread_auth(old)

    def get_issue(self, repo, number):
        return self._issue_api("GET", repo, f"issues/{number}")

    def patch_issue(self, repo, number, body):
        return self._issue_api("PATCH", repo, f"issues/{number}", body)

    def list_comments(self, repo, number):
        return self._issue_api(
            "GET", repo, f"issues/{number}/comments?per_page=100")

    def post_comment(self, repo, number, body):
        return self._issue_api(
            "POST", repo, f"issues/{number}/comments", {"body": body})


class GitBackend:
    """Actions 本地 git 后端：以分支头为基、临时 index 建 tree、
    commit-tree 单提交、push 非强推（不强推、不动工作区与
    当前检出分支）。push 前 fetch 分支头（显式 refspec 防单
    分支克隆冻结）；expect sha 对分支头树核对，不符回 409
    零写入；push 撞并发（non-fast-forward）回 409 由 Store
    重放。push=False 时只落本地分支 ref（离线测试/world
    dry-run）。"""

    def __init__(self, root, push=True, ident="store", fetch=None):
        self.root = root
        self.push = push
        self.ident = ident
        self._fetch = fetch  # 可注入 fetch 闭包（teamlib.fetch_args 口径）
        self._head_cache = {}  # branch -> commit（写成功更新、冲突失效）
        self.last_commit = ""

    def _git(self, args, input_bytes=None, env_extra=None):
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        p = subprocess.run(["git", "-C", self.root] + list(args),
                           input=input_bytes, capture_output=True, env=env)
        return p.returncode, p.stdout, p.stderr

    def head(self, branch):
        """分支头 commit（无此分支回 ""）。"""
        return self._parent(branch)

    def _parent(self, branch):
        if branch in self._head_cache:
            return self._head_cache[branch]
        if self.push:
            if self._fetch:
                self._fetch(self.root, branch)
            else:
                self._git(["fetch", "-q", "origin",
                           f"+refs/heads/{branch}:refs/remotes/origin/{branch}"])
        for ref in (f"origin/{branch}", f"refs/heads/{branch}"):
            rc, out, _ = self._git(["rev-parse", "--verify", "-q", ref])
            if rc == 0 and out.strip():
                head = out.strip().decode()
                self._head_cache[branch] = head
                return head
        return ""

    def _tree_shas(self, parent):
        if not parent:
            return {}
        rc, out, _ = self._git(["ls-tree", "-r", "-z", parent])
        if rc != 0:
            return {}
        shas = {}
        for entry in out.decode("utf-8", "replace").split("\0"):
            if "\t" not in entry:
                continue
            meta, path = entry.split("\t", 1)
            parts = meta.split()
            if len(parts) >= 3 and parts[1] == "blob":
                shas[path] = parts[2]
        return shas

    def get_contents(self, repo, path, branch=None):
        parent = self._parent(branch or "main")
        if not parent:
            return 404, None, None
        rc, out, _ = self._git(["show", f"{parent}:{path}"])
        if rc != 0:
            return 404, None, None
        return 200, out.decode("utf-8"), blob_sha(out)

    def list_paths(self, branch):
        """分支头树全部路径（world 受管命名空间清理用）。"""
        return sorted(self._tree_shas(self._parent(branch)))

    def batch_write(self, repo, branch, entries, message,
                    expect_shas=None):
        parent = self._parent(branch)
        current = self._tree_shas(parent)
        for path, sha in (expect_shas or {}).items():
            if current.get(path) != sha:
                self._head_cache.pop(branch, None)
                return CONFLICT_STATUS, {
                    "expect_shas_mismatch": [path]}
        fd, index = tempfile.mkstemp(prefix="store-index-")
        os.close(fd)
        os.unlink(index)
        env = {"GIT_INDEX_FILE": index}
        try:
            rc, _, err = self._git(["read-tree", parent or "--empty"],
                                   env_extra=env)
            if rc != 0:
                return 500, {"message": f"read-tree rc={rc} "
                                        f"{err.decode('utf-8', 'replace')[:200]}"}
            for path, content in entries:
                if content is None:
                    rc, _, err = self._git(
                        ["update-index", "--force-remove", "--", path],
                        env_extra=env)
                else:
                    rc, out, err = self._git(
                        ["hash-object", "-w", "--stdin"],
                        input_bytes=content.encode("utf-8"))
                    if rc == 0:
                        blob = out.strip().decode()
                        rc, _, err = self._git(
                            ["update-index", "--add", "--cacheinfo",
                             f"100644,{blob},{path}"], env_extra=env)
                if rc != 0:
                    return 500, {"message": f"update-index {path} rc={rc}"}
            rc, out, err = self._git(["write-tree"], env_extra=env)
            if rc != 0:
                return 500, {"message": f"write-tree rc={rc}"}
            tree = out.strip().decode()
        finally:
            if os.path.exists(index):
                os.unlink(index)
        args = ["commit-tree", tree, "-m", message]
        if parent:
            args += ["-p", parent]
        ident = {
            "GIT_AUTHOR_NAME": os.environ.get("GIT_AUTHOR_NAME")
            or self.ident,
            "GIT_AUTHOR_EMAIL": os.environ.get("GIT_AUTHOR_EMAIL")
            or f"{self.ident}@localhost",
            "GIT_COMMITTER_NAME": os.environ.get("GIT_COMMITTER_NAME")
            or self.ident,
            "GIT_COMMITTER_EMAIL": os.environ.get("GIT_COMMITTER_EMAIL")
            or f"{self.ident}@localhost"}
        rc, out, err = self._git(args, env_extra=ident)
        if rc != 0:
            return 500, {"message": f"commit-tree rc={rc}"}
        commit = out.strip().decode()
        self.last_commit = commit
        if self.push:
            rc, _, err = self._git(
                ["push", "-q", "origin", f"{commit}:refs/heads/{branch}"])
            if rc != 0:
                text = err.decode("utf-8", "replace")
                if "non-fast-forward" in text or "fetch first" in text \
                        or "rejected" in text:
                    self._head_cache.pop(branch, None)
                    return CONFLICT_STATUS, {
                        "message": f"push {branch} 撞并发：{text[:200]}",
                        "commit": commit}
                return 500, {"message": f"push {branch} rc={rc} "
                                        f"{text[:200]}",
                             "commit": commit}
        else:
            rc, _, err = self._git(
                ["update-ref", f"refs/heads/{branch}", commit])
            if rc != 0:
                return 500, {"message": f"update-ref rc={rc}",
                             "commit": commit}
        self._head_cache[branch] = commit
        self.last_commit = commit
        return 201, {"commit": commit}

    def put_contents(self, repo, path, content, message, sha=None,
                     branch=None):
        branch = branch or "main"
        current = self._tree_shas(self._parent(branch))
        cur = current.get(path)
        if sha is None and cur is not None:
            return CREATE_EXISTS_STATUS, {"message": f"{path} 已存在"}
        if sha is not None and cur != sha:
            return CONFLICT_STATUS, {"message": f"{path} sha 不符"}
        return self.batch_write(repo, branch, [(path, content)], message,
                                expect_shas={path: sha} if sha else None)

    def delete_contents(self, repo, path, message, sha=None, branch=None):
        branch = branch or "main"
        current = self._tree_shas(self._parent(branch))
        cur = current.get(path)
        if cur is None:
            return 404, {"message": f"{path} 不存在"}
        if sha is not None and cur != sha:
            return CONFLICT_STATUS, {"message": f"{path} sha 不符"}
        return self.batch_write(repo, branch, [(path, None)], message,
                                expect_shas={path: cur})


class FakeBackend:
    """测试假后端。root=None 纯内存；
    root 给定时落盘 root/<path>（issue 侧落 fake-issues/，
    真实板/单据零写入）。
    CAS 语义同 GitHub Contents：新建撞已有 422、sha 不符 409、
    删不存在 404、batch expect 不符 409 零写入。
    分支维度：同 path 在不同 branch 是不同文件（board 孤儿
    分支与 main 同名 board/<id>.tsv 不得串面）；main/缺省沿
    旧键（内存 files 的 path 键、落盘 root/<path>），其余
    分支内存键 "<branch>:<path>"、落盘 root@<branch>/<path>。"""

    def __init__(self, root=None, files=None):
        self.root = root
        self.files = dict(files or {})  # path -> text（内存模式）
        self.issues = {}  # (repo, number) -> dict（内存模式）
        self.writes = []  # [(path, sha)] 落写记录（测试断言用）
        self.write_branches = []  # 与 writes 同序的 branch 记录

    @staticmethod
    def _key(path, branch=None):
        return path if branch in (None, "main") else f"{branch}:{path}"

    def _dest(self, path, branch=None):
        if branch in (None, "main"):
            return os.path.join(self.root, path)
        return os.path.join(self.root + "@" + branch, path)

    def _read_file(self, path, branch=None):
        if self.root:
            try:
                with open(self._dest(path, branch), "rb") as f:
                    return f.read().decode("utf-8")
            except FileNotFoundError:
                return None
        return self.files.get(self._key(path, branch))

    def _write_file(self, path, content, branch=None):
        if self.root:
            dest = self._dest(path, branch)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(content.encode("utf-8"))
        else:
            self.files[self._key(path, branch)] = content

    def _remove_file(self, path, branch=None):
        if self.root:
            try:
                os.remove(self._dest(path, branch))
            except FileNotFoundError:
                pass
        else:
            self.files.pop(self._key(path, branch), None)

    def get_contents(self, repo, path, branch=None):
        text = self._read_file(path, branch)
        if text is None:
            return 404, None, None
        return 200, text, blob_sha(text)

    def put_contents(self, repo, path, content, message, sha=None,
                     branch=None):
        cur = self._read_file(path, branch)
        if cur is not None and sha is None and not self.root:
            # 影子落盘模式旧口径：本地文件即基底、无条件覆盖
            # （workflow 统一提交）；内存模式守 Contents 语义。
            return CREATE_EXISTS_STATUS, {"message": f"{path} 已存在"}
        if cur is not None and sha is not None \
                and blob_sha(cur) != sha:
            return CONFLICT_STATUS, {"message": f"{path} sha 不符"}
        self._write_file(path, content, branch)
        self.writes.append((path, sha))
        self.write_branches.append(branch or "main")
        return (200 if cur is not None else 201), {}

    def delete_contents(self, repo, path, message, sha=None, branch=None):
        cur = self._read_file(path, branch)
        if cur is None:
            return 404, {}
        if sha is not None and not self.root \
                and blob_sha(cur) != sha:
            # 落盘影子模式旧口径：本地文件即基底、删不核 sha
            # （transfer 清理载荷 sha 为远端树 sha，与影子文件
            # 字节无关）；内存模式守 Contents CAS 语义。
            return CONFLICT_STATUS, {"message": f"{path} sha 不符"}
        self._remove_file(path, branch)
        self.writes.append((path, sha))
        self.write_branches.append(branch or "main")
        return 200, {}

    def batch_write(self, repo, branch, entries, message,
                    expect_shas=None):
        for path, expect in (expect_shas or {}).items():
            cur = self._read_file(path, branch)
            if cur is None or blob_sha(cur) != expect:
                return CONFLICT_STATUS, {
                    "expect_shas_mismatch": [path]}
        for path, content in entries:
            if content is None:
                self._remove_file(path, branch)
            else:
                self._write_file(path, content, branch)
            self.writes.append((path, None))
            self.write_branches.append(branch or "main")
        return 200, {}

    # ---- issue 侧（影子落文件/内存，真实单据零写入） ----
    def _issue_path(self, repo, number):
        short = re.sub(r"[^A-Za-z0-9_.-]", "_",
                       str(repo or "").rsplit("/", 1)[-1] or "unknown")
        return os.path.join(self.root, "fake-issues", short,
                            f"{number}.json")

    def _load_issue(self, repo, number):
        if self.root:
            path = self._issue_path(repo, number)
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
        elif (repo, number) in self.issues:
            return self.issues[(repo, number)]
        return {"repo": repo, "number": number, "state": "open",
                "comments": []}

    def _save_issue(self, repo, data):
        if self.root:
            path = self._issue_path(repo, data["number"])
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        else:
            self.issues[(repo, data["number"])] = data

    def get_issue(self, repo, number):
        return 200, self._load_issue(repo, number)

    def patch_issue(self, repo, number, body):
        data = self._load_issue(repo, number)
        if (body or {}).get("state"):
            data["state"] = body["state"]
        if (body or {}).get("body") is not None:
            data["body"] = body["body"]
        self._save_issue(repo, data)
        return 200, data

    def list_comments(self, repo, number):
        return 200, self._load_issue(repo, number)["comments"]

    def post_comment(self, repo, number, body):
        data = self._load_issue(repo, number)
        data["comments"].append({"body": body})
        self._save_issue(repo, data)
        return 201, {}
