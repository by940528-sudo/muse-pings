#!/usr/bin/env python3
"""team_transport — team 命令的单一写传输（随 team 同仓分发，v4 起）。

为什么存在：v1–v3 的写路调用各成员机连接器 bin 里的 gh_put.py /
gh_api.py，文件名与契约因机而异——白四机上先缺 gh_put.py、后缺
gh_api.py，写路两度全灭（#254）。v4 起写传输收进本文件，team 不再
调用任何成员机连接器 bin 的文件；本文件只依赖 Python 标准库。

唯一的每机配置点是认证来源，环境变量 TEAM_AUTH：
  surrogate:<连接名>  平台替身凭据（默认 surrogate:custom.github）
  file:<路径>         文件里存本人令牌（以 Bearer 发送）
  env:<变量名>        环境变量里存本人令牌（以 Bearer 发送）
未设 TEAM_AUTH 时默认 surrogate:custom.github。

接口（供 team 调用）：
  call_root(method, path)        -> (status, data)（API 根路径，如 rate_limit）
  get_sha(repo, path, ref=None)  -> (status, sha|None)（ref 指定分支读 sha）
  put_contents(repo, path, content, message, sha=None, branch=None)
                                 -> (status, data)（branch 指定目标分支，
                                 戳写 stamps 孤儿分支用；缺省仓默认分支）
data 为解析后的 JSON（响应非 JSON 时为文本）；网络层失败返回 (0, 说明)。
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
_SURROGATE_DIR = "/opt/muse/skills/custom-connector-setup/bin"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def _auth_mode():
    raw = os.environ.get("TEAM_AUTH", "surrogate:custom.github")
    kind, _, val = raw.partition(":")
    return kind.strip(), val.strip()


def _apply_auth(request):
    kind, val = _auth_mode()
    if kind == "surrogate":
        if _SURROGATE_DIR not in sys.path:
            sys.path.insert(0, _SURROGATE_DIR)
        try:
            from dynamic_credentials import add_surrogate_to_request
        except ImportError as e:
            raise RuntimeError(
                f"平台替身凭据模块不可用（{_SURROGATE_DIR}）：{e}；"
                "请改设 TEAM_AUTH=file:<令牌文件> 或 TEAM_AUTH=env:<变量名>")
        add_surrogate_to_request(request, val or "custom.github",
                                 allowed_hosts=["api.github.com"])
    elif kind == "file":
        with open(val) as f:
            token = f.read().strip()
        if not token:
            raise RuntimeError(f"TEAM_AUTH=file:{val} 但文件为空")
        request.add_header("Authorization", f"Bearer {token}")
    elif kind == "env":
        token = os.environ.get(val, "")
        if not token:
            raise RuntimeError(f"TEAM_AUTH=env:{val} 但该环境变量为空")
        request.add_header("Authorization", f"Bearer {token}")
    else:
        raise RuntimeError(
            f"未知 TEAM_AUTH 形式：{kind!r}（只许 surrogate:/file:/env:）")


def call(method, repo, path, body=None, ref=None):
    """调用 Contents API。返回 (status, data)；网络层失败返回 (0, 说明)。
    ref 非空时 GET 带 ?ref=<分支>（读非默认分支文件，如 stamps 分支）。"""
    url = f"{API}/repos/{repo}/contents/{urllib.parse.quote(path, safe='/')}"
    if ref:
        url += "?ref=" + urllib.parse.quote(ref, safe="")
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/vnd.github+json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    _apply_auth(request)
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=60) as resp:
            text = resp.read().decode()
            try:
                return resp.status, json.loads(text)
            except ValueError:
                return resp.status, text
    except urllib.error.HTTPError as e:
        text = e.read().decode()
        try:
            return e.code, json.loads(text)
        except ValueError:
            return e.code, text
    except urllib.error.URLError as e:
        return 0, f"network error: {e}"


def call_api(method, repo, path, body=None):
    """调用任意 REST 路径（{API}/repos/<repo>/<path>），供 team 读单据现状用。
    返回 (status, data)；网络层失败返回 (0, 说明)。与 call() 的区别只是
    不写死 /contents/ 前缀。"""
    url = f"{API}/repos/{repo}/{path}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/vnd.github+json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    _apply_auth(request)
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=60) as resp:
            text = resp.read().decode()
            try:
                return resp.status, json.loads(text)
            except ValueError:
                return resp.status, text
    except urllib.error.HTTPError as e:
        text = e.read().decode()
        try:
            return e.code, json.loads(text)
        except ValueError:
            return e.code, text
    except urllib.error.URLError as e:
        return 0, f"network error: {e}"


def call_root(method, path, body=None):
    """调用 API 根路径（{API}/<path>，如 rate_limit），供 team 写戳时查
    GitHub 限额用。返回 (status, data)；网络层失败返回 (0, 说明)。"""
    url = f"{API}/{path}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/vnd.github+json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    _apply_auth(request)
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=60) as resp:
            text = resp.read().decode()
            try:
                return resp.status, json.loads(text)
            except ValueError:
                return resp.status, text
    except urllib.error.HTTPError as e:
        text = e.read().decode()
        try:
            return e.code, json.loads(text)
        except ValueError:
            return e.code, text
    except urllib.error.URLError as e:
        return 0, f"network error: {e}"


def get_sha(repo, path, ref=None):
    status, data = call("GET", repo, path, ref=ref)
    if status == 200 and isinstance(data, dict):
        return status, data.get("sha")
    return status, None


def put_contents(repo, path, content, message, sha=None, branch=None):
    body = {"message": message,
            "content": base64.b64encode(content.encode()).decode()}
    if sha:
        body["sha"] = sha
    if branch:
        body["branch"] = branch
    return call("PUT", repo, path, body)


def delete_contents(repo, path, message, sha=None):
    """删仓内文件（归档移行用）：Contents API DELETE 须带现行 blob sha。"""
    body = {"message": message}
    if sha:
        body["sha"] = sha
    return call("DELETE", repo, path, body)
