#!/usr/bin/env python3
"""镜像同步：目标与源逐文件对齐，源没有的目标文件删掉。

覆盖式拷贝只增改不删，源头删掉的旧文件在目标端留着被误用，
是 bug 根源。现行同步一律镜像：

- mirror_tree(src, dst, preserve): dst 里不在 src、也不在
  preserve 白名单（相对路径或顶层名）的文件删除，空目录剪掉，
  src 文件逐字拷贝到 dst。preserve 是目标端自有数据
  （state/、board-checkout/、空间数据文件等），永不删不改。
- clone_clean(clone): 成员克隆 pull 后清残留。git pull 只删
  已跟踪文件的删除，未跟踪的旧文件（旧模块 .py、旧目录）
  留着。只删工具自有路径（v2/、gitmonitor/、gh/、根目录
  *.py）下未跟踪文件与 __pycache__，克隆根的状态文件
  （.gm-ledger.json 等）与成员自己的未跟踪文件不动。

安全边界：mirror_tree 拒绝 src==dst、dst 是 src 祖先；
只删 dst 内部文件，不跟随符号链接（链接本身按文件删/拷）。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

TOOL_PATHS = ("v2", "gitmonitor", "gh")


def _rel_files(root):
    out = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if not os.path.islink(os.path.join(dirpath, d))]
        for name in filenames:
            out.add(os.path.relpath(os.path.join(dirpath, name), root))
    return out


def _preserved(rel, preserve):
    parts = rel.split(os.sep)
    return any(rel == p or parts[0] == p
               or rel.startswith(p.rstrip("/") + os.sep)
               for p in preserve)


def mirror_tree(src, dst, preserve=()):
    """镜像 src 到 dst。返回 {"copied": [...], "deleted": [...]}。"""
    src, dst = os.path.abspath(src), os.path.abspath(dst)
    if src == dst or src.startswith(dst + os.sep):
        raise ValueError(f"mirror dst must not contain src: {dst} "
                         f"(src={src}; 同步临时目录须建在目标外)")
    if not os.path.isdir(src):
        raise ValueError(f"mirror src missing: {src}")
    os.makedirs(dst, exist_ok=True)
    src_files = _rel_files(src)
    deleted = []
    for rel in sorted(_rel_files(dst) - src_files):
        if _preserved(rel, preserve):
            continue
        os.unlink(os.path.join(dst, rel))
        deleted.append(rel)
    copied = []
    for rel in sorted(src_files):
        if _preserved(rel, preserve):
            continue
        s, d = os.path.join(src, rel), os.path.join(dst, rel)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        if os.path.islink(d):
            os.unlink(d)
        shutil.copyfile(s, d)
        shutil.copymode(s, d)
        copied.append(rel)
    for dirpath, dirnames, filenames in os.walk(dst, topdown=False):
        rel = os.path.relpath(dirpath, dst)
        if rel == "." or _preserved(rel, preserve):
            continue
        if not dirnames and not filenames:
            os.rmdir(dirpath)
    return {"copied": copied, "deleted": deleted}


def clone_clean(clone, dry_run=False):
    """删克隆工具路径下未跟踪残留。返回删除的相对路径列表。"""
    clone = os.path.abspath(clone)
    out = subprocess.run(
        ["git", "-c", f"safe.directory={clone}", "-C", clone,
         "ls-files", "--others", "--exclude-standard", "-z"],
        capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(f"git ls-files failed: {out.stderr[:300]}")
    targets = []
    for rel in out.stdout.split("\0"):
        if not rel:
            continue
        top = rel.split("/")[0]
        if top in TOOL_PATHS or ("/" not in rel and rel.endswith(".py")):
            targets.append(rel)
    for top in TOOL_PATHS:
        for dirpath, dirnames, _ in os.walk(os.path.join(clone, top)):
            if "__pycache__" in dirnames:
                targets.append(os.path.relpath(
                    os.path.join(dirpath, "__pycache__"), clone))
                dirnames.remove("__pycache__")
    if not dry_run:
        for rel in targets:
            path = os.path.join(clone, rel)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            elif os.path.lexists(path):
                os.unlink(path)
        for top in TOOL_PATHS:
            for dirpath, dirnames, filenames in os.walk(
                    os.path.join(clone, top), topdown=False):
                if not dirnames and not filenames:
                    os.rmdir(dirpath)
    return sorted(targets)


def _hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_head(clone, ref):
    out = subprocess.run(
        ["git", "-c", f"safe.directory={clone}", "-C", clone,
         "rev-parse", ref], capture_output=True, text=True, timeout=30)
    return out.stdout.strip() if out.returncode == 0 else None


def write_sync_status(runtime, ok, error="", head=None):
    """调度自同步结论落固定状态文件，自检读它判读不翻日志。"""
    state = os.path.join(runtime, "state")
    os.makedirs(state, exist_ok=True)
    data = {"ok": bool(ok), "at": int(time.time()),
            "error": error[-2000:], "head": head}
    path = os.path.join(state, "sync-status.json")
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False)
    return data


def sync_check(clone, runtime, preserve=("state", "board-checkout")):
    """机读自检结论：克隆 HEAD、镜像差异、同步状态。

    源头是克隆 v2/，运行目录应与之逐文件一致（白名单除外，
    __pycache__ 不计）。正文、兜底、调度三处调同一道检查。
    """
    clone, runtime = os.path.abspath(clone), os.path.abspath(runtime)
    src = os.path.join(clone, "v2")
    src_files = {r for r in _rel_files(src)
                 if "__pycache__" not in r.split(os.sep)}
    dst_files = {r for r in _rel_files(runtime)
                 if "__pycache__" not in r.split(os.sep)
                 and not _preserved(r, preserve)} \
        if os.path.isdir(runtime) else set()
    differ = sorted(r for r in src_files & dst_files
                    if _hash(os.path.join(src, r))
                    != _hash(os.path.join(runtime, r)))
    status = None
    spath = os.path.join(runtime, "state", "sync-status.json")
    if os.path.isfile(spath):
        try:
            status = json.load(open(spath))
        except Exception as e:
            status = {"ok": False, "error": f"sync-status unreadable: {e}"}
    head, remote = _git_head(clone, "HEAD"), _git_head(clone, "origin/main")
    extra = sorted(dst_files - src_files)
    missing = sorted(src_files - dst_files)
    ok = (not extra and not missing and not differ
          and (remote is None or head == remote)
          and (status is None or status.get("ok") is not False))
    return {"ok": ok, "clone_head": head, "remote_head": remote,
            "extra": extra, "missing": missing, "differ": differ,
            "sync_status": status}


def main(argv):
    if argv[:1] == ["--verify"] and len(argv) == 3:
        result = sync_check(argv[1], argv[2])
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["ok"] else 1
    if argv[:1] == ["--sync-status"] and len(argv) in (3, 4):
        error = ""
        if len(argv) == 4 and os.path.isfile(argv[3]):
            error = open(argv[3], errors="replace").read()
        head = _git_head(os.environ.get("PINGS2_CLONE", ""), "origin/main") \
            if os.environ.get("PINGS2_CLONE") else None
        print(json.dumps(write_sync_status(
            argv[1], argv[2] == "ok", error, head), ensure_ascii=False))
        return 0
    if argv[:1] == ["--clone-clean"] and len(argv) == 2:
        for rel in clone_clean(argv[1]):
            print(f"removed {rel}")
        return 0
    preserve, args = [], []
    it = iter(argv)
    for a in it:
        if a == "--preserve":
            preserve.append(next(it))
        else:
            args.append(a)
    if len(args) != 2:
        print("usage: mirror.py [--preserve REL]... SRC DST\n"
              "       mirror.py --clone-clean CLONE\n"
              "       mirror.py --verify CLONE RUNTIME\n"
              "       mirror.py --sync-status RUNTIME ok|fail [ERRFILE]",
              file=sys.stderr)
        return 2
    result = mirror_tree(args[0], args[1], preserve)
    for rel in result["deleted"]:
        print(f"removed {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
