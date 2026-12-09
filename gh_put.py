#!/usr/bin/env python3
"""gh_put.py — team 脚本的写通道适配器（bai4 本机，2026-12-09）。

接口（team 的 api_write 约定）：argv = <内容文件> <仓内路径> <提交信息>，
环境变量 GH_REPO=<owner/repo>；成功时 stdout 含 "status: 20"、exit 0。
实现：转调本机连接器 github_api.py（凭据由它内部走安全通道，本脚本不接触令牌）：
先 GET 现行 sha（404 则无 sha 新建），再 PUT（body 走 --body-file 文件，不上 argv）。
"""
import base64
import json
import os
import subprocess
import sys

BIN = os.path.dirname(os.path.abspath(__file__))
API = os.path.join(BIN, "github_api.py")


def api(method, path, body_file=None):
    cmd = [sys.executable, API, method, path]
    if body_file:
        cmd += ["--body-file", body_file]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    out = r.stdout or ""
    status = None
    body = out
    if out.startswith("HTTP "):
        head, _, body = out.partition("\n")
        try:
            status = int(head.split()[1])
        except (IndexError, ValueError):
            status = None
    return status, body


def main():
    if len(sys.argv) != 4:
        print("usage: gh_put.py <content-file> <repo-path> <message>", file=sys.stderr)
        return 2
    content_file, path, message = sys.argv[1], sys.argv[2], sys.argv[3]
    repo = os.environ.get("GH_REPO")
    if not repo:
        print("error: GH_REPO not set", file=sys.stderr)
        return 2
    with open(content_file, "rb") as f:
        content_b64 = base64.b64encode(f.read()).decode()
    status, body = api("GET", f"/repos/{repo}/contents/{path}")
    payload = {"message": message, "content": content_b64}
    if status == 200:
        try:
            payload["sha"] = json.loads(body)["sha"]
        except (ValueError, KeyError):
            print("error: cannot parse current sha", file=sys.stderr)
            return 1
    elif status not in (404,):
        print(f"error: GET contents status {status}", file=sys.stderr)
        return 1
    tmp = f"/tmp/gh-put-{os.getpid()}.json"
    with open(tmp, "w") as f:
        json.dump(payload, f)
    try:
        status, body = api("PUT", f"/repos/{repo}/contents/{path}", tmp)
    finally:
        os.unlink(tmp)
    if status in (200, 201):
        print(f"status: {status}")
        return 0
    print(f"error: PUT status {status}: {body[:200]}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
