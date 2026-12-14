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
  batch_commit(repo, branch, files, message, base_branch=None)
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
      新树与基树相同（内容已在位）且分支已存在则停在 trees
      步、不建空提交，重跑幂等（EXP-0013）。branch 不存在且
      给了 base_branch 时以 base_branch 为基新建分支。
      返回 {"changed": bool, "commit": sha, "tree": sha,
      "branch": 名}；changed 指分支 ref 新建或 commit 移动
      （新建分支即使新树同基树、commit 未动也为 True，
      因 ref 确已创建）。任一步非预期状态抛 GhError
      （带 status 与响应），不静默跳过。

命令行（输出首行 HTTP <status>，其后 JSON，与成员惯用格式一致）：
  python3 ghclient.py GET <owner/repo> <path> [--body-file 文件]
  python3 ghclient.py GET - rate_limit
  python3 ghclient.py batch <清单.json>
      清单：{"repo": "...", "branch": "...", "message": "...",
             "base_branch": "..."(可选),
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
        if isinstance(value, dict):
            if "content" not in value:
                raise ValueError(f"batch_commit: {path} 缺 content 键")
            content, mode = value["content"], value.get("mode")
        else:
            content, mode = value, None
        if content is not None and not isinstance(content, str):
            raise ValueError(f"batch_commit: {path} content 须为文本或 None")
        if mode is not None and mode not in _MODES:
            raise ValueError(
                f"batch_commit: {path} mode {mode!r} 不支持"
                f"（只许 {'/'.join(_MODES)}）")
        out[path] = (content, mode)
    return out


def batch_commit(repo, branch, files, message, base_branch=None):
    """Git Data 批量提交（见文件头）。files 非空 dict。"""
    files = _normalize_files(files)
    creating = False
    status, data = call_api("GET", repo, f"git/ref/heads/{branch}")
    if status == 404 and base_branch:
        creating = True
        data = _expect("读基分支 ref", call_api(
            "GET", repo, f"git/ref/heads/{base_branch}"))
    elif status != 200:
        raise GhError("读分支 ref", status, data)
    base_sha = data["object"]["sha"]
    commit = _expect("读基 commit", call_api(
        "GET", repo, f"git/commits/{base_sha}"))
    base_tree = commit["tree"]["sha"]
    base = _expect("读基树", call_api(
        "GET", repo, f"git/trees/{base_tree}?recursive=1"))
    base_modes = {e["path"]: e["mode"] for e in base.get("tree", [])
                  if e.get("type") == "blob"}
    if base.get("truncated") and any(
            mode is None for _, mode in files.values()):
        raise ValueError(
            "batch_commit: 基树递归读回 truncated，无法确认既有 "
            "mode；请逐文件显式给 mode 再提交（不静默剥可执行位）")
    tree_entries = []
    for path, (content, mode) in sorted(files.items()):
        # 未显式给 mode 保留基树既有 mode，新文件缺省 100644。
        mode = mode or base_modes.get(path, "100644")
        if content is None:
            tree_entries.append({"path": path, "mode": mode,
                                 "type": "blob", "sha": None})
        else:
            tree_entries.append({"path": path, "mode": mode,
                                 "type": "blob", "content": content})
    tree = _expect("建树", call_api("POST", repo, "git/trees", {
        "base_tree": base_tree, "tree": tree_entries}))
    if tree["sha"] == base_tree and not creating:
        # 内容已在位：不建空提交，重跑幂等（EXP-0013）。
        return {"changed": False, "commit": base_sha,
                "tree": base_tree, "branch": branch}
    if tree["sha"] == base_tree and creating:
        new_sha = base_sha
    else:
        made = _expect("建 commit", call_api("POST", repo, "git/commits", {
            "message": message, "tree": tree["sha"],
            "parents": [base_sha]}))
        new_sha = made["sha"]
    if creating:
        _expect("建分支 ref", call_api("POST", repo, "git/refs", {
            "ref": f"refs/heads/{branch}", "sha": new_sha}))
    else:
        _expect("更新分支 ref", call_api(
            "PATCH", repo, f"git/refs/heads/{branch}", {"sha": new_sha}))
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
                                  spec.get("base_branch"))
        except GhError as e:
            print(f"HTTP {e.status}")
            print(json.dumps({"error": str(e)}, ensure_ascii=False))
            return 1
        except ValueError as e:
            return _usage_error(str(e))
        print("HTTP 200")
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
    print(f"HTTP {status}")
    print(data if isinstance(data, str)
          else json.dumps(data, ensure_ascii=False))
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
