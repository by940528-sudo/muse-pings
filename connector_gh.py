#!/usr/bin/env python3
"""connector_gh — custom.github 连接器共享 helper（随 muse-pings 克隆下发）。

为什么存在：各成员机连接器 helper（~/workspace/custom-connectors/
custom.github/bin/gh.py）是各机本地文件、形态不一，调用绕过
team_transport 账本即 REST 打点残差来源（by940528-sudo/muse-ops#479
裁定、子单 by940528-sudo/muse-ops#486）。本文件是共享实现：每次收到
GitHub 响应（含 HTTP 错误、含 Git Data 接口）经
team_transport.record_response 入同一账本（克隆旁 .rest-counts.json，
戳 rest_delta 捎带），打点零新增 REST；GraphQL 单列不进 REST 桶
（record_response 内分池）；网络层失败未达 GitHub 不记。凭据身份由
调用点明示 auth_label="member"（连接器拿的是成员令牌），不靠
TEAM_AUTH 环境变量猜——进程环境里 TEAM_AUTH 可能是文员凭据。

安装：team next/doctor 自动维持在位（by940528-sudo/muse-ops#510，
未装/指向落后自动换 shim、已装零动作、失败落本人 check 行），成员
无需人工装机；手动兜底 python3 <克隆>/connector_gh.py --install。
把本机 gh.py 换成薄 shim（旧文件备份不覆写、重跑幂等），shim 转调
克隆内本文件，账本即该克隆旁 .rest-counts.json，与同克隆 team next
写戳捎带同一账。

CLI 形态（同一 argv 只认一种契约，冲突形态显式 opt-in）：
  gh.py api-get /path            信封 {"status":…,"body":…}
                                （api-post/api-put/api-patch/api-delete
                                同理，第三参为 JSON body 或 - 读 stdin）
  gh.py get /path               裸 JSON 出 stdout，stderr「HTTP <码>」
                                （post/put/patch/delete 同理）
  gh.py [--raw] GET /path [body] 裸大写同上：JSON（--raw 原文）出
                                stdout 可直接解析，stderr「HTTP <码>」，
                                2xx 退出码 0、其余 1
  gh.py GET /path --include-status
                                大写 flag 形态（bai10 现行契约）：
                                信封 {"status":…,"headers":…,
                                "body":…} 出 stdout
  gh.py POST /path --data '<json>' | --data-file <file|->
                                大写 flag 传 body（--data-file -
                                读 stdin）；--accept <mime> 定 Accept
                                （配 --raw 取原文，--raw 方法前后
                                两位置都认）。body 以 -- 开头
                                时用 -- 分隔逃逸：GET /path -- <body>。
                                未知 --* flag 一律 exit 2 拒收
                                不发请求，绝不当 body 发送
  gh.py --status-first [--raw] GET /path [body]
                                opt-in 首行状态码、其后 JSON/原文
                                （bai11 本机旧 helper/CONNECTOR.md
                                契约的存量调用点迁移用；与裸大写
                                契约冲突，故不作裸形态缺省；
                                --status-first 配小写/信封、flag
                                置于 body 位、多余参数均 exit 2
                                拒收不发请求。--raw 配小写/信封
                                为 Accept raw＋原文/信封包裹。
                                空 body：裸形态 stdout 空、状态码
                                出 stderr；opt-in 出状态码＋null）
可 import：request(method, path, body=None, raw=False, accept=None)
  -> (status, headers dict, payload bytes)；网络层失败抛 URLError
  （与旧 helper 同契约，调用方自行处置；未达 GitHub 不打点）。
凭据只走 custom.github surrogate，令牌不进文件/日志。
"""
import json
import os
import shutil
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import team_transport  # noqa: E402

API = "https://api.github.com"
SURROGATE_NAME = "custom.github"
_SURROGATE_DIR = "/opt/muse/skills/custom-connector-setup/bin"
SHIM_MARKER = "connector-gh-shim v1"
DEFAULT_GH_PATH = os.path.expanduser(
    "~/workspace/custom-connectors/custom.github/bin/gh.py")
_METHODS = ("get", "post", "put", "patch", "delete")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # 3xx 以 HTTPError 呈现（与旧 helper 同），不自动跟随


def _apply_auth(request):
    if _SURROGATE_DIR not in sys.path:
        sys.path.insert(0, _SURROGATE_DIR)
    from dynamic_credentials import add_surrogate_to_request
    add_surrogate_to_request(request, SURROGATE_NAME,
                             allowed_hosts=["api.github.com"])


def _read_body(resp):
    try:
        if _SURROGATE_DIR not in sys.path:
            sys.path.insert(0, _SURROGATE_DIR)
        from dynamic_credentials import read_response_body
        return read_response_body(resp)
    except Exception:
        return resp.read()


def _opener():
    return urllib.request.build_opener(_NoRedirect())


def _ledger_path():
    """账本落点：与 team next 写戳捎带同一 .rest-counts.json。
    TEAM_REST_COUNT_FILE 明示优先；其次 TEAM_CLONE 克隆旁；再次
    本机固定克隆 ~/workspace/muse-pings 旁（手册建议路径，装 shim
    的克隆与跑 team 的克隆不一致时计数也不落错账）；都没有才落
    本文件旁。"""
    if os.environ.get("TEAM_REST_COUNT_FILE"):
        return os.environ["TEAM_REST_COUNT_FILE"]
    clone = os.environ.get("TEAM_CLONE")
    if clone:
        return os.path.join(clone, ".rest-counts.json")
    main_clone = os.path.expanduser("~/workspace/muse-pings")
    if os.path.isdir(main_clone):
        return os.path.join(main_clone, ".rest-counts.json")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        ".rest-counts.json")


def request(method, path, body=None, raw=False, accept=None):
    """一次连接器 REST 调用：收到响应即打点（auth_label 明示 member），
    返回 (status, headers, payload bytes)。HTTP 错误不抛、照常返回
    并打点；网络层失败抛 URLError 且不打点（未达 GitHub）。"""
    method = method.upper()
    url = path if path.startswith("http") else API + (
        path if path.startswith("/") else "/" + path)
    data = None
    headers = {
        "Accept": accept or ("application/vnd.github.raw+json" if raw
                             else "application/vnd.github+json"),
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "connector-gh",
    }
    if body is not None:
        data = body if isinstance(body, bytes) else (
            body.encode() if isinstance(body, str)
            else json.dumps(body).encode())
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers)
    os.environ.setdefault("TEAM_REST_COUNT_FILE", _ledger_path())
    _apply_auth(req)
    try:
        with _opener().open(req, timeout=60) as resp:
            team_transport.record_response(
                method, url, getattr(resp, "headers", None),
                auth_label="member")
            return resp.status, dict(resp.headers or {}), _read_body(resp)
    except urllib.error.HTTPError as e:
        team_transport.record_response(
            method, url, getattr(e, "headers", None), auth_label="member")
        return e.code, dict(e.headers or {}), _read_body(e)


# ---------- --install：本机 gh.py 换薄 shim ----------

def _shim_text(source=None):
    source = source or os.path.abspath(__file__)
    return f'''#!/usr/bin/env python3
# {SHIM_MARKER}：转调克隆内共享实现 connector_gh.py（REST 打点入
# team_transport 同一账本，by940528-sudo/muse-ops#486）。
# 勿手改本文件；重装：python3 {source} --install
import importlib.util
import sys

_spec = importlib.util.spec_from_file_location(
    "connector_gh", {source!r})
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
request = _mod.request
main = _mod.main

if __name__ == "__main__":
    raise SystemExit(main())
'''


def install(target=None, source=None):
    """把 target（默认本机连接器 gh.py）换成 shim。旧文件备份为
    <target>.pre-connector-gh（已存在则加序号，绝不覆写）；已是
    指向本实现的 shim 时幂等无操作。返回 (动作, 说明)。"""
    target = target or DEFAULT_GH_PATH
    source = source or os.path.abspath(__file__)
    shim = _shim_text(source)
    old = None
    if os.path.isfile(target):
        with open(target, encoding="utf-8", errors="replace") as f:
            old = f.read()
    if old == shim:
        return "already", f"{target} 已是 connector_gh shim，无操作"
    backup = None
    if old is not None:
        backup = target + ".pre-connector-gh"
        n = 1
        while os.path.exists(backup):
            n += 1
            backup = f"{target}.pre-connector-gh.{n}"
        shutil.copy2(target, backup)
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    tmp = target + ".tmp-connector-gh"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(shim)
    os.chmod(tmp, 0o755)
    os.replace(tmp, target)
    return "installed", (f"{target} 已换 connector_gh shim"
                         + (f"，旧文件备份 {backup}" if backup else ""))


# ---------- CLI 形态 ----------

def _parse_body_arg(args):
    if not args:
        return None
    return sys.stdin.read() if args[0] == "-" else args[0]


def _payload_json(payload):
    text = payload.decode("utf-8", errors="replace")
    if not text.strip():
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--install":
        _action, detail = install(args[1] if len(args) > 1 else None)
        print(detail)
        return 0
    raw = False
    status_first = False
    while args and args[0] in ("--raw", "--status-first"):
        if args[0] == "--raw":
            raw = True
        else:
            status_first = True
        args = args[1:]
    if len(args) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, path, rest = args[0], args[1], args[2:]
    is_upper = cmd.upper() in [m.upper() for m in _METHODS] and cmd.isupper()
    if status_first and not is_upper:
        # opt-in 只定义在大写形态上；小写/信封吞掉 flag 会静默错契约
        print("--status-first only applies to uppercase method",
              file=sys.stderr)
        return 2
    # 大写 flag 形态（bai10 现行契约）：--data/--data-file/
    # --include-status/--accept 只定义在大写形态上；未知 --* flag
    # 一律拒收不发请求，绝不当 body 发送（body 以 -- 开头用 -- 逃逸）
    include_status = False
    accept = None
    body = None
    body_set = False
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--":
            if body_set or i + 1 >= len(rest) or i + 2 != len(rest):
                print("unexpected argument: --", file=sys.stderr)
                return 2
            body, body_set = rest[i + 1], True
            i += 2
        elif arg in ("--data", "--data-file", "--accept"):
            if not is_upper or i + 1 >= len(rest):
                print(f"unexpected argument: {arg}", file=sys.stderr)
                return 2
            value = rest[i + 1]
            if arg == "--accept":
                accept = value
            else:
                if body_set:
                    print(f"unexpected argument: {arg}",
                          file=sys.stderr)
                    return 2
                if arg == "--data":
                    body = value
                elif value == "-":
                    body = sys.stdin.read()
                else:
                    try:
                        with open(value, encoding="utf-8") as f:
                            body = f.read()
                    except OSError as e:
                        print(f"--data-file: {e}", file=sys.stderr)
                        return 2
                body_set = True
            i += 2
        elif arg == "--include-status":
            if not is_upper:
                print("unexpected argument: --include-status",
                      file=sys.stderr)
                return 2
            include_status = True
            i += 1
        elif arg == "--raw":
            # 大写形态 --raw 方法前后两位置都认（bai10 现行文档
            # 形态 GET /path --accept <mime> --raw）；小写/信封拒收
            if not is_upper:
                print("unexpected argument: --raw", file=sys.stderr)
                return 2
            raw = True
            i += 1
        elif arg.startswith("--"):
            print(f"unexpected argument: {arg}", file=sys.stderr)
            return 2
        else:
            if body_set:
                print(f"unexpected argument: {arg}", file=sys.stderr)
                return 2
            body = sys.stdin.read() if arg == "-" else arg
            body_set = True
            i += 1
    if cmd.startswith("api-") and cmd[4:] in _METHODS:
        status, _h, payload = request(cmd[4:].upper(), path, body, raw=raw)
        print(json.dumps({"status": status,
                          "body": _payload_json(payload)},
                         ensure_ascii=False))
    elif cmd in _METHODS:
        status, _h, payload = request(cmd.upper(), path, body, raw=raw)
        text = payload.decode("utf-8", errors="replace")
        if text.strip():
            try:
                print(json.dumps(json.loads(text), ensure_ascii=False))
            except ValueError:
                sys.stdout.write(text if text.endswith("\n")
                                 else text + "\n")
        print(f"HTTP {status}", file=sys.stderr)
    elif is_upper:
        status, hdrs, payload = request(cmd, path, body, raw=raw,
                                        accept=accept)
        text = payload.decode("utf-8", errors="replace")
        if include_status:
            print(json.dumps(
                {"status": status, "headers": hdrs,
                 "body": text if raw else _payload_json(payload)},
                ensure_ascii=False))
            return 0 if 200 <= status < 300 else 1
        if status_first:
            print(status)
        if raw:
            sys.stdout.write(text)
            if status_first and text and not text.endswith("\n"):
                print()
        elif text.strip():
            try:
                print(json.dumps(json.loads(text),
                                 ensure_ascii=False, indent=2))
            except ValueError:
                sys.stdout.write(text if text.endswith("\n")
                                 else text + "\n")
        elif status_first:
            print(json.dumps(None, ensure_ascii=False, indent=2))
        if not status_first:
            print(f"HTTP {status}", file=sys.stderr)
    else:
        print(f"unknown command: {cmd}", file=sys.stderr)
        return 2
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
