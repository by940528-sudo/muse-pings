#!/usr/bin/env python3
"""gh.transport — GitHub 唯一传输实现（by940528-sudo/muse-ops#649）。

鉴权、打点账本、重定向/重试、ETag 条件请求只此一处；上层只调
gh 包登记接口，不自拼 urllib/凭据/账本。认证来源 TEAM_AUTH：
surrogate:<连接名>（缺省 surrogate:custom.github）/ file:<路径> /
env:<变量名>，后两形态以 Bearer 发送。

接口：request_raw(method, path, ...) -> (status, headers, bytes)；
download(url) -> bytes（签名地址、无凭据不入账）；call/call_api/
call_root/call_graphql -> (status, data)；get_sha/put_contents/
delete_contents；ledger_file/ensure_ledger_file/snapshot_counts/
probe_core_reading/single_doc_readings/
peek_stamp_delta/commit_stamp_delta/last_rate_signal/
last_response_remaining/route_bucket/record_response/set_thread_auth。
HTTP 错误照常返回并入账，网络层失败抛异常（_request 形态回
(0, 说明)）且不入账；无副作用读瞬时失败重试至多 2 次，写不重试。
GET 带 ETag 缓存：同进程重复读发 If-None-Match，304 回缓存体
不重拉全量；写请求清 ETag 缓存防读到写前状态。
REST 打点按方法＋路由模板＋仓＋凭据身份分桶，GraphQL 单列。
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


_AUTH_LOCAL = threading.local()


def set_thread_auth(raw):
    """线程级 TEAM_AUTH 覆盖（ops#563 文员按仓并行快照）：env 是
    进程全局、并行切换会串凭据；覆盖只作用当前线程，传 None 清除。
    返回旧值供恢复。"""
    old = getattr(_AUTH_LOCAL, "raw", None)
    _AUTH_LOCAL.raw = raw
    return old


def _auth_mode(raw=None):
    raw = raw or getattr(_AUTH_LOCAL, "raw", None) or os.environ.get(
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
_PROC = {"buckets": {}, "last_used": None, "last_remaining": None,
         "last_reset": None, "graphql_total": 0, "first_at": None,
         "last_at": None, "last_signal": None, "readings": {}}


# 组织共用连接 -> 它自己桶的标签：组织令牌是独立限额桶（独立
# 重置时刻），哪个进程用它都记它自己的池，不许随进程主人落进
# member/clerk-pat。键是连接名（凭据标识本身），不按仓名判。
_ORG_CONN_LABELS = {"custom.github-tssl": "tssl-org"}


def _auth_label(raw=None):
    """凭据身份标签：成员令牌与 Actions 的 github.token 不在同一
    限额池，文员两把凭据必须分开计数，否则残差对账失真。
    raw 为调用点明示 auth（ops#679）：明示凭据优先于环境推断，
    免显式 auth 的调用被环境标签错归池；bearer 明示须同时给
    auth_label（令牌值本身判不出池），未给时回退环境推断。
    surrogate 按连接名分池：组织共用连接（_ORG_CONN_LABELS）
    是它自己桶的独立标签，不随进程主人变。"""
    kind, val = _auth_mode(raw)
    if kind == "surrogate" and val in _ORG_CONN_LABELS:
        return _ORG_CONN_LABELS[val]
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
    # 账本落点唯一解析 ledger_file()（首审必改 3）：原此处自有一套
    # TEAM_REST_COUNT_FILE→文件旁，与 ledger_file 的 TEAM_CLONE/
    # 固定克隆解析分叉，patrol 等不钉环境路径入账会落异账；现转调
    # 单点，record_response/peek/commit 全部同落点。
    return ledger_file()


def ledger_file():
    """账本落点解析单点（原 connector_gh._ledger_path 并入）：
    TEAM_REST_COUNT_FILE 明示优先；其次 TEAM_CLONE 克隆旁；再次
    本机固定克隆 ~/workspace/muse-pings 旁（装 shim 的克隆与跑
    team 的克隆不一致时计数也不落错账）；都没有才落本文件旁。"""
    if flags.get("TEAM_REST_COUNT_FILE"):
        return flags.get("TEAM_REST_COUNT_FILE")
    clone = flags.get("TEAM_CLONE")
    if clone:
        return os.path.join(clone, ".rest-counts.json")
    main_clone = os.path.expanduser("~/workspace/muse-pings")
    if os.path.isdir(main_clone):
        return os.path.join(main_clone, ".rest-counts.json")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        ".rest-counts.json")


def ensure_ledger_file():
    """把账本落点钉进环境（连接器进程无 TEAM_CLONE 时与 team
    写戳捎带同一账），返回落点。"""
    if "TEAM_REST_COUNT_FILE" not in os.environ:
        os.environ["TEAM_REST_COUNT_FILE"] = ledger_file()
    return flags.get("TEAM_REST_COUNT_FILE")


def _load_count_file():
    try:
        with open(_count_file(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            for k, v in (("reset", None), ("buckets", {}),
                         ("reported", {}), ("pending", {}),
                         ("last_used", None), ("last_remaining", None),
                         ("readings", {}), ("seg_buckets", {}),
                         ("seg_reported", {})):
                d.setdefault(k, v)
            return d
    except (OSError, ValueError):
        pass
    return {"reset": None, "buckets": {}, "reported": {},
            "pending": {}, "last_used": None, "last_remaining": None,
            "readings": {}, "seg_buckets": {}, "seg_reported": {}}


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


def _merge_reading(readings, pool, resource, used, rem, reset, limit,
                   at):
    """读数按 (凭据池, resource) 分开记（ops#679）：旧口径全进程
    只有一个 last_used，clerk 进程里 clerk-pat 与 actions-token
    两池、core 与 search/graphql 两 resource 的响应头互相覆盖，
    序列分钟内大幅摆动、不可切窗。每条读数带池/resource/reset/
    记录时刻；同一 reset 窗内只升不降（并行响应乱序到达、或
    同池交错低读数不得把包络拉低，低读数计数 dropped_low 披露
    不静默吞），reset 变新才换窗。返回是否更新了包络。"""
    if used is None and rem is None:
        return False
    key = f"{pool}|{resource}"
    prev = readings.get(key)
    if prev is not None and reset is not None \
            and prev.get("reset") is not None:
        if reset < prev["reset"]:
            prev["dropped_low"] = prev.get("dropped_low", 0) + 1
            return False
        if reset == prev["reset"] and used is not None \
                and prev.get("used") is not None \
                and used < prev["used"]:
            prev["dropped_low"] = prev.get("dropped_low", 0) + 1
            return False
    readings[key] = {"pool": pool, "resource": resource,
                     "used": used, "remaining": rem,
                     "reset": reset, "limit": limit, "at": at,
                     "dropped_low": (prev or {}).get("dropped_low", 0)}
    return True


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
                    status=None, message="", auth_raw=None):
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
        pool = auth_label or _auth_label(auth_raw)
        try:
            resource = (headers.get("x-ratelimit-resource")
                        if headers is not None else None) or "core"
        except Exception:
            resource = "core"
        used = _header_int(headers, "x-ratelimit-used")
        rem = _header_int(headers, "x-ratelimit-remaining")
        reset = _header_int(headers, "x-ratelimit-reset")
        limit = _header_int(headers, "x-ratelimit-limit")
        if urllib.parse.urlparse(url).path.rstrip("/") == "/graphql":
            with _COUNT_LOCK:
                _PROC["graphql_total"] = _PROC.get("graphql_total", 0) + 1
                # GraphQL 读数单列 resource=graphql（ops#679），
                # 不覆盖 core 的 last_used/remaining/reset。
                _merge_reading(_PROC.setdefault("readings", {}), pool,
                               "graphql", used, rem, reset, limit,
                               int(time.time()))
            return
        bucket = route_bucket(method, url, auth_label=pool)
        with _COUNT_LOCK, _CountFileLock():
            _PROC["buckets"][bucket] = _PROC["buckets"].get(bucket, 0) + 1
            _now = time.time()
            if _PROC.get("first_at") is None:
                _PROC["first_at"] = _now
            _PROC["last_at"] = _now
            _merge_reading(_PROC.setdefault("readings", {}), pool,
                           resource, used, rem, reset, limit,
                           int(_now))
            # 旧字段 last_used/last_remaining/last_reset 只认
            # core resource（ops#679）：search 等独立桶读数不再
            # 覆盖 core 序列；多池进程里它仍是最近 core 响应，
            # 池别以 readings 为准，消费者不得再拿它当某池读数。
            if resource == "core":
                if used is not None:
                    _PROC["last_used"] = used
                if rem is not None:
                    _PROC["last_remaining"] = rem
                    _PROC["last_remaining_at"] = time.time()
                if reset is not None:
                    _PROC["last_reset"] = reset
            d = _load_count_file()
            _merge_reading(d.setdefault("readings", {}), pool,
                           resource, used, rem, reset, limit,
                           int(_now))
            # 按限额窗滚动：窗已过且见到新 reset 时，未上报增量先
            # 折进 pending 携带，累计清零，不丢窗尾计数。
            if (resource == "core" and reset is not None
                    and d.get("reset") is not None
                    and reset != d["reset"] and time.time() >= d["reset"]):
                for k, v in (d.get("buckets") or {}).items():
                    left = v - (d.get("reported") or {}).get(k, 0)
                    if left > 0:
                        d["pending"][k] = d["pending"].get(k, 0) + left
                d["buckets"], d["reported"] = {}, {}
            if resource == "core" and reset is not None:
                d["reset"] = reset
            d["buckets"][bucket] = d["buckets"].get(bucket, 0) + 1
            if reset is not None:
                # 按 (resource, 该桶当前 reset) 分开累计：
                # reset 只在响应到达的这一刻可见，戳区间跨重置点
                # 时唯有此处能精确切分；戳写出按段给出，对账按段
                # 整段入窗，不再按区间时长分摊。
                seg_key = f"{resource}|{int(reset)}|{bucket}"
                d.setdefault("seg_buckets", {})[seg_key] = \
                    d["seg_buckets"].get(seg_key, 0) + 1
            if pool == "member":
                # 成员池本机累计：只增不减、窗滚动不清，
                # 随戳 rest_cum 上报，采集漏读中间戳可差分补回。
                d["cum_member"] = int(d.get("cum_member") or 0) + 1
            if resource == "core" and used is not None:
                d["last_used"] = used
            if resource == "core" and rem is not None:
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
                # 按池/resource 分开的读数包络（ops#679），每条
                # 带 pool/resource/used/remaining/reset/limit/at；
                # 发射端补 source 即成单一口径读数序列。
                # 包络只作进程内观测：同池同 resource 的响应头
                # 仍可来自不同端点族、报不同 used/reset，整包
                # 不是单一桶序列，禁止整包写进机器文档；文档
                # readings 只许 probe_core_reading 的单条读数。
                "readings": [dict(v) for _k, v in sorted(
                    (_PROC.get("readings") or {}).items())],
                # 增量所属区间（ops#488 板行 3679）：采集侧按区间
                # 分摊归窗，不按落戳/快照时刻整段归窗。
                "interval_start": _PROC.get("first_at"),
                "interval_end": _PROC.get("last_at")}


def probe_core_reading(pool, source, auth=None, auth_label=None):
    """机器文档的唯一读数通道：以文档 pool 对应凭据直读
    GET /rate_limit 一次（该端点不计 core 额度），只取 core
    段，返回单条 reading dict；失败或形态不合回 None，发射端
    据此发空 readings，不许回退响应头包络。

    为什么不用响应头包络：同一凭据、同一 resource=core 的
    响应头按端点族分成两套 used/reset（实测 pulls/contents/
    commits 一套、issues/comments/git/trees 另一套），包络按
    (pool, resource) 合并后天然是双重置链，与 /rate_limit
    直读的单链不一致。固定凭据＋固定观测通道才是一个桶的
    读数。pool/source/auth 由发射端明示，不靠环境推断。"""
    try:
        status, _headers, payload = request_raw(
            "GET", "/rate_limit", auth=auth,
            auth_label=auth_label or pool, timeout=30)
        if status != 200:
            return None
        data = json.loads(payload.decode())
        core = (data.get("resources") or {}).get("core") or {}
        vals = (core.get("used"), core.get("remaining"),
                core.get("reset"), core.get("limit"))
        if not all(isinstance(v, int) and not isinstance(v, bool)
                   for v in vals):
            return None
        used, rem, reset, limit = vals
        return {"pool": pool, "resource": "core", "used": used,
                "remaining": rem, "reset": reset, "limit": limit,
                "at": int(time.time()), "source": source,
                "channel": "rate_limit"}
    except Exception:
        return None


def single_doc_readings(probe, pool, source):
    """文档 readings 契约门：只许 probe 单读数入档，且 pool/
    resource/source/channel 须与文档声明一致；不合或无 probe
    一律回空列表（集合只许变小，不回退包络）。
    返回 (readings, probe_status)。"""
    if not isinstance(probe, dict):
        return [], "missing"
    if (probe.get("pool") != pool
            or probe.get("resource") != "core"
            or probe.get("source") != source
            or probe.get("channel") != "rate_limit"
            or probe.get("used") is None
            or probe.get("reset") is None
            or probe.get("at") is None):
        return [], "rejected"
    return [dict(probe)], "ok"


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
        # used/remaining/reset 只认 member|core 包络读数：本机
        # 零星其它凭据池支出不许顶掉成员池读数，无 member 读数
        # 时回 None，不回退无池别的 last_* 裸标量（最近一次
        # core 响应可能属任何凭据桶，拿它当成员池读数正是
        # 测量假象来源）。快照带 pool/resource/reading_at，
        # 消费端凭池别判读；戳本身只带归因两行，不带池级字段。
        _m = (d.get("readings") or {}).get("member|core") or {}
        # 分段增量：seg_buckets 按 (resource, reset)
        # 累计、seg_reported 为已随戳上报水位；增量按段成形，
        # 各段之和恒等于同期平桶增量（带 reset 的调用全入段）。
        _seg_by_key = {}
        for k, v in (d.get("seg_buckets") or {}).items():
            left = v - (d.get("seg_reported") or {}).get(k, 0)
            if left > 0:
                _seg_by_key[k] = left
        _seg_grouped = {}
        for k in sorted(_seg_by_key):
            _res, _rst, _bkt = k.split("|", 2)
            _seg_grouped.setdefault((int(_rst), _res), {})[_bkt] = \
                _seg_by_key[k]
        segments = [{"reset": r, "resource": res, "buckets": b}
                    for (r, res), b in sorted(_seg_grouped.items())]
        snap = {"buckets": dict(d.get("buckets") or {}),
                "pending": dict(d.get("pending") or {}),
                "segments": segments,
                "seg_buckets": dict(d.get("seg_buckets") or {}),
                "pool": "member" if _m else None,
                "resource": "core" if _m else None,
                "reading_at": _m.get("at"),
                "reset": _m.get("reset"),
                "cum_member": (int(d["cum_member"])
                               if d.get("cum_member") is not None
                               else None)}
        return (dict(sorted(delta.items())), _m.get("used"),
                _m.get("remaining"), snap)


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
            # 分段销账：seg_reported 推进到 peek 时的
            # 分段累计；已全报且窗早已结束的段顺手清掉，免计数
            # 文件随窗数无限增长。
            for k, v in ((snap or {}).get("seg_buckets") or {}).items():
                if v <= (d.get("seg_buckets") or {}).get(k, 0):
                    d.setdefault("seg_reported", {})[k] = max(
                        d["seg_reported"].get(k, 0), v)
            _seg_cutoff = int(time.time()) - 7200
            for k in list((d.get("seg_buckets") or {}).keys()):
                try:
                    _seg_reset = int(k.split("|", 2)[1])
                except (IndexError, ValueError):
                    continue
                if _seg_reset < _seg_cutoff and \
                        (d.get("seg_reported") or {}).get(k, 0) >= \
                        d["seg_buckets"].get(k, 0):
                    d["seg_buckets"].pop(k, None)
                    d["seg_reported"].pop(k, None)
            _save_count_file(d)
    except Exception:
        pass


_ETAG_CACHE = {}  # (auth_label, 凭据摘要, Accept, url) -> 体
_WRITE_LISTENERS = []


def register_write_listener(fn):
    """登记写失效回调：任一非读请求经本层发出即通知
    （gh.Client 缓存失效单点）。"""
    if fn not in _WRITE_LISTENERS:
        _WRITE_LISTENERS.append(fn)


def _notify_write():
    for fn in list(_WRITE_LISTENERS):
        fn()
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


def _reset_counts_for_test():
    _etag_clear()
    with _COUNT_LOCK:
        _PROC.update({"buckets": {}, "last_used": None,
                      "last_remaining": None, "last_remaining_at": None,
                      "last_reset": None,
                      "graphql_total": 0, "first_at": None,
                      "last_at": None, "last_signal": None,
                      "readings": {}})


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
        _notify_write()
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
            etag = out_headers.get("ETag") or out_headers.get("etag")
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


def call(method, repo, path, body=None, ref=None, timeout=60):
    """调用 Contents API。返回 (status, data)；网络层失败返回 (0, 说明)。
    ref 非空时 GET 带 ?ref=<分支>（读非默认分支文件，如 stamps 分支）。"""
    url = f"{API}/repos/{repo}/contents/{urllib.parse.quote(path, safe='/')}"
    if ref:
        url += "?ref=" + urllib.parse.quote(ref, safe="")
    return _request(method, url, body, timeout=timeout)


def call_api(method, repo, path, body=None, timeout=60, auth=None,
             auth_label=None):
    """调用任意 REST 路径（{API}/repos/<repo>/<path>），供 team 读单据现状用。
    timeout 为单请求超时秒（缺省 60 与历史一致；有总预算的查询面
    传 min(单请求上限, 剩余预算)，by940528-sudo/muse-ops#379 板行 3832）。"""
    return _request(method, f"{API}/repos/{repo}/{path}", body,
                    timeout=timeout, auth=auth, auth_label=auth_label)


def call_root(method, path, body=None, timeout=60, auth=None,
              auth_label=None):
    """调用 API 根路径（{API}/<path>，如 rate_limit），供 team 写戳时查
    GitHub 限额用。"""
    return _request(method, f"{API}/{path}", body, timeout=timeout,
                    auth=auth, auth_label=auth_label)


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


def delete_contents(repo, path, message, sha=None, branch=None):
    """删仓内文件（归档移行用）：Contents API DELETE 须带现行 blob sha。"""
    body = {"message": message}
    if sha:
        body["sha"] = sha
    if branch:
        body["branch"] = branch
    return call("DELETE", repo, path, body)

