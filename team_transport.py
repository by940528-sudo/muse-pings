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
  call_api(method, repo, path)   -> (status, data)（仓内任意 REST 路径）
  call_graphql(query, variables) -> (status, data)（GraphQL 池，与 REST
                                    分开计额，by940528-sudo/muse-ops#452；
                                    计数单列 graphql_total，不进 REST
                                    分桶、不覆盖 REST used/remaining）
  get_sha(repo, path, ref=None)  -> (status, sha|None)（ref 指定分支读 sha）
  put_contents(repo, path, content, message, sha=None, branch=None)
                                 -> (status, data)（branch 指定目标分支，
                                 戳写 stamps 孤儿分支用；缺省仓默认分支）
data 为解析后的 JSON（响应非 JSON 时为文本）；网络层失败返回 (0, 说明)。

REST 打点（by940528-sudo/muse-ops#437 行 A）：_request 是全队
REST 唯一收口（team/clerk/worldbuild/ghread 都经此），在此按
「方法＋路由模板（ID 归一）＋仓＋凭据身份」分桶计数，记响应头
x-ratelimit-used/remaining/reset 最新值。计数纯本地（进程内＋
克隆旁未跟踪文件 .rest-counts.json 按限额窗滚动），打点本身
零新增 REST，计数失败绝不影响请求本身。消费者：戳增量
（team 写戳捎带）→ 采集器 team-quota-sync（行 B）累进时序账
并算残差（EXP-0004：留痕必须有消费者，本计数消费者即行 B）。
"""
import base64
import http.client
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
_SURROGATE_DIR = "/opt/muse/skills/custom-connector-setup/bin"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


_AUTH_LOCAL = threading.local()


def set_thread_auth(raw):
    """线程级 TEAM_AUTH 覆盖（ops#563 文员按仓并行快照）：env 是
    进程全局、并行切换会串凭据；覆盖只作用当前线程，传 None 清除。
    返回旧值供恢复。"""
    old = getattr(_AUTH_LOCAL, "raw", None)
    _AUTH_LOCAL.raw = raw
    return old


def _auth_mode():
    raw = getattr(_AUTH_LOCAL, "raw", None) or os.environ.get(
        "TEAM_AUTH", "surrogate:custom.github")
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


# ---------- REST 打点（ops#437 行 A） ----------

_COUNT_LOCK = threading.Lock()
_PROC = {"buckets": {}, "last_used": None, "last_remaining": None,
         "last_reset": None, "graphql_total": 0, "first_at": None,
         "last_at": None, "last_signal": None}


def _auth_label():
    """凭据身份标签：成员令牌与 Actions 的 github.token 不在同一
    限额池，文员两把凭据必须分开计数，否则残差对账失真。"""
    kind, val = _auth_mode()
    if kind == "surrogate":
        return "member"
    if kind == "env" and val == "CLERK_GH_TOKEN":
        return "clerk-pat"
    if kind == "env" and val == "GH_BOARD_TOKEN":
        return "actions-token"
    return "member"


_SHA_SEG = re.compile(r"^[0-9a-f]{7,40}$")


def route_bucket(method, url, auth_label=None):
    """(method, url) -> 分桶键「<auth>|<METHOD> <模板>@<仓>」。
    模板 ID 归一：数字段->{n}、sha 段->{sha}、contents/ 后路径
    折叠 {path}、branches/ 后折叠 {branch}、git/refs/ 与
    git/ref/ 后折叠 {ref}；非仓路径（rate_limit、search/code）
    仓记 -。auth_label 缺省按 TEAM_AUTH 环境推断（现行行为）；
    连接器路径由调用点明示 member，不靠环境猜（ops#486）。"""
    path = urllib.parse.urlparse(url).path.strip("/")
    segs = [urllib.parse.unquote(s) for s in path.split("/") if s]
    repo = "-"
    if len(segs) >= 3 and segs[0] == "repos":
        repo = segs[2]
        segs = segs[3:]
    out, i = [], 0
    while i < len(segs):
        s = segs[i]
        if s == "contents" and i + 1 < len(segs):
            out += ["contents", "{path}"]
            break
        if s == "branches" and i + 1 < len(segs):
            out += ["branches", "{branch}"]
            break
        if s == "refs" and i + 1 < len(segs) and out[-1:] == ["git"]:
            out += ["refs", "{ref}"]
            break
        if s == "ref" and i + 1 < len(segs) and out[-1:] == ["git"]:
            # GET git/ref/heads/<分支>（单数，批量提交读 ref 用，
            # by940528-sudo/muse-ops#487）：与 git/refs/ 同口径折叠，
            # 防分支名逐段进桶。
            out += ["ref", "{ref}"]
            break
        if s.isdigit():
            out.append("{n}")
        elif _SHA_SEG.match(s):
            out.append("{sha}")
        else:
            out.append(s)
        i += 1
    template = "/".join(out) or "(root)"
    return f"{auth_label or _auth_label()}|{method.upper()} {template}@{repo}"


def _count_file():
    return (os.environ.get("TEAM_REST_COUNT_FILE")
            or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            ".rest-counts.json"))


def _load_count_file():
    try:
        with open(_count_file(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            for k, v in (("reset", None), ("buckets", {}),
                         ("reported", {}), ("pending", {}),
                         ("last_used", None), ("last_remaining", None)):
                d.setdefault(k, v)
            return d
    except (OSError, ValueError):
        pass
    return {"reset": None, "buckets": {}, "reported": {},
            "pending": {}, "last_used": None, "last_remaining": None}


class _CountFileLock:
    """计数文件跨进程锁（同机多 team 进程并发读改写防丢增量）；
    fcntl 不可用时退化为无锁（计数尽力而为，不拖垮请求）。"""

    def __enter__(self):
        self._f = None
        try:
            import fcntl
            self._f = open(_count_file() + ".lock", "a+")
            fcntl.flock(self._f, fcntl.LOCK_EX)
        except Exception:
            if self._f is not None:
                self._f.close()
            self._f = None
        return self

    def __exit__(self, *a):
        if self._f is not None:
            self._f.close()
        return False


def _save_count_file(d):
    path = _count_file()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def _header_int(headers, name):
    try:
        v = headers.get(name) if headers is not None else None
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def response_message(data):
    """响应体 -> message 文本（dict 的 message 字段或原文截断）；
    只作限流信号事实捕获，判读归 teamlib.rate_limit_verdict。"""
    if isinstance(data, (bytes, bytearray)):
        data = bytes(data).decode("utf-8", "replace")
    if isinstance(data, str):
        try:
            parsed = json.loads(data)
        except ValueError:
            return data[:200]
        data = parsed
    if isinstance(data, dict):
        return str(data.get("message") or "")[:200]
    return ""


def last_rate_signal():
    """本进程最近一次限流相关响应事实（403/429 或 remaining=0）
    {status, retry_after_sec, remaining, reset_at, message, at}
    或 None。只捕获事实不判读：core/二级分类唯一判据在
    teamlib.rate_limit_verdict（by940528-sudo/muse-ops#596）。"""
    sig = _PROC.get("last_signal")
    return dict(sig) if isinstance(sig, dict) else None


def record_response(method, url, headers, auth_label=None,
                    status=None, message=""):
    """记一次已收到响应的 REST 调用（成功与 HTTP 错误都记，网络层
    失败未达 GitHub 不记）。纯本地计数＋文件落盘，零 REST；
    任何计数异常都吞掉，绝不影响请求结果。GraphQL 与 REST
    分池计额（by940528-sudo/muse-ops#452）：/graphql 只记 graphql_total，不进
    REST 分桶、不覆盖 REST 的 used/remaining/reset 最新值，
    免残差对账把 GraphQL 池读数误记进 REST 池。auth_label 见
    route_bucket（连接器明示 member，ops#486）。
    status/message（by940528-sudo/muse-ops#596）：限流信号事实
    捕获——403/429 或 x-ratelimit-remaining=0 时记 last_signal
    （含 retry-after），供 teamlib.rate_limit_verdict 区分 core
    耗尽与二级限流；此处不判读、不落盘。"""
    try:
        _rem = _header_int(headers, "x-ratelimit-remaining")
        if status in (403, 429) or _rem == 0:
            _PROC["last_signal"] = {
                "status": status,
                "retry_after_sec": _header_int(headers, "retry-after"),
                "remaining": _rem,
                "reset_at": _header_int(headers, "x-ratelimit-reset"),
                "message": str(message or "")[:200],
                "at": int(time.time())}
    except Exception:
        pass
    try:
        if urllib.parse.urlparse(url).path.rstrip("/") == "/graphql":
            with _COUNT_LOCK:
                _PROC["graphql_total"] = _PROC.get("graphql_total", 0) + 1
            return
        bucket = route_bucket(method, url, auth_label=auth_label)
        used = _header_int(headers, "x-ratelimit-used")
        rem = _header_int(headers, "x-ratelimit-remaining")
        reset = _header_int(headers, "x-ratelimit-reset")
        with _COUNT_LOCK, _CountFileLock():
            _PROC["buckets"][bucket] = _PROC["buckets"].get(bucket, 0) + 1
            _now = time.time()
            if _PROC.get("first_at") is None:
                _PROC["first_at"] = _now
            _PROC["last_at"] = _now
            if used is not None:
                _PROC["last_used"] = used
            if rem is not None:
                _PROC["last_remaining"] = rem
                _PROC["last_remaining_at"] = time.time()
            if reset is not None:
                _PROC["last_reset"] = reset
            d = _load_count_file()
            # 按限额窗滚动：窗已过且见到新 reset 时，未上报增量先
            # 折进 pending 携带，累计清零，不丢窗尾计数。
            if (reset is not None and d.get("reset") is not None
                    and reset != d["reset"] and time.time() >= d["reset"]):
                for k, v in (d.get("buckets") or {}).items():
                    left = v - (d.get("reported") or {}).get(k, 0)
                    if left > 0:
                        d["pending"][k] = d["pending"].get(k, 0) + left
                d["buckets"], d["reported"] = {}, {}
            if reset is not None:
                d["reset"] = reset
            d["buckets"][bucket] = d["buckets"].get(bucket, 0) + 1
            if used is not None:
                d["last_used"] = used
            if rem is not None:
                d["last_remaining"] = rem
            _save_count_file(d)
    except Exception:
        pass


def last_response_remaining(max_age_sec=120):
    """本进程最近一次 REST 响应头 x-ratelimit-remaining（无/过期
    则 None）。与 snapshot_counts 不同：不读计数文件——文件里的
    last_remaining 可能是数小时前别的进程留下的，拿它冒充新鲜
    quota_rem 会冻结数字（板行 3270 审计时单测抓到）；本进程值
    也只认 max_age_sec 内（next 路径 BRIEF 响应在数秒前）。"""
    rem = _PROC.get("last_remaining")
    at = _PROC.get("last_remaining_at")
    if rem is None or at is None or time.time() - at > max_age_sec:
        return None
    return rem


def snapshot_counts():
    """本进程累计计数（文员/worldbuild 随既有提交捎带用）：
    {buckets, total, last_used, last_remaining, last_reset,
    graphql_total, interval_start, interval_end}。total 只算
    REST 分桶，GraphQL 单列；interval_start/end 为本进程首/末
    记时刻（未记过为 None），buckets 为进程累计——对账侧同一
    进程 successive 快照须只取末份或先差分（reconcile 契约）。"""
    with _COUNT_LOCK:
        buckets = dict(sorted(_PROC["buckets"].items()))
        return {"buckets": buckets, "total": sum(buckets.values()),
                "last_used": _PROC["last_used"],
                "last_remaining": _PROC["last_remaining"],
                "last_reset": _PROC["last_reset"],
                "graphql_total": _PROC.get("graphql_total", 0),
                # 增量所属区间（ops#488 板行 3679）：采集侧按区间
                # 分摊归窗，不按落戳/快照时刻整段归窗。
                "interval_start": _PROC.get("first_at"),
                "interval_end": _PROC.get("last_at")}


def peek_stamp_delta():
    """自上次落戳以来的增量（不销账）：({桶: 增量}, last_used,
    last_remaining, 销账快照)。写戳成功后 commit_stamp_delta(快照)
    才销账，写戳自身的 GET/PUT 留到下一戳增量。"""
    with _COUNT_LOCK, _CountFileLock():
        d = _load_count_file()
        delta = dict(d.get("pending") or {})
        for k, v in (d.get("buckets") or {}).items():
            left = v - (d.get("reported") or {}).get(k, 0)
            if left > 0:
                delta[k] = delta.get(k, 0) + left
        snap = {"buckets": dict(d.get("buckets") or {}),
                "pending": dict(d.get("pending") or {})}
        return (dict(sorted(delta.items())), d.get("last_used"),
                d.get("last_remaining"), snap)


def commit_stamp_delta(snap):
    """落戳成功后销账：reported 推进到 peek 时的累计，pending 清空；
    peek 之后新到的调用（写戳自身等）不销，留下一戳。"""
    try:
        with _COUNT_LOCK, _CountFileLock():
            d = _load_count_file()
            # 窗滚动已清累计时旧快照作废：pending 已携带未报增量，
            # 只清与快照一致的 pending，避免误销新窗计数。
            if d.get("pending") == (snap or {}).get("pending"):
                d["pending"] = {}
            for k, v in ((snap or {}).get("buckets") or {}).items():
                if v <= (d.get("buckets") or {}).get(k, 0):
                    d["reported"][k] = max(
                        (d.get("reported") or {}).get(k, 0), v)
            _save_count_file(d)
    except Exception:
        pass


def _reset_counts_for_test():
    with _COUNT_LOCK:
        _PROC.update({"buckets": {}, "last_used": None,
                      "last_remaining": None, "last_remaining_at": None,
                      "last_reset": None,
                      "graphql_total": 0, "first_at": None,
                      "last_at": None, "last_signal": None})


def _is_retryable_read(method, url, body):
    """只重试无副作用读：GET/HEAD，或 GraphQL query（mutation 不重试，
    防重复写）。by940528-sudo/muse-ops#563：大 GraphQL 响应中途截断
    （IncompleteRead）曾整轮回退 REST 全量，读重试是第一道吸收。"""
    if method.upper() in ("GET", "HEAD"):
        return True
    if urllib.parse.urlparse(url).path.rstrip("/") == "/graphql" \
            and isinstance(body, dict):
        q = (body.get("query") or "").lstrip()
        return q.startswith("query") or q.startswith("{")
    return False


def _request(method, url, body=None, timeout=60):
    """唯一请求实现：call/call_api/call_root 只差 URL 拼法（ops#93
    三份合一），请求/异常处理只此一份。网络层失败返回 (0, 说明)，
    HTTP 错误返回 (状态码, 解析后响应)，不吞错。瞬时网络失败
    （含响应中途截断 IncompleteRead/连接重置，ops#563）对无副作用
    读重试至多 2 次；写不重试（结果未知时由调用方读回判读）。
    旧版只 catch URLError，IncompleteRead 直接穿透到调用方——
    文员快照因此整轮回退 REST 全量、事件轮直接失败。"""
    data = json.dumps(body).encode() if body is not None else None
    attempts = 3 if _is_retryable_read(method, url, body) else 1
    last = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Accept", "application/vnd.github+json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        _apply_auth(request)
        try:
            with urllib.request.build_opener(_NoRedirect()).open(
                    request, timeout=timeout) as resp:
                text = resp.read().decode()
                try:
                    data = json.loads(text)
                except ValueError:
                    data = text
                record_response(method, url,
                                getattr(resp, "headers", None),
                                status=resp.status,
                                message=response_message(data))
                return resp.status, data
        except urllib.error.HTTPError as e:
            try:
                text = e.read().decode()
            except (http.client.HTTPException, OSError) as read_err:
                last = f"network error: {type(read_err).__name__}: {read_err}"
                if attempt + 1 < attempts:
                    time.sleep(0.3 * (attempt + 1))
                    continue
                return 0, last
            try:
                data = json.loads(text)
            except ValueError:
                data = text
            record_response(method, url, getattr(e, "headers", None),
                            status=e.code,
                            message=response_message(data))
            return e.code, data
        except (urllib.error.URLError, http.client.HTTPException,
                ConnectionError, TimeoutError, OSError) as e:
            last = f"network error: {type(e).__name__}: {e}"
            if attempt + 1 < attempts:
                time.sleep(0.3 * (attempt + 1))
                continue
            return 0, last
    return 0, last or "network error: unknown"


def call(method, repo, path, body=None, ref=None, timeout=60):
    """调用 Contents API。返回 (status, data)；网络层失败返回 (0, 说明)。
    ref 非空时 GET 带 ?ref=<分支>（读非默认分支文件，如 stamps 分支）。"""
    url = f"{API}/repos/{repo}/contents/{urllib.parse.quote(path, safe='/')}"
    if ref:
        url += "?ref=" + urllib.parse.quote(ref, safe="")
    return _request(method, url, body, timeout=timeout)


def call_api(method, repo, path, body=None, timeout=60):
    """调用任意 REST 路径（{API}/repos/<repo>/<path>），供 team 读单据现状用。
    timeout 为单请求超时秒（缺省 60 与历史一致；有总预算的查询面
    传 min(单请求上限, 剩余预算)，by940528-sudo/muse-ops#379 板行 3832）。"""
    return _request(method, f"{API}/repos/{repo}/{path}", body,
                    timeout=timeout)


def call_root(method, path, body=None, timeout=60):
    """调用 API 根路径（{API}/<path>，如 rate_limit），供 team 写戳时查
    GitHub 限额用。"""
    return _request(method, f"{API}/{path}", body, timeout=timeout)


def call_graphql(query, variables=None, timeout=60):
    """调用 GraphQL（POST {API}/graphql）。返回 (status, data)，
    data 为解析后 JSON（含 data/errors）；网络层失败返回
    (0, 说明)。GraphQL 池与 REST 分开计额（by940528-sudo/muse-ops#452 挪池），
    计数见 record_response 的 graphql_total 单列。"""
    body = {"query": query}
    if variables:
        body["variables"] = variables
    return _request("POST", f"{API}/graphql", body, timeout=timeout)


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


def batch_commit(repo, branch, entries, message, expect_shas=None):
    """Git Data 一次 tree/commit 落多文件（板行 3268，clerk 归档
    批处理）：entries 为 [(path, content)]，content 为 None 表示
    删除该路径。固定 5 次 REST/批（读 ref、读 commit、建 tree、
    建 commit、更新 ref），与文件数无关；旧逐文件 Contents 路径
    为 2 次 REST＋2 个提交/行。ref 更新撞并发（409/422）时重读
    分支头、基于新头重建 tree/commit 只重试一次（force=False，
    不覆盖并发提交）；其余步骤失败立即返回、不盲重试。返回
    (status, data)，status 取末次调用状态码。

    expect_shas（板行 3354）：{path: snapshot blob sha}，每轮尝试
    先读基树递归核对这些路径的现行 blob sha 与快照一致，任一不
    符（快照后被并发改过／已不在／基树 truncated 读不到）回 409
    且零写入，由调用方重读合并后重试——否则基于新头重建 tree 会
    以 stale 内容整批覆盖＋删除、吞并发更新。带 expect_shas 时
    每轮尝试多 1 次 REST（读基树），仍与文件数无关。核对与落盘
    的原子性靠 ref 更新：核对后分支头再动，PATCH（force=False）
    必撞 409/422 进重试轮重新核对，不会带着旧核对落盘。"""
    tree_entries = []
    for path, content in entries:
        if content is None:
            tree_entries.append({"path": path, "mode": "100644",
                                 "type": "blob", "sha": None})
        else:
            tree_entries.append({"path": path, "mode": "100644",
                                 "type": "blob", "content": content})
    status, data = 0, None
    for attempt in range(2):
        status, data = call_api("GET", repo, f"git/ref/heads/{branch}")
        head = ((data or {}).get("object") or {}).get("sha") \
            if isinstance(data, dict) else None
        if status != 200 or not head:
            return status, data
        status, data = call_api("GET", repo, f"git/commits/{head}")
        base_tree = ((data or {}).get("tree") or {}).get("sha") \
            if isinstance(data, dict) else None
        if status != 200 or not base_tree:
            return status, data
        if expect_shas:
            status, data = call_api(
                "GET", repo, f"git/trees/{base_tree}?recursive=1")
            if status != 200 or not isinstance(data, dict):
                return status, data
            current = {x["path"]: x.get("sha")
                       for x in data.get("tree", [])
                       if x.get("type") == "blob" and x.get("path")}
            mismatched = sorted(
                path for path, sha in expect_shas.items()
                if current.get(path) != sha)
            if mismatched:
                return 409, {"expect_shas_mismatch": mismatched}
        status, data = call_api("POST", repo, "git/trees",
                                {"base_tree": base_tree,
                                 "tree": tree_entries})
        tree_sha = (data or {}).get("sha") if isinstance(data, dict) else None
        if status not in (200, 201) or not tree_sha:
            return status, data
        status, data = call_api("POST", repo, "git/commits",
                                {"message": message, "tree": tree_sha,
                                 "parents": [head]})
        commit_sha = (data or {}).get("sha") \
            if isinstance(data, dict) else None
        if status not in (200, 201) or not commit_sha:
            return status, data
        status, data = call_api("PATCH", repo, f"git/refs/heads/{branch}",
                                {"sha": commit_sha, "force": False})
        if status in (200, 201):
            return status, data
        if status not in (409, 422) or attempt == 1:
            return status, data
        # ref 撞并发：循环重读分支头后重建，只重试一次。
    return status, data
