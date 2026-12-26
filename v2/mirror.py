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
import os
import shutil
import subprocess
import sys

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


def main(argv):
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
              "       mirror.py --clone-clean CLONE", file=sys.stderr)
        return 2
    result = mirror_tree(args[0], args[1], preserve)
    for rel in result["deleted"]:
        print(f"removed {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
