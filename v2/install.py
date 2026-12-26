#!/usr/bin/env python3
"""成员一键装机 + 自检（板行10835）。

一条命令装通：主克隆 + board/world 双检出 + 环境变量 + 薄壳文本，
并以 doctor 方式逐项验收。cron 预定任务本身住各机调度器、脚本装不了，
脚本打印薄壳正文与间隔规格，由主 agent 用 cron 工具装入后读回。

用法：
  python3 v2/install.py --as bai16            # 装机（幂等）+ 自检
  python3 v2/install.py --as bai16 --check    # 只自检不装
  python3 v2/install.py --as bai16 --root ~/workspace
"""
import argparse
import json
import os
import subprocess
import sys

REMOTE = "https://github.com/by940528-sudo/muse-pings.git"


def run(cmd, cwd=None, env=None, check=False):
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise SystemExit(f"失败: {' '.join(cmd)}\n{r.stdout}{r.stderr}")
    return r


def git(repo, *args, check=False):
    return run(["git", "-C", repo, *args], check=check)


def ensure_clone(path, branch=None):
    if os.path.isdir(os.path.join(path, ".git")) or os.path.isfile(
        os.path.join(path, ".git")
    ):
        return "exists"
    cmd = ["git", "clone", "--quiet"]
    if branch:
        cmd += ["-b", branch]
    cmd += [REMOTE, path]
    run(cmd, check=True)
    return "cloned"


def ensure_checkout(main_clone, path, branch):
    """board/world 检出：优先 worktree 切 origin/<branch>（快），失败退克隆。"""
    if os.path.exists(os.path.join(path, ".git")):
        return "exists"
    git(main_clone, "fetch", "origin", branch)
    r = git(main_clone, "worktree", "add", "--detach", path, f"origin/{branch}")
    if r.returncode == 0:
        return "worktree"
    return ensure_clone(path, branch)


def sync(repo, branch):
    git(repo, "fetch", "origin", branch)
    r = git(repo, "reset", "--hard", f"origin/{branch}")
    return r.returncode == 0


def env_for(root):
    return {
        "PINGS2_BOARD_DIR": os.path.join(root, "muse-pings-board", "board"),
        "PINGS2_BOARD_PUSH": "api",
        "PINGS2_SNAPSHOT_DIR": os.path.join(root, "muse-pings-world", "snapshot"),
        "PINGS2_STAMPS_PUSH": "api",
    }


def doctor(root, who):
    """逐项验收，返回 [(项, ok, 说明)]。"""
    main = os.path.join(root, "muse-pings")
    board = os.path.join(root, "muse-pings-board")
    world = os.path.join(root, "muse-pings-world")
    env = dict(os.environ, **env_for(root), PINGS2_NO_REFRESH="1")
    items = []

    def add(name, ok, note=""):
        items.append((name, bool(ok), note))

    add("主克隆", os.path.isfile(os.path.join(main, "v2", "cli.py")), main)
    add("正文正本", os.path.isfile(os.path.join(main, "team-next-body.md")))
    add("board检出", os.path.isdir(os.path.join(board, "board")), board)
    add("world检出", os.path.isdir(os.path.join(world, "snapshot")), world)
    for name, repo, branch in (("board同步", board, "board"), ("world同步", world, "world")):
        head = git(repo, "rev-parse", "HEAD").stdout.strip()
        remote = git(repo, "rev-parse", f"origin/{branch}").stdout.strip()
        add(name, head and head == remote, head[:10])
    r = run([sys.executable, "v2/cli.py", "next", "--as", who], cwd=main, env=env)
    first = (r.stdout.strip().splitlines() or [""])[0]
    add("next取活", r.returncode == 0 and "数据" in first, first[:60])
    stamp = os.path.join(board, "stamps", f"{who}.json")
    ok, note = False, "无戳，轮末 stamp 后复查"
    if os.path.isfile(stamp):
        try:
            d = json.load(open(stamp))
            ok = "used_pct" in d and "template_ver" in d
            note = f"used_pct={d.get('used_pct')} template_ver={d.get('template_ver')}"
        except Exception as e:  # noqa: BLE001
            note = str(e)
    add("本人戳", ok, note)
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--as", dest="who", required=True)
    ap.add_argument("--root", default=os.path.expanduser("~/workspace"))
    ap.add_argument("--check", action="store_true", help="只自检不装")
    a = ap.parse_args()
    root = os.path.expanduser(a.root)
    main_clone = os.path.join(root, "muse-pings")
    board = os.path.join(root, "muse-pings-board")
    world = os.path.join(root, "muse-pings-world")

    if not a.check:
        print("主克隆:", ensure_clone(main_clone))
        git(main_clone, "pull", "--ff-only")
        print("board检出:", ensure_checkout(main_clone, board, "board"))
        print("world检出:", ensure_checkout(main_clone, world, "world"))
        print("board同步:", sync(board, "board"))
        print("world同步:", sync(world, "world"))
        print("\n环境变量（每条 v2 cli 命令带齐）：")
        for k, v in env_for(root).items():
            print(f"  {k}={v}")
        print("\ncron 薄壳（主 agent 用 cron 工具装入 team-next-%s，间隔15分钟，装后读回）：" % a.who)
        print(f"  把这个路径交给主 agent 看：{main_clone}/team-next-body.md")

    print("\n自检：")
    items = doctor(root, a.who)
    for name, ok, note in items:
        print(f"  {'PASS' if ok else 'FAIL'} {name} {note}")
    bad = [n for n, ok, _ in items if not ok]
    print("结论:", "全部通过" if not bad else f"未通过: {', '.join(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
