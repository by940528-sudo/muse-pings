"""CLI＋报信：成员每轮的唯一入口。

旧系统的 team / teamlib / doorbell / thin_shell 四个入口收敛成这一个：
命令只转调 ledger 状态机与 derive 纯函数，规则不在 CLI 里重写。
gh 与 board 存储都是可注入通道（构造参数），测试用假通道。

身份：--as <成员> 或环境 PINGS2_AS，缺失即报错——身份实现只有这一个。
board 目录：环境 PINGS2_BOARD_DIR，缺省 ~/workspace/pings2/board。
成员表：JSON 文件，环境 PINGS2_MEMBERS，缺省 <board 上级>/members.json，
        形状 {成员名: {used_pct, last_seen, capabilities}}，缺文件视为空表。
发布快照：next 优先读 <board 上级>/snapshot（环境 PINGS2_SNAPSHOT_DIR
        可覆盖）下的 world.json＋inbox/<成员>.json，新鲜线 10 分钟，
        不可用则回退 live 采集（见 load_snapshot）。
配置：JSON 文件，环境 PINGS2_CONFIG，覆盖 derive.DEFAULT_CONFIG 的阈值。
"""

import json
import math
import os
import hashlib
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import derive
import ledger
from ledger import Board, LedgerError

REPOS = {
    "pings": "by940528-sudo/muse-pings",
    "ops": "by940528-sudo/muse-ops",
    "tssl": "TSSL-ISI/sword-world-2-5-1",
}
GH_BIN = os.path.expanduser(
    "~/workspace/custom-connectors/custom.github/bin/gh.py")
_AUTHOR_TAG_RE = re.compile(r"^\[(bai\d+)\]")


class CliError(Exception):
    """CLI 层拒绝（参数、身份、通道事实不足）。"""


# ---------------------------------------------------------------- gh 通道

class GhChannel:
    """生产 gh 通道：经连接器 shim 的 --raw API。测试不走这里。"""

    def __init__(self, gh_bin=None, repos=None):
        # gh_bin：单个 shim 路径，或 {仓 slug: shim 路径}——组织仓与
        # 个人仓凭据不同源时按仓分流，"*" 为缺省。
        if gh_bin is None:
            gh_bin = {"*": os.environ.get("PINGS2_GH_BIN", GH_BIN)}
            tssl = os.environ.get("PINGS2_GH_BIN_TSSL")
            if tssl:
                gh_bin["TSSL-ISI/sword-world-2-5-1"] = tssl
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
        if text.startswith("HTTP "):
            status, _, text = text.partition("\n")
            if not status.startswith("HTTP 200"):
                raise CliError(f"gh {method} {path}: {status}")
        if out.returncode != 0 and not text:
            raise CliError(
                f"gh {method} {path} 失败: {(out.stderr or '')[:200]}")
        return json.loads(text) if text.strip() else None

    def _api_blob(self, path):
        """blob 读回：shim 打印的是解码后的文件内容本身——JSON 内容
        解析成对象返回，其余原样返回字符串（与 shim 的 _payload_json
        同契约）。_api 的无条件 json.loads 会在纯文本 blob（首行是
        数字的戳文件）上抛 Extra data，故 blob 只走这里。"""
        args = [sys.executable, self._bin_for(path), "--raw", "GET", path]
        out = subprocess.run(args, capture_output=True, text=True)
        text = out.stdout or ""
        if text.startswith("HTTP "):
            status, _, text = text.partition("\n")
            if not status.startswith("HTTP 200"):
                raise CliError(f"gh GET {path}: {status}")
        if out.returncode != 0 and not text:
            raise CliError(
                f"gh GET {path} 失败: {(out.stderr or '')[:200]}")
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except ValueError:
            return text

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
        alias, _, num = (ref or "").partition("#")
        repo = self.repos.get(alias)
        if repo is None or not num.isdigit():
            raise CliError(f"ref 无法解析: {ref!r}")
        return repo, int(num)

    def get_fact(self, ref):
        """ref -> derive 所需的 GitHub 事实 dict；对象不存在返回 None。"""
        repo, num = self._repo_num(ref)
        try:
            pr = self._api("GET", f"/repos/{repo}/pulls/{num}")
        except CliError:
            pr = None
        if isinstance(pr, dict) and "head" in pr:
            comments = self._api(
                "GET", f"/repos/{repo}/issues/{num}/comments?per_page=100"
                ) or []
            title = pr.get("title") or ""
            m = _AUTHOR_TAG_RE.match(title)
            return {
                "kind": "pr",
                "state": "closed" if pr.get("state") == "closed" else "open",
                "merged": bool(pr.get("merged_at") or pr.get("merged")),
                "author": m.group(1) if m else (pr.get("user") or {}
                                                ).get("login"),
                "head": (pr.get("head") or {}).get("sha") or "",
                "comments": [c.get("body") or "" for c in comments],
                "labels": [lb.get("name") for lb in pr.get("labels") or []],
                "changed_files": pr.get("changed_files") or 0,
                "additions": pr.get("additions") or 0,
            }
        try:
            issue = self._api("GET", f"/repos/{repo}/issues/{num}")
        except CliError:
            return None
        if not isinstance(issue, dict):
            return None
        return {
            "kind": "issue",
            "state": "closed" if issue.get("state") == "closed" else "open",
            "merged": False,
            "author": (issue.get("user") or {}).get("login"),
            "head": "",
            "comments": [],
            "labels": [lb.get("name") for lb in issue.get("labels") or []],
            "changed_files": 0, "additions": 0,
        }

    def open_prs(self):
        """全部已知仓的 open PR 事实 {ref: fact}（供 review 义务派生）。

        经 shim 列表端点时 state=open 会被滤空（实测），故取
        state=all 后本地按 state 过滤；单仓读失败只跳过该仓，
        不拖垮整轮简报。
        """
        out = {}
        for alias, repo in self.repos.items():
            try:
                prs = self._api(
                    "GET", f"/repos/{repo}/pulls?state=all&per_page=100")
            except CliError:
                continue
            if not isinstance(prs, list):
                continue
            for pr in prs:
                if not isinstance(pr, dict) or pr.get("state") != "open":
                    continue
                ref = f"{alias}#{pr.get('number')}"
                fact = self.get_fact(ref)
                if fact:
                    out[ref] = fact
        return out

    def checks(self, ref):
        """当前头 checks 聚合：green/red/pending/unknown。读不到就是
        unknown——不许替代核实（DESIGN 接缝原则）。"""
        fact = self.get_fact(ref)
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
        if not runs:
            return "unknown"
        if any(r.get("status") != "completed" for r in runs):
            return "pending"
        bad = {"failure", "timed_out", "cancelled", "action_required",
               "startup_failure"}
        if any(r.get("conclusion") in bad for r in runs):
            return "red"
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


def _gh_push(gh, repo, branch, message, pairs, deletes=()):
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

    def push(paths, message):
        for path in paths:
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            _gh_push(gh, repo, branch, message, [(rel, path)])
    return push


def branch_batch_push(repo, branch, gh_bin=None):
    """整批一提交的分支推送通道（_branch_push 的批量形态）：
    返回 push(pairs, message, deletes=())，全部文件＋删除一棵
    树一次提交。供「一份产物多文件、必须同轮到达」的发布面
    （publish 的快照分发）使用；逐文件形态见 _branch_push。"""
    gh = gh_bin or os.environ.get("PINGS2_GH_BIN", GH_BIN)

    def push(pairs, message, deletes=()):
        _gh_push(gh, repo, branch, message, pairs, deletes)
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


def _stamps_push(stamps_dir):
    """stamps 分支的推送通道：PINGS2_STAMPS_PUSH=api 时返回，
    否则 None（只写本地）。仓缺省与 board 同仓（PINGS2_STAMPS_REPO
    > PINGS2_BOARD_REPO > muse-pings），分支缺省 stamps
    （PINGS2_STAMPS_BRANCH 可覆盖）；root = 戳目录的上级，
    仓内路径即 stamps/<成员>.json。"""
    if os.environ.get("PINGS2_STAMPS_PUSH") != "api":
        return None
    repo = (os.environ.get("PINGS2_STAMPS_REPO")
            or os.environ.get("PINGS2_BOARD_REPO")
            or "by940528-sudo/muse-pings")
    branch = os.environ.get("PINGS2_STAMPS_BRANCH", "stamps")
    root = os.path.dirname(os.path.abspath(stamps_dir))
    return _branch_push(root, repo, branch)


def sync_branch_files(gh, repo, branch, prefix, dest_dir,
                      suffix=".json"):
    """把分支 prefix/ 下的直属文件镜像到本地目录（戳的读回面）。

    戳的权威存放是 stamps 分支，本地戳目录只是发布侧的镜像：
    本函数按分支现状精确对齐——分支有的写/覆写、分支没有的
    本地同后缀文件删掉。只经 gh 通道的 --raw API 读（树＋blob），
    不依赖本地克隆。返回镜像的文件名列表（排序后）。
    读不到/树被截断抛 CliError，不动本地半份。

    通道契约（实测）：shim 的 blob 读回的是解码后的文件内容
    本身——经 GhChannel._api_blob 读：JSON 内容解析成对象，
    其余原样字符串。故 dict/list 按 JSON 重新序列化落盘（戳
    文件本就是 JSON，语义等价）；字符串原样落盘。形状按后缀
    验（.txt 须字符串、.json 须对象），不合即抛——通道错误体
    不许落盘成假文件。本地已有同 git-blob-sha 的文件直接复用，
    未变文件不读 blob。
    """
    tree = gh._api("GET",
                   f"/repos/{repo}/git/trees/{branch}?recursive=1")
    if not isinstance(tree, dict) or tree.get("truncated"):
        raise CliError(f"分支 {branch} 树读不到或被截断")
    pre = prefix.rstrip("/") + "/"
    want = {}
    for node in tree.get("tree") or []:
        path = node.get("path") or ""
        if node.get("type") != "blob" or not path.startswith(pre):
            continue
        name = path[len(pre):]
        if "/" in name or not name.endswith(suffix):
            continue
        want[name] = node.get("sha")
    blob_api = getattr(gh, "_api_blob", None)
    blobs = {}
    for name, sha in sorted(want.items()):
        # 本地已有同 sha 的文件就复用，不再读 blob：戳多为未变，
        # 全量逐个读会把读侧绊线吃穿（同步在自噬）。
        local = os.path.join(dest_dir, name)
        if os.path.isfile(local):
            with open(local, "rb") as f:
                raw_local = f.read()
            digest = hashlib.sha1(
                b"blob " + str(len(raw_local)).encode()
                + b"\0" + raw_local).hexdigest()
            if digest == sha:
                blobs[name] = raw_local
                continue
        blob_path = f"/repos/{repo}/git/blobs/{sha}"
        try:
            data = (blob_api(blob_path) if blob_api is not None
                    else gh._api("GET", blob_path))
        except ValueError as e:
            raise CliError(f"blob 读不到: {pre}{name}: {e}") from e
        # 形状按后缀验：.txt 必须是字符串、.json 必须是对象——
        # 通道把错误体（如绊线拦截报文）当内容返回时在这里炸响，
        # 不许落盘成假文件（曾把拦截 JSON 写进 bai0.txt）。
        if suffix == ".txt" and not isinstance(data, str):
            raise CliError(f"blob 形状不对（.txt 应为文本）: {pre}{name}")
        if suffix == ".json" and not isinstance(data, (dict, list)):
            raise CliError(f"blob 形状不对（.json 应为对象）: {pre}{name}")
        if isinstance(data, (dict, list)):
            blobs[name] = json.dumps(
                data, ensure_ascii=False).encode("utf-8")
        elif isinstance(data, str):
            blobs[name] = data.encode("utf-8")
        else:
            raise CliError(f"blob 形状不对: {pre}{name}")
    os.makedirs(dest_dir, exist_ok=True)
    for name, raw in blobs.items():
        tmp = os.path.join(dest_dir, name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, os.path.join(dest_dir, name))
    for fn in os.listdir(dest_dir):
        if fn.endswith(suffix) and fn not in blobs:
            os.unlink(os.path.join(dest_dir, fn))
    return sorted(blobs)


# ---------------------------------------------------------------- 上下文

class Ctx:
    def __init__(self, member, board, gh, members, config, now):
        self.member = member
        self.board = board
        self.gh = gh
        self.members = members or {}
        self.config = config or {}
        self.now = int(time.time()) if now is None else int(now)

    def cfg(self):
        cfg = dict(derive.DEFAULT_CONFIG)
        cfg.update(self.config)
        return cfg

    def member_rec(self):
        return self.members.get(self.member) or {}


def _load_json_env(env_name, default_path=None):
    path = os.environ.get(env_name) or default_path
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _default_board():
    board_dir = os.environ.get(
        "PINGS2_BOARD_DIR",
        os.path.expanduser("~/workspace/pings2/board"))
    push = (_api_push(board_dir)
            if os.environ.get("PINGS2_BOARD_PUSH") == "api" else None)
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
                flags[k] = v
                i += 1
            elif i + 1 < len(argv):
                flags[a[2:]] = argv[i + 1]
                i += 2
            else:
                raise CliError(f"--{a[2:]} 缺值")
        else:
            pos.append(a)
            i += 1
    return pos, flags


def _need_id(pos, cmd):
    if not pos or not pos[0].isdigit():
        raise CliError(f"{cmd} 需要行号")
    return int(pos[0])


# ---------------------------------------------------------------- 板面命令

def cmd_add(pos, flags, ctx):
    title = flags.get("title")
    if not title:
        raise CliError("add 需要 --title")
    ref = flags.get("ref", "")
    clean = ledger._clean_text(title)
    # 防重放（BUILD 裁定 2）：同 ref＋title 的活行已有则返回既有行。
    for row in ctx.board.rows.values():
        if (row["state"] != "done" and row["ref"] == ref
                and row["title"] == clean):
            print(f"exists #{row['id']} [{row['state']}] {row['title']}")
            return 0
    blocked = flags.get("blocked-by")
    row = ctx.board.add(
        title, kind=flags.get("kind", "work"),
        owner=flags.get("owner", ledger.POOL), ref=ref,
        capability=flags.get("capability", ""),
        blocked_by=int(blocked) if blocked else None,
        actor=ctx.member, now=ctx.now)
    print(f"added #{row['id']} [{row['state']}] {row['title']}")
    return 0


def cmd_claim(pos, flags, ctx):
    row_id = _need_id(pos, "claim")
    rec = ctx.member_rec()
    quota = None
    if "used_pct" in rec:
        quota = (rec.get("used_pct") or 0,
                 derive.window_t(ctx.now, ctx.cfg()))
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
    row_id, field, value = int(pos[0]), pos[1], pos[2]
    row = ctx.board.correct(row_id, field, value, now=ctx.now)
    print(f"corrected #{row['id']} {field}={row[field]} gen={row['gen']}")
    return 0


def cmd_stamp(pos, flags, ctx):
    """写自己的成员戳：stamps/<成员>.json（成员戳的单一来源，
    publish 汇成 members 快照）。--used-pct / --capabilities /
    --reset-at 缺省沿用现有戳值（无则 0 / 空 / 不带）；last_seen
    恒为本轮时刻。reset_at 是本人订阅窗的重置时刻（epoch），
    随戳走，额度窗按人算的原料（S14）。
    本地写完后，PINGS2_STAMPS_PUSH=api 时经 _stamps_push 把戳推
    到 stamps 分支——戳的权威存放在分支上，本地只是先行落盘；
    推送失败抛错（本地戳保留，下一轮重戳即重试）。
    戳目录：环境 PINGS2_STAMPS_DIR，缺省 <board 上级>/stamps。"""
    stamps_dir = os.environ.get(
        "PINGS2_STAMPS_DIR",
        os.path.join(os.path.dirname(ctx.board.dir), "stamps"))
    path = os.path.join(stamps_dir, f"{ctx.member}.json")
    old = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    if "used-pct" in flags:
        try:
            used_pct = float(flags["used-pct"])
        except ValueError:
            raise CliError("--used-pct 须为小数")
    else:
        used_pct = old.get("used_pct", 0.0)
    if "capabilities" in flags:
        caps = [c.strip() for c in flags["capabilities"].split(",")
                if c.strip()]
    else:
        caps = old.get("capabilities") or []
    stamp = {"used_pct": used_pct, "last_seen": ctx.now,
             "capabilities": caps}
    if "reset-at" in flags:
        try:
            stamp["reset_at"] = int(flags["reset-at"])
        except ValueError:
            raise CliError("--reset-at 须为 epoch 整数")
    elif old.get("reset_at") is not None:
        stamp["reset_at"] = old["reset_at"]
    if "template-ver" in flags:
        stamp["template_ver"] = flags["template-ver"]
    elif old.get("template_ver"):
        stamp["template_ver"] = old["template_ver"]
    os.makedirs(stamps_dir, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(stamp, f, ensure_ascii=False)
    os.replace(tmp, path)
    print(f"stamped {ctx.member} used_pct={used_pct} "
          f"capabilities={','.join(caps)}")
    push = _stamps_push(stamps_dir)
    if push is not None:
        push([path], f"stamp {ctx.member}")
        rel = os.path.relpath(
            path, os.path.dirname(os.path.abspath(stamps_dir))
        ).replace(os.sep, "/")
        branch = os.environ.get("PINGS2_STAMPS_BRANCH", "stamps")
        print(f"pushed {rel} -> {branch}")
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

def on_duty(rec, now, cfg):
    """在岗判读（呈现层过滤的唯一实现，BUILD 派生裁定 3）：静默阈内
    （last_seen 距今不超 silence_sec）且额度门内（used_pct ≤ √t）。
    cli next 与 publish 的 inbox 共用这一个实现；只作用于池可认领段，
    指名义务永不过滤。"""
    rec = rec or {}
    seen = rec.get("last_seen")
    if seen is not None and now - seen > cfg["silence_sec"]:
        return False
    return (rec.get("used_pct") or 0) <= math.sqrt(
        derive.window_t(now, cfg))


def collect_facts(gh, rows):
    facts = {}
    if gh is None:
        return facts
    for ref in sorted({r.get("ref") for r in rows if r.get("ref")}):
        fact = gh.get_fact(ref)
        if fact is not None:
            facts[ref] = fact
    open_prs = getattr(gh, "open_prs", None)
    if callable(open_prs):
        for ref, fact in (open_prs() or {}).items():
            if fact is not None:
                facts.setdefault(ref, fact)
    return facts


# 发布快照可用的新鲜线（秒）：publish 周期 300s 的两倍。超过即
# 视为发布链停摆，回退 live 采集——不许静默吃陈旧快照（旧系统
# world 冻结、成员拿过期义务冻住全队，正是这个教训）。
SNAPSHOT_MAX_AGE_SEC = 600


def snapshot_dir(board):
    """发布快照目录：环境 PINGS2_SNAPSHOT_DIR 优先；缺省
    <board 上级>/snapshot——与 members.json、stamps 同一上级
    约定（team-next-task 装机口径：CLI 状态都住在检出上级）。"""
    env = os.environ.get("PINGS2_SNAPSHOT_DIR")
    if env:
        return env
    return os.path.join(os.path.dirname(board.dir), "snapshot")


def load_snapshot(board, member, now):
    """读发布快照（world.json＋inbox/<成员>.json）。

    两份同属一轮发布（generated_at 必须一致）、形状齐全、且
    年龄在 SNAPSHOT_MAX_AGE_SEC 内才用；缺失、坏 JSON、形状
    不对、两份不同轮、过期、时刻在未来（两机时钟不一致、
    新鲜无从证明），一律返回 None——调用方回退 live 采集，
    宁可慢，不吃陈旧或半份快照。
    返回 (world, inbox, age_sec)。"""
    d = snapshot_dir(board)
    try:
        with open(os.path.join(d, "world.json"),
                  encoding="utf-8") as f:
            world = json.load(f)
        with open(os.path.join(d, "inbox", f"{member}.json"),
                  encoding="utf-8") as f:
            inbox = json.load(f)
    except (OSError, ValueError):
        return None
    gen = world.get("generated_at")
    if not isinstance(gen, int) or inbox.get("generated_at") != gen:
        return None
    age = now - gen
    if age < 0 or age > SNAPSHOT_MAX_AGE_SEC:
        return None
    if not isinstance(world.get("obligations"), dict) \
            or not isinstance(world.get("findings"), list) \
            or not isinstance(inbox.get("obligations"), list) \
            or not isinstance(inbox.get("available"), list):
        return None
    return world, inbox, age


def _named_ob_lines(obs, by_id):
    """指名义务 -> 简报行（四种义务的格式一处实现，live 派生
    与快照派生共用，两条路径只差义务来源）。"""
    lines = []
    for ob in obs:
        if ob["kind"] == "work":
            row = by_id.get(ob["row"]) or {}
            line = _row_line(row) if row else f"#{ob['row']}"
            if ob.get("blocked_by"):
                line += " 卡于 " + ",".join(
                    f"#{b}" for b in ob["blocked_by"])
            lines.append(line)
        elif ob["kind"] == "unblock":
            lines.append(
                f"#{ob['row']} 解卡：卡着 {','.join(str(x) for x in ob['for_rows'])}"
                f" ({ob.get('ref') or ''})")
        elif ob["kind"] == "rework":
            lines.append(f"{ob['ref']} 当前头被 changes，待返工")
        else:
            lines.append(f"{ob['kind']} #{ob.get('row')} {ob.get('ref') or ''}")
    return lines


def _pool_ob_line(ob, by_id):
    """一条池义务（已按本人过滤）-> 简报行；非 claim/review
    返回 None。"""
    if ob["kind"] == "claim":
        row = by_id.get(ob["row"]) or {}
        return _row_line(row) if row else f"#{ob['row']}"
    if ob["kind"] == "review":
        return (f"{ob['ref']} 待审 approve {ob['approvals']}/"
                f"{ob['needed']}")
    return None


def cmd_next(pos, flags, ctx):
    board = ctx.board
    rows = list(board.rows.values())
    by_id = {r["id"]: r for r in rows}
    member = ctx.member
    lines = []

    # 取数两条路：优先发布快照（publish 集中算一次、成员读
    # 快照，单轮零 GitHub 扇出——旧系统快的思想）；快照不可用
    # 才回退 live 现场采集（collect_facts 逐 ref 串行 REST，
    # 慢但永远新鲜）。派生仍只有 derive 一处：快照里的义务与
    # findings 就是 publish 跑 derive 的产物，本处不重算。
    snap = load_snapshot(board, member, ctx.now)
    if snap is not None:
        world, inbox, age = snap
        age_txt = f"{age} 秒前" if age < 60 else f"{age // 60} 分钟前"
        lines.append(f"数据：发布快照（{age_txt}）")
        mine = inbox["obligations"]
        pool_ready = inbox["available"]
        findings = world["findings"]
    else:
        facts = collect_facts(ctx.gh, rows)
        out = derive.derive(rows, facts, ctx.members, ctx.now,
                            ctx.config)
        lines.append("数据：实时采集")
        mine = out["obligations"].get(member, [])
        pool_ready = None  # 下方按 live 口径从全量池义务里筛
        findings = out["findings"]

    lines.append(f"-- 本人活（{member}）--")
    lines.extend(_named_ob_lines(mine, by_id) or ["（无）"])

    lines.append("-- 可认领 --")
    rec = ctx.member_rec()
    if not on_duty(rec, ctx.now, ctx.cfg()):
        # 在岗过滤只作用于这一段（BUILD 派生裁定 3）：指名义务永不过滤。
        lines.append("（不在岗：静默超阈或额度门外，略）")
    else:
        if pool_ready is None:
            pool_ready = [
                ob for ob in out["obligations"].get("pool", [])
                if (ob["kind"] == "claim"
                    and member in ob["claimable_by"])
                or (ob["kind"] == "review"
                    and member in ob["eligible"])]
        shown = [ln for ln in
                 (_pool_ob_line(ob, by_id) for ob in pool_ready)
                 if ln]
        lines.extend(shown or ["（无）"])

    lines.append("-- findings（与本人相关）--")
    rel = []
    for f in findings:
        t = f["target"]
        if t["type"] == "member" and t["id"] == member:
            rel.append(f)
        elif t["type"] == "row":
            row = by_id.get(t["id"]) or {}
            if row.get("owner") == member:
                rel.append(f)
    if not rel:
        lines.append("（无）")
    for f in rel:
        t = f["target"]
        where = f"成员 {t['id']}" if t["type"] == "member" else f"#{t['id']}"
        lines.append(f"! {f['expectation']} {where} {f['evidence']}")

    if len(lines) > 40:
        lines = lines[:39] + [f"…… 余 {len(lines) - 39} 行略"]
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------- 裁决

def cmd_verdict(pos, flags, ctx):
    if len(pos) < 2 or pos[1] not in ("approve", "changes"):
        raise CliError("verdict 需要 <PR ref> <approve|changes>")
    ref, v = pos[0], pos[1]
    if ctx.gh is None:
        raise CliError("无 gh 通道")
    fact = ctx.gh.get_fact(ref)
    if not fact or fact.get("kind") != "pr":
        raise CliError(f"{ref} 不是可读的 PR")
    head8 = (fact.get("head") or "")[:8].lower()
    if not head8:
        raise CliError(f"{ref} 读不到当前头")
    body = f"verdict: {v} @{head8} by {ctx.member}"
    ctx.gh.post_comment(ref, body)
    print(f"verdict posted {ref}: {body}")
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
    st = derive.review_state(fact, ctx.cfg())
    if st["status"] != "approved":
        raise CliError(
            f"拒合：verdict 未满额 approve {st['approvals']}/"
            f"{st['needed']}（{st['status']}）")
    checks = ctx.gh.checks(ref)
    if checks != "green":
        raise CliError(f"拒合：checks={checks}（须 green；读不到即拒）")
    if not ctx.gh.merge(ref):
        raise CliError("拒合：合入后读回未 merged")
    print(f"merged {ref}")
    return 0


COMMANDS = {
    "add": cmd_add, "claim": cmd_claim, "done": cmd_done,
    "release": cmd_release, "gate": cmd_gate, "ungate": cmd_ungate,
    "note": cmd_note, "progress": cmd_progress, "correct": cmd_correct,
    "show": cmd_show, "find": cmd_find, "next": cmd_next,
    "stamp": cmd_stamp, "verdict": cmd_verdict, "merge": cmd_merge,
}


def main(argv=None, board=None, gh=None, members=None, config=None,
         now=None):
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
    if not rest or rest[0] not in COMMANDS:
        print(f"用法：cli.py <{'|'.join(COMMANDS)}> [--as 成员] ...",
              file=sys.stderr)
        return 2
    cmd, argv = rest[0], rest[1:]
    if board is None:
        board = _default_board()
    if gh is None and cmd in ("next", "verdict", "merge"):
        gh = GhChannel()
    if members is None:
        members = _load_json_env(
            "PINGS2_MEMBERS",
            os.path.join(os.path.dirname(board.dir), "members.json"))
    if config is None:
        config = _load_json_env("PINGS2_CONFIG")
    ctx = Ctx(member, board, gh, members, config, now)
    try:
        pos, flags = _parse(argv)
        return COMMANDS[cmd](pos, flags, ctx)
    except (LedgerError, CliError) as e:
        print(f"拒绝：{e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
