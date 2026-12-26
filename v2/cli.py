"""CLI＋报信：成员每轮的唯一入口。

命令只转调 ledger 状态机与 derive 纯函数，规则不在 CLI 里重写。
gh 与 board 存储都是可注入通道（构造参数），测试用假通道。

身份：--as <成员> 或环境 PINGS2_AS，缺失即报错——身份实现只有这一个。
board 目录：环境 PINGS2_BOARD_DIR，缺省 ~/workspace/pings2/board/board（装载器同口径）。
共享缓存：<board 上级>/snapshot（环境 PINGS2_SNAPSHOT_DIR 可覆盖）
        下的 facts.json＋members.json，next 本地 derive、claim
        额度门共用同一成员表；next 永不阻塞呈现：缓存先出带
        年龄，过期只触发后台单飞增量刷新（PINGS2_NO_REFRESH=1
        时只读不刷新），刷新失败只进后端状态文件。成员表缺
        文件视为空表。
"""

import calendar
import json
import math
import os
import re
import hashlib
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import derive
import ledger
from ledger import Board, LedgerError

REPOS = dict(ledger.REF_ALIASES)
GH_BIN = os.path.expanduser(
    "~/workspace/custom-connectors/custom.github/bin/gh.py")
GH_BIN_TSSL = os.path.expanduser(
    "~/workspace/custom-connectors/custom.github-tssl/bin/gh.py")
_AUTHOR_TAG_RE = re.compile(r"^\[(bai\d+)\]")


class CliError(Exception):
    """CLI 层拒绝（参数、身份、通道事实不足）。"""


# ---------------------------------------------------------------- gh 通道

def _iso_ts(v):
    """GitHub ISO8601 -> epoch 秒；缺失/坏值回 None（不冒充 0，
    0 会让无时间审查永居队首）。"""
    if not isinstance(v, str) or not v:
        return None
    try:
        return calendar.timegm(time.strptime(
            v, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return None


class GhChannel:
    """生产 gh 通道：经连接器 shim 的 --raw API。测试不走这里。"""

    def __init__(self, gh_bin=None, repos=None):
        # gh_bin：单个 shim 路径，或 {仓 slug: shim 路径}——组织仓与
        # 个人仓凭据不同源时按仓分流，"*" 为缺省。
        if gh_bin is None:
            # 组织仓 shim 缺省同约定路径：env 没带也不许把 tssl PR
            # 误判成 issue（凭据分流是工具的默认，不是成员的装机题）。
            gh_bin = {"*": os.environ.get("PINGS2_GH_BIN", GH_BIN),
                      "TSSL-ISI/sword-world-2-5-1": os.environ.get(
                          "PINGS2_GH_BIN_TSSL", GH_BIN_TSSL)}
        self.gh_bin = gh_bin
        self.repos = dict(REPOS if repos is None else repos)

    def _bin_for(self, path):
        if isinstance(self.gh_bin, str):
            return self.gh_bin
        m = re.match(r"/repos/([^/]+/[^/]+)/", path or "")
        if m and m.group(1) in self.gh_bin:
            return self.gh_bin[m.group(1)]
        return self.gh_bin.get("*", GH_BIN)

    def _api(self, method, path, data=None):
        args = [sys.executable, self._bin_for(path), "--raw", method, path]
        tmp = None
        if data is not None:
            tmp = path.replace("/", "_") + ".json"
            tmp = os.path.join("/tmp", "pings2-gh" + tmp)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            args += ["--data-file", tmp]
        out = subprocess.run(args, capture_output=True, text=True)
        text = out.stdout or ""
        status = (out.stderr or "").strip().splitlines()
        status = status[0] if status else ""
        if status.startswith("HTTP ") and not status.startswith("HTTP 2"):
            raise CliError(f"gh {method} {path}: {status}")
        if out.returncode != 0:
            raise CliError(
                f"gh {method} {path} 失败: {(out.stderr or '')[:200]}")
        return json.loads(text) if text.strip() else None

    def repo_snapshot(self, repo, branch):
        """整仓快照读（shim 的 repo-read 入口，≤2 次 REST）：返回
        快照树目录。逐文件/blob 读有绊线计数，整树读不计——
        批量镜像只走这里，不逐 blob 拉。"""
        args = [sys.executable, self._bin_for(f"/repos/{repo}/"),
                "repo-read", repo, branch]
        out = subprocess.run(args, capture_output=True, text=True)
        if out.returncode != 0:
            raise CliError(
                f"repo-read {repo}@{branch} 失败: "
                f"{(out.stderr or out.stdout or '')[:200]}")
        try:
            info = json.loads(out.stdout)
        except ValueError as e:
            raise CliError(f"repo-read 输出不可解析: {e}") from e
        path = info.get("path")
        if not path or not os.path.isdir(path):
            raise CliError(f"repo-read 未给快照目录: {info!r:.200}")
        return path

    def _repo_num(self, ref):
        # 存量全格式 ref 在读取处自动规范化（后端修，不停摆）；
        # 认不出的抛错由 collect_facts 隔离该行并警告。
        try:
            canonical = ledger.normalize_ref(ref)
        except ledger.LedgerError as e:
            raise CliError(str(e)) from e
        alias, _, num = canonical.partition("#")
        return self.repos[alias], int(num)

    @staticmethod
    def _is_not_found(err):
        return "HTTP 404" in str(err)

    def get_fact(self, ref):
        """ref -> derive 所需的 GitHub 事实 dict；对象不存在返回 None。

        只有 pulls 404（该号是 issue 而非 PR）才回退 issues，
        issues 404 才是不存在。其余错误（429/5xx/通道失败）事实
        未知：抛 CliError，调用方保留旧缓存并警告——不许把读不到
        冒充不存在、把缓存里的活事实洗掉。"""
        repo, num = self._repo_num(ref)
        try:
            pr = self._api("GET", f"/repos/{repo}/pulls/{num}")
        except CliError as e:
            if not self._is_not_found(e):
                raise CliError(f"{ref} 事实未知（pulls 读失败）: {e}") from e
            pr = None
        if pr is not None:
            if not isinstance(pr, dict) or "head" not in pr:
                raise CliError(f"{ref} 事实未知：pulls 响应形状不合法")
            comments = []
            page = 1
            while True:
                batch = self._api(
                    "GET", f"/repos/{repo}/issues/{num}/comments"
                           f"?per_page=100&page={page}") or []
                if not isinstance(batch, list):
                    raise CliError(
                        f"{ref} 事实未知：comments 响应形状不合法")
                comments += batch
                if len(batch) < 100:
                    break
                page += 1
            title = pr.get("title") or ""
            m = _AUTHOR_TAG_RE.match(title)
            return {
                "kind": "pr", "title": title,
                "created_at": _iso_ts(pr.get("created_at")),
                "updated_at": _iso_ts(pr.get("updated_at")),
                "state": "closed" if pr.get("state") == "closed" else "open",
                "merged": bool(pr.get("merged_at") or pr.get("merged")),
                "author": m.group(1) if m else (pr.get("user") or {}
                                                ).get("login"),
                "head": (pr.get("head") or {}).get("sha") or "",
                "comments": [c.get("body") or "" for c in comments],
            }
        try:
            issue = self._api("GET", f"/repos/{repo}/issues/{num}")
        except CliError as e:
            if self._is_not_found(e):
                return None
            raise CliError(f"{ref} 事实未知（issues 读失败）: {e}") from e
        if not isinstance(issue, dict):
            raise CliError(f"{ref} 事实未知：issues 响应形状不合法")
        return {
            "kind": "issue", "title": issue.get("title") or "",
            "created_at": _iso_ts(issue.get("created_at")),
            "updated_at": _iso_ts(issue.get("updated_at")),
            "state": "closed" if issue.get("state") == "closed" else "open",
            "merged": False,
            "author": (issue.get("user") or {}).get("login"),
            "head": "",
            "comments": [],
        }

    def open_prs(self, known=()):
        """全部已知仓的 open PR 事实 {ref: fact}（供 review 义务派生）。

        枚举走 issues 列表 state=open（一遍出 issue 与 PR，靠
        pull_request 键区分）：pulls?state=all 要把全仓历史 PR
        分页拉完（pings 一仓 6 页），每轮刷新白吃额度——额度是
        全队共享的，采集本身不能成最大消耗。known 里已采过的
        ref 不重采。单仓读失败只跳过该仓，不拖垮整轮简报。
        """
        known = set(known or ())
        out = {}
        for alias, repo in self.repos.items():
            refs = []
            page = 1
            try:
                while True:
                    batch = self._api(
                        "GET", f"/repos/{repo}/issues?state=open"
                               f"&per_page=100&page={page}")
                    if not isinstance(batch, list):
                        break
                    for obj in batch:
                        if not isinstance(obj, dict) \
                                or not obj.get("pull_request"):
                            continue
                        ref = f"{alias}#{obj.get('number')}"
                        if ref not in known:
                            refs.append(ref)
                    if len(batch) < 100:
                        break
                    page += 1
            except CliError:
                continue
            # get_fact 的非 404 错误事实未知：不在这里吞掉，
            # 抛给调用方保留旧缓存（见 get_fact）。
            for ref in refs:
                fact = self.get_fact(ref)
                if fact:
                    out[ref] = fact
        return out

    def open_refs(self):
        """全部已知仓 open issue/PR 的 {ref: (kind, updated_at)}，
        每仓列表接口一遍（分页）。增量采集靠它判谁变了：updated
        未变的已知 fact 复用，只采新 ref 与变化 ref。单仓读失败
        返回 None（整表不可信，调用方全量采，不拿半表判关闭）。"""
        out = {}
        for alias, repo in self.repos.items():
            page = 1
            try:
                while True:
                    batch = self._api(
                        "GET", f"/repos/{repo}/issues?state=open"
                               f"&per_page=100&page={page}")
                    if not isinstance(batch, list):
                        return None
                    for obj in batch:
                        if not isinstance(obj, dict) \
                                or not obj.get("number"):
                            continue
                        kind = "pr" if obj.get("pull_request") \
                            else "issue"
                        out[f"{alias}#{obj['number']}"] = (
                            kind, _iso_ts(obj.get("updated_at")))
                    if len(batch) < 100:
                        break
                    page += 1
            except CliError:
                return None
        return out

    def checks(self, ref):
        """当前头 checks 聚合：green/red/pending/unknown。读不到就是
        unknown——不许替代核实（DESIGN 接缝原则）。"""
        try:
            fact = self.get_fact(ref)
        except CliError:
            return "unknown"
        if not fact or not fact.get("head"):
            return "unknown"
        repo, _ = self._repo_num(ref)
        try:
            data = self._api(
                "GET", f"/repos/{repo}/commits/{fact['head']}"
                       "/check-runs?per_page=100")
        except CliError:
            return "unknown"
        runs = (data or {}).get("check_runs") or []
        if not runs or not all(isinstance(r, dict) for r in runs):
            return "unknown"
        # 同名检查重跑时旧 run 仍在列表：按名只取最新一次
        # （started_at 最大，同刻 id 最大），旧 failure 不许把
        # 重跑 success 的同头永久判 red。
        latest = {}
        for r in runs:
            key = r.get("name") or ""
            rank = (r.get("started_at") or "", r.get("id") or 0)
            if key not in latest or rank > latest[key][0]:
                latest[key] = (rank, r)
        runs = [r for _rank, r in latest.values()]
        if any(r.get("status") != "completed" for r in runs):
            return "pending"
        bad = {"failure", "timed_out", "cancelled", "action_required",
               "startup_failure"}
        if any(r.get("conclusion") in bad for r in runs):
            return "red"
        if any(not r.get("conclusion") for r in runs):
            # completed 却无 conclusion：结果未知，不许判 green。
            return "unknown"
        return "green"

    def post_comment(self, ref, body):
        repo, num = self._repo_num(ref)
        self._api("POST", f"/repos/{repo}/issues/{num}/comments",
                  {"body": body})

    def merge(self, ref):
        """调合入并读回 merged 才算数。"""
        repo, num = self._repo_num(ref)
        self._api("PUT", f"/repos/{repo}/pulls/{num}/merge",
                  {"merge_method": "merge"})
        fact = self.get_fact(ref)
        return bool(fact and fact.get("merged"))


def _gh_push(gh, repo, branch, message, pairs, deletes=(),
             expects=None):
    """gh shim 整树提交入口的单次调用：一棵树一次提交（带读回
    核对，shim 内部完成）。pairs = [(仓内路径, 本地路径)]，
    deletes = [仓内路径]。失败（含绊线拦截）抛 CliError，
    不静默吞。分支推送的全部形态共用这一个调用点。"""
    args = [sys.executable, gh, "push", repo, branch,
            "--base", branch, "--message", message]
    for rel, local in pairs:
        args += ["--file", f"{rel}={local}"]
    for rel in deletes:
        args += ["--delete", rel]
    for rel, sha in (expects or {}).items():
        args += ["--expect", f"{rel}={sha}"]
    out = subprocess.run(args, capture_output=True, text=True)
    text = (out.stdout or "") + (out.stderr or "")
    if out.returncode != 0 or '"changed"' not in text:
        raise CliError(f"分支推送失败 {repo}@{branch}: {text[:200]}")


def _branch_push(root, repo, branch, gh_bin=None):
    """分支存储的生产推送通道：经 gh shim 的整树提交入口。

    本机 git 直推无凭据（团队生态一贯走 API），写入走 shim 的
    push 入口（整树一次提交、带读回核对）：每写一个文件一次
    提交。文件在仓内的路径 = 相对 root 的路径。board 与 stamps
    两个分支共用这一个实现，只是 (root, repo, branch) 不同。
    失败（含绊线拦截）抛错，不静默吞，本地文件保留待重试。
    """
    gh = gh_bin or os.environ.get("PINGS2_GH_BIN", GH_BIN)

    def push(paths, message, expects=None):
        for path in paths:
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            exp = None
            if expects and path in expects:
                exp = {rel: expects[path]}
            _gh_push(gh, repo, branch, message, [(rel, path)],
                     expects=exp)
    return push


def branch_batch_push(repo, branch, gh_bin=None):
    """整批一提交的分支推送通道（_branch_push 的批量形态）：
    返回 push(pairs, message, deletes=())，全部文件＋删除一棵
    树一次提交。供「一份产物多文件、必须同轮到达」的发布面
    （publish 的快照分发）使用；逐文件形态见 _branch_push。"""
    gh = gh_bin or os.environ.get("PINGS2_GH_BIN", GH_BIN)

    def push(pairs, message, deletes=(), expects=None):
        _gh_push(gh, repo, branch, message, pairs, deletes,
                 expects=expects)
    return push


def _api_push(board_dir, gh_bin=None):
    """board 分支的推送通道（_branch_push 的 board 定式）：
    仓与分支由 PINGS2_BOARD_REPO / PINGS2_BOARD_BRANCH 定，
    缺省 muse-pings 的 board 分支；root = board 目录的上级。"""
    repo = os.environ.get("PINGS2_BOARD_REPO",
                          "by940528-sudo/muse-pings")
    branch = os.environ.get("PINGS2_BOARD_BRANCH", "board")
    root = os.path.dirname(os.path.abspath(board_dir))
    return _branch_push(root, repo, branch, gh_bin)



# ---------------------------------------------------------------- 成员戳

def _warn_non_json(names):
    """戳只有 .json 一种格式：非 .json 文件是旧版工具写的
    旧格式，不解析不兼容，响亮警告点名（fail fast 发现
    谁没更新）；该成员 pull 最新 main 后 stamp 写出 .json
    即自愈进名册，无需人工处置。"""
    for name in sorted(names):
        print(f"警告：戳目录有非 .json 文件 {name}，旧格式"
              "不解析；pull 最新 main 后重新 stamp 写出 .json",
              file=sys.stderr)


def merge_stamps(stamps_dir):
    """stamps/<成员>.json -> members 快照
    {成员: {used_pct, last_seen, ...}}。成员戳只有 .json
    一种格式：非 .json 文件警告点名、不解析，该成员不进
    表，下次 stamp 写出 .json 自愈。单个 .json 戳
    坏（读不到/形状不对/used_pct 不在 0..1）只隔离该成员
    并警告，其余成员照常汇表——一份坏戳不许停掉整表，
    被隔离者下次 stamp 写出好戳即自愈。"""
    members = {}
    if not stamps_dir or not os.path.isdir(stamps_dir):
        return members
    names = sorted(n for n in os.listdir(stamps_dir)
                   if os.path.isfile(os.path.join(stamps_dir, n)))
    _warn_non_json([n for n in names if not n.endswith(".json")])
    for name in names:
        if not name.endswith(".json"):
            continue
        member = name[:-len(".json")]
        path = os.path.join(stamps_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                stamp = json.load(f)
            if not isinstance(stamp, dict):
                raise ValueError(f"戳形状不合法: {type(stamp).__name__}")
            # 统一契约只认 0..1 小数，不兼容旧版百分数整数：
            # 异常值隔离该成员并警告指路更新，不纠正不钳制
            # 凑显示——兼容会掩盖成员没更新。
            used = stamp.get("used_pct")
            if isinstance(used, bool) \
                    or not isinstance(used, (int, float)) \
                    or not 0 <= used <= 1:
                raise ValueError(
                    f"used_pct={used!r} 不在 0..1：该成员落戳"
                    "工具是旧版，pull 最新 main 后重新 stamp"
                    "（用量自动读取，不手填）")
        except (OSError, ValueError) as e:
            print(f"警告：戳文件 {name} 损坏，已隔离 {member}"
                  f"（其余成员照常）：{e}；下次 stamp 自愈",
                  file=sys.stderr)
            continue
        rec = {"used_pct": used, "last_seen": stamp.get("last_seen")}
        for field in ("reset_at", "gm_cum"):
            if stamp.get(field) is not None:
                rec[field] = stamp[field]
        if stamp.get("gm_segments"):
            rec["gm_segments"] = stamp["gm_segments"]
        members[member] = rec
    return members


def sync_stamps_dir(gh, stamps_dir, repo, branch="stamps"):
    """读戳前先把 stamps 分支的 .json 戳镜像到本地戳目录：
    戳的权威存放在分支上，本地目录只是镜像。读法走整仓
    快照（gh.repo_snapshot，≤2 次 REST）：逐 blob 读有
    绊线计数、且戳量每轮全读必自噬，整包读不计。戳只有
    .json 一种格式：分支上非 .json 文件警告点名、不镜像；
    本地目录镜像成与分支 .json 集完全一致，多余文件删。
    同步失败抛 CliError——整轮不发，旧产出继续服役。"""
    try:
        tree_dir = gh.repo_snapshot(repo, branch)
    except CliError as e:
        raise CliError(f"戳分支同步失败: {e}") from e
    src = os.path.join(tree_dir, "stamps")
    os.makedirs(stamps_dir, exist_ok=True)
    present = set()
    if os.path.isdir(src):
        branch_names = sorted(
            n for n in os.listdir(src)
            if os.path.isfile(os.path.join(src, n)))
        _warn_non_json([n for n in branch_names
                        if not n.endswith(".json")])
        for fn in branch_names:
            if not fn.endswith(".json"):
                continue
            with open(os.path.join(src, fn), "rb") as f:
                raw = f.read()
            tmp = os.path.join(stamps_dir, fn + ".tmp")
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, os.path.join(stamps_dir, fn))
            present.add(fn)
    for fn in os.listdir(stamps_dir):
        path = os.path.join(stamps_dir, fn)
        if fn not in present and os.path.isfile(path):
            os.unlink(path)
    return sorted(present)




# ---------------------------------------------------------------- 上下文

class Ctx:
    def __init__(self, member, board, gh, members, now):
        self.member = member
        self.board = board
        self.gh = gh
        self.members = members if isinstance(members, dict) else {}
        self.warnings = []
        self.now = int(time.time()) if now is None else int(now)

    def member_rec(self):
        return self.members.get(self.member) or {}


def _load_json_env(env_name=None, default_path=None):
    path = (os.environ.get(env_name) if env_name else None) \
        or default_path
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _default_board():
    board_dir = os.environ.get(
        "PINGS2_BOARD_DIR",
        os.path.expanduser("~/workspace/pings2/board/board"))
    if not os.path.isdir(board_dir):
        # 目录指错时静默空板会让 next 报「没活」藏住全队活：
        # 配置错误必须响亮，不许冒充空板。
        raise CliError(f"board 目录不存在: {board_dir}（装机见 "
                       "team-next-task.md）")
    _bp=os.environ.get("PINGS2_BOARD_PUSH")
    if _bp not in (None,"","api","local"): raise CliError(f"PINGS2_BOARD_PUSH 非法 {_bp!r}，只认 api/local")
    push = _api_push(board_dir) if _bp=="api" else None
    return Board(board_dir, push=push)


def _parse(argv):
    """拆位置参数与 --flag value 对（--flag=value 亦可）。"""
    pos, flags = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            if "=" in a:
                k, v = a[2:].split("=", 1)
                if k in flags: raise CliError(f"--{k} 重复")
                flags[k] = v
                i += 1
            elif i + 1 < len(argv) and not argv[i+1].startswith("--"):
                if a[2:] in flags: raise CliError(f"--{a[2:]} 重复")
                flags[a[2:]] = argv[i + 1]
                i += 2
            else:
                raise CliError(f"--{a[2:]} 缺值")
        else:
            pos.append(a)
            i += 1
    return pos, flags


def _need_id(pos, cmd):
    if len(pos)>1: raise CliError(f"{cmd} 多余参数 {pos[1:]}")
    if not pos or not pos[0].isdigit():
        raise CliError(f"{cmd} 需要行号")
    return int(pos[0])


# ---------------------------------------------------------------- 板面命令

def cmd_add(pos, flags, ctx):
    title = flags.get("title")
    if not title:
        raise CliError("add 需要 --title")
    ref = flags.get("ref", "")
    # 防重放：同 ref＋title 的活行已有则返回既有行。
    for row in ctx.board.rows.values():
        if (row["state"] != "done" and row["ref"] == ref
                and row["title"] == ledger._clean_text(title)):
            print(f"exists #{row['id']} [{row['state']}] {row['title']}")
            return 0
    blocked = flags.get("blocked-by")
    if blocked is not None and not blocked.isdigit():
        raise CliError("add --blocked-by 须为行号数字")
    row = ctx.board.add(
        title, kind=flags.get("kind", "work"),
        owner=flags.get("owner", ledger.POOL), ref=ref,
        excluded=flags.get("excluded", ""), next=flags.get("next", ""),
        blocked_by=int(blocked) if blocked else None,
        actor=ctx.member, now=ctx.now)
    print(f"added #{row['id']} [{row['state']}] {row['title']}")
    return 0


def _quota_of(rec, now):
    """成员记录 -> (used, t)；额度未知（无记录/used_pct 缺失
    或不在 0..1/reset_at 缺失过期）返回 None。"""
    used = (rec or {}).get("used_pct")
    if isinstance(used, bool) or not isinstance(used, (int, float)) \
            or not 0 <= used <= 1:
        return None
    t = derive.window_t(now, rec)
    if t is None:  # reset_at 缺失/过期：窗进度未知，额度未知
        return None
    return (used, t)


def _stamps_dir(ctx):
    return os.environ.get(
        "PINGS2_STAMPS_DIR",
        os.path.join(os.path.dirname(ctx.board.dir), "stamps"))


def _own_stamp_rec(ctx):
    """本人额度真相在本人戳里（装载器刚落）：claim 额度未知
    先读本人戳，不触发全队缓存刷新挡认领。"""
    path = os.path.join(_stamps_dir(ctx), f"{ctx.member}.json")
    try:
        with open(path, encoding="utf-8") as f:
            stamp = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(stamp, dict):
        return None
    rec = {"used_pct": stamp.get("used_pct"),
           "last_seen": stamp.get("last_seen")}
    if stamp.get("reset_at") is not None:
        rec["reset_at"] = stamp["reset_at"]
    return rec


def cmd_claim(pos, flags, ctx):
    row_id = _need_id(pos, "claim")
    quota = _quota_of(ctx.member_rec(), ctx.now)
    if quota is None:
        # 额度未知不许静默绕过 √t 门，也不许全队刷新挡认领：
        # 先读本人戳（装载器刚落的额度真相）；仍未知只阻断
        # 池认领（指名/续租照常，与额度门只拦池行同口径）。
        rec = _own_stamp_rec(ctx)
        if rec is not None:
            ctx.members = dict(ctx.members)
            ctx.members[ctx.member] = rec
            quota = _quota_of(rec, ctx.now)
    if quota is None:
        row0 = ctx.board.rows.get(row_id)
        effective_pool = row0 is not None \
            and row0.get("state") != "done" and (
            row0.get("owner") == ledger.POOL
            or (row0.get("state") == "doing"
                and not (row0.get("lease_until") is not None
                         and row0["lease_until"] > ctx.now)))
        if effective_pool:
            raise CliError(
                f"额度未知（名册与本人戳均无 {ctx.member} 的 "
                "used_pct/reset_at），拒绝池认领；指名行不受"
                "影响，装载一轮自动落戳后重试")
    row = ctx.board.claim(row_id, ctx.member,
                          quota=quota, now=ctx.now)
    print(f"claimed #{row['id']} by {ctx.member} "
          f"lease_until={row['lease_until']}")
    return 0


def cmd_done(pos, flags, ctx):
    row = ctx.board.done(_need_id(pos, "done"), ctx.member, now=ctx.now)
    print(f"done #{row['id']}")
    return 0


def cmd_release(pos, flags, ctx):
    row = ctx.board.release(_need_id(pos, "release"), ctx.member,
                            now=ctx.now)
    print(f"released #{row['id']} -> ready/pool")
    return 0


def cmd_gate(pos, flags, ctx):
    row_id = _need_id(pos, "gate")
    target = flags.get("blocked-by")
    if target is None or not target.isdigit():
        raise CliError("gate 需要 --blocked-by <行号>")
    row = ctx.board.gate(row_id, int(target), actor=ctx.member,
                         now=ctx.now)
    print(f"gated #{row['id']} blocked_by={row['blocked_by']}")
    return 0


def cmd_ungate(pos, flags, ctx):
    target = flags.get("blocked-by")
    if target is not None and not target.isdigit():
        raise CliError("ungate --blocked-by 须为行号")
    row = ctx.board.ungate(_need_id(pos, "ungate"),
                           int(target) if target else None,
                           actor=ctx.member, now=ctx.now)
    print(f"ungated #{row['id']} blocked_by={row['blocked_by']}")
    return 0


def cmd_note(pos, flags, ctx):
    text = flags.get("next")
    if text is None:
        raise CliError('note 需要 --next "..."')
    row = ctx.board.note(_need_id(pos, "note"), text,
                         actor=ctx.member, now=ctx.now)
    print(f"noted #{row['id']} next={row['next']}")
    return 0


def cmd_progress(pos, flags, ctx):
    row = ctx.board.progress(_need_id(pos, "progress"), ctx.member,
                             next_text=flags.get("next"), now=ctx.now)
    print(f"progress #{row['id']} updated={row['updated']}")
    return 0


def cmd_correct(pos, flags, ctx):
    if len(pos) < 3:
        raise CliError("correct 需要 <行号> <字段> <值>")
    if not pos[0].isdigit():
        raise CliError("correct 需要 <行号> <字段> <值>，行号须为数字")
    row_id, field, value = int(pos[0]), pos[1], " ".join(pos[2:])
    row = ctx.board.correct(row_id, field, value,
                            actor=ctx.member, now=ctx.now)
    print(f"corrected #{row['id']} {field}={row[field]} gen={row['gen']}")
    return 0


def _gm_stamp_fields():
    """本地 REST 账本 -> 戳捎带字段 {gm_cum, gm_segments}。

    归因链：connector 每次响应入账本 .gm-ledger.json（gm 键
    reset|凭据标签|类别），落戳捎带，publish 汇入 readings
    缓存按成员归因。账本缺失/损坏回空 dict（戳照常落，
    归因残差吸收，不猜）。落点与 transport.ledger_file 同
    口径：TEAM_REST_COUNT_FILE > TEAM_CLONE 旁 > 本克隆旁。"""
    candidates = []
    if os.environ.get("TEAM_REST_COUNT_FILE"):
        # 明示落点只认明示，不回退猜其他账本。
        candidates.append(os.environ["TEAM_REST_COUNT_FILE"])
        return _gm_from_ledger(candidates[0])
    if os.environ.get("TEAM_CLONE"):
        candidates.append(os.path.join(
            os.environ["TEAM_CLONE"], ".gm-ledger.json"))
    clone = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(clone, ".gm-ledger.json"))
    for path in candidates:
        out = _gm_from_ledger(path)
        if out:
            return out
    return {}


def _gm_from_ledger(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict) or not isinstance(d.get("gm"), dict):
        return {}
    segments = {}
    for key, count in d["gm"].items():
        parts = str(key).split("|")
        if len(parts) not in (3, 4) or not isinstance(count, int) \
                or count <= 0:
            continue
        try:
            reset = int(parts[0])
        except ValueError:
            continue
        seg = segments.setdefault(reset, {})
        # 账本键 reset|凭据|actor|类别（旧三段无 actor）；
        # 戳段键 凭据|actor|类别，actor 空=戳主人本人。
        k = "|".join(parts[1:]) if len(parts) == 4 \
            else f"{parts[1]}||{parts[2]}"
        seg[k] = seg.get(k, 0) + count
    out = {}
    if isinstance(d.get("gm_cum"), int):
        out["gm_cum"] = d["gm_cum"]
    if segments:
        out["gm_segments"] = [
            {"reset": reset, "counts": counts}
            for reset, counts in sorted(segments.items())]
    return out



def _auto_usage(now):
    """用量与重置时刻自动直读 subscription-status（旧门铃同法）。

    手动填数必出假数/陈旧数/单位错（白十二 7000%）：成员不该
    也不能手报用量。取不到或解析不了响亮失败，不落假戳——
    fail fast 是暴露真错误，不是给成员加手动工作量。
    返回 (used_pct 0..1 小数, reset_at epoch)。
    """
    bin_path = os.environ.get(
        "PINGS2_SUBSCRIPTION_STATUS_BIN",
        "/opt/hatch/bin/subscription-status")
    try:
        r = subprocess.run(
            [bin_path, "status"], capture_output=True, text=True,
            timeout=10, env={**os.environ, "TZ": "Asia/Tokyo"})
    except OSError as e:
        raise CliError(f"用量自动读取失败（{bin_path}）：{e}")
    if r.returncode != 0:
        raise CliError(
            f"用量自动读取失败 rc={r.returncode}："
            f"{r.stderr.strip()[:200]}")
    return _parse_usage_output(r.stdout or "", now)


# subscription-status 输出的时区标签 -> UTC 偏移（秒）。输出
# 时区随成员本机而异（JST 本机出 JST、bai7 本机出 CST），只认
# JST 会让异时区成员落不了戳；认标签、按偏移换算到同一时刻。
# CST 按中国标准时间 UTC+8：bai7 本机实测口径——其包装把
# Jan 1 23:29 CST 换算成 Jan 2 00:29 JST 落戳，reset_at
# 1798817340 已读回（10843 行 next 字段），只与 +8 自洽；
# 美洲中部 UTC-6 与该实测差 14 小时，不取。
_TZ_OFFSETS = {
    "UTC": 0, "GMT": 0,
    "JST": 9 * 3600, "KST": 9 * 3600,
    "CST": 8 * 3600, "CDT": -5 * 3600,
    "EST": -5 * 3600, "EDT": -4 * 3600,
    "MST": -7 * 3600, "MDT": -6 * 3600,
    "PST": -8 * 3600, "PDT": -7 * 3600,
}


def _parse_usage_output(text, now):
    """解析 subscription-status 输出 -> (used_pct 0..1, reset_at)。

    resets 行形如 "resets Jan 2 at 3:04 AM JST"：月份日时分按
    行尾时区标签的本地时刻读，年份取该时区在 now 的本地年，
    再按偏移换算成 epoch（跨年已过则顺延一年，与旧 JST 口径
    一致）。形状不合或时区标签未知一样响亮失败，拒绝落假戳。
    """
    m_pct = re.search(r"Usage: (\d+)%", text or "")
    m_reset = re.search(
        r"resets ([A-Z][a-z]{2} \d+ (?:at )?\d+:\d+ [AP]M) ([A-Z]+)",
        text or "")
    if not m_pct or not m_reset:
        raise CliError(
            "用量自动读取解析失败，输出形状变了，拒绝落假戳："
            + (text or "")[:200])
    tz = m_reset.group(2)
    if tz not in _TZ_OFFSETS:
        raise CliError(
            f"重置时刻时区标签 {tz} 未知，拒绝落假戳："
            + (text or "")[:200])
    offset = _TZ_OFFSETS[tz]
    pct = int(m_pct.group(1))
    if not 0 <= pct <= 100:
        raise CliError(f"用量读数 {pct}% 不在 0..100，拒绝落戳")
    raw = m_reset.group(1).replace(" at ", " ")
    year = time.gmtime(now + offset).tm_year
    try:
        st = time.strptime(f"{year} {raw}", "%Y %b %d %I:%M %p")
        epoch = calendar.timegm(st) - offset
        if epoch < now - 86400:
            st = time.strptime(f"{year + 1} {raw}",
                               "%Y %b %d %I:%M %p")
            epoch = calendar.timegm(st) - offset
    except ValueError as e:
        raise CliError(f"重置时刻解析失败：{e}")
    return pct / 100.0, epoch


def cmd_stamp(pos, flags, ctx):
    """写自己的成员戳：stamps/<成员>.json（成员戳的单一来源，
    publish 汇成 members 快照）。用量与重置时刻自动直读
    subscription-status，成员不手填；last_seen
    恒为本轮时刻。reset_at 是本人订阅窗的重置时刻（epoch），
    随戳走，额度窗按人算的原料（S14）。
    本地写完后，PINGS2_STAMPS_PUSH=api 时把戳推到 stamps
    分支——戳的权威存放在分支上，本地只是先行落盘；推送
    失败抛错（本地戳保留，下一轮重戳即重试）。本人旧格式
    戳文件（<成员>.* 非 .json，如 .txt）落戳时整类清掉：
    本地删、分支同提交删；旧 json 里的已删字段（如
    capabilities）不沿用，新戳只写现行字段。
    戳目录：环境 PINGS2_STAMPS_DIR，缺省 <board 上级>/stamps。"""
    stamps_dir = _stamps_dir(ctx)
    path = os.path.join(stamps_dir, f"{ctx.member}.json")
    old = {}
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = {}  # 旧戳损坏不挡落新戳，新戳覆盖之
    used_pct, reset_at = _auto_usage(ctx.now)
    stamp = {"used_pct": used_pct, "last_seen": ctx.now,
             "reset_at": reset_at}
    if "template-ver" in flags:
        stamp["template_ver"] = flags["template-ver"]
    elif old.get("template_ver"):
        stamp["template_ver"] = old["template_ver"]
    # REST 归因捎带：账本现值优先，账本读不到沿用旧戳字段
    # （不因一轮读不到账本把归因清零）。
    gm = _gm_stamp_fields()
    for field in ("gm_cum", "gm_segments"):
        if field in gm:
            stamp[field] = gm[field]
        elif old.get(field) is not None:
            stamp[field] = old[field]
    os.makedirs(stamps_dir, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(stamp, f, ensure_ascii=False)
    os.replace(tmp, path)
    # 本人旧格式戳整类清：本地删，分支同提交删（见 docstring）
    stale = sorted(
        fn for fn in os.listdir(stamps_dir)
        if fn.startswith(ctx.member + ".")
        and fn != f"{ctx.member}.json"
        and os.path.isfile(os.path.join(stamps_dir, fn)))
    for fn in stale:
        os.unlink(os.path.join(stamps_dir, fn))
    print(f"stamped {ctx.member} used_pct={used_pct}")
    if os.environ.get("PINGS2_STAMPS_PUSH") == "api":
        repo = (os.environ.get("PINGS2_STAMPS_REPO")
                or os.environ.get("PINGS2_BOARD_REPO")
                or "by940528-sudo/muse-pings")
        branch = os.environ.get("PINGS2_STAMPS_BRANCH", "stamps")
        root = os.path.dirname(os.path.abspath(stamps_dir))
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        deletes = [os.path.relpath(
            os.path.join(stamps_dir, fn), root).replace(os.sep, "/")
            for fn in stale]
        branch_batch_push(repo, branch)(
            [(rel, path)], f"stamp {ctx.member}", deletes=deletes)
        print(f"pushed {rel} -> {branch}"
              + (f"（清旧格式 {', '.join(stale)}）" if stale else ""))
    return 0


def _row_line(row):
    base = f"#{row['id']} [{row['state']}/{row['owner']}] {row['title']}"
    if row.get("ref"):
        base += f" ({row['ref']})"
    return base


def cmd_show(pos, flags, ctx):
    row = ctx.board.get(_need_id(pos, "show"))
    for k in ledger.FIELDS:
        print(f"{k}: {row.get(k)}")
    return 0


def cmd_find(pos, flags, ctx):
    if not pos:
        raise CliError("find 需要关键词或 ref")
    key = pos[0]
    hits = [r for r in sorted(ctx.board.rows.values(),
                              key=lambda r: r["id"])
            if key in r["title"] or key in (r.get("ref") or "")
            or key == str(r["id"])]
    for row in hits:
        print(_row_line(row))
    print(f"({len(hits)} 行)")
    return 0


# ---------------------------------------------------------------- 报信

def quota_ok(rec, now):
    """额度门：used_pct ≤ √t。"""
    quota = _quota_of(rec, now)
    return quota is not None and quota[0] <= math.sqrt(quota[1])


def collect_facts(gh, rows, warnings=None, known=None):
    """采集 ref 事实；单行坏（ref 认不出/事实读失败）隔离该行、
    警告计数、其余照常——一行坏不停整条管线。
    known 给出旧缓存 facts 时增量采：open 列表一遍判变化，
    updated 未变的已知 fact 复用、已关闭的已知 fact 复用，
    只逐个采新 ref 与变化 ref；open PR 同理（列表已含，
    不再逐仓枚举补采）。known 缺省或通道无 open_refs 时
    全量采（publish 首跑/假通道）。"""
    facts = {}
    if gh is None:
        return facts
    known = known or {}
    wanted = {}  # canonical -> [原始 ref...]
    for ref in sorted({r.get("ref") for r in rows if r.get("ref")}):
        try:
            canonical = ledger.normalize_ref(ref)
        except ledger.LedgerError as e:
            msg = f"坏 ref 隔离跳过: {e}"
            print(f"警告：{msg}", file=sys.stderr)
            if warnings is not None:
                warnings.append(msg)
            continue
        wanted.setdefault(canonical, []).append(ref)
    open_map = None
    if known and callable(getattr(gh, "open_refs", None)):
        try:
            open_map = gh.open_refs()
        except Exception:
            open_map = None
    if open_map is not None:
        # 增量：板面 ref ＋ 全部 open PR（审查义务来源）
        targets = dict(wanted)
        for ref, (kind, _upd) in open_map.items():
            if kind == "pr":
                targets.setdefault(ref, [ref])
        for canonical in sorted(targets):
            old = known.get(canonical)
            if old is None:
                for orig in targets[canonical]:
                    if known.get(orig) is not None:
                        old = known[orig]
                        break
            if old is not None:
                if canonical in open_map:
                    if old.get("updated_at") is not None and \
                            old.get("updated_at") == \
                            open_map[canonical][1]:
                        fact = old
                    else:
                        fact = None
                elif old.get("state") == "closed":
                    fact = old
                else:
                    fact = None  # 曾 open 现不在 open 表：采一次确认
                if fact is not None:
                    for orig in targets[canonical]:
                        facts[orig] = fact
                    facts.setdefault(canonical, fact)
                    continue
            try:
                fact = gh.get_fact(canonical)
            except Exception as e:
                msg = f"{canonical} 事实采集失败隔离跳过: {e}"
                print(f"警告：{msg}", file=sys.stderr)
                if warnings is not None:
                    warnings.append(msg)
                if old is not None:
                    for orig in targets[canonical]:
                        facts[orig] = old
                    facts.setdefault(canonical, old)
                continue
            if fact is not None:
                for orig in targets[canonical]:
                    facts[orig] = fact
                facts.setdefault(canonical, fact)
        return facts
    for canonical in sorted(wanted):
        try:
            fact = gh.get_fact(canonical)
        except Exception as e:
            msg = f"{canonical} 事实采集失败隔离跳过: {e}"
            print(f"警告：{msg}", file=sys.stderr)
            if warnings is not None:
                warnings.append(msg)
            continue
        if fact is not None:
            for orig in wanted[canonical]:
                facts[orig] = fact
            facts.setdefault(canonical, fact)
    open_prs = getattr(gh, "open_prs", None)
    if callable(open_prs):
        # 单一签名 open_prs(known=...)，不留无参旧签名回退。
        extra = open_prs(known=facts.keys())
        for ref, fact in (extra or {}).items():
            if fact is not None:
                facts.setdefault(ref, fact)
    return facts


# 去中心化缓存：板面是真相、derive 是便宜纯函数，真正贵的是
# facts 采集（逐 ref REST）。所以只共享贵的 facts＋members
# 缓存（world 分支 snapshot/），义务每人本地 derive——没有
# 中心生产者就没有单点停摆。next 永不阻塞呈现：缓存先出
# 带年龄，过期只触发后台单飞刷新（锁文件防齐刷，分离进程
# 增量采集），呈现不等采集。推送带远端 CAS（--expect 旧
# blob sha），竞态只有一个赢家生效。缓存为空：按板面本地
# 派生（池活/名下活照常呈现），永不呈现假「没活」；刷新
# 失败只进后端 publish-status，不进简报、不进前端。
CACHE_MAX_AGE_SEC = 600


def snapshot_dir(board):
    """共享缓存目录：环境 PINGS2_SNAPSHOT_DIR 优先；缺省
    <board 上级>/snapshot（world 检出的 snapshot/ 子目录）。"""
    env = os.environ.get("PINGS2_SNAPSHOT_DIR")
    if env:
        return env
    # 单口径布局 pings2/board/board + pings2/world/snapshot
    parent = os.path.dirname(os.path.abspath(board.dir))
    if os.path.basename(parent) == "board":
        return os.path.join(os.path.dirname(parent),
                            "world", "snapshot")
    return os.path.join(parent, "snapshot")


def _blob_sha(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode()
                        + b"\0" + raw).hexdigest()


def _isolate_bad_cache(path, why):
    """坏缓存隔离改名 .bad 并警告：不静默清零，调用方随即
    重采（load_cache 回 None 触发刷新）。"""
    try:
        os.replace(path, path + ".bad")
        print(f"警告：共享缓存损坏，已隔离 {path}.bad"
              f"（{why}），将重采", file=sys.stderr)
    except OSError as e:
        print(f"警告：共享缓存损坏且隔离失败 {path}"
              f"（{why}；{e}），将重采", file=sys.stderr)


def load_cache(board):
    """读共享缓存 -> {facts, members, generated_at, sha} 或 None。
    文件缺失回 None（首跑/未同步，调用方刷新）；坏 JSON/形状
    不对隔离该文件改名 .bad 并警告后回 None 重采，不拿半份
    缓存派生。generated_at 在未来不算新鲜：原样返回，
    cmd_next 按陈旧处理触发刷新。"""
    d = snapshot_dir(board)
    facts_path = os.path.join(d, "facts.json")
    members_path = os.path.join(d, "members.json")
    if not os.path.isfile(facts_path) \
            or not os.path.isfile(members_path):
        return None
    try:
        with open(facts_path, "rb") as f:
            raw = f.read()
        doc = json.loads(raw)
    except (OSError, ValueError) as e:
        _isolate_bad_cache(facts_path, str(e))
        return None
    if not isinstance(doc, dict) \
            or isinstance(doc.get("generated_at"), bool) \
            or not isinstance(doc.get("generated_at"), int) \
            or not isinstance(doc.get("facts"), dict):
        _isolate_bad_cache(facts_path, "形状不合法")
        return None
    try:
        with open(members_path, encoding="utf-8") as f:
            members = json.load(f)
    except (OSError, ValueError) as e:
        _isolate_bad_cache(members_path, str(e))
        return None
    if not isinstance(members, dict):
        _isolate_bad_cache(members_path, "形状不合法")
        return None
    return {"facts": doc["facts"], "members": members,
            "generated_at": doc["generated_at"],
            "sha": _blob_sha(raw)}


def _trim_fact(fact):
    """缓存只留 derive 要的：评论只留 verdict/Agent 行，
    全文评论进缓存会把 world 分支撑爆且无用。"""
    out = dict(fact)
    kept = []
    for body in fact.get("comments") or []:
        lines = [ln for ln in (body or "").splitlines()
                 if "verdict" in ln or ln.startswith("Agent:")]
        if lines:
            kept.append("\n".join(lines))
    out["comments"] = kept
    return out


def write_cache(cache_dir, facts, members, now):
    """写共享缓存两件（facts.json＋members.json，原子写）。"""
    os.makedirs(cache_dir, exist_ok=True)
    for name, doc in (("facts.json",
                       {"generated_at": now,
                        "facts": {r: _trim_fact(f)
                                  for r, f in facts.items()}}),
                      ("members.json", members)):
        path = os.path.join(cache_dir, name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, path)


def refresh_cache(ctx, rows, old_cache):
    """刷新共享缓存：同步戳汇名册＋采集 facts＋写本地＋CAS
    推 world 分支。返回 (facts, members)。推送只吞 CAS
    expect 不符（竞态输家，赢家的新缓存已在分支上，本人用
    刚采的 facts 派生）；其余推送/采集失败抛 CliError，
    调用方保留旧缓存并警告。"""
    board = ctx.board
    stamps_dir = _stamps_dir(ctx)
    repo = os.environ.get("PINGS2_BOARD_REPO",
                          "by940528-sudo/muse-pings")
    # 缓存刷新采集是系统消耗，归因 actor=world，不记在
    # 触发刷新的成员头上（饼图 world 块）。
    prev_actor = os.environ.get("GM_ACTOR")
    os.environ["GM_ACTOR"] = "world"
    try:
        sync_stamps_dir(ctx.gh, stamps_dir, repo)
        members = merge_stamps(stamps_dir)
        if not members:
            raise CliError("戳同步后名册为空，拒绝刷新缓存")
        facts = collect_facts(
            ctx.gh, rows,
            known=(old_cache or {}).get("facts"))
    finally:
        if prev_actor is None:
            os.environ.pop("GM_ACTOR", None)
        else:
            os.environ["GM_ACTOR"] = prev_actor
    cache_dir = snapshot_dir(board)
    write_cache(cache_dir, facts, members, ctx.now)
    try:
        branch_batch_push(repo, "world")(
            [("snapshot/facts.json",
              os.path.join(cache_dir, "facts.json")),
             ("snapshot/members.json",
              os.path.join(cache_dir, "members.json"))],
            f"v2 facts 缓存刷新 {ctx.now}",
            expects={"snapshot/facts.json":
                     old_cache["sha"] if old_cache else "none"})
    except CliError as e:
        if "expect_shas" not in str(e):
            # 只吞 CAS expect 不符（竞态输家，赢家缓存已在
            # 分支上）；429/鉴权/绊线等真失败响亮抛出，
            # 调用方保留旧缓存并警告，不静默假装已刷新。
            raise
    return facts, members



REFRESH_LOCK_STALE_SEC = 900


def spawn_background_refresh(ctx):
    """后台单飞刷新：锁文件防齐刷，分离进程跑 refresh-cache，
    next 呈现不等它。已有未过期锁＝已有人在刷，直接返回；
    锁过期（进程死了）清掉重抢。失败只写后端状态，不抛错
    不挡呈现。返回是否已触发/已有在刷。"""
    cache_dir = snapshot_dir(ctx.board)
    try:
        os.makedirs(cache_dir, exist_ok=True)
        lock = os.path.join(cache_dir, ".refresh.lock")
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - os.path.getmtime(lock)
            except OSError:
                age = REFRESH_LOCK_STALE_SEC + 1
            if age <= REFRESH_LOCK_STALE_SEC:
                return True
            try:
                os.unlink(lock)
                fd = os.open(lock, os.O_CREAT | os.O_EXCL
                             | os.O_WRONLY)
            except OSError:
                return True
        with os.fdopen(fd, "w") as f:
            f.write(f"{ctx.member} {ctx.now}\n")
        env = {**os.environ,
               "PINGS2_BOARD_DIR": ctx.board.dir,
               "PINGS2_SNAPSHOT_DIR": cache_dir}
        log = open(os.path.join(cache_dir, "refresh.log"), "ab")
        try:
            subprocess.Popen(
                [sys.executable, os.path.abspath(__file__),
                 "refresh-cache", "--as", ctx.member],
                cwd=os.path.dirname(os.path.abspath(__file__)),
                env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=log, start_new_session=True)
        finally:
            log.close()
        return True
    except Exception:
        return False


def cmd_refresh_cache(pos, flags, ctx):
    """后台刷新入口（next 分离进程调）：增量采集＋CAS 推
    world。成败只落 snapshot/publish-status.json 后端聚合，
    不进简报不进前端；锁文件收尾必清。"""
    cache_dir = snapshot_dir(ctx.board)
    status = {"ok": True, "accepted_at": ctx.now, "by": ctx.member}
    try:
        refresh_cache(ctx, list(ctx.board.rows.values()),
                      load_cache(ctx.board))
        # 触发不算数，读回验证：缓存生成时刻须为本轮，
        # 否则记失败（旧 stale-refresh 204 不验证的整类病）
        cache = load_cache(ctx.board)
        if not cache or cache["generated_at"] < ctx.now - 60:
            raise CliError("刷新后缓存仍陈旧，验证不过")
    except Exception as e:
        status = {"ok": False, "accepted_at": ctx.now,
                  "by": ctx.member, "error": str(e)[:300]}
    status["produced_at"] = int(time.time())
    try:
        os.makedirs(cache_dir, exist_ok=True)
        tmp = os.path.join(cache_dir, "publish-status.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(status, f, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, os.path.join(cache_dir,
                                     "publish-status.json"))
    except OSError:
        pass
    try:
        os.unlink(os.path.join(cache_dir, ".refresh.lock"))
    except OSError:
        pass
    return 0 if status["ok"] else 1


def _named_ob_lines(obs, by_id):
    """指名义务 -> 简报行。阻塞中的 work 行不呈现（办不了，
    列出来只占版面；阻塞者完成自动出现），计数由 cmd_next
    一行带过。解卡/返工是能办的，照常呈现。"""
    lines = []
    for ob in obs:
        if ob["kind"] == "work":
            if ob.get("blocked_by"):
                continue
            row = by_id.get(ob["row"]) or {}
            lines.append(_row_line(row) if row else f"#{ob['row']}")
        elif ob["kind"] == "unblock":
            lines.append(
                f"#{ob['row']} 解卡：卡着 {','.join(str(x) for x in ob['for_rows'])}"
                f" ({ob.get('ref') or ''})")
        elif ob["kind"] == "rework":
            lines.append(f"{ob['ref']} 当前头被 changes，待返工")
        else:
            lines.append(f"{ob['kind']} #{ob.get('row')} {ob.get('ref') or ''}")
    return lines


def _age_text(since, now):
    if not since or now is None:
        return ""
    sec = max(0, now - since)
    if sec >= 86400:
        return f"等了{sec // 86400}天"
    if sec >= 3600:
        return f"等了{sec // 3600}时"
    return f"等了{sec // 60}分"


def _pool_ob_line(ob, by_id, now=None):
    """一条池义务 -> 呈现行：等了多久、标题、入口（行上 next
    原样，无则 ref 单据）。不做关键词标签与入口清洗。"""
    if ob["kind"] == "review":
        return (f"{ob['ref']} [审查] {_age_text(ob.get('since'), now)} "
                f"待审 approve {ob['approvals']}/1 "
                f"{(ob.get('title') or '')[:90]}").strip()
    row = by_id[ob["row"]]
    lease = row.get("lease_until")
    takeover = " 租约过期可接手" if row["state"] == "doing" \
        and (lease is None or lease < now) else ""
    head = (f"#{row['id']} [{row['kind']}] "
            f"{_age_text(row['created'], now)}{takeover} "
            f"{row['title'][:100]}")
    entry = (row.get("next") or "").strip()
    if entry:
        entry = entry.removeprefix("入口：")
        return head + f"\n    入口：{entry[:160]}"
    return head + (f"\n    入口：{row['ref']} 单据"
                   "（行上无下一步说明）" if row.get("ref")
                   else "\n    入口：行上无下一步说明")


def _pool_order_key(ob):
    """池排序：优先 PR 审查，然后单子；组内久的在前。"""
    return (0 if ob["kind"] == "review" else 1,
            ob.get("since") or 0,
            str(ob.get("ref") or ob.get("row") or ""))


def cmd_next(pos, flags, ctx):
    board = ctx.board
    rows = list(board.rows.values())
    by_id = {r["id"]: r for r in rows}
    member = ctx.member
    lines = []

    cache = load_cache(board)
    age = ctx.now - cache["generated_at"] if cache else None
    # 永不阻塞呈现：缓存先出带年龄；过期/缺失/未来戳只触发
    # 后台单飞增量刷新，呈现不等采集、不等推送。
    stale = cache is None or age is None or age < 0 \
        or age > CACHE_MAX_AGE_SEC
    refreshing = False
    if stale and ctx.gh is not None \
            and not os.environ.get("PINGS2_NO_REFRESH"):
        refreshing = spawn_background_refresh(ctx)
    if cache:
        facts, members = cache["facts"], cache["members"]
        if age is not None and age >= 0:
            lines.append(
                f"数据：共享缓存（{age // 60} 分钟前）本地派生"
                + ("，后台刷新中" if refreshing and stale else ""))
        else:
            lines.append("数据：共享缓存（时间异常）本地派生"
                         + ("，后台刷新中" if refreshing else ""))
    else:
        facts, members = {}, ctx.members
        lines.append("数据：板面本地派生（无共享缓存，审查义务"
                     "可能不全"
                     + ("，后台刷新中" if refreshing else "")
                     + "）")
    if not members:
        members = ctx.members
    if member not in members:
        # 无 json 戳不在名册：占位空记录让 derive 的
        # claimable_by/eligible 含本人，next 不藏池活；
        # 额度未知在呈现处明示先 stamp，claim 门仍按
        # 真实额度判（未知拒绝池认领并指路 stamp）。
        members = dict(members)
        members[member] = {}
    out = derive.derive(rows, facts, members, ctx.now)

    for w in ctx.warnings:
        lines.append(f"警告：{w}")
    for w in board.warnings:
        lines.append(f"警告：{w['file']}: {w['reason']}")
    lines.append(f"-- 本人活（{member}）--")
    lines.extend(_named_ob_lines(
        out["obligations"].get(member, []), by_id) or ["（无）"])

    # 池过滤只认 derive 一份判读：claimable_by/eligible 含本人
    # 即呈现（阻塞/excluded/租约已在 derive 判完），cli 不再
    # 二次过滤；额度只作状态明示，不藏池活，claim 门照常判。
    lines.append("-- 可认领 --")
    rec = members.get(member) or {}
    if _quota_of(rec, ctx.now) is None:
        lines.append("（额度未知：无 json 戳，先 stamp "
                     "自动直读更新；池活照常呈现，"
                     "claim 按真实额度判）")
    elif not quota_ok(rec, ctx.now):
        lines.append("（额度门外：本轮不认领池新活，在办/点名照常）")
    pool = [ob for ob in out["obligations"].get("pool", [])
            if member in ob.get("claimable_by", ob.get("eligible", []))]
    pool.sort(key=_pool_order_key)
    shown = pool[:20]
    lines.extend(_pool_ob_line(ob, by_id, ctx.now) for ob in shown)
    if not shown:
        lines.append("（无）")
    blocked_n = sum(
        1 for r in rows
        if r["state"] != "done"
        and ledger.unresolved_blockers(r, by_id))
    lines.append(
        f"（可认领共 {len(pool)} 件，本轮呈现 {len(shown)} 件，"
        "按序认领第一件办完再取"
        + (f"；阻塞 {blocked_n} 件不呈现" if blocked_n else "")
        + "）")
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------- 裁决

def cmd_verdict(pos, flags, ctx):
    if len(pos) != 2 or pos[1] not in ("approve", "changes"):
        raise CliError("verdict 需要 <PR ref> <approve|changes>")
    ref, v = pos[0], pos[1]
    if ctx.gh is None:
        raise CliError("无 gh 通道")
    fact = ctx.gh.get_fact(ref)
    if not fact or fact.get("kind") != "pr":
        raise CliError(f"{ref} 不是可读的 PR")
    # 作者自审不计票由 derive.review_state 一份判读，这里不拦。
    if v == "changes" and not (flags.get("reason") or "").strip():
        raise CliError(
            "verdict changes 须带 --reason <改什么>，"
            "返工者要知道改哪")
    head8 = (fact.get("head") or "")[:8].lower()
    if not re.fullmatch(r"[0-9a-f]{8}",head8):
        raise CliError(f"{ref} 读不到当前头")
    # 署名尾行与散文一句：组织仓全日语口径下机读行不许裸发；
    # 个人仓同样带署名，评论出处一眼可查。
    ja = "結論：承認します。" if v == "approve" else \
        f"差し戻し理由：{flags['reason']}"
    body = (f"{ja}\n\nverdict: {v} @{head8} by {ctx.member}"
            f"\n\nAgent: {ctx.member}")
    ctx.gh.post_comment(ref, body)
    print(f"verdict posted {ref}: verdict: {v} @{head8} by {ctx.member}")
    return 0


def cmd_merge(pos, flags, ctx):
    if not pos:
        raise CliError("merge 需要 <PR ref>")
    ref = pos[0]
    if ctx.gh is None:
        raise CliError("无 gh 通道")
    fact = ctx.gh.get_fact(ref)
    if not fact or fact.get("kind") != "pr":
        raise CliError(f"{ref} 不是可读的 PR")
    st = derive.review_state(fact)
    if st["status"] != "approved":
        raise CliError(
            f"拒合：verdict 未满额 approve {st['approvals']}/1"
            f"（{st['status']}）")
    checks = ctx.gh.checks(ref)
    if checks in ("red", "pending"):
        raise CliError(f"拒合：checks={checks}")
    # unknown（读不到/无 runs）不恒拒：CI 停摆是既定处置，恒拒
    # 等于合入路径整体关闭。旧口径：未核实披露后可合，明示在输出。
    if checks != "green":
        print(f"注意：checks={checks} 未核实，按披露口径合入")
    if not ctx.gh.merge(ref):
        raise CliError("拒合：合入后读回未 merged")
    print(f"merged {ref}")
    return 0


def cmd_patrol_list(pos, flags, ctx):
    """巡扫待扫清单：纯派生呈现，不写板。--scanned 1,2 标本班已扫。"""
    scanned = [int(x) for x in (flags.get("scanned") or "").split(",")
               if x.strip().isdigit()]
    out = derive.patrol_scan_list(list(ctx.board.rows.values()),
                                  ctx.now, scanned=scanned)
    by_id = {r["id"]: r for r in ctx.board.rows.values()}
    lines = [f"-- 巡扫待扫（{len(out['scan'])} 件，未扫 "
             f"{out['remaining']}）--"]
    for e in out["scan"]:
        age = "年龄未知" if e["age_sec"] is None else f"{e['age_sec'] // 60}分前更新"
        mark = "已扫" if e["scanned"] else "待扫"
        title = (by_id.get(e["id"]) or {}).get("title", "")
        lines.append(f"#{e['id']} [{mark}/{e['state']}/{e['owner']}] "
                     f"{age} {title}")
    lines.append(f"不扫：更新<1h {len(out['skipped_fresh'])} 件、"
                 f"blocked {len(out['skipped_blocked'])} 件、"
                 f"done {out['done_count']} 件")
    print("\n".join(lines))
    return 0


COMMANDS = {
    "add": cmd_add, "claim": cmd_claim, "done": cmd_done,
    "release": cmd_release, "gate": cmd_gate, "ungate": cmd_ungate,
    "note": cmd_note, "progress": cmd_progress, "correct": cmd_correct,
    "show": cmd_show, "find": cmd_find, "next": cmd_next,
    "patrol-list": cmd_patrol_list,
    "stamp": cmd_stamp, "verdict": cmd_verdict, "merge": cmd_merge,
    "refresh-cache": cmd_refresh_cache,
}


def main(argv=None, board=None, gh=None, members=None, now=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # 身份先行抽出：--as 可出现在任意位置。
    member = os.environ.get("PINGS2_AS") or None
    rest = []
    i = 0
    while i < len(argv):
        if argv[i] == "--as" and i + 1 < len(argv):
            member = argv[i + 1]
            i += 2
        elif argv[i].startswith("--as="):
            member = argv[i][5:]
            i += 1
        else:
            rest.append(argv[i])
            i += 1
    if not member:
        print("缺身份：--as <成员> 或环境 PINGS2_AS", file=sys.stderr)
        return 2
    if not ledger._NAME_RE.match(member):
        print(f"拒绝：成员名非法 {member!r}，须为字母数字_- 组成"
              "（如 bai6）；拼错名会造假 owner、戳写错位置",
              file=sys.stderr)
        return 2
    if not rest or rest[0] not in COMMANDS:
        print(f"用法：cli.py <{'|'.join(COMMANDS)}> [--as 成员] ...",
              file=sys.stderr)
        return 2
    cmd, argv = rest[0], rest[1:]
    try:
        return _run(cmd, argv, board, gh, members, now, member)
    except (LedgerError, CliError) as e:
        print(f"拒绝：{e}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as e:
        print(f"拒绝：{type(e).__name__}: {e}；先核装机"
              "（team-next-task.md）与检出同步再重试", file=sys.stderr)
        return 1


_ALLOWED_FLAGS = {
    "add": {"title", "ref", "kind", "owner", "blocked-by",
            "excluded", "next"},
    "gate": {"blocked-by"}, "ungate": {"blocked-by"},
    "note": {"next"}, "progress": {"next"},
    "stamp": {"template-ver"},
    "verdict": {"reason"},
    "patrol-list": {"scanned"},
}


def _run(cmd, argv, board, gh, members, now, member):
    if board is None:
        board = _default_board()
    if gh is None and cmd in ("next", "verdict", "merge", "claim",
                              "refresh-cache"):
        gh = GhChannel()
    warnings = []
    if members is None and cmd in ("next", "claim"):
        try:
            members = _load_json_env(default_path=os.path.join(
                snapshot_dir(board), "members.json"))
        except Exception as e:
            members = {}
            warnings.append(f"members.json 坏已隔离降级: {e}")
        if not isinstance(members, dict):
            members = {}
            warnings.append("members.json 非 dict 已隔离降级")
    if member == "pool":
        raise CliError("身份禁 pool 保留名")
    ctx = Ctx(member, board, gh, members, now)
    ctx.warnings = warnings
    pos, flags = _parse(argv)
    unknown = set(flags) - _ALLOWED_FLAGS.get(cmd, set())
    if unknown:
        raise CliError(
            f"{cmd} 不认旗标 --{'/--'.join(sorted(unknown))}；"
            f"可用：{' '.join('--'+f for f in sorted(_ALLOWED_FLAGS.get(cmd, set()))) or '无'}"
            "。未知旗标静默吞掉会让排除/理由等没落行")
    return COMMANDS[cmd](pos, flags, ctx)


if __name__ == "__main__":
    sys.exit(main())
