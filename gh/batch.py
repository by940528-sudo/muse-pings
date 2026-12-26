#!/usr/bin/env python3
"""gh.batch — Git Data 批量提交单实现（by940528-sudo/muse-ops#649）。

batch_commit(repo, branch, files, message, base_branch=None,
expect_shas=None, parents=(), api=None)：一棵树一次提交多文件，
files {路径: 文本|None(删)|{"content"/"blob_sha", "mode"}}；
未显式 mode 保留基树 mode；expect_shas 基树核对不符抛
GhError 409 零写入；新树同基树不建空提交（幂等重入）。
逐次调用经 gh.transport 收口入账恰一次。返回
{changed, commit, tree, branch}，任一步非预期抛 GhError。
"""
import functools
import json
import sys

import reporeg  # 仓注册表凭据规格单点

from . import transport


class GhError(RuntimeError):
    def __init__(self, step, status, data):
        super().__init__(f"{step} 失败：HTTP {status} {data!r}")
        self.step, self.status, self.data = step, status, data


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
        if not isinstance(path,str) or not path or path.startswith("/") or ".." in path.split("/") or "" in path.split("/"):
            raise ValueError(f"batch_commit: path 非法 {path!r}")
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
    repo = str(repo or "").strip().strip("/")
    repo = reporeg.repo_full_target(repo) or repo
    if "/" not in repo:
        raise ValueError(
            f"未注册仓裸名 {repo!r}：不猜 owner，请写 owner/name 全称")
    if api is None:
        # 缺省通道凭据按 reporeg 注册自动派生：组织仓走其
        # 连接规格（标签随凭据派生），其余走 ambient 缺省。
        auth = reporeg.repo_auth(repo)
        api = functools.partial(
            transport.call_api, auth=auth,
            auth_label=transport._auth_label(auth) if auth else None)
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
    print(f"gh.batch: {msg}", file=sys.stderr)
    print("用法见文件头：python3 -m gh.batch batch <清单.json>"
          "（裸 REST 走 gh.py 底层形态/gh 登记接口）",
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
    return _usage_error(
        "只认 batch <清单.json>（裸 REST 形态已删，见文件头）")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
