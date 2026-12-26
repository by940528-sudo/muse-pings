#!/usr/bin/env python3
"""gh.transport — GitHub 唯一传输实现（by940528-sudo/muse-ops#649）。

鉴权、打点账本、重定向/重试、ETag 条件请求只此一处；上层只调
gh 包登记接口，不自拼 urllib/凭据/账本。认证来源 TEAM_AUTH：
surrogate:<连接名>（缺省 surrogate:custom.github）/ file:<路径> /
env:<变量名>，后两形态以 Bearer 发送。

接口：request_raw(method, path, ...) -> (status, headers, bytes)；
download(url) -> bytes（签名地址、无凭据不入账）；
call_api -> (status, data)；ledger_file/ensure_ledger_file；
probe_counter_b_reading 第二计数器读数；record_response 入账。
HTTP 错误照常返回并入账，网络层失败抛异常（_request 形态回
(0, 说明)）且不入账；无副作用读瞬时失败重试至多 2 次，写不重试。
GET 带 ETag 缓存：同进程重复读发 If-None-Match，304 回缓存体
不重拉全量；写请求清 ETag 缓存防读到写前状态。
归因打点按（凭据标签、类别枚举、core reset 段）聚合，账本带版本；
账本落点自动派生（明示文件/TEAM_CLONE/本代码克隆根），损坏或
旧版账本隔离留存并告警后重建，未知凭据落 quarantine 不默认
member，计数失败 stderr 告警不拦已完成请求。
"""
import base64
import hashlib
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
import uuid

import flags  # 开关统一登记入口（ops#645）

API = "https://api.github.com"
_SURROGATE_DIR = "/opt/muse/skills/custom-connector-setup/bin"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


class _PresentRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # 3xx 以 HTTPError 呈现（连接器旧契约），不跟随


def _opener(redirect="raise"):
    if redirect == "raise":
        return urllib.request.build_opener(_NoRedirect())
    if redirect == "present":
        return urllib.request.build_opener(_PresentRedirect())
    if redirect == "follow":
        return urllib.request.build_opener()
    raise ValueError(f"redirect 只许 raise/present/follow：{redirect!r}")


def _read_body(resp):
    """响应体读取单点：平台替身凭据的 read_response_body 优先
    （surrogate 响应可能需其解包），不可用/失败回退 resp.read()。
    成功与 HTTP 错误体同走此路（connector_gh 旧 _read_body 并入）。"""
    try:
        if _SURROGATE_DIR not in sys.path:
            sys.path.insert(0, _SURROGATE_DIR)
        from dynamic_credentials import read_response_body
        return read_response_body(resp)
    except Exception:
        return resp.read()







def _auth_mode(raw=None):
    raw = raw or os.environ.get(
        "TEAM_AUTH", "surrogate:custom.github")
    kind, _, val = raw.partition(":")
    return kind.strip(), val.strip()


def _apply_auth(request, raw=None):
    kind, val = _auth_mode(raw)
    if kind == "bearer":
        # 调用点已持有令牌值时明示传入（patrol 读 CLERK_GH_TOKEN
        # 核心段）；令牌只进请求头，不落文件/日志。
        if not val:
            raise RuntimeError("bearer 凭据为空")
        request.add_header("Authorization", f"Bearer {val}")
        return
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
            f"未知 TEAM_AUTH 形式：{kind!r}"
            "（只许 surrogate:/file:/env:/bearer:）")


# ---------- REST 打点（ops#437 行 A） ----------

_COUNT_LOCK = threading.Lock()
_PROC = {"last_remaining": None, "last_remaining_at": None,
         "first_at": None, "last_at": None, "last_signal": None}
GM_LEDGER_VERSION = 2


# 组织共用连接 -> tssl-org 标签：该标签只作凭据身份识别，
# 其调用退出用量计数（用户 2026-12-23 裁定，decide
# 6915 作废），不进 gm 段/gm_cum，也不随进程主人落进
# member/clerk-pat。键是连接名（凭据标识本身），不按仓名判。
_ORG_CONN_LABELS = {"custom.github-tssl": "tssl-org"}
_MEMBER_CONN = "custom.github"  # 成员连接名（缺省 surrogate）
_KNOWN_AUTH_LABELS = frozenset(
    {"member", "clerk-pat", "actions-token", "tssl-org"})


def _warn(msg):
    """计数/账本告警单点：只出 stderr，不拦已完成请求、
    不污染 stdout 的 JSON。"""
    print(f"[gh.transport] 警告：{msg}", file=sys.stderr)


def _auth_label(raw=None):
    """凭据身份标签：成员令牌与 Actions 的 github.token 不在同一
    限额池，文员两把凭据必须分开计数，否则残差对账失真。
    raw 为调用点明示 auth（ops#679）：明示凭据优先于环境推断，
    免显式 auth 的调用被环境标签错归池。只认登记过的凭据
    形态：surrogate:custom.github=member、组织连接=tssl-org、
    env:CLERK_GH_TOKEN=clerk-pat、env:GH_BOARD_TOKEN=
    actions-token；其余（未知连接名、未知 env 变量、file:、
    bearer: 未明示 auth_label、未知 kind）一律回 None，
    由 record_response 落 quarantine，绝不默认 member
    把未知池的量算进成员账。"""
    kind, val = _auth_mode(raw)
    if kind == "surrogate" and val in _ORG_CONN_LABELS:
        return _ORG_CONN_LABELS[val]
    if kind == "surrogate" and val in ("", _MEMBER_CONN):
        # 空连接名在 _apply_auth 即缺省成员连接，标签随实际凭据
        return "member"
    if kind == "env" and val == "CLERK_GH_TOKEN":
        return "clerk-pat"
    if kind == "env" and val == "GH_BOARD_TOKEN":
        return "actions-token"
    return None





def _count_file():
    # 账本落点唯一解析 ledger_file()。
    return ledger_file()


def ledger_file():
    """账本落点解析单点（原 connector_gh._ledger_path 并入）：
    TEAM_REST_COUNT_FILE 明示优先；其次 TEAM_CLONE 克隆旁；
    都没有则由本文件位置自动派生克隆根（gh/ 的上级目录，
    即装 shim 的那份克隆）旁。硬编码 ~/workspace/muse-pings
    回退已删：克隆不在该路径的机器会把账落到另一份克隆、
    与写戳捎带的账分叉，派生落点随实际代码走不错账。"""
    if flags.get("TEAM_REST_COUNT_FILE"):
        return flags.get("TEAM_REST_COUNT_FILE")
    clone = flags.get("TEAM_CLONE")
    if clone:
        return os.path.join(clone, ".gm-ledger.json")
    clone_root = os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    return os.path.join(clone_root, ".gm-ledger.json")


def ensure_ledger_file():
    """把账本落点钉进环境（连接器进程无 TEAM_CLONE 时与 team
    写戳捎带同一账），返回落点。"""
    if "TEAM_REST_COUNT_FILE" not in os.environ:
        os.environ["TEAM_REST_COUNT_FILE"] = ledger_file()
    return flags.get("TEAM_REST_COUNT_FILE")


def _gm_fresh():
    # ledger_id 标识一份账本的生命期：fresh checkout 新账本必
    # 换 id，文员发射靠它区分「同一账本重发」与「新账本累加」
    # （first_at 秒级粒度同秒两轮会撞，不作判据）。
    return {"version": GM_LEDGER_VERSION, "gm": {},
            "gm_cum": 0, "gm_quarantine": 0,
            "gm_used": {},
            "first_at": None, "last_at": None,
            "ledger_id": uuid.uuid4().hex}


def _quarantine_file(path, reason):
    """损坏/旧版状态文件隔离：改名留存（不删历史、不静默
    覆写）并 stderr 告警，返回隔离路径；改名失败亦告警
    回 None，调用方照常重建新账。"""
    dest = f"{path}.quarantine-{int(time.time())}-{os.getpid()}"
    n = 1
    while os.path.exists(dest):
        n += 1
        dest = f"{path}.quarantine-{int(time.time())}-{os.getpid()}-{n}"
    try:
        os.replace(path, dest)
    except OSError as e:
        _warn(f"状态文件隔离失败（{reason}）：{path} -> {dest}：{e}；"
              "将重建，旧文件可能被覆写")
        return None
    _warn(f"状态文件{reason}，已隔离到 {dest} 并重建；"
          "隔离件留存备查，不自动迁移旧内容")
    return dest


def _ledger_shape_ok(d):
    """账本结构校验：现行版字段齐全且类型对才认；缺字段/
    类型错即损坏（不再 setdefault 补齐旧形态静默续命）。"""
    if not isinstance(d, dict):
        return False
    if not isinstance(d.get("gm"), dict) \
            or not isinstance(d.get("gm_used"), dict):
        return False
    if any(not isinstance(v, int) or isinstance(v, bool)
           for v in d["gm"].values()):
        return False
    if any(not (isinstance(v, list) and len(v) == 2
                and all(isinstance(x, int) for x in v))
           for v in d["gm_used"].values()):
        return False
    for k in ("gm_cum", "gm_quarantine"):
        if not isinstance(d.get(k), int) \
                or isinstance(d.get(k), bool):
            return False
    for k in ("first_at", "last_at"):
        if d.get(k) is not None and not isinstance(d.get(k), int):
            return False
    return isinstance(d.get("ledger_id"), str) \
        and bool(d["ledger_id"])


def _load_count_file():
    """读账本：不存在回新账（正常首跑）；损坏（JSON 坏/
    结构错）或旧版（version 非现行）隔离原文件、告警、
    回新账重建，绝不静默吞掉后覆写丢历史。调用方持计数锁。"""
    path = _count_file()
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return _gm_fresh()
    except (OSError, ValueError) as e:
        _quarantine_file(path, f"损坏不可读（{type(e).__name__}: {e}）")
        return _gm_fresh()
    if not isinstance(d, dict) \
            or d.get("version") != GM_LEDGER_VERSION:
        ver = d.get("version") if isinstance(d, dict) else type(d).__name__
        _quarantine_file(
            path, f"为旧版/异形态（version={ver!r}，现行 "
            f"{GM_LEDGER_VERSION}）")
        return _gm_fresh()
    if not _ledger_shape_ok(d):
        _quarantine_file(path, "结构损坏（字段缺失或类型错）")
        return _gm_fresh()
    return d


class _CountFileLock:
    """计数文件跨进程锁（同机多 team 进程并发读改写防丢增量）；
    锁不可用时退化为无锁并告警（计数尽力而为，不拖垮
    已完成请求，但不静默吞错）。"""

    def __enter__(self):
        self._f = None
        try:
            import fcntl
            self._f = open(_count_file() + ".lock", "a+")
            fcntl.flock(self._f, fcntl.LOCK_EX)
        except Exception as e:
            _warn(f"账本锁不可用，退化无锁计数（并发可能丢增量）："
                  f"{type(e).__name__}: {e}")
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


def _header_value(headers, name):
    """响应头大小写不敏感查找，缺头回 None。

    headers 可能是 HTTPMessage（.get 本身大小写不敏感），也可能
    是 request_raw 返回的普通 dict——其键大小写随传输层原样保留
    （GitHub 生产形态为 X-RateLimit-*），精确键匹配会恒查不到
    （第二计数器探针曾因此在生产恒回 None）。故先精确 get，
    未中再按 lower 归一扫键。"""
    if headers is None:
        return None
    try:
        v = headers.get(name)
    except Exception:
        return None
    if v is not None:
        return v
    try:
        items = headers.items()
    except Exception:
        return None
    want = name.lower()
    for k, val in items:
        if isinstance(k, str) and k.lower() == want:
            return val
    return None


def _header_int(headers, name):
    try:
        v = _header_value(headers, name)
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




def record_response(method, url, headers, auth_label=None,
                    status=None, message="", auth_raw=None):
    """记一次已收到响应的 REST 调用（成功与 HTTP 错误都记，网络层
    失败未达 GitHub 不记）。纯本地计数＋文件落盘，零 REST；
    计数异常 stderr 告警但绝不抛错拦已完成请求（请求结果
    已定，计数失败只影响账面、必须可见不许静默吞）。
    GraphQL 与 REST gm 聚合（Git 监控切换裁定一）：
    classify_call 排除 /rate_limit、search/graphql、非 core、
    304；无响应与未知凭据标签进隔离计数（quarantine），
    未知 auth 不默认 member。auth_label 为凭据标签。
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
    except Exception as e:
        _warn(f"限流信号捕获失败（不拦已完成请求）："
              f"{type(e).__name__}: {e}")
    try:
        pool = auth_label or _auth_label(auth_raw)
        try:
            resource = _header_value(
                headers, "x-ratelimit-resource") or "core"
        except Exception as e:
            _warn(f"读 x-ratelimit-resource 失败，按 core 计："
                  f"{type(e).__name__}: {e}")
            resource = "core"
        rem = _header_int(headers, "x-ratelimit-remaining")
        reset = _header_int(headers, "x-ratelimit-reset")
        path = urllib.parse.urlparse(url).path
        from reststamp import classify_call
        try:
            kind, value = classify_call(method, path, status, resource)
        except Exception as e:
            _warn(f"classify_call 失败，按 unclassified 计数："
                  f"{type(e).__name__}: {e}")
            kind, value = "count", "unclassified"
        with _COUNT_LOCK, _CountFileLock():
            _now = time.time()
            if _PROC.get("first_at") is None:
                _PROC["first_at"] = _now
            _PROC["last_at"] = _now
            if resource == "core" and rem is not None:
                _PROC["last_remaining"] = rem
                _PROC["last_remaining_at"] = _now
            if kind == "exclude" or pool == "tssl-org":
                # tssl-org 退出用量计数：不落 gm 段、
                # 不动 gm_cum；组织仓单据展示的只读调用本身不受影响。
                return
            d = _load_count_file()
            if d.get("first_at") is None:
                d["first_at"] = int(_now)
            d["last_at"] = int(_now)
            if pool not in _KNOWN_AUTH_LABELS:
                # 未知 auth（未知连接名/env/file:/bearer 未明示
                # 标签/未知标签）：落 quarantine 并告警，
                # 不默认 member 把未知池算进成员账。
                # 只报 auth 形态不报值（bearer 值即令牌，不进日志）
                _warn(f"未知凭据标签 {pool!r}"
                      f"（auth 形态 {_auth_mode(auth_raw)[0]!r}），"
                      f"{method} {path} 落 quarantine 不计入 "
                      "member；明示 auth_label 或登记凭据形态后恢复")
                kind = "quarantine"
            if kind == "quarantine" or reset is None:
                d["gm_quarantine"] = int(d.get("gm_quarantine") or 0) + 1
            else:
                # actor 段：系统进程（world 发布采集/文员）与成员
                # 本人分开归因，饼图才看得出额度被谁吃。明示
                # GM_ACTOR 优先；文员凭据缺省 actor=clerk；成员
                # 本人留空，落戳时由戳主人补。
                actor = os.environ.get("GM_ACTOR") or (
                    "clerk" if pool == "clerk-pat" else "")
                key = f"{int(reset)}|{pool}|{actor}|{value}"
                d["gm"][key] = int(d["gm"].get(key) or 0) + 1
                # 未归因定位：同账本内每（reset|凭据标签）
                # 计数器记响应头 used 的 min/max。账本段合计与
                # used 跨度（max-min+1）之差即同一 job 内同令牌
                # 未入账调用量（外部调用者或未过滤标签），逐 job
                # 可量化，不再靠整窗残差猜来源。只记事实不改计数。
                used = _header_int(headers, "x-ratelimit-used")
                if used is not None:
                    ukey = f"{int(reset)}|{pool}"
                    rng = (d.get("gm_used") or {}).get(ukey)
                    if not (isinstance(rng, list) and len(rng) == 2):
                        rng = [used, used]
                    else:
                        rng = [min(rng[0], used), max(rng[1], used)]
                    d.setdefault("gm_used", {})[ukey] = rng
                d["gm_cum"] = int(d.get("gm_cum") or 0) + 1
            _save_count_file(d)
    except Exception as e:
        # 计数失败告警不抛：请求已完成，结果不许被账面问题
        # 拖垮；但吞错会让残差无声扩大，必须 stderr 可见。
        _warn(f"REST 计数入账失败（不拦已完成请求 "
              f"{method} {url} HTTP {status}）："
              f"{type(e).__name__}: {e}")









# 第二计数器探针端点：GitHub core 至少两个偏移重置窗
# 的计数器，/rate_limit 只报其一；issues 列表实测恒走另一计数器
# （reset 偏移约 935 秒、used 独立推进），其响应头即第二计数器
# 的权威读数。探针本身是一次真实 counted 调用，照常入账本。
COUNTER_B_PROBE_PATH = (
    "/repos/by940528-sudo/muse-pings/issues?per_page=1")


def probe_counter_b_reading(pool, source, auth=None,
                            auth_label=None):
    """以指定凭据探第二计数器一次，取响应头 used/reset 单条读数；
    失败回 None。channel=counter_b，与 /rate_limit 读数同为权威
    总量来源、各自成窗。"""
    try:
        status, headers, _payload = request_raw(
            "GET", COUNTER_B_PROBE_PATH, auth=auth,
            auth_label=auth_label or pool, timeout=30,
            headers={"If-None-Match": "gitmonitor-counter-b"})
        if status not in (200, 304):
            return None
        vals = tuple(_header_int(headers, f"x-ratelimit-{name}")
                     for name in ("used", "remaining", "reset",
                                  "limit"))
        if not all(isinstance(v, int) for v in vals):
            return None
        used, rem, reset, limit = vals
        return {"pool": pool, "resource": "core", "used": used,
                "remaining": rem, "reset": reset, "limit": limit,
                "at": int(time.time()), "source": source,
                "channel": "counter_b"}
    except Exception:
        return None








_ETAG_CACHE = {}  # (auth_label, 凭据摘要, Accept, url) -> 体




_ETAG_LOCK = threading.Lock()


def _etag_get(key):
    with _ETAG_LOCK:
        return _ETAG_CACHE.get(key)


def _etag_put(key, value):
    with _ETAG_LOCK:
        _ETAG_CACHE[key] = value


def _etag_clear():
    with _ETAG_LOCK:
        _ETAG_CACHE.clear()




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


def request_raw(method, path, body=None, headers=None, auth=None,
                auth_label=None, timeout=60, redirect="raise"):
    """gh 传输层唯一 REST 实现（ops#609 R1）：path 为 API 路径
    （带不带前导 / 均可）或完整 URL。返回 (status, headers dict,
    payload bytes)；HTTP 错误不抛、照常返回并打点；网络层失败
    抛 URLError/HTTPException/OSError 且不打点（未达 GitHub）。
    body 可为 dict（JSON 编码）/str/bytes/None。headers 为调用方
    头（Accept 缺省 application/vnd.github+json，显式键优先）。
    auth/auth_label 见文件头；redirect 三态见 _opener（team 面
    raise 防误跟、连接器面 present 呈现 3xx、CI poll 面 follow
    与旧 urlopen 同）。收到响应（含 HTTP 错误）即 record_response
    入同一账本恰一次，打点零新增请求。"""
    if not isinstance(path,str) or not path: raise ValueError("path 须非空 str")
    if path.startswith("http"):
        import urllib.parse as _up
        _h=_up.urlparse(path).hostname
        if _h not in ("api.github.com","github.com","codeload.github.com") and not (_h or "").endswith(".githubusercontent.com"):
            raise ValueError(f"带凭据请求 host 不在白名单: {_h}")
    url = path if path.startswith("http") else API + (
        path if path.startswith("/") else "/" + path)
    if body is None:
        data = None
    elif isinstance(body, bytes):
        data = body
    elif isinstance(body, str):
        data = body.encode()
    else:
        data = json.dumps(body).encode()
    req_headers = {"Accept": "application/vnd.github+json"}
    req_headers.update(headers or {})
    # ETag 条件请求（ops#649）：同进程重复 GET 带 If-None-Match，
    # 304 回缓存体不重拉全量；调用方显式给该头时以调用方为准
    # （repo_read 快照自带 etag 语义，不进本缓存）。
    explicit_etag = any(k.lower() == "if-none-match"
                        for k in req_headers)
    # 键含实际凭据模式与 Accept：不同凭据/呈现形态不串体。
    _kind, _val = _auth_mode(auth)
    etag_key = (auth_label, _kind,
                hashlib.sha256(_val.encode()).hexdigest()[:12],
                req_headers.get("Accept"), url)
    cached = _etag_get(etag_key) if method.upper() == "GET" \
        and not explicit_etag else None
    if cached:
        req_headers["If-None-Match"] = cached[0]
    if method.upper() not in ("GET", "HEAD") \
            and not _is_retryable_read(method, url, body):
        _etag_clear()  # 写后读不许吃写前缓存（GraphQL query 除外）
    if data is not None:
        req_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method,
                                     headers=req_headers)
    # 池标签在发请求时按实际施加的凭据一次绑定：响应到达时
    # 进程/线程的 ambient auth 可能已被并发切换（文员双凭据
    # 会话），记录时再推断会把读数归到另一把凭据的池。
    bound_label = auth_label or _auth_label(auth)
    _apply_auth(request, auth)
    try:
        with _opener(redirect).open(request, timeout=timeout) as resp:
            payload = _read_body(resp)
            if isinstance(payload, str):
                payload = payload.encode()
            record_response(method, url, getattr(resp, "headers", None),
                            auth_label=bound_label, status=resp.status,
                            auth_raw=auth,
                            message=response_message(payload))
            out_headers = dict(getattr(resp, "headers", None) or {})
            if resp.status == 304 and cached:
                return cached[1], dict(cached[2]), cached[3]
            etag = _header_value(out_headers, "etag")
            if method.upper() == "GET" and resp.status == 200 \
                    and etag and not explicit_etag:
                _etag_put(etag_key,
                          (etag, resp.status, out_headers, payload))
            return resp.status, out_headers, payload
    except urllib.error.HTTPError as e:
        payload = _read_body(e)
        if isinstance(payload, str):
            payload = payload.encode()
        record_response(method, url, getattr(e, "headers", None),
                        auth_label=bound_label, status=e.code, auth_raw=auth,
                        message=response_message(payload))
        if e.code == 304 and cached:
            return cached[1], dict(cached[2]), cached[3]
        return e.code, dict(e.headers or {}), payload


def download(url, timeout=300, headers=None):
    """签名地址下载（不带 Authorization，签名本身授权；不入
    REST 账）。原 connector_gh._download 并入gh 传输层。"""
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = _read_body(resp)
        # 与 request_raw 同口径 bytes 兜底（首审建议）：surrogate
        # 读体可能回 str，签名 zipball 消费者要 bytes。
        if isinstance(payload, str):
            payload = payload.encode()
        return payload


def _request(method, url, body=None, timeout=60, auth=None,
             auth_label=None):
    """team 面形态：request_raw 之上加无副作用读重试与 JSON
    解析，返回 (status, data)；网络层失败返回 (0, 说明)，
    HTTP 错误返回 (状态码, 解析后响应)，不吞错。瞬时网络失败
    （含响应中途截断 IncompleteRead/连接重置，ops#563）对无副
    作用读重试至多 2 次；写不重试（结果未知时由调用方读回
    判读）。每次实际收到响应在 request_raw 内入账恰一次，
    重试的失败尝试未达 GitHub 不入账。"""
    attempts = 3 if _is_retryable_read(method, url, body) else 1
    last = None
    for attempt in range(attempts):
        try:
            status, _headers, payload = request_raw(
                method, url, body, auth=auth, auth_label=auth_label,
                timeout=timeout)
        except (urllib.error.URLError, http.client.HTTPException,
                ConnectionError, TimeoutError, OSError) as e:
            last = f"network error: {type(e).__name__}: {e}"
            if attempt + 1 < attempts:
                time.sleep(0.3 * (attempt + 1))
                continue
            return 0, last
        text = payload.decode()
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text
    return 0, last or "network error: unknown"




def call_api(method, repo, path, body=None, timeout=60, auth=None,
             auth_label=None):
    """调用任意 REST 路径（{API}/repos/<repo>/<path>），供 team 读单据现状用。
    timeout 为单请求超时秒（缺省 60 与历史一致；有总预算的查询面
    传 min(单请求上限, 剩余预算)，by940528-sudo/muse-ops#379 板行 3832）。"""
    return _request(method, f"{API}/repos/{repo}/{path}", body,
                    timeout=timeout, auth=auth, auth_label=auth_label)











