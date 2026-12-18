#!/usr/bin/env python3
"""ghclient — 成员日常 REST 调用的共享入口（by940528-sudo/muse-ops#487 子单 C）。

为什么存在：by940528-sudo/muse-ops#479 裁定 REST 打点全覆盖。
现行打点收口在 team_transport._request（by940528-sudo/muse-ops#437
行 A：按方法＋路由模板＋仓分桶计数，戳增量 rest_delta 捎带）；
成员脚本若自拼 REST 绕过收口，调用就不入账（2026-12-15 01:10
对账残差 4,167 次/小时即源于此）。本文件给成员脚本与命令行一个
共享入口：全部转调 team_transport.call_api/call_root，计数只在
transport 收口记一次，本文件自身不另记（同一调用只入一账，
不与 team/文员已有通道重复计数）；打点纯本地、零新增 REST，
随克隆分发，全队拉新即得，不靠成员记得开（EXP-0001/0004）。

接口：
  call_api(method, repo, path, body=None) -> (status, data)
  call_root(method, path, body=None)      -> (status, data)
  batch_commit(repo, branch, files, message, base_branch=None,
               expect_shas=None)
      Git Data 批量提交：一棵树一次提交多文件。files 为
      {仓内路径: 文本内容}，值为 None 表示删该文件；值也可为
      {"content": 文本或 None, "mode": "100644"|"100755"}
      显式指定 mode。未显式给 mode 时保留基树既有 mode
      （更新现存可执行文件不静默剥 100755；基树无此路径的
      新文件缺省 100644）——为此多一次 GET git/trees 读基树，
      同样逐次入账；基树递归读回 truncated 且有文件未显式
      给 mode 时拒绝执行（不猜 mode），请逐文件显式给 mode。
      流程读 ref→读 commit→读基树→POST git/trees→
      POST git/commits→更新/新建 ref，逐次调用逐次入账。
      parents 可选额外父提交 sha 列表（双亲 merge commit）；
      files 值也可为 {"blob_sha": 已上传 blob sha, "mode": …}
      （大文件/二进制先经 git/blobs 上传再引用，connector_gh
      push 一行命令即此路）；api 可注入 (method,repo,path,body)
      ->(status,data) 传输（缺省 team_transport 收口），
      connector_gh 注入连接器通道共用本实现、不另拼一份。
      expect_shas 可选 {路径: snapshot blob sha}（板行 3364，
      出处 muse-pings#162 bai8 复核另单）：备料时记下的基底
      快照，写入前对基树逐项核对，任一不符（备料后被并发
      改过／已不在／基树 truncated 读不到）抛 GhError 409
      且零写入，错误带每项 path 与期望/实际 sha，调用方重读
      合并后重试——否则以旧克隆内容整批覆盖可吞并发更新，
      调用内 ref 非 force 只护调用窗、护不住备料到调用之间。
      期望值为 None 表示备料时该路径不存在（新建文件防撞
      并发新建）；但基树 truncated 且期望路径未在读回列表
      出现时，「读不到」与「确实不存在」不可区分，不论期望
      sha 或 None 一律判不符 fail-closed（路径已读回且相符
      才放行）；路径现为 tree/commit 等非 blob 条目同样判
      不符，不读作不存在。核对与落盘的原子性靠 ref 更新
      force=False：
      核对后分支头再动，PATCH 必撞非快进拒绝抛错，不带旧
      核对落盘。本函数本就读基树保 mode，核对零新增 REST。
      不传 expect_shas 时行为与旧版完全一致（向后兼容）。
      新树与基树相同（内容已在位）且分支已存在则停在 trees
      步、不建空提交，重跑幂等（EXP-0013）。branch 不存在且
      给了 base_branch 时以 base_branch 为基新建分支。
      返回 {"changed": bool, "commit": sha, "tree": sha,
      "branch": 名}；changed 指分支 ref 新建或 commit 移动
      （新建分支即使新树同基树、commit 未动也为 True，
      因 ref 确已创建）。任一步非预期状态抛 GhError
      （带 status 与响应），不静默跳过。

命令行（stdout 纯 JSON 可直接管道解析，HTTP 状态出 stderr；
日常读单/评论/发评论/推分支正路是 gh.py 一行命令
（connector_gh issue/pr/comments/comment/push），本 CLI 只留
batch 清单与裸 REST 兜底）：
  python3 ghclient.py GET <owner/repo> <path> [--body-file 文件]
  python3 ghclient.py GET - rate_limit
  python3 ghclient.py batch <清单.json>
      清单：{"repo": "...", "branch": "...", "message": "...",
             "base_branch": "..."(可选),
             "expect_shas": {"路径": "snapshot blob sha" 或 null}
                            (可选，语义同上),
             "files": {"路径": "内容" 或 null 或
                        {"content": "内容", "mode": "100755"}}}
认证与 team 同口径：TEAM_AUTH 环境变量（见 team_transport 文件头）。
"""
import json
import sys

import team_transport as _transport


class GhError(RuntimeError):
    def __init__(self, step, status, data):
        super().__init__(f"{step} 失败：HTTP {status} {data!r}")
        self.step, self.status, self.data = step, status, data


def call_api(method, repo, path, body=None):
    return _transport.call_api(method, repo, path, body)


def call_root(method, path, body=None):
    return _transport.call_root(method, path, body)


def _expect(step, result, ok=(200, 201)):
    status, data = result
    if status not in ok:
        raise GhError(step, status, data)
    return data


_MODES = ("100644", "100755")


def _normalize_files(files):
    """files -> {路径: (content, mode 或 None)}；非法形态在任何
    REST 调用前拒绝（零调用），不静默猜。"""
    if not isinstance(files, dict) or not files:
        raise ValueError("batch_commit: files 为空或非 dict，无可提交")
    out = {}
    for path, value in files.items():
        blob_sha = None
        if isinstance(value, dict):
            if "blob_sha" in value:
                blob_sha, content = value["blob_sha"], None
                if not isinstance(blob_sha, str) or not blob_sha:
                    raise ValueError(
                        f"batch_commit: {path} blob_sha 须为非空文本")
            elif "content" in value:
                content = value["content"]
            else:
                raise ValueError(
                    f"batch_commit: {path} 缺 content/blob_sha 键")
            mode = value.get("mode")
        else:
            content, mode = value, None
        if blob_sha is None and content is not None \
                and not isinstance(content, str):
            raise ValueError(f"batch_commit: {path} content 须为文本或 None")
        if mode is not None and mode not in _MODES:
            raise ValueError(
                f"batch_commit: {path} mode {mode!r} 不支持"
                f"（只许 {'/'.join(_MODES)}）")
        out[path] = (content, mode, blob_sha)
    return out


def _normalize_expect_shas(expect_shas):
    """expect_shas -> {路径: sha 或 None}；非法形态在任何 REST
    调用前拒绝（零调用），不静默猜。None 期望＝备料时不存在。"""
    if expect_shas is None:
        return {}
    if not isinstance(expect_shas, dict):
        raise ValueError(
            "batch_commit: expect_shas 须为 {路径: snapshot blob sha} dict")
    out = {}
    for path, sha in expect_shas.items():
        if not isinstance(path, str) or not path:
            raise ValueError(f"batch_commit: expect_shas 路径 {path!r} 非法")
        if sha is not None and (not isinstance(sha, str) or not sha):
            raise ValueError(
                f"batch_commit: expect_shas[{path}] 须为 blob sha 文本或 None")
        out[path] = sha
    return out


def batch_commit(repo, branch, files, message, base_branch=None,
                 expect_shas=None, parents=(), api=None):
    """Git Data 批量提交（见文件头）。files 非空 dict；
    expect_shas 可选 snapshot 核对，不符抛 GhError 409 零写入。"""
    files = _normalize_files(files)
    expect_shas = _normalize_expect_shas(expect_shas)
    parents = list(parents or ())
    if any(not isinstance(p, str) or not p for p in parents):
        raise ValueError("batch_commit: parents 须为非空 sha 文本列表")
    api = api or call_api
    creating = False
    status, data = api("GET", repo, f"git/ref/heads/{branch}")
    if status == 404 and base_branch:
        creating = True
        data = _expect("读基分支 ref", api(
            "GET", repo, f"git/ref/heads/{base_branch}"))
    elif status != 200:
        raise GhError("读分支 ref", status, data)
    base_sha = data["object"]["sha"]
    commit = _expect("读基 commit", api(
        "GET", repo, f"git/commits/{base_sha}"))
    base_tree = commit["tree"]["sha"]
    base = _expect("读基树", api(
        "GET", repo, f"git/trees/{base_tree}?recursive=1"))
    base_modes = {e["path"]: e["mode"] for e in base.get("tree", [])
                  if e.get("type") == "blob"}
    if expect_shas:
        truncated = bool(base.get("truncated"))
        # 核对面收全部条目类型：非 blob（tree/commit）也算
        # 路径已存在，不读作不存在（期望 None 防撞同形漏检）。
        base_entries = {e["path"]: e for e in base.get("tree", [])
                        if e.get("path")}
        mismatched = []
        for path, sha in sorted(expect_shas.items()):
            entry = base_entries.get(path)
            if entry is None:
                # truncated 时未读回＝读不到，与确实不存在不可
                # 区分：不论期望 sha 或 None 一律不符，防截断
                # 面外并发新建被静默吞掉。未 truncated 且期望
                # None 才是确认不存在、放行。
                if truncated or sha is not None:
                    mismatched.append({"path": path, "expected": sha,
                                       "actual": None})
            elif entry.get("type") != "blob":
                mismatched.append({"path": path, "expected": sha,
                                   "actual": entry.get("sha"),
                                   "actual_type": entry.get("type")})
            elif entry.get("sha") != sha:
                mismatched.append({"path": path, "expected": sha,
                                   "actual": entry.get("sha")})
        if mismatched:
            # 备料后基底已被并发改动／读不到：零写入报错
            # （至此只有 GET），调用方重读合并后以新
            # snapshot 重试。
            raise GhError("expect_shas 基树核对", 409, {
                "expect_shas_mismatch": mismatched,
                "base_tree_truncated": truncated})
    if base.get("truncated") and any(
            mode is None for _, mode, _b in files.values()):
        raise ValueError(
            "batch_commit: 基树递归读回 truncated，无法确认既有 "
            "mode；请逐文件显式给 mode 再提交（不静默剥可执行位）")
    tree_entries = []
    for path, (content, mode, blob_sha) in sorted(files.items()):
        # 未显式给 mode 保留基树既有 mode，新文件缺省 100644。
        mode = mode or base_modes.get(path, "100644")
        if blob_sha is not None:
            tree_entries.append({"path": path, "mode": mode,
                                 "type": "blob", "sha": blob_sha})
        elif content is None:
            tree_entries.append({"path": path, "mode": mode,
                                 "type": "blob", "sha": None})
        else:
            tree_entries.append({"path": path, "mode": mode,
                                 "type": "blob", "content": content})
    tree = _expect("建树", api("POST", repo, "git/trees", {
        "base_tree": base_tree, "tree": tree_entries}))
    if tree["sha"] == base_tree and not creating and not parents:
        # 内容已在位：不建空提交，重跑幂等（EXP-0013）。
        return {"changed": False, "commit": base_sha,
                "tree": base_tree, "branch": branch}
    if tree["sha"] == base_tree and creating and not parents:
        new_sha = base_sha
    else:
        made = _expect("建 commit", api("POST", repo, "git/commits", {
            "message": message, "tree": tree["sha"],
            "parents": [base_sha] + parents}))
        new_sha = made["sha"]
    if creating:
        _expect("建分支 ref", api("POST", repo, "git/refs", {
            "ref": f"refs/heads/{branch}", "sha": new_sha}))
    else:
        # force=False 明写：核对后分支头再动必撞非快进拒绝，
        # 不带旧核对落盘（expect_shas 原子性靠此）。
        _expect("更新分支 ref", api(
            "PATCH", repo, f"git/refs/heads/{branch}",
            {"sha": new_sha, "force": False}))
    # changed 含新建 ref：新建分支即使 commit 未动也确有变化。
    return {"changed": creating or new_sha != base_sha,
            "commit": new_sha, "tree": tree["sha"], "branch": branch}


def _usage_error(msg):
    print(f"ghclient: {msg}", file=sys.stderr)
    print("用法见文件头：ghclient.py <METHOD> <owner/repo|-> <path> "
          "[--body-file 文件] ｜ ghclient.py batch <清单.json>",
          file=sys.stderr)
    return 2


def main(argv):
    if len(argv) >= 2 and argv[1] == "batch":
        if len(argv) != 3:
            return _usage_error("batch 须带且只带一个清单文件参数")
        try:
            with open(argv[2], encoding="utf-8") as f:
                spec = json.load(f)
        except (OSError, ValueError) as e:
            return _usage_error(f"清单读不了：{e}")
        if not isinstance(spec, dict):
            return _usage_error("清单须为 JSON 对象")
        missing = [k for k in ("repo", "branch", "files", "message")
                   if k not in spec]
        if missing:
            return _usage_error(f"清单缺键：{', '.join(missing)}")
        try:
            result = batch_commit(spec["repo"], spec["branch"],
                                  spec["files"], spec["message"],
                                  spec.get("base_branch"),
                                  spec.get("expect_shas"),
                                  spec.get("parents") or ())
        except GhError as e:
            print(f"HTTP {e.status} {e}", file=sys.stderr)
            return 1
        except ValueError as e:
            return _usage_error(str(e))
        print("HTTP 200", file=sys.stderr)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if len(argv) < 4:
        return _usage_error("参数不足")
    method, repo, path = argv[1].upper(), argv[2], argv[3].lstrip("/")
    body = None
    if "--body-file" in argv:
        i = argv.index("--body-file")
        if i + 1 >= len(argv):
            return _usage_error("--body-file 缺文件参数")
        try:
            with open(argv[i + 1], encoding="utf-8") as f:
                body = json.load(f)
        except (OSError, ValueError) as e:
            return _usage_error(f"--body-file 读不了：{e}")
    if repo == "-":
        status, data = call_root(method, path, body)
    else:
        status, data = call_api(method, repo, path, body)
    print(f"HTTP {status}", file=sys.stderr)
    if 200 <= status < 300:
        print(data if isinstance(data, str)
              else json.dumps(data, ensure_ascii=False))
    else:
        print(json.dumps(data, ensure_ascii=False), file=sys.stderr)
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
